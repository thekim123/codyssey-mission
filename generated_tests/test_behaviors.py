"""avmbd.testgen 이 생성했다. 손으로 고치지 않는다. 전이로 나타내지 않는 동작(state_model.json 의 behaviors)의 시험."""


def test_bh_state_evt_once_per_change(d):
    """@trace SRS-001 SRS-034
    BH-STATE-EVT: 상태가 바뀔 때마다 from_state, to_state 를 담은 STATE_EVT 를 한 번 내보낸다(SAFE 에서도)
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
    # 상태가 바뀐 횟수만큼만, 바뀐 순서대로 나간다. 상태가 그대로인 전이(무장)에서는 나가지 않는다
    assert d.sent('STATE_EVT') == [{'from_state': 'PAD', 'to_state': 'BOOST'}, {'from_state': 'BOOST', 'to_state': 'SAFE'}]


def test_bh_run_count_kept_across_other_messages(d):
    """@trace SRS-002 SRS-038
    BH-RUN-COUNT: 연속 개수와 직전 표본은 semantics.run 을 따르며 메시지 종류마다 최근 64개를 넘겨 보관하지 않는다
    """
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    # 사이에 다른 종류의 메시지가 들어와도 개수를 유지한다 (IMU 프레임 없이 같은 시각에 넣는다)
    d.raw('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    d.raw('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.raw('BATT_DATA', {'voltage_v': 7.6})
    assert d.state == 'PAD'
    d.frame(30)
    assert d.state == 'BOOST'


def test_bh_run_count_reset_by_miss(d):
    """@trace SRS-002 SRS-038
    BH-RUN-COUNT: 연속 개수와 직전 표본은 semantics.run 을 따르며 메시지 종류마다 최근 64개를 넘겨 보관하지 않는다
    """
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    # 조건에 맞지 않는 같은 종류의 표본이 들어오면 0 으로 되돌린다
    d.frame(29.9)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    assert d.state == 'PAD'
    d.frame(30)
    assert d.state == 'BOOST'


def test_bh_run_count_reset_by_state_change(d):
    """@trace SRS-002 SRS-038
    BH-RUN-COUNT: 연속 개수와 직전 표본은 semantics.run 을 따르며 메시지 종류마다 최근 64개를 넘겨 보관하지 않는다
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
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    assert d.state == 'BOOST'
    # 상태가 바뀌면 0 에서 다시 센다
    # TR-07: run(IMU_DATA.accel_z < 0) >= 5
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    d.frame(-0.1)
    out = d.frame(-0.1)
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
    assert d.state == 'COAST'
    d.sample('BATT_DATA', {'voltage_v': 6.5})
    assert d.state == 'SAFE'


def test_bh_ignore_cmd_in_boost(d):
    """@trace SRS-004 SRS-026
    BH-IGNORE-CMD: PAD 가 아닌 상태의 GND_CMD 는 어떤 전이에도 쓰이지 않으므로 무시된다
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
    before = len(d.log)
    d.sample('GND_CMD', {'cmd': 'ARM'})
    d.sample('GND_CMD', {'cmd': 'DISARM'})
    assert d.state == 'BOOST'
    assert [m for _t, m in d.log[before:] if m['message_id'] in ('FAULT_EVT', 'STATE_EVT')] == []


def test_bh_ignore_cmd_in_safe(d):
    """@trace SRS-004 SRS-026
    BH-IGNORE-CMD: PAD 가 아닌 상태의 GND_CMD 는 어떤 전이에도 쓰이지 않으므로 무시된다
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
    before = len(d.log)
    d.sample('GND_CMD', {'cmd': 'ARM'})
    d.sample('GND_CMD', {'cmd': 'DISARM'})
    assert d.state == 'SAFE'
    assert [m for _t, m in d.log[before:] if m['message_id'] in ('FAULT_EVT', 'STATE_EVT')] == []


