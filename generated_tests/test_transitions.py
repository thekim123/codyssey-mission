"""avmbd.testgen 이 생성했다. 손으로 고치지 않는다. 전이마다 시험. 기대 결과는 state_model.json 의 도착 상태와 동작이다."""


def test_tr_01_pad_to_pad(d):
    """@trace SRS-003 SRS-005 SRS-044
    TR-01 PAD -> PAD (GND_CMD). 조건: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0. 동작: set armed
    """
    # 대상 전이 TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'PAD'
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    assert d.state == 'PAD'
    assert [m for m in out if m['message_id'] == 'STATE_EVT'] == []
    assert [m for m in out if m['message_id'] in ('FAULT_EVT', 'PYRO_CMD')] == []
    # 확인: TR-02 의 나머지 조건을 채웠을 때 전이하면 무장된 것이다
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'


def test_tr_02_pad_to_boost(d):
    """@trace SRS-007 SRS-008 SRS-009
    TR-02 PAD -> BOOST (IMU_DATA). 조건: armed and run(IMU_DATA.accel_z >= 30) >= 5. 동작: none
    """
    # 대상 전이 TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # 무장하지 않으면 조건의 나머지를 채워도 전이하지 않는다
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'PAD'
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    # 경계값(기준에 가장 가깝지만 조건에 맞지 않는 값)으로는 전이하지 않는다
    d.frame(29.9)
    d.frame(29.9)
    d.frame(29.9)
    d.frame(29.9)
    d.frame(29.9)
    assert d.state == 'PAD'
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'PAD'
    out = d.frame(30)
    assert d.state == 'BOOST'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'PAD', 'to_state': 'BOOST'}} in out
    assert [m for m in out if m['message_id'] in ('FAULT_EVT', 'PYRO_CMD')] == []


def test_tr_03_pad_to_pad_case_1(d):
    """@trace SRS-003 SRS-005 SRS-006 SRS-044
    TR-03 PAD -> PAD (GND_CMD). 조건: GND_CMD.cmd == ARM and not(last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0). 동작: emit FAULT_EVT(code=ARM_REJECTED). 괄호 안의 값을 받은 적이 없는 경우
    """
    # 대상 전이 TR-03: GND_CMD.cmd == ARM and not(last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0)
    # 괄호 안의 메시지를 한 번도 받지 않은 경우
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'PAD'
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    assert d.state == 'PAD'
    assert [m for m in out if m['message_id'] == 'STATE_EVT'] == []
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'ARM_REJECTED', 'state': 'PAD'}} in out
    # 확인: TR-02 의 나머지 조건을 채웠을 때 전이하지 않으면 무장되지 않은 것이다
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'PAD'


def test_tr_03_pad_to_pad_case_2(d):
    """@trace SRS-003 SRS-005 SRS-006 SRS-044
    TR-03 PAD -> PAD (GND_CMD). 조건: GND_CMD.cmd == ARM and not(last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0). 동작: emit FAULT_EVT(code=ARM_REJECTED). last(GNSS_DATA.fix) == 3 만 거짓인 경우
    """
    # 대상 전이 TR-03: GND_CMD.cmd == ARM and not(last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0)
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 2})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'PAD'
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    assert d.state == 'PAD'
    assert [m for m in out if m['message_id'] == 'STATE_EVT'] == []
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'ARM_REJECTED', 'state': 'PAD'}} in out
    # 확인: TR-02 의 나머지 조건을 채웠을 때 전이하지 않으면 무장되지 않은 것이다
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'PAD'


def test_tr_03_pad_to_pad_case_3(d):
    """@trace SRS-003 SRS-005 SRS-006 SRS-044
    TR-03 PAD -> PAD (GND_CMD). 조건: GND_CMD.cmd == ARM and not(last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0). 동작: emit FAULT_EVT(code=ARM_REJECTED). last(BATT_DATA.voltage_v) >= 7.0 만 거짓인 경우
    """
    # 대상 전이 TR-03: GND_CMD.cmd == ARM and not(last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0)
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 6.9})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'PAD'
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    assert d.state == 'PAD'
    assert [m for m in out if m['message_id'] == 'STATE_EVT'] == []
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'ARM_REJECTED', 'state': 'PAD'}} in out
    # 확인: TR-02 의 나머지 조건을 채웠을 때 전이하지 않으면 무장되지 않은 것이다
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'PAD'


