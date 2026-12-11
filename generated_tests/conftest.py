"""avmbd.testgen 이 생성했다. 손으로 고치지 않는다. 생성 시험이 함께 쓰는 Driver.

시각 규칙: frame() 은 20 ms 를 보내고 IMU_DATA 하나를 넣는다. sample() 은 frame() 뒤 같은 시각에 다른 메시지를 넣는다.
그래서 IMU 가 끊기지 않은 채로 다른 센서의 표본을 넣을 수 있다. IMU 가 끊긴 상황은 wait() 와 raw() 로 만든다.
"""
import pytest

from generated.flight_fsm import FlightFsm

# 상태마다, IMU 를 유지하는 프레임이 어떤 전이도 일으키지 않는 accel_z
NEUTRAL_ACCEL = {'PAD': 0.0, 'BOOST': 0.0, 'COAST': 0.0, 'APOGEE': 0.0, 'DESCENT': 0.0, 'RECOVERY': 0.0, 'SAFE': 0.0}


class Driver:
    def __init__(self):
        self.fsm = FlightFsm()
        self.t = 0
        self.seq = 0
        self.log = []                             # (시각, 내보낸 메시지)
        self.enter_t = {self.fsm.state: 0}        # 상태 -> 그 상태가 된 시각

    @property
    def state(self):
        return self.fsm.state

    def raw(self, message_id, payload):
        """지금 시각에 메시지 하나를 넣고 내보낸 메시지를 돌려준다."""
        before = self.fsm.state
        out = self.fsm.step({"t_ms": self.t, "message_id": message_id, "payload": dict(payload)})
        if self.fsm.state != before:
            self.enter_t[self.fsm.state] = self.t
        self.log += [(self.t, m) for m in out]
        return out

    def frame(self, accel_z=None):
        """20 ms 를 보내고 IMU_DATA 를 넣는다. accel_z 를 주지 않으면 전이를 일으키지 않는 값을 쓴다."""
        self.t += 20
        if accel_z is None:
            accel_z = NEUTRAL_ACCEL[self.fsm.state]
        out = self.raw("IMU_DATA", {"accel_z": accel_z, "seq": self.seq})
        self.seq = (self.seq + 1) % 65536
        return out

    def sample(self, message_id, payload):
        """IMU 한 프레임을 넣은 뒤 같은 시각에 message_id 를 넣는다. 돌려주는 것은 message_id 가 내보낸 메시지다."""
        self.frame()
        return self.raw(message_id, payload)

    def wait(self, ms):
        """메시지 없이 시각만 보낸다."""
        self.t += ms

    def frames_until(self, state, ms):
        """state 가 된 시각부터 ms 가 될 때까지 프레임을 넣는다."""
        while self.t < self.enter_t[state] + ms:
            self.frame()

    def sent(self, message_id):
        return [m["payload"] for _t, m in self.log if m["message_id"] == message_id]

    def sent_at(self, message_id):
        return [(t, m["payload"]) for t, m in self.log if m["message_id"] == message_id]


@pytest.fixture
def d():
    return Driver()
