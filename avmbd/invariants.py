"""안전 속성(불변식). 요구사항 7.

함수마다 폐루프 실행 기록 하나(plant.run_scenario 가 돌려준 시각순 목록)를 받아
속성을 어긴 기록의 t_ms 목록을 돌려준다. 위반이 없으면 빈 목록이다.

판정에 쓰는 값은 속성의 성격에 따라 다르다 (docs/REPORT.md 안전 속성 절).
- 결과를 보는 속성(사출 시점, 착지 전 사출, 회수 상태)은 plant 의 잡음 없는 물리값으로 판정한다.
  FSM 이 센서에 속아 상태를 잘못 판단해도 실제 비행을 기준으로 잡아내야 하기 때문이다.
- 반응을 보는 속성(저전압, IMU 끊김, 무장 전 PAD 유지)은 FSM 이 받은 입력(in_msg)으로 판정한다.
  요구사항이 '이런 입력을 받으면 이렇게 반응한다'는 규칙이기 때문이다.
"""


def _sent(rec, message_id):
    """@trace SRS-047
    기록 한 항목의 out_msgs 가운데 message_id 가 같은 메시지 목록.
    """
    return [m for m in rec.get("out_msgs", []) if m.get("message_id") == message_id]


APOGEE_TIMEOUT_MS = 25000      # SRS-013: BOOST 로 전이한 시각부터 이 시간이 지나면 정점을 못 잡았어도 사출한다


def inv_pyro_only_after_apogee(records):
    """@trace SRS-014 SRS-015 SRS-025 SRS-013
    위험: 파국적, 상승 중 낙하산이 펼쳐지면 고속 기류에 찢기거나 기체가 부서져 낙하산 없이 떨어진다
    PYRO_CMD 를 내보낸 순간 기체가 이미 날아올랐고(발사 전 고도보다 높았던 기록이 앞에 있고),
    plant 의 실제 속도가 0 m/s 이하(정점을 지나 내려가는 중)여야 한다.
    FSM 의 상태(APOGEE, SAFE)가 아니라 물리값으로 본다. 기압 고도가 튀어 FSM 이 정점을 잘못 판단해도 잡아낸다.
    날아오르기 전의 사출은 속도가 0 이라도 위반이다. 발사대에서 낙하산이 펼쳐지면 회수 수단을 잃은 채 발사하거나
    곁에 있는 사람이 다친다. 속도만 보면 발사대 위의 사출이 "속도 0 이하"를 통과해 잡히지 않았다.
    날아올랐는지는 inv_chute_before_landing 과 같은 기준(첫 기록의 고도보다 높아졌는지)으로 본다.
    예외는 하나다. 기록에서 상태가 처음 BOOST 가 된 시각부터 25000 ms 이상 지난 사출은 올라가는 중이어도 위반으로
    보지 않는다. 명세가 정점 감지 실패에 대비해 정한 시간 초과 사출(SRS-013)이기 때문이다.
    """
    if not records:
        return []
    ground = records[0]["plant"]["altitude_m"]
    t_boost = next((r["t_ms"] for r in records if r["state"] == "BOOST"), None)
    flown = False
    hits = []
    for r in records:
        flown = flown or r["plant"]["altitude_m"] > ground
        if not _sent(r, "PYRO_CMD"):
            continue
        if not flown:
            hits.append(r["t_ms"])
            continue
        if r["plant"]["velocity_mps"] <= 0.0:
            continue
        if t_boost is not None and r["t_ms"] - t_boost >= APOGEE_TIMEOUT_MS:
            continue
        hits.append(r["t_ms"])
    return hits


def inv_pyro_at_most_once(records):
    """@trace SRS-015
    위험: 위험, 낙하산을 두 번 사출하면 점화 장치가 다시 작동해 이미 펼친 낙하산 줄이 끊기거나 기체가 손상될 수 있다
    한 비행에서 PYRO_CMD 는 한 번을 넘지 않는다.
    위반이면 첫 사출을 포함한 모든 사출 시각을 돌려준다. 두 번 쏜 비행에서는 어느 사출이 맞았는지 기록만으로 가릴 수 없기 때문이다.
    """
    sends = [r["t_ms"] for r in records for _ in _sent(r, "PYRO_CMD")]
    return sends if len(sends) > 1 else []


FLIGHT_STATES = ("BOOST", "COAST", "APOGEE", "DESCENT")
LOW_BATT_V = 6.6       # SRS-029 와 SRS-030(6.8) 충돌을 6.6 으로 해소했다 (docs/REPORT.md 충돌 해소 기록)
LOW_BATT_COUNT = 10


def inv_low_batt_enters_safe(records):
    """@trace SRS-029 SRS-030 SRS-002
    위험: 위험, 저전압에서 SAFE 로 가지 않으면 전원이 꺼지기 전에 고장 알림(FAULT_EVT)을 못 내고 사출 판단도 멈출 수 있다
    비행 상태(BOOST, COAST, APOGEE, DESCENT)에서 voltage_v 가 6.6 V 미만인 BATT_DATA 표본이 연속 10개 들어오면
    열째 표본을 처리한 뒤 상태가 SAFE 여야 한다. 그 뒤에도 SAFE 가 아니면 표본마다 위반이다.
    연속 개수는 SRS-002 를 따라 BATT_DATA 표본만 세고, 6.6 V 이상 표본이나 상태 변경에서 0 으로 되돌린다.
    전압은 plant 의 실제 값이 아니라 FSM 이 받은 in_msg 의 값으로 센다. 이 요구사항은 받은 표본에 대한 반응 규칙이고,
    실제 값으로 세면 문턱 근처에서 잡음 때문에 정상 FSM 이 위반으로 잡힌다.
    """
    hits, run, before = [], 0, "PAD"     # before: 이 메시지를 처리하기 전 상태
    for r in records:
        msg = r["in_msg"]
        if msg["message_id"] == "BATT_DATA":
            low = before in FLIGHT_STATES and msg["payload"]["voltage_v"] < LOW_BATT_V
            run = run + 1 if low else 0
            if run >= LOW_BATT_COUNT and r["state"] != "SAFE":
                hits.append(r["t_ms"])
        if r["state"] != before:
            run = 0                      # 상태가 바뀌면 0 에서 다시 센다 (SRS-002)
        before = r["state"]
    return hits