def test_tr_04_pad_to_pad(d):
    """@trace SRS-003
    TR-04 PAD -> PAD (GND_CMD). 조건: GND_CMD.cmd == DISARM. 동작: clear armed
    """
    # 대상 전이 TR-04: GND_CMD.cmd == DISARM
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'PAD'
    out = d.sample('GND_CMD', {'cmd': 'DISARM'})
    assert d.state == 'PAD'
    assert [m for m in out if m['message_id'] == 'STATE_EVT'] == []
    assert [m for m in out if m['message_id'] in ('FAULT_EVT', 'PYRO_CMD')] == []
    # 확인: TR-02 의 나머지 조건을 채웠을 때 전이하지 않으면 무장되지 않은 것이다
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'PAD'


def test_tr_05_boost_to_safe_case_1(d):
    """@trace SRS-022 SRS-023 SRS-026
    TR-05 BOOST -> SAFE (ANY). 조건: since_last(IMU_DATA) > 200. 동작: emit FAULT_EVT(code=IMU_LOST)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # 대상 전이 TR-05: since_last(IMU_DATA) > 200
    d.wait(200)
    d.raw('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'BOOST'
    d.wait(1)
    out = d.raw('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'BOOST', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'IMU_LOST', 'state': 'SAFE'}} in out


def test_tr_05_boost_to_safe_case_2(d):
    """@trace SRS-022 SRS-023 SRS-026
    TR-05 BOOST -> SAFE (ANY). 조건: since_last(IMU_DATA) > 200. 동작: emit FAULT_EVT(code=IMU_LOST). 끊겼던 메시지 자신이 늦게 온 경우
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # 대상 전이 TR-05: since_last(IMU_DATA) > 200
    d.wait(180)
    d.frame()
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'BOOST'
    d.wait(181)
    out = d.frame()
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'BOOST', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'IMU_LOST', 'state': 'SAFE'}} in out


def test_tr_06_boost_to_safe(d):
    """@trace SRS-026 SRS-029 SRS-030 SRS-031
    TR-06 BOOST -> SAFE (BATT_DATA). 조건: run(BATT_DATA.voltage_v < 6.6) >= 10. 동작: emit FAULT_EVT(code=LOW_BATT)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # 대상 전이 TR-06: run(BATT_DATA.voltage_v < 6.6) >= 10
    # 경계값(기준에 가장 가깝지만 조건에 맞지 않는 값)으로는 전이하지 않는다
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    assert d.state == 'BOOST'
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'BOOST'
    out = d.sample('BATT_DATA', {'voltage_v': 6.5})
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'BOOST', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'LOW_BATT', 'state': 'SAFE'}} in out


def test_tr_07_boost_to_coast(d):
    """@trace SRS-010
    TR-07 BOOST -> COAST (IMU_DATA). 조건: run(IMU_DATA.accel_z < 0) >= 5. 동작: none
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # 대상 전이 TR-07: run(IMU_DATA.accel_z < 0) >= 5
    # 경계값(기준에 가장 가깝지만 조건에 맞지 않는 값)으로는 전이하지 않는다
    d.frame(0)
    d.frame(0)
    d.frame(0)
    d.frame(0)
    d.frame(0)
    assert d.state == 'BOOST'
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'BOOST'
    out = d.frame(-0.1)
    assert d.state == 'COAST'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'BOOST', 'to_state': 'COAST'}} in out
    assert [m for m in out if m['message_id'] in ('FAULT_EVT', 'PYRO_CMD')] == []


