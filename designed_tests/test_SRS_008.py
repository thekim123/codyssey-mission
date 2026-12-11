"""SRS-008 (state). 무장되어 있고 accel_z 가 30 m/s^2 이상인 표본이 연속 5개 들어오면 다섯째 표본에서 BOOST 로 전이한다.

충돌 해소 기록의 SRS-008 / SRS-009 행을 대상으로 한다. 채택 요구사항 SRS-008, 채택 값 30.
"""


def test_srs_008_liftoff_on_fifth_sample_at_30(flight):
    """@trace SRS-008
    무장 뒤 정확히 30.0 인 표본 4개까지는 PAD, 다섯째 표본에서 BOOST 이고 STATE_EVT 가 한 번 나간다.
    """
    flight.arm()
    flight.imu(30.0, 4)
    assert flight.state == "PAD"
    out = flight.imu(30.0)
    assert flight.state == "BOOST"
    assert [m["payload"] for m in out if m["message_id"] == "STATE_EVT"] == [
        {"from_state": "PAD", "to_state": "BOOST"}]
    assert len(flight.sent("STATE_EVT")) == 1


def test_srs_008_no_liftoff_between_25_and_30(flight):
    """@trace SRS-008
    채택하지 않은 SRS-009 의 기준(25)은 넘고 채택 값(30)에는 못 미치는 27.0, 29.9 표본은 20개씩 넣어도 PAD 에 머문다.
    """
    flight.arm()
    flight.imu(27.0, 20)
    assert flight.state == "PAD"
    flight.imu(29.9, 20)
    assert flight.state == "PAD"
    assert flight.sent("STATE_EVT") == []


def test_srs_008_broken_run_restarts(flight):
    """@trace SRS-008
    30.0 표본 4개 뒤에 0.0 표본이 하나 끼면 다시 센다. 이어지는 30.0 표본 4개까지 PAD, 다섯째에서 BOOST.
    """
    flight.arm()
    flight.imu(30.0, 4)
    flight.imu(0.0)
    flight.imu(30.0, 4)
    assert flight.state == "PAD"
    flight.imu(30.0)
    assert flight.state == "BOOST"
