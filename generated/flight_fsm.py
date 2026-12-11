"""비행 제어 상태 기계. avmbd.codegen 이 state_model.json 에서 생성했다. 손으로 고치지 않는다.

model_sha256: f9b66ae599cadfe75f49d5ba047a536e05658aa953676b51e5299a08e6ddba85
고칠 것이 있으면 모델이나 생성기를 고치고 다시 생성한다.
"""

STATES = ('PAD', 'BOOST', 'COAST', 'APOGEE', 'DESCENT', 'RECOVERY', 'SAFE')
INITIAL_STATE = 'PAD'
INPUT_MESSAGES = ('IMU_DATA', 'BARO_DATA', 'GNSS_DATA', 'BATT_DATA', 'GND_CMD')      # 메시지 흐름에서 프로세서 모듈이 받는 메시지
OUTPUT_MESSAGES = ('PYRO_CMD', 'STATE_EVT', 'FAULT_EVT', 'TELEMETRY', 'BEACON')    # 메시지 흐름에서 프로세서 모듈이 내보내는 메시지
TELEMETRY_PERIOD_MS = 100
BEACON_PERIOD_MS = 1000
# 입력 메시지의 필드 검사 표 (interfaces.yaml). int, num 은 (종류, 최소, 최대), enum 은 (종류, 허용 값)
FIELD_RANGES = {
    'IMU_DATA': {
        'accel_z': ('num', -160, 160),
        'seq': ('int', 0, 65535),
    },
    'BARO_DATA': {
        'altitude_m': ('num', 0, 5000),
        'pressure_pa': ('num', 10000, 110000),
    },
    'GNSS_DATA': {
        'lat_deg': ('num', -90, 90),
        'lon_deg': ('num', -180, 180),
        'alt_m': ('num', -500, 20000),
        'fix': ('int', 0, 3),
    },
    'BATT_DATA': {
        'voltage_v': ('num', 0, 12),
    },
    'GND_CMD': {
        'cmd': ('enum', ('ARM', 'DISARM')),
    },
}


def _in_range(mid, payload):
    """@trace SRS-024
    입력 메시지가 받는 메시지이고 모든 필드가 있으며 값이 범위 안이면 True.
    """
    fields = FIELD_RANGES.get(mid)
    if fields is None or not isinstance(payload, dict):
        return False
    for name, spec in fields.items():
        if name not in payload:
            return False
        value = payload[name]
        if spec[0] == "enum":
            if value not in spec[1]:
                return False
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        if spec[0] == "int" and not isinstance(value, int):
            return False
        if value != value or not spec[1] <= value <= spec[2]:
            return False
    return True


def _next_due(due, t, period):
    """@trace SRS-032 SRS-033 SRS-034 SRS-048
    주기 송신의 다음 예정 시각. 예정 시각에 맞춰 더해 간격이 밀리지 않게 하고,
    입력이 한 주기 넘게 끊겼으면 지금 시각부터 다시 센다.
    """
    return due + period if t - due < period else t + period