def test_tr_08_boost_to_apogee(d):
    """@trace SRS-011 SRS-013 SRS-014
    TR-08 BOOST -> APOGEE (ANY). 조건: since_enter(BOOST) >= 25000. 동작: emit PYRO_CMD(channel=DROGUE, duration_ms=1000)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # 대상 전이 TR-08: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'BOOST'
    assert d.sent('PYRO_CMD') == []
    out = d.frame()
    assert d.state == 'APOGEE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'BOOST', 'to_state': 'APOGEE'}} in out
    assert {'message_id': 'PYRO_CMD', 'payload': {'channel': 'DROGUE', 'duration_ms': 1000}} in out


def test_tr_09_coast_to_safe_case_1(d):
    """@trace SRS-022 SRS-023 SRS-026
    TR-09 COAST -> SAFE (ANY). 조건: since_last(IMU_DATA) > 200. 동작: emit FAULT_EVT(code=IMU_LOST)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-07: run(IMU_DATA.accel_z < 0) >= 5
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    out = d.frame(-0.1)
    assert d.state == 'COAST'
    # 대상 전이 TR-09: since_last(IMU_DATA) > 200
    d.wait(200)
    d.raw('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'COAST'
    d.wait(1)
    out = d.raw('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'COAST', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'IMU_LOST', 'state': 'SAFE'}} in out


def test_tr_09_coast_to_safe_case_2(d):
    """@trace SRS-022 SRS-023 SRS-026
    TR-09 COAST -> SAFE (ANY). 조건: since_last(IMU_DATA) > 200. 동작: emit FAULT_EVT(code=IMU_LOST). 끊겼던 메시지 자신이 늦게 온 경우
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-07: run(IMU_DATA.accel_z < 0) >= 5
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    out = d.frame(-0.1)
    assert d.state == 'COAST'
    # 대상 전이 TR-09: since_last(IMU_DATA) > 200
    d.wait(180)
    d.frame()
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'COAST'
    d.wait(181)
    out = d.frame()
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'COAST', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'IMU_LOST', 'state': 'SAFE'}} in out


def test_tr_10_coast_to_safe(d):
    """@trace SRS-026 SRS-029 SRS-030 SRS-031
    TR-10 COAST -> SAFE (BATT_DATA). 조건: run(BATT_DATA.voltage_v < 6.6) >= 10. 동작: emit FAULT_EVT(code=LOW_BATT)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-07: run(IMU_DATA.accel_z < 0) >= 5
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    out = d.frame(-0.1)
    assert d.state == 'COAST'
    # 대상 전이 TR-10: run(BATT_DATA.voltage_v < 6.6) >= 10
    # 경계값(기준에 가장 가깝지만 조건에 맞지 않는 값)으로는 전이하지 않는다
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    assert d.state == 'COAST'
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'COAST'
    out = d.sample('BATT_DATA', {'voltage_v': 6.5})
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'COAST', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'LOW_BATT', 'state': 'SAFE'}} in out


def test_tr_11_coast_to_apogee(d):
    """@trace SRS-012 SRS-014
    TR-11 COAST -> APOGEE (BARO_DATA). 조건: run(BARO_DATA.altitude_m < prev) >= 5. 동작: emit PYRO_CMD(channel=DROGUE, duration_ms=1000)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-07: run(IMU_DATA.accel_z < 0) >= 5
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    out = d.frame(-0.1)
    assert d.state == 'COAST'
    # 대상 전이 TR-11: run(BARO_DATA.altitude_m < prev) >= 5
    d.sample('BARO_DATA', {'altitude_m': 1050.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1040.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1030.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1020.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1010.0, 'pressure_pa': 90000.0})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'COAST'
    assert d.sent('PYRO_CMD') == []
    out = d.sample('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    assert d.state == 'APOGEE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'COAST', 'to_state': 'APOGEE'}} in out
    assert {'message_id': 'PYRO_CMD', 'payload': {'channel': 'DROGUE', 'duration_ms': 1000}} in out


def test_tr_12_coast_to_apogee(d):
    """@trace SRS-013 SRS-014
    TR-12 COAST -> APOGEE (ANY). 조건: since_enter(BOOST) >= 25000. 동작: emit PYRO_CMD(channel=DROGUE, duration_ms=1000)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-07: run(IMU_DATA.accel_z < 0) >= 5
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    out = d.frame(-0.1)
    assert d.state == 'COAST'
    # 대상 전이 TR-12: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'COAST'
    assert d.sent('PYRO_CMD') == []
    out = d.frame()
    assert d.state == 'APOGEE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'COAST', 'to_state': 'APOGEE'}} in out
    assert {'message_id': 'PYRO_CMD', 'payload': {'channel': 'DROGUE', 'duration_ms': 1000}} in out


def test_tr_13_apogee_to_safe_case_1(d):
    """@trace SRS-022 SRS-023 SRS-026
    TR-13 APOGEE -> SAFE (ANY). 조건: since_last(IMU_DATA) > 200. 동작: emit FAULT_EVT(code=IMU_LOST)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-08: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    out = d.frame()
    assert d.state == 'APOGEE'
    # 대상 전이 TR-13: since_last(IMU_DATA) > 200
    d.wait(200)
    d.raw('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'APOGEE'
    d.wait(1)
    out = d.raw('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'APOGEE', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'IMU_LOST', 'state': 'SAFE'}} in out


def test_tr_13_apogee_to_safe_case_2(d):
    """@trace SRS-022 SRS-023 SRS-026
    TR-13 APOGEE -> SAFE (ANY). 조건: since_last(IMU_DATA) > 200. 동작: emit FAULT_EVT(code=IMU_LOST). 끊겼던 메시지 자신이 늦게 온 경우
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-08: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    out = d.frame()
    assert d.state == 'APOGEE'
    # 대상 전이 TR-13: since_last(IMU_DATA) > 200
    d.wait(180)
    d.frame()
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'APOGEE'
    d.wait(181)
    out = d.frame()
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'APOGEE', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'IMU_LOST', 'state': 'SAFE'}} in out


