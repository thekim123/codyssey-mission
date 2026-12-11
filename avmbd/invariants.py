"""안전 속성(불변식). 요구사항 7.

함수마다 폐루프 실행 기록 하나(plant.run_scenario 가 돌려준 시각순 목록)를 받아
속성을 어긴 기록의 t_ms 목록을 돌려준다. 위반이 없으면 빈 목록이다.

판정은 FSM 이 스스로 보고한 상태보다 plant 의 잡음 없는 물리값을 먼저 쓴다.
FSM 이 센서에 속아 상태를 잘못 판단해도 불변식은 실제 비행을 기준으로 잡아내야 하기 때문이다.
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
    PYRO_CMD 를 내보낸 순간 plant 의 실제 속도가 0 m/s 이하(정점을 지나 내려가는 중)여야 한다.
    FSM 의 상태(APOGEE, SAFE)가 아니라 물리값으로 본다. 기압 고도가 튀어 FSM 이 정점을 잘못 판단해도 잡아낸다.
    예외는 하나다. 기록에서 상태가 처음 BOOST 가 된 시각부터 25000 ms 이상 지난 사출은 올라가는 중이어도 위반으로
    보지 않는다. 명세가 정점 감지 실패에 대비해 정한 시간 초과 사출(SRS-013)이기 때문이다.
    """
    t_boost = next((r["t_ms"] for r in records if r["state"] == "BOOST"), None)
    hits = []
    for r in records:
        if not _sent(r, "PYRO_CMD") or r["plant"]["velocity_mps"] <= 0.0:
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
