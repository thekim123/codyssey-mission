"""SRS-025 (safety). SAFE 에서 PYRO_CMD 를 아직 내보내지 않았고 직전보다 낮은 BARO_DATA 표본이 연속 5개 들어오면
다섯째 표본에서 SRS-014 와 같은 PYRO_CMD 를 한 번 내보낸다."""


def _safe_from_coast(flight, altitude_m):
    """COAST 에서 IMU 가 200 ms 넘게 끊긴 뒤 BARO_DATA(altitude_m)를 받아 SAFE 로 간다."""
    flight.wait(201)
    flight.baro(altitude_m)
    assert flight.state == "SAFE"
    assert [p["code"] for p in flight.sent("FAULT_EVT")] == ["IMU_LOST"]


def test_srs_025_backup_pyro_on_fifth_descending_sample(flight):
    """@trace SRS-025
    사출 전에 SAFE 에 들어간 뒤 하강 표본 4개까지는 PYRO_CMD 가 없고 다섯째 표본에서 DROGUE, 1000 으로 한 번 나간다.
    """
    flight.to_coast()
    flight.baro(500.0)
    _safe_from_coast(flight, 600.0)            # 오르는 중에 SAFE 진입
    for altitude in (590.0, 580.0, 570.0, 560.0):
        flight.wait(40)
        flight.baro(altitude)
    assert flight.sent("PYRO_CMD") == []
    flight.wait(40)
    out = flight.baro(550.0)
    assert [m["payload"] for m in out if m["message_id"] == "PYRO_CMD"] == [
        {"channel": "DROGUE", "duration_ms": 1000}]
    assert flight.state == "SAFE"


def test_srs_025_count_restarts_in_safe(flight):
    """@trace SRS-025
    COAST 에서 이미 하강 표본 3개를 받았어도 SAFE 에 들어가면 다시 센다. SAFE 에서 넷째까지 없고 다섯째에서 나간다.
    """
    flight.to_coast()
    for altitude in (600.0, 590.0, 580.0, 570.0):      # 하강 표본 3개 (첫 표본은 기준)
        flight.imu(-5.0)
        flight.baro(altitude)
    assert flight.state == "COAST"
    flight.wait(201)
    flight.batt(7.5)                                   # IMU 끊김으로 SAFE 진입
    assert flight.state == "SAFE"
    for altitude in (560.0, 550.0, 540.0, 530.0):
        flight.wait(40)
        flight.baro(altitude)
    assert flight.sent("PYRO_CMD") == []
    flight.wait(40)
    flight.baro(520.0)
    assert len(flight.sent("PYRO_CMD")) == 1


def test_srs_025_rising_sample_restarts_count(flight):
    """@trace SRS-025
    SAFE 에서 하강 표본 4개 뒤에 오르는 표본이 하나 끼면 다시 센다.
    """
    flight.to_coast()
    flight.baro(500.0)
    _safe_from_coast(flight, 600.0)
    for altitude in (590.0, 580.0, 570.0, 560.0, 565.0, 555.0, 545.0, 535.0, 525.0):
        flight.wait(40)
        flight.baro(altitude)
    assert flight.sent("PYRO_CMD") == []
    flight.wait(40)
    flight.baro(515.0)
    assert len(flight.sent("PYRO_CMD")) == 1