def test_tr_14_apogee_to_safe(d):
    """@trace SRS-026 SRS-029 SRS-030 SRS-031
    TR-14 APOGEE -> SAFE (BATT_DATA). 조건: run(BATT_DATA.voltage_v < 6.6) >= 10. 동작: emit FAULT_EVT(code=LOW_BATT)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-08: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    out = d.frame()
    assert d.state == 'APOGEE'
    # 대상 전이 TR-14: run(BATT_DATA.voltage_v < 6.6) >= 10
    # 경계값(기준에 가장 가깝지만 조건에 맞지 않는 값)으로는 전이하지 않는다
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    assert d.state == 'APOGEE'
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'APOGEE'
    out = d.sample('BATT_DATA', {'voltage_v': 6.5})
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'APOGEE', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'LOW_BATT', 'state': 'SAFE'}} in out


def test_tr_15_apogee_to_descent(d):
    """@trace SRS-017
    TR-15 APOGEE -> DESCENT (BARO_DATA). 조건: true. 동작: none
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-08: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    out = d.frame()
    assert d.state == 'APOGEE'
    # 대상 전이 TR-15: true
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'APOGEE'
    out = d.sample('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    assert d.state == 'DESCENT'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'APOGEE', 'to_state': 'DESCENT'}} in out
    assert [m for m in out if m['message_id'] in ('FAULT_EVT', 'PYRO_CMD')] == []


def test_tr_16_descent_to_safe_case_1(d):
    """@trace SRS-022 SRS-023 SRS-026
    TR-16 DESCENT -> SAFE (ANY). 조건: since_last(IMU_DATA) > 200. 동작: emit FAULT_EVT(code=IMU_LOST)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-08: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    out = d.frame()
    assert d.state == 'APOGEE'
    # TR-15: true
    out = d.sample('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    assert d.state == 'DESCENT'
    # 대상 전이 TR-16: since_last(IMU_DATA) > 200
    d.wait(200)
    d.raw('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'DESCENT'
    d.wait(1)
    out = d.raw('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'DESCENT', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'IMU_LOST', 'state': 'SAFE'}} in out


def test_tr_16_descent_to_safe_case_2(d):
    """@trace SRS-022 SRS-023 SRS-026
    TR-16 DESCENT -> SAFE (ANY). 조건: since_last(IMU_DATA) > 200. 동작: emit FAULT_EVT(code=IMU_LOST). 끊겼던 메시지 자신이 늦게 온 경우
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-08: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    out = d.frame()
    assert d.state == 'APOGEE'
    # TR-15: true
    out = d.sample('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    assert d.state == 'DESCENT'
    # 대상 전이 TR-16: since_last(IMU_DATA) > 200
    d.wait(180)
    d.frame()
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'DESCENT'
    d.wait(181)
    out = d.frame()
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'DESCENT', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'IMU_LOST', 'state': 'SAFE'}} in out