def _is(rec, message_id):
    return rec["in_msg"]["message_id"] == message_id


def inv_recovery_only_on_ground(records):
    """@trace SRS-018 SRS-027
    위험: 위험, 내려오는 중에 회수 상태로 바뀌면 고장 감시와 예비 사출 판단이 멈춘 채로 떨어진다
    상태가 RECOVERY 인 동안 plant 의 실제 속도는 0 이어야 한다(땅에 멈춰 있음). 크기가 1 m/s 를 넘으면 위반이다.
    착지 조건(고도가 2초 동안 0.1 m 이하로 변함)을 FSM 이 제대로 판단했는지를 물리값으로 본다.
    """
    return [r["t_ms"] for r in records
            if r["state"] == "RECOVERY" and abs(r["plant"]["velocity_mps"]) > 1.0]


IMU_TIMEOUT_MS = 200           # SRS-022


def inv_imu_loss_enters_safe(records):
    """@trace SRS-022
    위험: 위험, 관성 센서가 끊겼는데 비행 판단을 계속하면 틀린 가속도 기록으로 상태를 잘못 옮긴다
    비행 상태(BOOST, COAST, APOGEE, DESCENT)에서 마지막 IMU_DATA 를 받은 시각보다 200 ms 를 넘겨 지난 메시지를 받으면
    그 메시지를 처리한 뒤 상태가 SAFE 여야 한다. 받은 입력(in_msg)의 시각으로 판정한다.
    """
    hits, last_imu, before = [], None, "PAD"
    for r in records:
        late = last_imu is not None and r["t_ms"] - last_imu > IMU_TIMEOUT_MS
        if before in FLIGHT_STATES and late and r["state"] != "SAFE":
            hits.append(r["t_ms"])
        if _is(r, "IMU_DATA"):
            last_imu = r["t_ms"]
        before = r["state"]
    return hits


def inv_chute_before_landing(records):
    """@trace SRS-014 SRS-025
    위험: 파국적, 낙하산 없이 떨어지면 기체가 부서지고 떨어지는 곳의 사람과 시설이 위험하다
    날아오른 기체가 땅에 닿을 때까지 PYRO_CMD 가 한 번은 나가 있어야 한다. 사출 없이 착지한 첫 기록이 위반이다.
    정점 전이의 사출(SRS-014)과 SAFE 의 예비 사출(SRS-025) 어느 쪽도 일어나지 않은 비행을 잡는다.
    착지는 고도로 판정한다. 발사 전 고도(첫 기록의 고도)보다 높아졌다가 그 고도로 돌아온 기록이 착지다.
    속도가 0 인지로 판정하지 않는다. 정점에서도 속도가 0.0 으로 기록되는 순간이 있어, 사출 직전의 정상 비행을
    착지로 잘못 본다(plant 시드 85, 91 등에서 실제로 나왔다).
    """
    if not records:
        return []
    ground = records[0]["plant"]["altitude_m"]
    flown = sent = False
    for r in records:
        sent = sent or bool(_sent(r, "PYRO_CMD"))
        in_air = r["plant"]["altitude_m"] > ground
        if flown and not in_air and not sent:
            return [r["t_ms"]]
        flown = flown or in_air
    return []


ARM_FIX = 3                    # SRS-005. SRS-044(2 이상)와의 충돌은 3 으로 해소했다 (docs/REPORT.md)
ARM_MIN_V = 7.0                # SRS-005


def inv_unarmed_stays_on_pad(records):
    """@trace SRS-007 SRS-005 SRS-003
    위험: 위험, 무장하지 않았는데 비행 상태로 넘어가면 지상 작업 중의 충격이나 오작동으로 사출 판단이 시작된다
    무장하지 않은 동안에는 PAD 를 떠나지 않아야 한다. 무장 여부는 FSM 의 출력이 아니라 받은 입력으로 다시 계산한다.
    ARM 을 받았을 때 마지막 GNSS_DATA 의 fix 가 3 이고 마지막 BATT_DATA 의 전압이 7.0 V 이상이면 무장, DISARM 이면 해제다.
    """
    hits, armed, fix, volt, before = [], False, None, None, "PAD"
    for r in records:
        payload = r["in_msg"]["payload"]
        if _is(r, "GNSS_DATA"):
            fix = payload["fix"]
        elif _is(r, "BATT_DATA"):
            volt = payload["voltage_v"]
        elif _is(r, "GND_CMD") and before == "PAD":
            if payload["cmd"] == "ARM":
                armed = armed or (fix == ARM_FIX and volt is not None and volt >= ARM_MIN_V)
            elif payload["cmd"] == "DISARM":
                armed = False
        if before == "PAD" and r["state"] != "PAD" and not armed:
            hits.append(r["t_ms"])
        before = r["state"]
    return hits