def test_bh_pyro_once_per_flight(d):
    """@trace SRS-015
    BH-PYRO-ONCE: PYRO_CMD 는 한 비행에서 한 번을 넘지 않는다. 이미 보냈으면 emit PYRO_CMD 동작을 건너뛴다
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
    # TR-11: run(BARO_DATA.altitude_m < prev) >= 5
    d.sample('BARO_DATA', {'altitude_m': 1050.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1040.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1030.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1020.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1010.0, 'pressure_pa': 90000.0})
    out = d.sample('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    assert d.state == 'APOGEE'
    assert len(d.sent('PYRO_CMD')) == 1
    # TR-14: run(BATT_DATA.voltage_v < 6.6) >= 10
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
    # TR-19 의 나머지 조건을 채워도 이미 사출했으므로 다시 내보내지 않는다
    d.sample('BARO_DATA', {'altitude_m': 1050.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1040.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1030.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1020.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1010.0, 'pressure_pa': 90000.0})
    out = d.sample('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1040.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1030.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1020.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1010.0, 'pressure_pa': 90000.0})
    assert len(d.sent('PYRO_CMD')) == 1


def test_bh_gnss_hold_last_position(d):
    """@trace SRS-019
    BH-GNSS-HOLD: 마지막으로 받은 GNSS_DATA 의 lat_deg, lon_deg 를 보관한다
    """
    # fix 가 0 인 표본도, 비행 중에 받은 표본도 마지막 것이 보관된다
    d.sample('GNSS_DATA', {'lat_deg': 10.0, 'lon_deg': 20.0, 'alt_m': 122.0, 'fix': 3})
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
    d.sample('GNSS_DATA', {'lat_deg': 33.9, 'lon_deg': 126.3, 'alt_m': 122.0, 'fix': 0})
    # TR-18: run(abs(BARO_DATA.altitude_m - prev) <= 0.1) >= 50
    d.sample('BARO_DATA', {'altitude_m': 1050.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.9, 'pressure_pa': 90000.0})
    out = d.sample('BARO_DATA', {'altitude_m': 1055.0, 'pressure_pa': 90000.0})
    assert d.state == 'RECOVERY'
    assert d.sent('BEACON')[0] == {'lat_deg': 33.9, 'lon_deg': 126.3}


def test_bh_beacon_period_and_position(d):
    """@trace SRS-020 SRS-021
    BH-BEACON: RECOVERY 에서 보관한 위치를 담은 BEACON 을 1000 ms 마다 내보내며 첫 BEACON 은 전이한 메시지에서 내보낸다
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
    d.sample('GNSS_DATA', {'lat_deg': 33.81, 'lon_deg': 126.21, 'alt_m': 122.0, 'fix': 3})
    # TR-18: run(abs(BARO_DATA.altitude_m - prev) <= 0.1) >= 50
    d.sample('BARO_DATA', {'altitude_m': 1050.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1050.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1051.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1052.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1053.9, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.0, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.1, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.2, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.3, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.4, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.5, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.6, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.7, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.8, 'pressure_pa': 90000.0})
    d.sample('BARO_DATA', {'altitude_m': 1054.9, 'pressure_pa': 90000.0})
    out = d.sample('BARO_DATA', {'altitude_m': 1055.0, 'pressure_pa': 90000.0})
    assert d.state == 'RECOVERY'
    landed = d.t
    beacons = d.sent_at('BEACON')
    # 회수 상태에 들어가기 전에는 내보내지 않고, 전이한 메시지에서 첫 BEACON 을 내보낸다
    assert [t for t, _p in beacons] == [landed]
    assert beacons[0][1] == {'lat_deg': 33.81, 'lon_deg': 126.21}
    # 그 뒤 새 위치를 받으면 다음 BEACON 부터 그 위치를 담는다
    d.sample('GNSS_DATA', {'lat_deg': 33.82, 'lon_deg': 126.22, 'alt_m': 122.0, 'fix': 3})
    d.frames_until('RECOVERY', 3000)
    beacons = d.sent_at('BEACON')
    assert [t - landed for t, _p in beacons] == [0, 1000, 2000, 3000]
    assert all(p == {'lat_deg': 33.82, 'lon_deg': 126.22} for _t, p in beacons[1:])


def test_bh_range_out_of_range_sample_dropped(d):
    """@trace SRS-024
    BH-RANGE: 필드 값이 interfaces.yaml 의 범위를 벗어난 입력 메시지는 상태 판단에 쓰지 않고 버린다
    """
    # TR-01: GND_CMD.cmd == ARM and last(GNSS_DATA.fix) == 3 and last(BATT_DATA.voltage_v) >= 7.0
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    d.frame(30)
    d.frame(30)
    d.frame(30)
    d.frame(30)
    # 범위(-160 ~ 160)를 벗어난 표본은 버린다. 세지도 않고 개수를 되돌리지도 않는다
    d.frame(200)
    assert d.state == 'PAD'
    d.frame(30)
    assert d.state == 'BOOST'