def test_tr_17_descent_to_safe(d):
    """@trace SRS-026 SRS-029 SRS-030 SRS-031
    TR-17 DESCENT -> SAFE (BATT_DATA). 조건: run(BATT_DATA.voltage_v < 6.6) >= 10. 동작: emit FAULT_EVT(code=LOW_BATT)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-08: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    out = d.frame()
    assert d.state == 'APOGEE'
    # TR-15: true
    out = d.sample('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    assert d.state == 'DESCENT'
    # 대상 전이 TR-17: run(BATT_DATA.voltage_v < 6.6) >= 10
    # 경계값(기준에 가장 가깝지만 조건에 맞지 않는 값)으로는 전이하지 않는다
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    d.sample('BATT_DATA', {'voltage_v': 6.6})
    assert d.state == 'DESCENT'
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'DESCENT'
    out = d.sample('BATT_DATA', {'voltage_v': 6.5})
    assert d.state == 'SAFE'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'DESCENT', 'to_state': 'SAFE'}} in out
    assert {'message_id': 'FAULT_EVT', 'payload': {'code': 'LOW_BATT', 'state': 'SAFE'}} in out


def test_tr_18_descent_to_recovery(d):
    """@trace SRS-018
    TR-18 DESCENT -> RECOVERY (BARO_DATA). 조건: run(abs(BARO_DATA.altitude_m - prev) <= 0.1) >= 50. 동작: none
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-08: since_enter(BOOST) >= 25000
    d.frames_until('BOOST', 24980)
    out = d.frame()
    assert d.state == 'APOGEE'
    # TR-15: true
    out = d.sample('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    assert d.state == 'DESCENT'
    # 대상 전이 TR-18: run(abs(BARO_DATA.altitude_m - prev) <= 0.1) >= 50
    # 경계값(기준에 가장 가깝지만 조건에 맞지 않는 값)으로는 전이하지 않는다
    d.sample('BARO_DATA', {'altitude_m': 1000.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1000.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1000.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1000.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1010.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1010.2, 'pressure_pa': 90000.0})
    assert d.state == 'DESCENT'
    d.sample('BARO_DATA', {'altitude_m': 1060.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1065.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1065.1, 'pressure_pa': 90000.0})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'DESCENT'
    out = d.sample('BARO_DATA', {'altitude_m': 1065.2, 'pressure_pa': 90000.0})
    assert d.state == 'RECOVERY'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'DESCENT', 'to_state': 'RECOVERY'}} in out
    assert [m for m in out if m['message_id'] in ('FAULT_EVT', 'PYRO_CMD')] == []


def test_tr_19_safe_to_safe(d):
    """@trace SRS-014 SRS-025
    TR-19 SAFE -> SAFE (BARO_DATA). 조건: not pyro_sent and run(BARO_DATA.altitude_m < prev) >= 5. 동작: emit PYRO_CMD(channel=DROGUE, duration_ms=1000)
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-06: run(BATT_DATA.voltage_v < 6.6) >= 10
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    out = d.sample('BATT_DATA', {'voltage_v': 6.5})
    assert d.state == 'SAFE'
    # 대상 전이 TR-19: not pyro_sent and run(BARO_DATA.altitude_m < prev) >= 5
    d.sample('BARO_DATA', {'altitude_m': 1050.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1040.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1030.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1020.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1010.0, 'pressure_pa': 90000.0})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'SAFE'
    assert d.sent('PYRO_CMD') == []
    out = d.sample('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    assert d.state == 'SAFE'
    assert [m for m in out if m['message_id'] == 'STATE_EVT'] == []
    assert {'message_id': 'PYRO_CMD', 'payload': {'channel': 'DROGUE', 'duration_ms': 1000}} in out


def test_tr_20_safe_to_recovery(d):
    """@trace SRS-018 SRS-027
    TR-20 SAFE -> RECOVERY (BARO_DATA). 조건: run(abs(BARO_DATA.altitude_m - prev) <= 0.1) >= 50. 동작: none
    """
    # TR-02: armed and run(IMU_DATA.accel_z >= 30) >= 5
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    out = d.frame(30)
    assert d.state == 'BOOST'
    # TR-06: run(BATT_DATA.voltage_v < 6.6) >= 10
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    out = d.sample('BATT_DATA', {'voltage_v': 6.5})
    assert d.state == 'SAFE'
    # 대상 전이 TR-20: run(abs(BARO_DATA.altitude_m - prev) <= 0.1) >= 50
    # 경계값(기준에 가장 가깝지만 조건에 맞지 않는 값)으로는 전이하지 않는다
    d.sample('BARO_DATA', {'altitude_m': 1000.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1000.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1000.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1000.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1001.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1002.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1003.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1004.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1005.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1006.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1007.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1008.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1009.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1010.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1010.2, 'pressure_pa': 90000.0})
    assert d.state == 'SAFE'
    d.sample('BARO_DATA', {'altitude_m': 1060.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1060.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1061.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1062.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1063.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1064.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1065.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1065.1, 'pressure_pa': 90000.0})
    # 조건을 다 채우기 전에는 전이하지 않는다
    assert d.state == 'SAFE'
    out = d.sample('BARO_DATA', {'altitude_m': 1065.2, 'pressure_pa': 90000.0})
    assert d.state == 'RECOVERY'
    assert {'message_id': 'STATE_EVT', 'payload': {'from_state': 'SAFE', 'to_state': 'RECOVERY'}} in out
    assert [m for m in out if m['message_id'] in ('FAULT_EVT', 'PYRO_CMD')] == []
