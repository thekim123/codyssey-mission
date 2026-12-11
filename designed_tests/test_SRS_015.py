"""SRS-015 (safety). PYRO_CMD 는 SRS-014 와 SRS-025 의 경우에만 내보내며 한 비행에서 한 번을 넘지 않는다."""


def _descend(flight, start, count):
    """IMU 를 유지하면서 고도가 10 m 씩 낮아지는 BARO_DATA 를 count 개 넣는다."""
    for i in range(count):
        flight.imu(-5.0)
        flight.baro(start - 10.0 * i)


def test_srs_015_no_pyro_before_apogee(flight):
    """@trace SRS-015
    이륙해 COAST 에서 고도가 계속 오르는 동안(표본 20개)에는 PYRO_CMD 가 없다.
    """
    flight.to_coast()
    for i in range(20):
        flight.imu(-5.0)
        flight.baro(300.0 + 10.0 * i)
    assert flight.state == "COAST"
    assert flight.sent("PYRO_CMD") == []


def test_srs_015_single_pyro_over_whole_flight(flight):
    """@trace SRS-015
    정점에서 한 번 사출한 뒤 IMU 가 끊겨 SAFE 로 가고, SAFE 에서 하강 표본 10개가 더 와도 PYRO_CMD 는 모두 1개다.
    """
    flight.to_coast()
    flight.imu(-5.0)
    flight.baro(600.0)
    _descend(flight, 590.0, 5)                 # 다섯째 하강 표본에서 APOGEE, 사출
    assert flight.state == "APOGEE"
    assert flight.sent("PYRO_CMD") == [{"channel": "DROGUE", "duration_ms": 1000}]
    flight.imu(-5.0)
    flight.baro(530.0)                         # 처음 받은 BARO_DATA 에서 DESCENT
    assert flight.state == "DESCENT"
    flight.wait(201)                           # IMU 가 200 ms 넘게 끊김
    flight.batt(7.5)
    assert flight.state == "SAFE"
    for i in range(10):
        flight.wait(40)
        flight.baro(520.0 - 10.0 * i)
    assert flight.state == "SAFE"
    assert len(flight.sent("PYRO_CMD")) == 1


def test_srs_015_single_pyro_after_timeout(flight):
    """@trace SRS-015
    BOOST 진입 뒤 25000 ms 시간 초과로 사출한 뒤, DESCENT 와 SAFE 를 거치며 하강 표본이 와도 PYRO_CMD 는 모두 1개다.
    """
    flight.to_boost()
    flight.imu(60.0, 1249)                     # BOOST 진입 뒤 24980 ms
    assert flight.state == "BOOST"
    assert flight.sent("PYRO_CMD") == []
    flight.imu(60.0)                           # 25000 ms
    assert flight.state == "APOGEE"
    assert len(flight.sent("PYRO_CMD")) == 1
    flight.baro(900.0)
    assert flight.state == "DESCENT"
    flight.wait(201)
    flight.batt(7.5)
    assert flight.state == "SAFE"
    for i in range(10):
        flight.wait(40)
        flight.baro(890.0 - 10.0 * i)
    assert len(flight.sent("PYRO_CMD")) == 1
