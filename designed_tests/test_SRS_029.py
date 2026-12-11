"""SRS-029 (state). 비행 상태에서 voltage_v 가 6.6 V 미만인 BATT_DATA 표본이 연속 10개 들어오면 열째 표본에서 SAFE 로 전이한다.

충돌 해소 기록의 SRS-029 / SRS-030 행을 대상으로 한다. 채택 요구사항 SRS-029, 채택 값 6.6.
"""


def _batt_samples(flight, voltage_v, count):
    """IMU 를 유지하면서 BATT_DATA 를 count 개 넣는다. 마지막 표본이 내보낸 메시지를 돌려준다."""
    out = []
    for _ in range(count):
        flight.imu(60.0)
        out = flight.batt(voltage_v)
    return out


def test_srs_029_safe_on_tenth_sample_below_6_6(flight):
    """@trace SRS-029
    BOOST 에서 6.5 V 표본 9개까지는 BOOST, 열째 표본에서 SAFE 이고 LOW_BATT 알림과 STATE_EVT 가 나간다.
    """
    flight.to_boost()
    _batt_samples(flight, 6.5, 9)
    assert flight.state == "BOOST"
    out = _batt_samples(flight, 6.5, 1)
    assert flight.state == "SAFE"
    assert {"message_id": "FAULT_EVT", "payload": {"code": "LOW_BATT", "state": "SAFE"}} in out
    assert {"message_id": "STATE_EVT", "payload": {"from_state": "BOOST", "to_state": "SAFE"}} in out


def test_srs_029_no_safe_between_6_6_and_6_8(flight):
    """@trace SRS-029
    채택하지 않은 SRS-030 의 기준(6.8)보다 낮고 채택 값(6.6)보다 낮지 않은 6.7 V, 6.6 V 표본은 20개씩 넣어도 BOOST 에 머문다.
    """
    flight.to_boost()
    _batt_samples(flight, 6.7, 20)
    assert flight.state == "BOOST"
    _batt_samples(flight, 6.6, 20)
    assert flight.state == "BOOST"
    assert flight.sent("FAULT_EVT") == []


def test_srs_029_recovered_sample_restarts_count(flight):
    """@trace SRS-029
    6.5 V 표본 9개 뒤에 6.6 V 표본이 하나 끼면 다시 센다. 이어지는 6.5 V 표본 9개까지 BOOST, 열째에서 SAFE.
    """
    flight.to_boost()
    _batt_samples(flight, 6.5, 9)
    _batt_samples(flight, 6.6, 1)
    _batt_samples(flight, 6.5, 9)
    assert flight.state == "BOOST"
    _batt_samples(flight, 6.5, 1)
    assert flight.state == "SAFE"
