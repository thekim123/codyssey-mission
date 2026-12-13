"""SRS-007 (safety). 무장하지 않은 동안에는 가속도 값과 관계없이 PAD 에서 다른 상태로 전이하지 않는다."""


def test_srs_007_unarmed_ignores_acceleration(flight):
    """@trace SRS-007
    ARM 없이 이륙 기준(30)의 두 배인 가속도 표본 20개를 넣어도 PAD 에 머물고 STATE_EVT 가 없다.
    """
    flight.gnss(3)
    flight.batt(7.6)
    flight.imu(60.0, 20)
    assert flight.state == "PAD"
    assert flight.sent("STATE_EVT") == []


def test_srs_007_rejected_arm_stays_on_pad(flight):
    """@trace SRS-007
    fix 가 0 이라 ARM 이 거부된 뒤에는 가속도 표본 20개를 넣어도 PAD 에 머문다.
    """
    flight.imu(0.0)
    flight.gnss(0)
    flight.batt(7.6)
    flight.cmd("ARM")
    assert [p["code"] for p in flight.sent("FAULT_EVT")] == ["ARM_REJECTED"]
    flight.imu(60.0, 20)
    assert flight.state == "PAD"
    assert flight.sent("STATE_EVT") == []


def test_srs_007_disarm_blocks_liftoff(flight):
    """@trace SRS-007
    무장한 뒤 DISARM 을 넣으면 가속도 표본 20개를 넣어도 PAD 에 머문다.
    """
    flight.arm()
    flight.cmd("DISARM")
    flight.imu(60.0, 20)
    assert flight.state == "PAD"
    assert flight.sent("STATE_EVT") == []
