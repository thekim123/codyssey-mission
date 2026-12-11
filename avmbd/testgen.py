"""요구사항 9. 상태 전이 모델에서 시험을 생성한다. LLM 을 쓰지 않는다.

python -m avmbd.testgen --model outputs/model --codegen generated --spec outputs/spec --output generated_tests

만드는 것
- conftest.py         : 시험이 함께 쓰는 Driver (메시지를 넣고 내보낸 메시지를 모은다)
- test_transitions.py : 전이마다 시험. 조건 부품에서 입력 열을 만들고, 기대 결과(도착 상태, 동작)는 모델에서 가져온다.
                        생성 코드를 실행해 본 결과를 기대값으로 쓰지 않는다.
- test_behaviors.py   : 전이로 나타내지 않는 동작(behaviors)마다 시험 틀(BEHAVIOR_TESTS).
- test_manifest.json  : 시험마다 검증하는 요구사항과 덮는 전이, 전이 커버리지.

전이 시험의 짜임
1. 초기 상태에서 출발 상태까지 가는 전이들을 차례로 일으키고 상태를 확인한다.
2. 조건이 한 표본 모자라거나 경계값일 때 전이하지 않는지 확인한다.
3. 조건을 채우는 마지막 메시지를 넣고 도착 상태, STATE_EVT, 동작의 메시지를 확인한다.

모든 전이가 시험 하나 이상에 덮이지 않거나, verify_method 가 test 인 요구사항에 시험이 없거나,
생성기가 모르는 부품이나 behavior 가 모델에 있으면 생성하지 않고 실패한다.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from avagent.statemodel import ACTION_TERMS, GUARD_TERMS, _ARG, _NUM
from avspec.common import read_json, read_jsonl

ANY_EVENT = "ANY"
FRAME_MS = 20
STEP = 0.1          # 경계값을 만들 때 기준에서 벗어나는 크기
# 시험에 쓰는 정상 입력. 조건 부품이 정한 필드만 바꿔 넣는다.
NOMINAL = {
    "IMU_DATA": {"accel_z": 0.0, "seq": 0},
    "BARO_DATA": {"altitude_m": 1000.0, "pressure_pa": 90000.0},
    "GNSS_DATA": {"lat_deg": 33.8, "lon_deg": 126.2, "alt_m": 122.0, "fix": 3},
    "BATT_DATA": {"voltage_v": 7.6},
    "GND_CMD": {"cmd": "ARM"},
}


class TestgenError(Exception):
    """모델에 생성기가 시험으로 옮길 수 없는 내용이 있다."""


def _num(text):
    value = float(text)
    return int(value) if value == int(value) and "." not in text else value


def _value(text):
    return _num(text) if re.fullmatch(_NUM, text) else text


def satisfying(op, value):
    """value 와 op 로 조건을 채우는 값."""
    if not isinstance(value, (int, float)):
        return value if op == "==" else f"NOT_{value}"
    return {">=": value, "<=": value, "==": value, ">": round(value + STEP, 6), "<": round(value - STEP, 6),
            "!=": value + 1}[op]


def nearest_miss(op, value):
    """조건을 채우지 못하는 값 가운데 기준에 가장 가까운 값. 경계 시험에 쓴다."""
    return {">=": round(value - STEP, 6), "<=": round(value + STEP, 6), ">": value, "<": value}.get(op)


def parse_terms(transition):
    """조건 부품을 (종류, 정규식 결과) 목록으로."""
    parsed = []
    for term in transition["guard_terms"]:
        kind = next((k for k, rx in GUARD_TERMS.items() if rx.fullmatch(term)), None)
        if kind is None:
            raise TestgenError(f"{transition['id']}: 생성기가 모르는 조건 부품 {term!r}")
        parsed.append((kind, GUARD_TERMS[kind].fullmatch(term), term))
    return parsed


def parse_emits(transition, interfaces):
    """동작의 emit 을 (메시지, payload) 목록으로. 필드 state 는 도착 상태로 채운다."""
    emits = []
    for action in transition["actions"]:
        m = ACTION_TERMS["emit"].fullmatch(action)
        if not m:
            continue
        payload = {}
        for part in [p.strip() for p in m.group(2).split(",") if p.strip()]:
            am = _ARG.fullmatch(part)
            payload[am.group(1)] = _value(am.group(2))
        names = [f["name"] for f in interfaces[m.group(1)]["fields"]]
        if "state" in names:
            payload["state"] = transition["to"]
        emits.append((m.group(1), {k: payload[k] for k in names if k in payload}))
    return emits


# ---------------------------------------------------------------- 입력 열을 만드는 문맥
class Script:
    """시험 하나의 본문 줄을 쌓으면서, 지금 상태와 마지막 고도 같은 문맥을 따라간다."""

    def __init__(self, gen):
        self.gen = gen
        self.lines = []
        self.state = gen.model["initial_state"]
        self.armed = False
        self.pyro = False
        self.alt = NOMINAL["BARO_DATA"]["altitude_m"]
        self.received = set()
        self.late_by_same = False     # since_last 시험에서 끊긴 메시지 자신을 늦게 넣을지

    def add(self, line):
        self.lines.append("    " + line)

    def comment(self, text):
        self.add(f"# {text}")

    def payload(self, message_id, **fields):
        data = dict(NOMINAL[message_id])
        data.update(fields)
        return data

    def sample(self, message_id, capture=False, **fields):
        """IMU 한 프레임을 넣고 같은 시각에 message_id 를 넣는다. IMU_DATA 면 프레임 자체가 표본이다."""
        self.received.add(message_id)
        head = "out = " if capture else ""
        if message_id == "IMU_DATA":
            self.add(f"{head}d.frame({fields['accel_z']!r})")
            return
        if message_id == "BARO_DATA" and "altitude_m" in fields:
            self.alt = fields["altitude_m"]
        self.add(f"{head}d.sample({message_id!r}, {self.payload(message_id, **fields)!r})")

    def expect_state(self, state):
        self.add(f"assert d.state == {state!r}")

    # ---- 전이 하나를 일으키는 줄
    def prerequisites(self, transition):
        """플래그와 last 부품처럼 미리 갖춰야 하는 것을 넣는다."""
        for kind, m, _term in parse_terms(transition):
            if kind == "flag" and m.group(2) == "armed" and not m.group(1) and not self.armed:
                self.fire(self.gen.setter_of("set armed", self.state), check=False)
            elif kind == "flag" and m.group(2) == "pyro_sent" and bool(m.group(1)) == self.pyro:
                raise TestgenError(f"{transition['id']}: 이 경로에서는 {m.group(0)} 를 채울 수 없음")
            elif kind == "last":
                self.sample(m.group(1), **{m.group(2): satisfying(m.group(3), _value(m.group(4)))})

    def stream(self, transition):
        """(마지막 메시지 앞까지 넣는 함수, 마지막 메시지를 넣는 함수, 경계값으로 넣는 함수 또는 None).

        조건 부품 가운데 입력 열을 정하는 부품은 하나라고 본다(run, since_enter, since_last, 또는 지금 메시지).
        """
        terms = parse_terms(transition)
        event = transition["event"]
        current = {m.group(2): satisfying(m.group(3), _value(m.group(4))) for k, m, _t in terms if k == "current"}
        drivers = [(k, m) for k, m, _t in terms if k in ("run", "run_abs", "since_enter", "since_last")]
        if len(drivers) > 1:
            raise TestgenError(f"{transition['id']}: 입력 열을 정하는 부품이 둘 이상")
        if not drivers:
            if event == ANY_EVENT:
                raise TestgenError(f"{transition['id']}: event 가 ANY 인데 시각 부품이 없음")
            return (lambda: None), (lambda: self.sample(event, capture=True, **current)), None
        kind, m = drivers[0]
        if kind == "run":
            msg, field, op, value, count = m.groups()
            count = int(count)
            if value == "prev":
                step = -10.0 if op == "<" else 10.0

                def before():
                    self.sample(msg, **{field: round(self.alt - 5 * step, 6)})      # 반대 방향 표본으로 개수를 0 으로
                    for _ in range(count - 1):
                        self.sample(msg, **{field: round(self.alt + step, 6)})

                return before, (lambda: self.sample(msg, capture=True, **{field: round(self.alt + step, 6)})), None
            good = satisfying(op, _num(value))
            miss = nearest_miss(op, _num(value))

            def before():
                for _ in range(count - 1):
                    self.sample(msg, **{field: good})

            def boundary():
                for _ in range(count):
                    self.sample(msg, **{field: miss})

            return before, (lambda: self.sample(msg, capture=True, **{field: good})), boundary
        if kind == "run_abs":
            msg, field, op, value_text, count = m.groups()
            count = int(count)
            near = satisfying(op, _num(value_text))        # 기준을 채우는 가장 큰 차이 (예 0.1 이하이면 0.1)
            far = nearest_miss(op, _num(value_text))       # 기준을 넘는 가장 작은 차이

            def before():
                self.sample(msg, **{field: round(self.alt + 50.0, 6)})              # 크게 다른 표본으로 개수를 0 으로
                for _ in range(count - 1):
                    self.sample(msg, **{field: round(self.alt + near, 6)})

            def boundary():
                for _ in range(count + 1):
                    self.sample(msg, **{field: round(self.alt + far, 6)})

            return before, (lambda: self.sample(msg, capture=True, **{field: round(self.alt + near, 6)})), boundary
        if kind == "since_enter":
            state, _op, ms = m.group(1), m.group(2), int(m.group(3))
            return ((lambda: self.add(f"d.frames_until({state!r}, {ms - FRAME_MS})")),
                    (lambda: self.add("out = d.frame()")), None)
        # since_last: 그 메시지를 끊고, 기준 시각에는 전이하지 않고 1 ms 뒤에 전이하는지 본다
        lost, ms = m.group(1), int(m.group(3))
        if self.late_by_same and lost == "IMU_DATA":
            # 끊겼던 메시지 자신이 늦게 온 경우. 그 메시지로 수신 시각을 갱신하기 전의 값과 비교해야 한다
            return ((lambda: (self.add(f"d.wait({ms - FRAME_MS})"), self.add("d.frame()"))),
                    (lambda: (self.add(f"d.wait({ms + 1 - FRAME_MS})"), self.add("out = d.frame()"))), None)
        other = next(mid for mid in NOMINAL if mid != lost and mid not in self.gen.events_from(self.state))

        def before():
            self.add(f"d.wait({ms})")
            self.add(f"d.raw({other!r}, {self.payload(other)!r})")

        def last():
            self.add("d.wait(1)")
            self.add(f"out = d.raw({other!r}, {self.payload(other)!r})")

        return before, last, None

    def fire(self, transition, check=True):
        """전이를 일으킨다. check 면 도착 상태를 확인한다."""
        self.comment(f"{transition['id']}: {transition['guard']}")
        self.prerequisites(transition)
        before, last, _boundary = self.stream(transition)
        before()
        last()
        self.after(transition)
        if check:
            self.expect_state(transition["to"])

    def after(self, transition):
        self.state = transition["to"]
        if "set armed" in transition["actions"]:
            self.armed = True
        if "clear armed" in transition["actions"]:
            self.armed = False
        if any(a.startswith("emit PYRO_CMD") for a in transition["actions"]):
            self.pyro = True

    def goto(self, state, avoid_pyro=False):
        for transition in self.gen.path(self.state, state, avoid_pyro):
            self.fire(transition)


# ---------------------------------------------------------------- 생성기
class Generator:
    def __init__(self, model, interfaces, requirements):
        self.model = model
        self.interfaces = interfaces
        self.requirements = requirements
        self.transitions = sorted(model["transitions"], key=lambda t: t["id"])
        self.tests = []           # (파일, test_id, verifies, covers, 본문 줄)

    def events_from(self, state):
        return {t["event"] for t in self.transitions if t["from"] == state}

    def setter_of(self, action, state):
        found = [t for t in self.transitions if t["from"] == state and action in t["actions"]]
        if not found:
            raise TestgenError(f"{state} 에서 {action!r} 을 하는 전이가 없음")
        return found[0]

    def path(self, start, goal, avoid_pyro=False):
        """start 에서 goal 까지의 전이 목록(너비 우선). 시각 조건보다 메시지 조건 전이를 먼저 고른다."""
        if start == goal:
            return []
        usable = sorted((t for t in self.transitions if t["from"] != t["to"]),
                        key=lambda t: (t["event"] == ANY_EVENT, t["id"]))
        if avoid_pyro:
            usable = [t for t in usable if not any(a.startswith("emit PYRO_CMD") for a in t["actions"])]
        frontier, seen = [(start, [])], {start}
        while frontier:
            state, route = frontier.pop(0)
            for t in usable:
                if t["from"] != state or t["to"] in seen:
                    continue
                if t["to"] == goal:
                    return route + [t]
                seen.add(t["to"])
                frontier.append((t["to"], route + [t]))
        raise TestgenError(f"{start} 에서 {goal} 로 가는 경로가 없음")

    def verifies(self, transition):
        """전이가 인용한 요구사항과, 그 전이에 채택 값이 쓰인 충돌의 채택하지 않은 요구사항."""
        ids = list(transition["req_ids"])
        numbers = {float(n) for n in re.findall(_NUM, transition["guard"])}
        for decision in self.model.get("conflict_decisions", []):
            if decision["adopted"] in ids and float(decision["value"]) in numbers:
                ids += [r for r in decision["pair"] if r not in ids]
        return sorted(ids)

    def add_test(self, file, test_id, verifies, covers, title, script):
        doc = [f'    """@trace {" ".join(verifies)}', f"    {title}", '    """']
        self.tests.append((file, test_id, sorted(verifies), sorted(covers),
                           [f"def {test_id}(d):"] + doc + script.lines))

    # ---- 전이 시험
    def transition_tests(self):
        for t in self.transitions:
            variants = [None]
            negated = [(k, m) for k, m, _term in parse_terms(t) if k == "not_all"]
            if negated:
                inner = negated[0][1].group(1).split(" and ")
                variants = [None] + list(range(len(inner)))
            elif any(k == "since_last" for k, _m, _term in parse_terms(t)):
                variants = [None, "late_by_same"]
            for index, variant in enumerate(variants):
                suffix = "" if len(variants) == 1 else f"_case_{index + 1}"
                name = f"test_{t['id'].lower().replace('-', '_')}_{t['from'].lower()}_to_{t['to'].lower()}{suffix}"
                self.one_transition_test(t, name, variant, negated)

    def one_transition_test(self, t, name, variant, negated):
        s = Script(self)
        needs_no_pyro = any(k == "flag" and m.group(0) == "not pyro_sent" for k, m, _x in parse_terms(t))
        s.goto(t["from"], avoid_pyro=needs_no_pyro)
        terms = parse_terms(t)
        armed_term = any(k == "flag" and m.group(0) == "armed" for k, m, _x in terms)
        title = f"{t['id']} {t['from']} -> {t['to']} ({t['event']}). 조건: {t['guard']}. 동작: {t['action']}"
        s.comment(f"대상 전이 {t['id']}: {t['guard']}")

        if negated:
            inner = negated[0][1].group(1).split(" and ")
            parsed = [GUARD_TERMS["last"].fullmatch(x) for x in inner]
            if not isinstance(variant, int):
                s.comment("괄호 안의 메시지를 한 번도 받지 않은 경우")
                title += ". 괄호 안의 값을 받은 적이 없는 경우"
            else:
                for i, m in enumerate(parsed):
                    want = _value(m.group(4))
                    value = satisfying(m.group(3), want)
                    if i == variant:
                        value = nearest_miss(m.group(3), want)
                        value = (want - 1 if m.group(3) == "==" else value)
                    s.sample(m.group(1), **{m.group(2): value})
                title += f". {inner[variant]} 만 거짓인 경우"

        if variant == "late_by_same":
            s.late_by_same = True
            title += ". 끊겼던 메시지 자신이 늦게 온 경우"
        if "clear armed" in t["actions"] and not s.armed:
            s.fire(self.setter_of("set armed", s.state), check=False)       # 해제를 보려면 먼저 무장한다
        before, last, boundary = s.stream(t)
        if armed_term and not s.armed:
            s.comment("무장하지 않으면 조건의 나머지를 채워도 전이하지 않는다")
            before()
            last()
            s.expect_state(t["from"])
        s.prerequisites(t)
        if boundary:
            s.comment("경계값(기준에 가장 가깝지만 조건에 맞지 않는 값)으로는 전이하지 않는다")
            boundary()
            s.expect_state(t["from"])
        before()
        s.comment("조건을 다 채우기 전에는 전이하지 않는다")
        s.expect_state(t["from"])
        if any(a.startswith("emit PYRO_CMD") for a in t["actions"]):
            s.add("assert d.sent('PYRO_CMD') == []")
        last()
        s.after(t)
        s.expect_state(t["to"])
        if t["to"] != t["from"]:
            s.add("assert {'message_id': 'STATE_EVT', 'payload': "
                  f"{{'from_state': {t['from']!r}, 'to_state': {t['to']!r}}}}} in out")
        else:
            s.add("assert [m for m in out if m['message_id'] == 'STATE_EVT'] == []")
        for msg, payload in parse_emits(t, self.interfaces):
            s.add(f"assert {{'message_id': {msg!r}, 'payload': {payload!r}}} in out")
        if not parse_emits(t, self.interfaces):
            s.add("assert [m for m in out if m['message_id'] in ('FAULT_EVT', 'PYRO_CMD')] == []")
        self.flag_probe(t, s)
        self.add_test("test_transitions.py", name, self.verifies(t), [t["id"]], title, s)

    def flag_probe(self, t, s):
        """무장 여부는 내보내는 메시지로 보이지 않으므로, 무장이 필요한 전이가 일어나는지로 확인한다."""
        probes = [p for p in self.transitions if p["from"] == s.state and p["to"] != p["from"]
                  and "armed" in p["guard_terms"]]
        touches = "set armed" in t["actions"] or "clear armed" in t["actions"] or (
            s.state == t["from"] and probes and t["event"] == self.setter_of("set armed", s.state)["event"])
        if not probes or not touches or t in probes:
            return
        probe = probes[0]
        expect = probe["to"] if "set armed" in t["actions"] else probe["from"]
        s.comment(f"확인: {probe['id']} 의 나머지 조건을 채웠을 때 "
                  + ("전이하면 무장된 것이다" if expect == probe["to"] else "전이하지 않으면 무장되지 않은 것이다"))
        armed, s.armed = s.armed, True          # 무장 절차를 다시 넣지 않고 나머지 조건만 채운다
        before, last, _b = s.stream(probe)
        before()
        last()
        s.armed = armed
        s.expect_state(expect)

    # ---- behavior 시험
    def run_number_transition(self, state):
        """state 에서 나가는, 숫자 기준의 run 부품을 가진 전이와 그 부품."""
        for t in self.transitions:
            if t["from"] != state or t["to"] == t["from"]:
                continue
            for kind, m, _term in parse_terms(t):
                if kind == "run" and m.group(4) != "prev":
                    return t, m
        raise TestgenError(f"{state} 에 숫자 기준 run 부품을 가진 전이가 없음")

    def bh_state_evt(self, bh):
        s = Script(self)
        safety = next(st["id"] for st in self.model["states"] if st["safety"])
        route = self.path(s.state, safety, avoid_pyro=True)
        for t in route:
            s.fire(t)
        expected = [{"from_state": t["from"], "to_state": t["to"]} for t in route]
        s.comment("상태가 바뀐 횟수만큼만, 바뀐 순서대로 나간다. 상태가 그대로인 전이(무장)에서는 나가지 않는다")
        s.add(f"assert d.sent('STATE_EVT') == {expected!r}")
        self.add_test("test_behaviors.py", "test_bh_state_evt_once_per_change", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

    def bh_run_count(self, bh):
        t, m = self.run_number_transition(self.model["initial_state"])
        msg, field, op, value, count = m.groups()
        good, miss, count = satisfying(op, _num(value)), nearest_miss(op, _num(value)), int(count)
        others = [mid for mid in NOMINAL if mid != msg and mid not in self.events_from(t["from"])]

        s = Script(self)
        s.prerequisites(t)
        for _ in range(count - 1):
            s.sample(msg, **{field: good})
        s.comment("사이에 다른 종류의 메시지가 들어와도 개수를 유지한다 (IMU 프레임 없이 같은 시각에 넣는다)")
        for other in others:
            s.add(f"d.raw({other!r}, {s.payload(other)!r})")
        s.expect_state(t["from"])
        s.sample(msg, **{field: good})
        s.expect_state(t["to"])
        self.add_test("test_behaviors.py", "test_bh_run_count_kept_across_other_messages", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

        s = Script(self)
        s.prerequisites(t)
        for _ in range(count - 1):
            s.sample(msg, **{field: good})
        s.comment("조건에 맞지 않는 같은 종류의 표본이 들어오면 0 으로 되돌린다")
        s.sample(msg, **{field: miss})
        for _ in range(count - 1):
            s.sample(msg, **{field: good})
        s.expect_state(t["from"])
        s.sample(msg, **{field: good})
        s.expect_state(t["to"])
        self.add_test("test_behaviors.py", "test_bh_run_count_reset_by_miss", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

        # 상태가 바뀌면 다시 센다: 같은 run 부품을 가진 두 상태 A, B 와 A -> B 전이를 찾는다
        for a in self.transitions:
            for kind, am, term in parse_terms(a):
                if kind != "run" or am.group(4) == "prev" or a["to"] == a["from"]:
                    continue
                for b in self.transitions:
                    if b["from"] == a["from"] or term not in b["guard_terms"] or b["to"] == b["from"]:
                        continue
                    links = [x for x in self.transitions if x["from"] == a["from"] and x["to"] == b["from"]
                             and x["event"] not in (ANY_EVENT, am.group(1))]
                    if not links:
                        continue
                    amsg, afield, aop, avalue, acount = am.groups()
                    agood, acount = satisfying(aop, _num(avalue)), int(acount)
                    s = Script(self)
                    s.goto(a["from"])
                    for _ in range(acount - 1):
                        s.sample(amsg, **{afield: agood})
                    s.expect_state(a["from"])
                    s.comment("상태가 바뀌면 0 에서 다시 센다")
                    s.fire(links[0])
                    for _ in range(acount - 1):
                        s.sample(amsg, **{afield: agood})
                    s.expect_state(b["from"])
                    s.sample(amsg, **{afield: agood})
                    s.expect_state(b["to"])
                    self.add_test("test_behaviors.py", "test_bh_run_count_reset_by_state_change", bh["req_ids"], [],
                                  f"{bh['id']}: {bh['text']}", s)
                    return

    def bh_ignore_cmd(self, bh):
        initial = self.model["initial_state"]
        safety = [st["id"] for st in self.model["states"] if st["safety"]]
        flight = next(t["to"] for t in self.transitions if t["from"] == initial and t["to"] != initial)
        for state in [flight] + safety:
            if "GND_CMD" in self.events_from(state):
                continue
            s = Script(self)
            s.goto(state, avoid_pyro=True)
            s.add("before = len(d.log)")
            for cmd in ("ARM", "DISARM"):
                s.sample("GND_CMD", cmd=cmd)
            s.expect_state(state)
            s.add("assert [m for _t, m in d.log[before:] if m['message_id'] in ('FAULT_EVT', 'STATE_EVT')] == []")
            self.add_test("test_behaviors.py", f"test_bh_ignore_cmd_in_{state.lower()}", bh["req_ids"], [],
                          f"{bh['id']}: {bh['text']}", s)

    def bh_pyro_once(self, bh):
        safety = next(st["id"] for st in self.model["states"] if st["safety"])
        first = next(t for t in self.transitions if any(a.startswith("emit PYRO_CMD") for a in t["actions"])
                     and t["to"] != t["from"] and t["event"] != ANY_EVENT)
        again = next(t for t in self.transitions if any(a.startswith("emit PYRO_CMD") for a in t["actions"])
                     and t["from"] == safety)
        s = Script(self)
        s.goto(first["from"])
        s.fire(first)
        s.add("assert len(d.sent('PYRO_CMD')) == 1")
        s.goto(safety)
        s.comment(f"{again['id']} 의 나머지 조건을 채워도 이미 사출했으므로 다시 내보내지 않는다")
        s.pyro = False                           # 줄만 만들기 위해 문맥을 잠시 돌린다
        before, last, _b = s.stream(again)
        before()
        last()
        before()
        s.pyro = True
        s.add("assert len(d.sent('PYRO_CMD')) == 1")
        self.add_test("test_behaviors.py", "test_bh_pyro_once_per_flight", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

    def bh_beacon(self, bh):
        period = next(m["period_ms"] for m in self.interfaces.values() if m["message_id"] == "BEACON")
        s = Script(self)
        s.goto("DESCENT")
        s.sample("GNSS_DATA", lat_deg=33.81, lon_deg=126.21)
        s.goto("RECOVERY")
        lines = [
            "landed = d.t",
            "beacons = d.sent_at('BEACON')",
            "# 회수 상태에 들어가기 전에는 내보내지 않고, 전이한 메시지에서 첫 BEACON 을 내보낸다",
            f"assert [t for t, _p in beacons] == [landed]",
            "assert beacons[0][1] == {'lat_deg': 33.81, 'lon_deg': 126.21}",
            "# 그 뒤 새 위치를 받으면 다음 BEACON 부터 그 위치를 담는다",
        ]
        for line in lines:
            s.add(line)
        s.sample("GNSS_DATA", lat_deg=33.82, lon_deg=126.22)
        s.add(f"d.frames_until('RECOVERY', {3 * period})")
        s.add("beacons = d.sent_at('BEACON')")
        s.add(f"assert [t - landed for t, _p in beacons] == {[i * period for i in range(4)]!r}")
        s.add("assert all(p == {'lat_deg': 33.82, 'lon_deg': 126.22} for _t, p in beacons[1:])")
        self.add_test("test_behaviors.py", "test_bh_beacon_period_and_position", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

    def bh_gnss_hold(self, bh):
        s = Script(self)
        s.comment("fix 가 0 인 표본도, 비행 중에 받은 표본도 마지막 것이 보관된다")
        s.sample("GNSS_DATA", lat_deg=10.0, lon_deg=20.0)
        s.goto("DESCENT")
        s.sample("GNSS_DATA", lat_deg=33.9, lon_deg=126.3, fix=0)
        s.goto("RECOVERY")
        s.add("assert d.sent('BEACON')[0] == {'lat_deg': 33.9, 'lon_deg': 126.3}")
        self.add_test("test_behaviors.py", "test_bh_gnss_hold_last_position", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

    def bh_range(self, bh):
        t, m = self.run_number_transition(self.model["initial_state"])
        msg, field, op, value, count = m.groups()
        good, count = satisfying(op, _num(value)), int(count)
        spec = next(f for f in self.interfaces[msg]["fields"] if f["name"] == field)
        outside = spec["range"][1] + 40
        s = Script(self)
        s.prerequisites(t)
        for _ in range(count - 1):
            s.sample(msg, **{field: good})
        s.comment(f"범위({spec['range'][0]} ~ {spec['range'][1]})를 벗어난 표본은 버린다. 세지도 않고 개수를 되돌리지도 않는다")
        s.sample(msg, **{field: outside})
        s.expect_state(t["from"])
        s.sample(msg, **{field: good})
        s.expect_state(t["to"])
        self.add_test("test_behaviors.py", "test_bh_range_out_of_range_sample_dropped", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

        arm = self.setter_of("set armed", self.model["initial_state"])
        lasts = [mm for k, mm, _x in parse_terms(arm) if k == "last"]
        s = Script(self)
        s.comment("범위를 벗어난 값은 보관하지 않으므로 수락 조건을 채우지 못한다")
        for i, mm in enumerate(lasts):
            f = next(x for x in self.interfaces[mm.group(1)]["fields"] if x["name"] == mm.group(2))
            value = f["range"][1] + 1 if i == 0 else satisfying(mm.group(3), _value(mm.group(4)))
            s.sample(mm.group(1), **{mm.group(2): value})
        current = {mm.group(2): _value(mm.group(4)) for k, mm, _x in parse_terms(arm) if k == "current"}
        s.sample(arm["event"], capture=True, **current)
        s.add("assert [m['payload']['code'] for m in out if m['message_id'] == 'FAULT_EVT'] == ['ARM_REJECTED']")
        self.add_test("test_behaviors.py", "test_bh_range_out_of_range_value_not_stored", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

    def bh_telemetry(self, bh):
        period = next(m["period_ms"] for m in self.interfaces.values() if m["message_id"] == "TELEMETRY")
        check = [
            "times = [t for t, _p in d.sent_at('TELEMETRY')]",
            "gaps = [b - a for a, b in zip(times, times[1:])]",
            f"assert len(times) >= 18 and all(abs(g - {period}) <= 20 for g in gaps)",
        ]
        s = Script(self)
        s.sample("BARO_DATA", altitude_m=123.4)
        s.sample("BATT_DATA", voltage_v=7.612)
        s.add(f"d.frames_until({self.model['initial_state']!r}, 2000)")
        for line in check:
            s.add(line)
        s.comment("state, 마지막 기압 고도, mV 정수 전압을 담는다")
        s.add("last = d.sent('TELEMETRY')[-1]")
        s.add(f"assert last == {{'state': {self.model['initial_state']!r}, 'altitude_m': 123.4, 'batt_v': 7612}}")
        s.add("assert isinstance(last['batt_v'], int)")
        self.add_test("test_behaviors.py", "test_bh_telemetry_period_and_fields", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

        s = Script(self)
        s.comment("입력이 40 ms 간격으로 드물게 와서 예정 시각과 어긋나도, 간격이 밀려 쌓이지 않는다")
        s.add("for _ in range(100):")
        s.add("    d.wait(40)")
        s.add(f"    d.raw('BARO_DATA', {s.payload('BARO_DATA')!r})")
        s.add("times = [t for t, _p in d.sent_at('TELEMETRY')]")
        s.add("gaps = [b - a for a, b in zip(times, times[1:])]")
        s.add(f"assert all(abs(g - {period}) <= 20 for g in gaps)")
        s.add(f"assert abs(len(times) - 4000 // {period}) <= 1")
        self.add_test("test_behaviors.py", "test_bh_telemetry_no_drift_with_sparse_input", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

        safety = next(st["id"] for st in self.model["states"] if st["safety"])
        s = Script(self)
        s.goto(safety, avoid_pyro=True)
        s.add("entered = d.t")
        s.add(f"d.frames_until({safety!r}, 2000)")
        s.add("times = [t for t, _p in d.sent_at('TELEMETRY') if t >= entered]")
        s.add("gaps = [b - a for a, b in zip(times, times[1:])]")
        s.add(f"assert len(times) >= 18 and all(abs(g - {period}) <= 20 for g in gaps)")
        s.add(f"assert d.sent('TELEMETRY')[-1]['state'] == {safety!r}")
        self.add_test("test_behaviors.py", f"test_bh_telemetry_continues_in_{safety.lower()}", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

    def bh_order(self, bh):
        arm = self.setter_of("set armed", self.model["initial_state"])
        lasts = [mm for k, mm, _x in parse_terms(arm) if k == "last"]
        current = {mm.group(2): _value(mm.group(4)) for k, mm, _x in parse_terms(arm) if k == "current"}
        s = Script(self)
        s.comment("같은 시각의 메시지는 들어온 순서대로 처리한다. 명령이 센서 값보다 먼저 들어오면 거부된다")
        s.add("d.frame()")
        s.add(f"out = d.raw({arm['event']!r}, {s.payload(arm['event'], **current)!r})")
        for mm in lasts:
            value = satisfying(mm.group(3), _value(mm.group(4)))
            s.add(f"d.raw({mm.group(1)!r}, {s.payload(mm.group(1), **{mm.group(2): value})!r})")
        s.add("assert [m['payload']['code'] for m in out if m['message_id'] == 'FAULT_EVT'] == ['ARM_REJECTED']")
        s.comment("센서 값이 먼저 들어온 뒤의 같은 시각 명령은 수락된다")
        s.add(f"out = d.raw({arm['event']!r}, {s.payload(arm['event'], **current)!r})")
        s.add("assert [m for m in out if m['message_id'] == 'FAULT_EVT'] == []")
        self.add_test("test_behaviors.py", "test_bh_order_same_time_in_arrival_order", bh["req_ids"], [],
                      f"{bh['id']}: {bh['text']}", s)

    def behavior_tests(self):
        # behavior ID -> 시험 틀. None 은 따로 만들지 않고 다른 시험이 확인한다는 뜻이며 이유를 적는다.
        table = {
            "BH-STATE-EVT": self.bh_state_evt, "BH-RUN-COUNT": self.bh_run_count,
            "BH-IGNORE-CMD": self.bh_ignore_cmd, "BH-PYRO-ONCE": self.bh_pyro_once,
            "BH-GNSS-HOLD": self.bh_gnss_hold, "BH-BEACON": self.bh_beacon, "BH-RANGE": self.bh_range,
            "BH-TELEMETRY": self.bh_telemetry, "BH-ORDER": self.bh_order,
            "BH-ENTER-TIME": None,      # since_enter 를 쓰는 전이 시험(시간 초과 전이)이 전이 시각 기록을 확인한다
        }
        for bh in self.model.get("behaviors", []):
            if bh["id"] not in table:
                raise TestgenError(f"시험 틀이 없는 behavior: {bh['id']}")
            if table[bh["id"]]:
                table[bh["id"]](bh)

    # ---- 파일
    def neutral_accel(self):
        """상태마다, IMU 를 유지하는 프레임이 어떤 전이도 일으키지 않는 accel_z."""
        table = {}
        for state in [s["id"] for s in self.model["states"]]:
            terms = [m for t in self.transitions if t["from"] == state for k, m, _x in parse_terms(t)
                     if k == "run" and m.group(1) == "IMU_DATA" and m.group(4) != "prev"]
            for candidate in (0.0, 10.0, -10.0):
                if not any(eval(f"{candidate} {m.group(3)} {m.group(4)}") for m in terms):   # 부품 문법이 검증한 식
                    table[state] = candidate
                    break
            else:
                raise TestgenError(f"{state}: IMU 를 유지할 중립 가속도를 찾지 못함")
        return table

    def render(self):
        self.transition_tests()
        self.behavior_tests()
        files = {"conftest.py": CONFTEST.replace("__NEUTRAL__", repr(self.neutral_accel()))}
        heads = {
            "test_transitions.py": "전이마다 시험. 기대 결과는 state_model.json 의 도착 상태와 동작이다.",
            "test_behaviors.py": "전이로 나타내지 않는 동작(state_model.json 의 behaviors)의 시험.",
        }
        for name, head in heads.items():
            body = [f'"""avmbd.testgen 이 생성했다. 손으로 고치지 않는다. {head}"""', ""]
            for file, _id, _v, _c, lines in self.tests:
                if file == name:
                    body += [""] + lines + [""]
            files[name] = "\n".join(body).rstrip("\n") + "\n"
        covered = {c for _f, _i, _v, covers, _l in self.tests for c in covers}
        all_ids = [t["id"] for t in self.transitions]
        manifest = {
            "tests": [{"test_id": test_id, "file": file, "verifies": verifies, "covers_transitions": covers}
                      for file, test_id, verifies, covers, _lines in self.tests],
            "transition_coverage": len(covered & set(all_ids)) / len(all_ids) if all_ids else 0.0,
        }
        uncovered = [t for t in all_ids if t not in covered]
        verified = {r for _f, _i, verifies, _c, _l in self.tests for r in verifies}
        untested = [r["id"] for r in self.requirements
                    if r["level"] == "srs" and r["verify_method"] == "test" and r["id"] not in verified]
        if uncovered:
            raise TestgenError(f"시험이 덮지 않는 전이: {', '.join(uncovered)}")
        if untested:
            raise TestgenError(f"시험이 없는 시험 대상 요구사항: {', '.join(untested)}")
        names = [test_id for _f, test_id, _v, _c, _l in self.tests]
        if len(names) != len(set(names)):
            raise TestgenError("시험 이름이 겹침")
        files["test_manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=1) + "\n"
        return files, manifest


CONFTEST = '''"""avmbd.testgen 이 생성했다. 손으로 고치지 않는다. 생성 시험이 함께 쓰는 Driver.