class FlightFsm:
    """step(msg) 로 입력 메시지를 하나씩 받고, 그 메시지로 내보낸 메시지 목록을 돌려준다. state 는 현재 상태."""

    def __init__(self):
        """@trace SRS-002 SRS-011 SRS-019 SRS-038
        보관하는 값은 메시지 종류마다 마지막 표본 하나와 연속 개수뿐이다.
        """
        self.state = INITIAL_STATE
        self._armed = False
        self._pyro_sent = False
        self._last = {}          # 메시지 ID -> 마지막으로 받은 payload
        self._last_t = {}        # 메시지 ID -> 마지막으로 받은 시각
        self._enter_t = {}       # 상태 -> 그 상태로 전이한 시각
        self._run = {
            "IMU_DATA.accel_z >= 30": 0,
            "BATT_DATA.voltage_v < 6.6": 0,
            "IMU_DATA.accel_z < 0": 0,
            "BARO_DATA.altitude_m < prev": 0,
            "abs(BARO_DATA.altitude_m - prev) <= 0.1": 0,
        }
        self._telemetry_due = None
        self._beacon_due = None

    def step(self, msg):
        """@trace SRS-024 SRS-035 SRS-036
        메시지 하나를 처리한다. 범위를 벗어난 메시지는 상태 판단에 쓰지 않고 버리며,
        주기 송신은 그 시각으로 계속 본다. 파일이나 네트워크에 접근하지 않는다.
        """
        t = msg["t_ms"]
        mid = msg["message_id"]
        p = msg["payload"]
        out = []
        if _in_range(mid, p):
            prev = self._last.get(mid)
            prev_t = self._last_t.get(mid)
            self._update_runs(mid, p, prev)
            self._last[mid] = p
            self._last_t[mid] = t
            self._dispatch(t, mid, p, prev_t, out)
        self._periodic(t, out)
        return out

    def _update_runs(self, mid, p, prev):
        """@trace SRS-002 SRS-038
        연속 개수를 갱신한다. 그 메시지 종류의 표본만 세고, 조건에 맞지 않으면 0 으로 되돌린다.
        prev 는 바로 앞에 받은 같은 종류의 표본이며 없으면 조건은 거짓이다.
        """
        if mid == "IMU_DATA":
            self._run["IMU_DATA.accel_z >= 30"] = self._run["IMU_DATA.accel_z >= 30"] + 1 if p["accel_z"] >= 30 else 0
            self._run["IMU_DATA.accel_z < 0"] = self._run["IMU_DATA.accel_z < 0"] + 1 if p["accel_z"] < 0 else 0
        elif mid == "BARO_DATA":
            self._run["BARO_DATA.altitude_m < prev"] = self._run["BARO_DATA.altitude_m < prev"] + 1 if prev is not None and p["altitude_m"] < prev["altitude_m"] else 0
            self._run["abs(BARO_DATA.altitude_m - prev) <= 0.1"] = self._run["abs(BARO_DATA.altitude_m - prev) <= 0.1"] + 1 if prev is not None and round(abs(p["altitude_m"] - prev["altitude_m"]), 9) <= 0.1 else 0
        elif mid == "BATT_DATA":
            self._run["BATT_DATA.voltage_v < 6.6"] = self._run["BATT_DATA.voltage_v < 6.6"] + 1 if p["voltage_v"] < 6.6 else 0

    def _dispatch(self, t, mid, p, prev_t, out):
        """@trace SRS-003 SRS-004 SRS-005 SRS-006 SRS-007 SRS-008 SRS-010 SRS-011 SRS-012 SRS-013 SRS-014 SRS-017 SRS-018 SRS-022 SRS-023 SRS-025 SRS-026 SRS-027 SRS-029 SRS-031
        현재 상태의 전이를 priority 순(같으면 전이 ID 순)으로 보고 조건이 참인 첫 전이 하나만 실행한다.
        현재 상태에 그 메시지를 쓰는 전이가 없으면 아무것도 하지 않는다.
        """
        if self.state == "PAD":
            if mid == "GND_CMD" and self._tr_01(t, mid, p, prev_t, out):
                return
            if mid == "IMU_DATA" and self._tr_02(t, mid, p, prev_t, out):
                return
            if mid == "GND_CMD" and self._tr_03(t, mid, p, prev_t, out):
                return
            if mid == "GND_CMD" and self._tr_04(t, mid, p, prev_t, out):
                return
        elif self.state == "BOOST":
            if self._tr_05(t, mid, p, prev_t, out):
                return
            if mid == "BATT_DATA" and self._tr_06(t, mid, p, prev_t, out):
                return
            if mid == "IMU_DATA" and self._tr_07(t, mid, p, prev_t, out):
                return
            if self._tr_08(t, mid, p, prev_t, out):
                return
        elif self.state == "COAST":
            if self._tr_09(t, mid, p, prev_t, out):
                return
            if mid == "BATT_DATA" and self._tr_10(t, mid, p, prev_t, out):
                return
            if mid == "BARO_DATA" and self._tr_11(t, mid, p, prev_t, out):
                return
            if self._tr_12(t, mid, p, prev_t, out):
                return
        elif self.state == "APOGEE":
            if self._tr_13(t, mid, p, prev_t, out):
                return
            if mid == "BATT_DATA" and self._tr_14(t, mid, p, prev_t, out):
                return
            if mid == "BARO_DATA" and self._tr_15(t, mid, p, prev_t, out):
                return
        elif self.state == "DESCENT":
            if self._tr_16(t, mid, p, prev_t, out):
                return
            if mid == "BATT_DATA" and self._tr_17(t, mid, p, prev_t, out):
                return
            if mid == "BARO_DATA" and self._tr_18(t, mid, p, prev_t, out):
                return
        elif self.state == "SAFE":
            if mid == "BARO_DATA" and self._tr_19(t, mid, p, prev_t, out):
                return
            if mid == "BARO_DATA" and self._tr_20(t, mid, p, prev_t, out):
                return

    def _tr_01(self, t, mid, p, prev_t, out):
        """@trace SRS-003 SRS-005
        TR-01 PAD -> PAD (GND_CMD)
        조건: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
        동작: set armed
        """
        if not (p["cmd"] == 'ARM' and ("GNSS_DATA" in self._last and self._last["GNSS_DATA"]["fix"] == 3) and ("BATT_DATA" in self._last and self._last["BATT_DATA"]["voltage_v"] >= 7.0)):
            return False
        self._armed = True
        return True

    def _tr_02(self, t, mid, p, prev_t, out):
        """@trace SRS-007 SRS-008
        TR-02 PAD -> BOOST (IMU_DATA)
        조건: armed and run(IMU_DATA.accel_z >= 30) >= 5
        동작: none
        """
        if not (self._armed and self._run["IMU_DATA.accel_z >= 30"] >= 5):
            return False
        self._enter("BOOST", t, out)
        return True

    def _tr_03(self, t, mid, p, prev_t, out):
        """@trace SRS-003 SRS-005 SRS-006
        TR-03 PAD -> PAD (GND_CMD)
        조건: GND_CMD.cmd == ARM and not(last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0)
        동작: emit FAULT_EVT(code=ARM_REJECTED)
        """
        if not (p["cmd"] == 'ARM' and not (("GNSS_DATA" in self._last and self._last["GNSS_DATA"]["fix"] == 3) and ("BATT_DATA" in self._last and self._last["BATT_DATA"]["voltage_v"] >= 7.0))):
            return False
        out.append({"message_id": "FAULT_EVT", "payload": {"code": 'ARM_REJECTED', "state": "PAD"}})
        return True

    def _tr_04(self, t, mid, p, prev_t, out):
        """@trace SRS-003
        TR-04 PAD -> PAD (GND_CMD)
        조건: GND_CMD.cmd == DISARM
        동작: clear armed
        """
        if not (p["cmd"] == 'DISARM'):
            return False
        self._armed = False
        return True

    def _tr_05(self, t, mid, p, prev_t, out):
        """@trace SRS-022 SRS-023 SRS-026
        TR-05 BOOST -> SAFE (ANY)
        조건: since_last(IMU_DATA) > 200
        동작: emit FAULT_EVT(code=IMU_LOST)
        """
        if not (self._since_last("IMU_DATA", t, mid, prev_t) > 200):
            return False
        self._enter("SAFE", t, out)
        out.append({"message_id": "FAULT_EVT", "payload": {"code": 'IMU_LOST', "state": "SAFE"}})
        return True

    def _tr_06(self, t, mid, p, prev_t, out):
        """@trace SRS-026 SRS-029 SRS-031
        TR-06 BOOST -> SAFE (BATT_DATA)
        조건: run(BATT_DATA.voltage_v < 6.6) >= 10
        동작: emit FAULT_EVT(code=LOW_BATT)
        """
        if not (self._run["BATT_DATA.voltage_v < 6.6"] >= 10):
            return False
        self._enter("SAFE", t, out)
        out.append({"message_id": "FAULT_EVT", "payload": {"code": 'LOW_BATT', "state": "SAFE"}})
        return True

    def _tr_07(self, t, mid, p, prev_t, out):
        """@trace SRS-010
        TR-07 BOOST -> COAST (IMU_DATA)
        조건: run(IMU_DATA.accel_z < 0) >= 5
        동작: none
        """
        if not (self._run["IMU_DATA.accel_z < 0"] >= 5):
            return False
        self._enter("COAST", t, out)
        return True

    def _tr_08(self, t, mid, p, prev_t, out):
        """@trace SRS-011 SRS-013 SRS-014
        TR-08 BOOST -> APOGEE (ANY)
        조건: since_enter(BOOST) >= 25000
        동작: emit PYRO_CMD(channel=DROGUE, duration_ms=1000)
        """
        if not (self._since_enter("BOOST", t) >= 25000):
            return False
        self._enter("APOGEE", t, out)
        self._emit_pyro(out, {"channel": 'DROGUE', "duration_ms": 1000})
        return True

    def _tr_09(self, t, mid, p, prev_t, out):
        """@trace SRS-022 SRS-023 SRS-026
        TR-09 COAST -> SAFE (ANY)
        조건: since_last(IMU_DATA) > 200
        동작: emit FAULT_EVT(code=IMU_LOST)
        """
        if not (self._since_last("IMU_DATA", t, mid, prev_t) > 200):
            return False
        self._enter("SAFE", t, out)
        out.append({"message_id": "FAULT_EVT", "payload": {"code": 'IMU_LOST', "state": "SAFE"}})
        return True

    def _tr_10(self, t, mid, p, prev_t, out):
        """@trace SRS-026 SRS-029 SRS-031
        TR-10 COAST -> SAFE (BATT_DATA)
        조건: run(BATT_DATA.voltage_v < 6.6) >= 10
        동작: emit FAULT_EVT(code=LOW_BATT)
        """
        if not (self._run["BATT_DATA.voltage_v < 6.6"] >= 10):
            return False
        self._enter("SAFE", t, out)
        out.append({"message_id": "FAULT_EVT", "payload": {"code": 'LOW_BATT', "state": "SAFE"}})
        return True

    def _tr_11(self, t, mid, p, prev_t, out):
        """@trace SRS-012 SRS-014
        TR-11 COAST -> APOGEE (BARO_DATA)
        조건: run(BARO_DATA.altitude_m < prev) >= 5
        동작: emit PYRO_CMD(channel=DROGUE, duration_ms=1000)
        """
        if not (self._run["BARO_DATA.altitude_m < prev"] >= 5):
            return False
        self._enter("APOGEE", t, out)
        self._emit_pyro(out, {"channel": 'DROGUE', "duration_ms": 1000})
        return True

    def _tr_12(self, t, mid, p, prev_t, out):
        """@trace SRS-013 SRS-014
        TR-12 COAST -> APOGEE (ANY)
        조건: since_enter(BOOST) >= 25000
        동작: emit PYRO_CMD(channel=DROGUE, duration_ms=1000)
        """
        if not (self._since_enter("BOOST", t) >= 25000):
            return False
        self._enter("APOGEE", t, out)
        self._emit_pyro(out, {"channel": 'DROGUE', "duration_ms": 1000})
        return True

    def _tr_13(self, t, mid, p, prev_t, out):
        """@trace SRS-022 SRS-023 SRS-026
        TR-13 APOGEE -> SAFE (ANY)
        조건: since_last(IMU_DATA) > 200
        동작: emit FAULT_EVT(code=IMU_LOST)
        """
        if not (self._since_last("IMU_DATA", t, mid, prev_t) > 200):
            return False
        self._enter("SAFE", t, out)
        out.append({"message_id": "FAULT_EVT", "payload": {"code": 'IMU_LOST', "state": "SAFE"}})
        return True

    def _tr_14(self, t, mid, p, prev_t, out):
        """@trace SRS-026 SRS-029 SRS-031
        TR-14 APOGEE -> SAFE (BATT_DATA)
        조건: run(BATT_DATA.voltage_v < 6.6) >= 10
        동작: emit FAULT_EVT(code=LOW_BATT)
        """
        if not (self._run["BATT_DATA.voltage_v < 6.6"] >= 10):
            return False
        self._enter("SAFE", t, out)
        out.append({"message_id": "FAULT_EVT", "payload": {"code": 'LOW_BATT', "state": "SAFE"}})
        return True

    def _tr_15(self, t, mid, p, prev_t, out):
        """@trace SRS-017
        TR-15 APOGEE -> DESCENT (BARO_DATA)
        조건: true
        동작: none
        """
        if not (True):
            return False
        self._enter("DESCENT", t, out)
        return True

    def _tr_16(self, t, mid, p, prev_t, out):
        """@trace SRS-022 SRS-023 SRS-026
        TR-16 DESCENT -> SAFE (ANY)
        조건: since_last(IMU_DATA) > 200
        동작: emit FAULT_EVT(code=IMU_LOST)
        """
        if not (self._since_last("IMU_DATA", t, mid, prev_t) > 200):
            return False
        self._enter("SAFE", t, out)
        out.append({"message_id": "FAULT_EVT", "payload": {"code": 'IMU_LOST', "state": "SAFE"}})
        return True

    def _tr_17(self, t, mid, p, prev_t, out):
        """@trace SRS-026 SRS-029 SRS-031
        TR-17 DESCENT -> SAFE (BATT_DATA)
        조건: run(BATT_DATA.voltage_v < 6.6) >= 10
        동작: emit FAULT_EVT(code=LOW_BATT)
        """
        if not (self._run["BATT_DATA.voltage_v < 6.6"] >= 10):
            return False
        self._enter("SAFE", t, out)
        out.append({"message_id": "FAULT_EVT", "payload": {"code": 'LOW_BATT', "state": "SAFE"}})
        return True

    def _tr_18(self, t, mid, p, prev_t, out):
        """@trace SRS-018
        TR-18 DESCENT -> RECOVERY (BARO_DATA)
        조건: run(abs(BARO_DATA.altitude_m - prev) <= 0.1) >= 50
        동작: none
        """
        if not (self._run["abs(BARO_DATA.altitude_m - prev) <= 0.1"] >= 50):
            return False
        self._enter("RECOVERY", t, out)
        return True

    def _tr_19(self, t, mid, p, prev_t, out):
        """@trace SRS-014 SRS-025
        TR-19 SAFE -> SAFE (BARO_DATA)
        조건: not pyro_sent and run(BARO_DATA.altitude_m < prev) >= 5
        동작: emit PYRO_CMD(channel=DROGUE, duration_ms=1000)
        """
        if not (not self._pyro_sent and self._run["BARO_DATA.altitude_m < prev"] >= 5):
            return False
        self._emit_pyro(out, {"channel": 'DROGUE', "duration_ms": 1000})
        return True

    def _tr_20(self, t, mid, p, prev_t, out):
        """@trace SRS-018 SRS-027
        TR-20 SAFE -> RECOVERY (BARO_DATA)
        조건: run(abs(BARO_DATA.altitude_m - prev) <= 0.1) >= 50
        동작: none
        """
        if not (self._run["abs(BARO_DATA.altitude_m - prev) <= 0.1"] >= 50):
            return False
        self._enter("RECOVERY", t, out)
        return True

    def _enter(self, to_state, t, out):
        """@trace SRS-001 SRS-002 SRS-011 SRS-020 SRS-021 SRS-034 SRS-038
        상태를 바꾼다. STATE_EVT 를 한 번 내보내고, 전이 시각을 기록하고, 연속 개수를 0 으로 되돌린다.
        """
        out.append({"message_id": "STATE_EVT", "payload": {"from_state": self.state, "to_state": to_state}})
        self.state = to_state
        self._enter_t[to_state] = t
        for key in self._run:
            self._run[key] = 0
        if to_state == "RECOVERY":
            self._beacon_due = t         # 첫 BEACON 은 전이한 메시지에서 내보낸다

    def _emit_pyro(self, out, payload):
        """@trace SRS-011 SRS-012 SRS-013 SRS-014 SRS-015 SRS-025
        PYRO_CMD 를 내보낸다. 한 비행에서 한 번을 넘지 않게, 이미 보냈으면 건너뛴다.
        """
        if self._pyro_sent:
            return
        self._pyro_sent = True
        out.append({"message_id": "PYRO_CMD", "payload": payload})

    def _since_enter(self, state, t):
        """@trace SRS-011 SRS-013 SRS-014
        state 로 전이한 시각부터 t 까지의 ms. 전이한 적이 없으면 -1.
        """
        entered = self._enter_t.get(state)
        return -1 if entered is None else t - entered

    def _since_last(self, message_id, t, mid, prev_t):
        """@trace SRS-022 SRS-023 SRS-026
        지금 메시지 이전에 message_id 를 마지막으로 받은 시각부터 t 까지의 ms. 받은 적이 없으면 -1.
        지금 메시지가 그 종류이면 갱신하기 전의 시각(prev_t)을 쓴다.
        """
        last = prev_t if mid == message_id else self._last_t.get(message_id)
        return -1 if last is None else t - last

    def _periodic(self, t, out):
        """@trace SRS-020 SRS-021 SRS-032 SRS-033 SRS-034 SRS-048
        주기 송신. TELEMETRY 는 첫 입력에서 한 주기 뒤부터, BEACON 은 회수 상태에서 내보낸다.
        입력 메시지가 올 때만 시각을 볼 수 있으므로 예정 시각 이후의 첫 메시지에서 내보낸다.
        """
        if self._telemetry_due is None:
            self._telemetry_due = t + TELEMETRY_PERIOD_MS
        elif t >= self._telemetry_due:
            out.append(self._telemetry())
            self._telemetry_due = _next_due(self._telemetry_due, t, TELEMETRY_PERIOD_MS)
        if self.state == "RECOVERY" and self._beacon_due is not None and t >= self._beacon_due:
            out.append(self._beacon())
            self._beacon_due = _next_due(self._beacon_due, t, BEACON_PERIOD_MS)

    def _telemetry(self):
        """@trace SRS-032 SRS-033 SRS-034 SRS-048
        TELEMETRY 한 건. altitude_m 는 마지막 기압 고도, batt_v 는 마지막 전압을 mV 정수로 담는다.
        아직 받은 값이 없으면 0 으로 둔다.
        """
        baro = self._last.get("BARO_DATA")
        batt = self._last.get("BATT_DATA")
        return {"message_id": "TELEMETRY", "payload": {
            "state": self.state,
            "altitude_m": baro["altitude_m"] if baro else 0.0,
            "batt_v": int(round(batt["voltage_v"] * 1000)) if batt else 0,
        }}

    def _beacon(self):
        """@trace SRS-019 SRS-020 SRS-021
        BEACON 한 건. 마지막으로 받은 GNSS_DATA 의 위치를 담는다. 받은 적이 없으면 0 으로 둔다.
        """
        gnss = self._last.get("GNSS_DATA")
        return {"message_id": "BEACON", "payload": {
            "lat_deg": gnss["lat_deg"] if gnss else 0.0,
            "lon_deg": gnss["lon_deg"] if gnss else 0.0,
        }}