def test_bh_range_out_of_range_value_not_stored(d):
    """@trace SRS-024
    BH-RANGE: 필드 값이 interfaces.yaml 의 범위를 벗어난 입력 메시지는 상태 판단에 쓰지 않고 버린다
    """
    # 범위를 벗어난 값은 보관하지 않으므로 수락 조건을 채우지 못한다
    d.sample('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 4})
    d.sample('BATT_DATA', {'voltage_v': 7.0})
    out = d.sample('GND_CMD', {'cmd': 'ARM'})
    assert [m['payload']['code'] for m in out if m['message_id'] == 'FAULT_EVT'] == ['ARM_REJECTED']


def test_bh_telemetry_period_and_fields(d):
    """@trace SRS-032 SRS-033 SRS-034 SRS-048
    BH-TELEMETRY: TELEMETRY 를 100 ms 마다 state, altitude_m, batt_v(mV 정수)로 내보낸다(SAFE 에서도)
    """
    d.sample('BARO_DATA', {'altitude_m': 123.4, 'pressure_pa': 90000.0})
    d.sample('BATT_DATA', {'voltage_v': 7.612})
    d.frames_until('PAD', 2000)
    times = [t for t, _p in d.sent_at('TELEMETRY')]
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert len(times) >= 18 and all(abs(g - 100) <= 20 for g in gaps)
    # state, 마지막 기압 고도, mV 정수 전압을 담는다
    last = d.sent('TELEMETRY')[-1]
    assert last == {'state': 'PAD', 'altitude_m': 123.4, 'batt_v': 7612}
    assert isinstance(last['batt_v'], int)


def test_bh_telemetry_no_drift_with_sparse_input(d):
    """@trace SRS-032 SRS-033 SRS-034 SRS-048
    BH-TELEMETRY: TELEMETRY 를 100 ms 마다 state, altitude_m, batt_v(mV 정수)로 내보낸다(SAFE 에서도)
    """
    # 입력이 40 ms 간격으로 드물게 와서 예정 시각과 어긋나도, 간격이 밀려 쌓이지 않는다
    for _ in range(100):
        d.wait(40)
        d.raw('BARO_DATA', {'altitude_m': 1000.0, 'pressure_pa': 90000.0})
    times = [t for t, _p in d.sent_at('TELEMETRY')]
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert all(abs(g - 100) <= 20 for g in gaps)
    assert abs(len(times) - 4000 // 100) <= 1


def test_bh_telemetry_continues_in_safe(d):
    """@trace SRS-032 SRS-033 SRS-034 SRS-048
    BH-TELEMETRY: TELEMETRY 를 100 ms 마다 state, altitude_m, batt_v(mV 정수)로 내보낸다(SAFE 에서도)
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
    entered = d.t
    d.frames_until('SAFE', 2000)
    times = [t for t, _p in d.sent_at('TELEMETRY') if t >= entered]
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert len(times) >= 18 and all(abs(g - 100) <= 20 for g in gaps)
    assert d.sent('TELEMETRY')[-1]['state'] == 'SAFE'


def test_bh_order_same_time_in_arrival_order(d):
    """@trace SRS-035 SRS-036
    BH-ORDER: 같은 t_ms 의 입력은 들어온 순서대로 처리하고, 처리 중 파일이나 네트워크에 접근하지 않는다
    """
    # 같은 시각의 메시지는 들어온 순서대로 처리한다. 명령이 센서 값보다 먼저 들어오면 거부된다
    d.frame()
    out = d.raw('GND_CMD', {'cmd': 'ARM'})
    d.raw('GNSS_DATA', {'lat_deg': 33.8, 'lon_deg': 126.2, 'alt_m': 122.0, 'fix': 3})
    d.raw('BATT_DATA', {'voltage_v': 7.0})
    assert [m['payload']['code'] for m in out if m['message_id'] == 'FAULT_EVT'] == ['ARM_REJECTED']
    # 센서 값이 먼저 들어온 뒤의 같은 시각 명령은 수락된다
    out = d.raw('GND_CMD', {'cmd': 'ARM'})
    assert [m for m in out if m['message_id'] == 'FAULT_EVT'] == []