시각 규칙: frame() 은 20 ms 를 보내고 IMU_DATA 하나를 넣는다. sample() 은 frame() 뒤 같은 시각에 다른 메시지를 넣는다.
그래서 IMU 가 끊기지 않은 채로 다른 센서의 표본을 넣을 수 있다. IMU 가 끊긴 상황은 wait() 와 raw() 로 만든다.
"""
import pytest

from generated.flight_fsm import FlightFsm

# 상태마다, IMU 를 유지하는 프레임이 어떤 전이도 일으키지 않는 accel_z
NEUTRAL_ACCEL = __NEUTRAL__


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
'''


def main(argv=None):
    ap = argparse.ArgumentParser(description="상태 전이 모델에서 시험 생성")
    ap.add_argument("--model", required=True)
    ap.add_argument("--codegen", required=True, help="생성 코드 폴더. 이 모델에서 생성한 코드인지 확인한다")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--spec-pkg", default="spec_pkg")
    args = ap.parse_args(argv)

    import yaml
    model_path = Path(args.model) / "state_model.json"
    model = read_json(model_path)
    manifest_path = Path(args.codegen) / "codegen_manifest.json"
    if not manifest_path.exists():
        print(f"[Fail] {manifest_path} 가 없다. avmbd.codegen 을 먼저 실행한다.")
        return 2
    if read_json(manifest_path)["model_sha256"] != hashlib.sha256(model_path.read_bytes()).hexdigest():
        print("[Fail] 생성 코드가 지금 모델에서 만든 것이 아니다. avmbd.codegen 을 다시 실행한다.")
        return 2
    with open(Path(args.spec_pkg) / "interfaces.yaml", encoding="utf-8") as fh:
        interfaces = {m["message_id"]: m for m in yaml.safe_load(fh)["messages"]}
    requirements = read_jsonl(Path(args.spec) / "requirements.jsonl")
    try:
        files, manifest = Generator(model, interfaces, requirements).render()
    except TestgenError as exc:
        print(f"[Fail] {exc}")
        return 1
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_bytes(text.encode("utf-8"))
    verified = {r for t in manifest["tests"] for r in t["verifies"]}
    print(f"tests={len(manifest['tests'])} transition_coverage={manifest['transition_coverage']} "
          f"requirements_verified={len(verified)}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
