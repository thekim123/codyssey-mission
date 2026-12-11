"""직접 작성한 요구 기반 시험이 함께 쓰는 도우미. 시험 절차는 docs/REPORT.md 의 요구 기반 시험 설계 절에 있다.

시각 규칙: IMU_DATA 를 넣을 때마다 20 ms 가 지난다(센서 주기). 다른 메시지는 직전 IMU_DATA 와 같은 시각에 넣는다.
IMU 가 끊긴 상황은 wait 로 시각만 보낸 뒤 다른 메시지를 넣어 만든다.
"""
import pytest

from generated.flight_fsm import FlightFsm


class Flight:
    def __init__(self):
        self.fsm = FlightFsm()
        self.t = 0
        self.seq = 0
        self.log = []                 # (시각, 내보낸 메시지)

    @property
    def state(self):
        return self.fsm.state

    def _step(self, message_id, payload):
        out = self.fsm.step({"t_ms": self.t, "message_id": message_id, "payload": payload})
        self.log += [(self.t, m) for m in out]
        return out

    def imu(self, accel_z, count=1):
        """IMU_DATA 를 20 ms 간격으로 count 개 넣는다. 마지막 표본이 내보낸 메시지를 돌려준다."""
        out = []
        for _ in range(count):
            self.t += 20
            out = self._step("IMU_DATA", {"accel_z": accel_z, "seq": self.seq})
            self.seq = (self.seq + 1) % 65536
        return out

    def baro(self, altitude_m):
        return self._step("BARO_DATA", {"altitude_m": altitude_m, "pressure_pa": 90000.0})

    def batt(self, voltage_v):
        return self._step("BATT_DATA", {"voltage_v": voltage_v})

    def gnss(self, fix, lat_deg=33.8, lon_deg=126.2):
        return self._step("GNSS_DATA", {"lat_deg": lat_deg, "lon_deg": lon_deg, "alt_m": 122.0, "fix": fix})

    def cmd(self, cmd):
        return self._step("GND_CMD", {"cmd": cmd})

    def wait(self, ms):
        """메시지 없이 시각만 보낸다."""
        self.t += ms

    def sent(self, message_id):
        """지금까지 내보낸 message_id 메시지의 payload 목록."""
        return [m["payload"] for _t, m in self.log if m["message_id"] == message_id]

    # 자주 쓰는 준비 절차
    def arm(self):
        """수락 조건(fix 3, 7.6 V)을 갖추고 ARM 을 넣는다."""
        self.imu(0.0)
        self.gnss(3)
        self.batt(7.6)
        return self.cmd("ARM")

    def to_boost(self):
        self.arm()
        self.imu(60.0, 5)
        assert self.state == "BOOST"

    def to_coast(self):
        self.to_boost()
        self.imu(-5.0, 5)
        assert self.state == "COAST"


@pytest.fixture
def flight():
    return Flight()
