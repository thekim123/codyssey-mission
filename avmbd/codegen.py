"""요구사항 8. 상태 전이 모델에서 비행 제어 코드를 생성한다. LLM 을 쓰지 않는다.

python -m avmbd.codegen --model outputs/model --flow outputs/design --review outputs/review --output generated
python -m avmbd.codegen --model outputs/model --flow outputs/design --review outputs/review --output generated --check

입력과 쓰는 곳
- state_model.json : 전이마다 메서드 하나(_tr_NN)를 만든다. 조건 부품과 동작 부품을 파이썬 식으로 옮긴다.
                     behaviors(전이로 나타내지 않는 동작)는 아래 BEHAVIOR_IMPL 의 생성 함수가 구현한다.
                     생성기가 모르는 behavior 나 부품이 모델에 있으면 생성하지 않고 실패한다.
- message_flow.json, physical_arch.json : 프로세서 노드의 모듈이 받는 메시지와 내보내는 메시지, 주기를 정한다.
                     전이의 event 와 emit 이 이 흐름에 없으면 실패한다.
- interfaces.yaml  : 입력 메시지의 필드 범위(범위 밖 입력을 버리는 검사)와 출력 메시지의 필드 이름.
- 검토 기록        : 검토 필수 산출물이 pending 이거나 invalid 이면 출력 폴더를 만들지 않고 끝낸다.

같은 입력이면 같은 파일이 나온다. 시각, 절대 경로, 난수를 쓰지 않고 집합을 순회하지 않는다.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import yaml

from avagent.statemodel import ACTION_TERMS, GUARD_TERMS, _ARG, _NUM
from avreview import content_sha256
from avreview.status import blocking, judge, read_csv
from avspec.common import read_json

import re

ANY_EVENT = "ANY"
BEACON_STATE = "RECOVERY"       # BH-BEACON: 이 상태에서 BEACON 을 주기 송신한다
# behavior ID -> 그것을 구현하는 생성 함수. 모델의 behaviors 가 모두 여기 있어야 생성한다.
BEHAVIOR_IMPL = {
    "BH-STATE-EVT": ["FlightFsm._enter"],
    "BH-RUN-COUNT": ["FlightFsm.__init__", "FlightFsm._update_runs", "FlightFsm._enter"],
    "BH-IGNORE-CMD": ["FlightFsm._dispatch"],
    "BH-ENTER-TIME": ["FlightFsm.__init__", "FlightFsm._enter", "FlightFsm._since_enter"],
    "BH-PYRO-ONCE": ["FlightFsm._emit_pyro"],
    "BH-GNSS-HOLD": ["FlightFsm.__init__", "FlightFsm._beacon"],
    "BH-BEACON": ["FlightFsm._enter", "FlightFsm._periodic", "FlightFsm._beacon"],
    "BH-RANGE": ["_in_range", "FlightFsm.step"],
    "BH-TELEMETRY": ["FlightFsm._periodic", "FlightFsm._telemetry", "_next_due"],
    "BH-ORDER": ["FlightFsm.step"],
}


class CodegenError(Exception):
    """모델이나 흐름이 생성기가 옮길 수 없는 내용을 담고 있다."""


def _lit(text):
    """부품의 값 글자를 파이썬 리터럴로. 숫자는 그대로, 낱말은 문자열."""
    return text if re.fullmatch(_NUM, text) else repr(text)


def _q(text):
    return json.dumps(text, ensure_ascii=False)


# ---------------------------------------------------------------- 조건, 동작 부품을 파이썬 식으로
def compile_term(term, runs):
    """조건 부품 하나를 파이썬 식으로 옮긴다. run 부품은 runs 에 (메시지, 표본 조건 식)을 등록한다."""
    kind = next((k for k, rx in GUARD_TERMS.items() if rx.fullmatch(term)), None)
    if kind is None:
        raise CodegenError(f"생성기가 모르는 조건 부품: {term!r}")
    m = GUARD_TERMS[kind].fullmatch(term)
    if kind == "flag":
        return ("not " if m.group(1) else "") + f"self._{m.group(2)}"
    if kind == "not_all":
        inner = [compile_term(t, runs) for t in m.group(1).split(" and ")]
        return "not (" + " and ".join(inner) + ")"
    if kind == "current":
        return f"p[{_q(m.group(2))}] {m.group(3)} {_lit(m.group(4))}"
    if kind == "last":
        msg, field = _q(m.group(1)), _q(m.group(2))
        return f"({msg} in self._last and self._last[{msg}][{field}] {m.group(3)} {_lit(m.group(4))})"
    if kind == "run":
        msg, field, op, value, count = m.groups()
        key = f"{msg}.{field} {op} {value}"
        if value == "prev":
            sample = f"prev is not None and p[{_q(field)}] {op} prev[{_q(field)}]"
        else:
            sample = f"p[{_q(field)}] {op} {value}"
        runs.setdefault(key, (msg, sample))
        return f"self._run[{_q(key)}] >= {count}"
    if kind == "run_abs":
        msg, field, op, value, count = m.groups()
        key = f"abs({msg}.{field} - prev) {op} {value}"
        # 소수 둘째 자리 값끼리의 차이가 이진 부동소수 오차로 기준을 넘지 않게 반올림한다
        sample = f"prev is not None and round(abs(p[{_q(field)}] - prev[{_q(field)}]), 9) {op} {value}"
        runs.setdefault(key, (msg, sample))
        return f"self._run[{_q(key)}] >= {count}"
    if kind == "since_enter":
        return f"self._since_enter({_q(m.group(1))}, t) {m.group(2)} {m.group(3)}"
    if kind == "since_last":
        return f"self._since_last({_q(m.group(1))}, t, mid, prev_t) {m.group(2)} {m.group(3)}"
    raise CodegenError(f"생성기가 옮기지 못하는 조건 부품 종류: {kind}")


def compile_action(action, to_state, out_fields):
    """동작 부품 하나를 파이썬 문장으로 옮긴다."""
    kind = next((k for k, rx in ACTION_TERMS.items() if rx.fullmatch(action)), None)
    if kind == "flag":
        return f"self._armed = {action.startswith('set')}"
    if kind != "emit":
        raise CodegenError(f"생성기가 모르는 동작 부품: {action!r}")
    m = ACTION_TERMS["emit"].fullmatch(action)
    msg, args = m.group(1), {}
    for part in [p.strip() for p in m.group(2).split(",") if p.strip()]:
        am = _ARG.fullmatch(part)
        args[am.group(1)] = _lit(am.group(2))
    if msg not in out_fields:
        raise CodegenError(f"메시지 흐름에서 프로세서가 내보내지 않는 메시지: {msg}")
    if "state" in out_fields[msg]:
        args["state"] = _q(to_state)          # 필드 state 는 전이한 뒤 상태 (모델의 동작 부품 설명)
    payload = "{" + ", ".join(f"{_q(k)}: {args[k]}" for k in out_fields[msg] if k in args) + "}"
    if msg == "PYRO_CMD":
        return f"self._emit_pyro(out, {payload})"
    return f"out.append({{\"message_id\": {_q(msg)}, \"payload\": {payload}}})"


# ---------------------------------------------------------------- 입력 읽기와 검사
def load_inputs(model_dir, flow_dir, spec_pkg):
    model_path = Path(model_dir) / "state_model.json"
    model = read_json(model_path)
    flow = read_json(Path(flow_dir) / "message_flow.json")
    physical = read_json(Path(flow_dir) / "physical_arch.json")
    with open(Path(spec_pkg) / "interfaces.yaml", encoding="utf-8") as fh:
        interfaces = {m["message_id"]: m for m in yaml.safe_load(fh)["messages"]}
    processors = {n["id"] for n in physical["nodes"] if n["kind"] == "processor"}
    on_cpu = {m["id"] for m in physical["modules"] if m["node_id"] in processors}
    inputs = [m["message_id"] for m in flow["messages"] if on_cpu & set(m["consumer_modules"])]
    outputs = [m["message_id"] for m in flow["messages"] if m["producer_module"] in on_cpu]
    periods = {m["message_id"]: m["period_ms"] for m in flow["messages"]}
    sha = hashlib.sha256(model_path.read_bytes()).hexdigest()
    return model, interfaces, inputs, outputs, periods, sha


def field_ranges(interfaces, inputs):
    """입력 메시지의 필드 검사 표. (종류, ...) 로 적는다."""
    table = {}
    for mid in inputs:
        fields = {}
        for f in interfaces[mid]["fields"]:
            rng = f.get("range") or []
            if f.get("unit") == "enum" and not all(isinstance(v, (int, float)) for v in rng):
                fields[f["name"]] = ("enum", tuple(rng))
            elif f["type"] == "int":
                fields[f["name"]] = ("int", rng[0], rng[1])
            else:
                fields[f["name"]] = ("num", rng[0], rng[1])
        table[mid] = fields
    return table


def review_gate(model, review_dir, policy_path):
    """코드 생성을 막는 artifact_id 목록. 비었으면 생성해도 된다."""
    queue = read_csv(Path(review_dir) / "review_queue.csv")
    if not queue:
        return ["(review_queue.csv 없음: avreview.queue 를 먼저 실행)"]
    with open(policy_path, encoding="utf-8") as fh:
        must_differ = bool(yaml.safe_load(fh).get("reviewer_must_differ", True))
    status, _problems = judge(queue, read_csv(Path(review_dir) / "review_records.csv"), must_differ)
    blocked = blocking(status, queue)
    # 대기열이 지금 모델의 판을 가리키는지도 본다. 모델을 다시 만든 뒤 대기열을 갱신하지 않았으면 검토한 판이 아니다.
    queued = {q["artifact_id"]: q["content_sha256"] for q in queue}
    for t in model["transitions"]:
        if queued.get(t["id"]) != content_sha256(t) and t["id"] not in blocked:
            blocked.append(t["id"])
    return blocked


# ---------------------------------------------------------------- 소스 만들기
def _doc(req_ids, *lines):
    body = ["    " * 2 + '"""@trace ' + " ".join(req_ids)]
    body += ["    " * 2 + line for line in lines]
    body.append("    " * 2 + '"""')
    return body


def render(model, interfaces, inputs, outputs, periods, model_sha):
    """(flight_fsm.py 의 본문, trace_tags 목록)."""
    states = [s["id"] for s in model["states"]]
    out_fields = {m: [f["name"] for f in interfaces[m]["fields"]] for m in outputs}
    behaviors = {b["id"]: b for b in model.get("behaviors", [])}
    unknown = [b for b in behaviors if b not in BEHAVIOR_IMPL]
    if unknown:
        raise CodegenError(f"생성기가 구현하지 않은 behavior: {', '.join(unknown)}")
    for need in ("TELEMETRY", "BEACON", "STATE_EVT"):
        if need not in outputs:
            raise CodegenError(f"메시지 흐름에서 프로세서가 {need} 를 내보내지 않음")

    # 함수마다 근거 요구사항을 모은다: behavior 의 req_ids, 그리고 그 함수를 쓰는 전이의 req_ids.
    tags = {}

    def tag(symbol, req_ids):
        bucket = tags.setdefault(symbol, [])
        bucket.extend(r for r in req_ids if r not in bucket)

    for bid, symbols in BEHAVIOR_IMPL.items():
        if bid in behaviors:
            for symbol in symbols:
                tag(symbol, behaviors[bid]["req_ids"])

    runs, methods = {}, []
    transitions = sorted(model["transitions"], key=lambda t: t["id"])
    for t in transitions:
        if t["event"] != ANY_EVENT and t["event"] not in inputs:
            raise CodegenError(f"{t['id']}: 메시지 흐름에서 프로세서가 받지 않는 event {t['event']}")
        guard = " and ".join(compile_term(term, runs) for term in t["guard_terms"]) or "True"
        name = "_tr_" + t["id"].split("-")[1]
        tag(f"FlightFsm.{name}", t["req_ids"])
        tag("FlightFsm._dispatch", t["req_ids"])
        for term in t["guard_terms"]:
            if term.startswith("since_last("):
                tag("FlightFsm._since_last", t["req_ids"])
            if term.startswith("since_enter("):
                tag("FlightFsm._since_enter", t["req_ids"])
        if any(a.startswith("emit PYRO_CMD") for a in t["actions"]):
            tag("FlightFsm._emit_pyro", t["req_ids"])
        body = [f"    def {name}(self, t, mid, p, prev_t, out):"]
        body += _doc(sorted(t["req_ids"]),
                     f"{t['id']} {t['from']} -> {t['to']} ({t['event']})",
                     f"조건: {t['guard']}", f"동작: {t['action']}")
        body.append(f"        if not ({guard}):")
        body.append("            return False")
        if t["to"] != t["from"]:
            body.append(f"        self._enter({_q(t['to'])}, t, out)")
        for action in t["actions"]:
            body.append("        " + compile_action(action, t["to"], out_fields))
        body.append("        return True")
        methods.append((t, name, body))

    need_order = ["FlightFsm.__init__", "FlightFsm.step", "FlightFsm._update_runs", "FlightFsm._dispatch",
                  "FlightFsm._enter", "FlightFsm._emit_pyro", "FlightFsm._since_enter", "FlightFsm._since_last",
                  "FlightFsm._periodic", "FlightFsm._telemetry", "FlightFsm._beacon", "_in_range", "_next_due"]
    missing = [s for s in need_order if not tags.get(s)]
    if missing:
        raise CodegenError(f"근거 요구사항이 없는 생성 함수: {', '.join(missing)}")

    def doc(symbol, *lines):
        return _doc(sorted(tags[symbol]), *lines)

    def top_doc(symbol, *lines):
        return [line[4:] for line in _doc(sorted(tags[symbol]), *lines)]

    ranges = field_ranges(interfaces, inputs)
    src = [
        '"""비행 제어 상태 기계. avmbd.codegen 이 state_model.json 에서 생성했다. 손으로 고치지 않는다.',
        "",
        f"model_sha256: {model_sha}",
        "고칠 것이 있으면 모델이나 생성기를 고치고 다시 생성한다.",
        '"""',
        "",
        f"STATES = {tuple(states)!r}",
        f"INITIAL_STATE = {model['initial_state']!r}",
        f"INPUT_MESSAGES = {tuple(inputs)!r}      # 메시지 흐름에서 프로세서 모듈이 받는 메시지",
        f"OUTPUT_MESSAGES = {tuple(outputs)!r}    # 메시지 흐름에서 프로세서 모듈이 내보내는 메시지",
        f"TELEMETRY_PERIOD_MS = {periods['TELEMETRY']}",
        f"BEACON_PERIOD_MS = {periods['BEACON']}",
        "# 입력 메시지의 필드 검사 표 (interfaces.yaml). int, num 은 (종류, 최소, 최대), enum 은 (종류, 허용 값)",
        "FIELD_RANGES = {",
    ]
    for mid in inputs:
        src.append(f"    {mid!r}: {{")
        for name, spec in ranges[mid].items():
            src.append(f"        {name!r}: {spec!r},")
        src.append("    },")
    src += [
        "}",
        "",
        "",
        "def _in_range(mid, payload):",
        *top_doc("_in_range", "입력 메시지가 받는 메시지이고 모든 필드가 있으며 값이 범위 안이면 True."),
        "    fields = FIELD_RANGES.get(mid)",
        "    if fields is None or not isinstance(payload, dict):",
        "        return False",
        "    for name, spec in fields.items():",
        "        if name not in payload:",
        "            return False",
        "        value = payload[name]",
        "        if spec[0] == \"enum\":",
        "            if value not in spec[1]:",
        "                return False",
        "            continue",
        "        if isinstance(value, bool) or not isinstance(value, (int, float)):",
        "            return False",
        "        if spec[0] == \"int\" and not isinstance(value, int):",
        "            return False",
        "        if value != value or not spec[1] <= value <= spec[2]:",
        "            return False",
        "    return True",
        "",
        "",
        "def _next_due(due, t, period):",
        *top_doc("_next_due", "주기 송신의 다음 예정 시각. 예정 시각에 맞춰 더해 간격이 밀리지 않게 하고,",
                 "입력이 한 주기 넘게 끊겼으면 지금 시각부터 다시 센다."),
        "    return due + period if t - due < period else t + period",
        "",
        "",
        "class FlightFsm:",
        '    """step(msg) 로 입력 메시지를 하나씩 받고, 그 메시지로 내보낸 메시지 목록을 돌려준다. state 는 현재 상태."""',
        "",
        "    def __init__(self):",
        *doc("FlightFsm.__init__", "보관하는 값은 메시지 종류마다 마지막 표본 하나와 연속 개수뿐이다."),
        "        self.state = INITIAL_STATE",
        "        self._armed = False",
        "        self._pyro_sent = False",
        "        self._last = {}          # 메시지 ID -> 마지막으로 받은 payload",
        "        self._last_t = {}        # 메시지 ID -> 마지막으로 받은 시각",
        "        self._enter_t = {}       # 상태 -> 그 상태로 전이한 시각",
        "        self._run = {",
    ]
    for key in runs:
        src.append(f"            {_q(key)}: 0,")
    src += [
        "        }",
        "        self._telemetry_due = None",
        "        self._beacon_due = None",
        "",
        "    def step(self, msg):",
        *doc("FlightFsm.step", "메시지 하나를 처리한다. 범위를 벗어난 메시지는 상태 판단에 쓰지 않고 버리며,",
             "주기 송신은 그 시각으로 계속 본다. 파일이나 네트워크에 접근하지 않는다."),
        "        t = msg[\"t_ms\"]",
        "        mid = msg[\"message_id\"]",
        "        p = msg[\"payload\"]",
        "        out = []",
        "        if _in_range(mid, p):",
        "            prev = self._last.get(mid)",
        "            prev_t = self._last_t.get(mid)",
        "            self._update_runs(mid, p, prev)",
        "            self._last[mid] = p",
        "            self._last_t[mid] = t",
        "            self._dispatch(t, mid, p, prev_t, out)",
        "        self._periodic(t, out)",
        "        return out",
        "",
        "    def _update_runs(self, mid, p, prev):",
        *doc("FlightFsm._update_runs", "연속 개수를 갱신한다. 그 메시지 종류의 표본만 세고, 조건에 맞지 않으면 0 으로 되돌린다.",
             "prev 는 바로 앞에 받은 같은 종류의 표본이며 없으면 조건은 거짓이다."),
    ]
    by_msg = {}
    for key, (msg, sample) in runs.items():
        by_msg.setdefault(msg, []).append((key, sample))
    first = True
    for msg in inputs:
        if msg not in by_msg:
            continue
        src.append(f"        {'if' if first else 'elif'} mid == {_q(msg)}:")
        first = False
        for key, sample in by_msg[msg]:
            src.append(f"            self._run[{_q(key)}] = self._run[{_q(key)}] + 1 if {sample} else 0")
    if first:
        src.append("        return")
    src += [
        "",
        "    def _dispatch(self, t, mid, p, prev_t, out):",
        *doc("FlightFsm._dispatch", "현재 상태의 전이를 priority 순(같으면 전이 ID 순)으로 보고 조건이 참인 첫 전이 하나만 실행한다.",
             "현재 상태에 그 메시지를 쓰는 전이가 없으면 아무것도 하지 않는다."),
    ]
    first = True
    for state in states:
        mine = sorted((m for m in methods if m[0]["from"] == state), key=lambda m: (m[0]["priority"], m[0]["id"]))
        if not mine:
            continue
        src.append(f"        {'if' if first else 'elif'} self.state == {_q(state)}:")
        first = False
        for t, name, _body in mine:
            call = f"self.{name}(t, mid, p, prev_t, out)"
            cond = call if t["event"] == ANY_EVENT else f"mid == {_q(t['event'])} and {call}"
            src.append(f"            if {cond}:")
            src.append("                return")
    src.append("")
    for _t, _name, body in methods:
        src += body + [""]
    src += [
        "    def _enter(self, to_state, t, out):",
        *doc("FlightFsm._enter", "상태를 바꾼다. STATE_EVT 를 한 번 내보내고, 전이 시각을 기록하고, 연속 개수를 0 으로 되돌린다."),
        "        out.append({\"message_id\": \"STATE_EVT\", \"payload\": {\"from_state\": self.state, \"to_state\": to_state}})",
        "        self.state = to_state",
        "        self._enter_t[to_state] = t",
        "        for key in self._run:",
        "            self._run[key] = 0",
        f"        if to_state == {_q(BEACON_STATE)}:",
        "            self._beacon_due = t         # 첫 BEACON 은 전이한 메시지에서 내보낸다",
        "",
        "    def _emit_pyro(self, out, payload):",
        *doc("FlightFsm._emit_pyro", "PYRO_CMD 를 내보낸다. 한 비행에서 한 번을 넘지 않게, 이미 보냈으면 건너뛴다."),
        "        if self._pyro_sent:",
        "            return",
        "        self._pyro_sent = True",
        "        out.append({\"message_id\": \"PYRO_CMD\", \"payload\": payload})",
        "",
        "    def _since_enter(self, state, t):",
        *doc("FlightFsm._since_enter", "state 로 전이한 시각부터 t 까지의 ms. 전이한 적이 없으면 -1."),
        "        entered = self._enter_t.get(state)",
        "        return -1 if entered is None else t - entered",
        "",
        "    def _since_last(self, message_id, t, mid, prev_t):",
        *doc("FlightFsm._since_last", "지금 메시지 이전에 message_id 를 마지막으로 받은 시각부터 t 까지의 ms. 받은 적이 없으면 -1.",
             "지금 메시지가 그 종류이면 갱신하기 전의 시각(prev_t)을 쓴다."),
        "        last = prev_t if mid == message_id else self._last_t.get(message_id)",
        "        return -1 if last is None else t - last",
        "",
        "    def _periodic(self, t, out):",
        *doc("FlightFsm._periodic", "주기 송신. TELEMETRY 는 첫 입력에서 한 주기 뒤부터, BEACON 은 회수 상태에서 내보낸다.",
             "입력 메시지가 올 때만 시각을 볼 수 있으므로 예정 시각 이후의 첫 메시지에서 내보낸다."),
        "        if self._telemetry_due is None:",
        "            self._telemetry_due = t + TELEMETRY_PERIOD_MS",
        "        elif t >= self._telemetry_due:",
        "            out.append(self._telemetry())",
        "            self._telemetry_due = _next_due(self._telemetry_due, t, TELEMETRY_PERIOD_MS)",
        f"        if self.state == {_q(BEACON_STATE)} and self._beacon_due is not None and t >= self._beacon_due:",
        "            out.append(self._beacon())",
        "            self._beacon_due = _next_due(self._beacon_due, t, BEACON_PERIOD_MS)",
        "",
        "    def _telemetry(self):",
        *doc("FlightFsm._telemetry", "TELEMETRY 한 건. altitude_m 는 마지막 기압 고도, batt_v 는 마지막 전압을 mV 정수로 담는다.",
             "아직 받은 값이 없으면 0 으로 둔다."),
        "        baro = self._last.get(\"BARO_DATA\")",
        "        batt = self._last.get(\"BATT_DATA\")",
        "        return {\"message_id\": \"TELEMETRY\", \"payload\": {",
        "            \"state\": self.state,",
        "            \"altitude_m\": baro[\"altitude_m\"] if baro else 0.0,",
        "            \"batt_v\": int(round(batt[\"voltage_v\"] * 1000)) if batt else 0,",
        "        }}",
        "",
        "    def _beacon(self):",
        *doc("FlightFsm._beacon", "BEACON 한 건. 마지막으로 받은 GNSS_DATA 의 위치를 담는다. 받은 적이 없으면 0 으로 둔다."),
        "        gnss = self._last.get(\"GNSS_DATA\")",
        "        return {\"message_id\": \"BEACON\", \"payload\": {",
        "            \"lat_deg\": gnss[\"lat_deg\"] if gnss else 0.0,",
        "            \"lon_deg\": gnss[\"lon_deg\"] if gnss else 0.0,",
        "        }}",
    ]
    order = ["_in_range", "_next_due", "FlightFsm.__init__", "FlightFsm.step", "FlightFsm._update_runs",
             "FlightFsm._dispatch"] + [f"FlightFsm.{name}" for _t, name, _b in methods] + [
             "FlightFsm._enter", "FlightFsm._emit_pyro", "FlightFsm._since_enter", "FlightFsm._since_last",
             "FlightFsm._periodic", "FlightFsm._telemetry", "FlightFsm._beacon"]
    trace_tags = [{"symbol": s, "req_ids": sorted(tags[s])} for s in order]
    return "\n".join(src) + "\n", trace_tags


def build_files(model_dir, flow_dir, spec_pkg):
    """출력 폴더 기준 상대 경로 -> 파일 내용."""
    model, interfaces, inputs, outputs, periods, model_sha = load_inputs(model_dir, flow_dir, spec_pkg)
    source, trace_tags = render(model, interfaces, inputs, outputs, periods, model_sha)
    files = {
        "__init__.py": '"""avmbd.codegen 이 생성한 패키지. 손으로 고치지 않는다."""\n',
        "flight_fsm.py": source,
    }
    manifest = {"model_sha256": model_sha, "files": sorted(files), "trace_tags": trace_tags}
    files["codegen_manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=1) + "\n"
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description="상태 전이 모델에서 코드 생성")
    ap.add_argument("--model", required=True, help="state_model.json 이 있는 폴더")
    ap.add_argument("--flow", required=True, help="message_flow.json, physical_arch.json 이 있는 폴더")
    ap.add_argument("--review", required=True, help="review_queue.csv, review_records.csv 가 있는 폴더")
    ap.add_argument("--output", required=True, help="생성 코드 폴더 (예 generated)")
    ap.add_argument("--check", action="store_true", help="다시 생성해 현재 파일과 비교만 한다")
    ap.add_argument("--spec-pkg", default="spec_pkg")
    ap.add_argument("--policy", default="configs/review_policy.yaml")
    args = ap.parse_args(argv)

    model = read_json(Path(args.model) / "state_model.json")
    blocked = review_gate(model, args.review, args.policy)
    if blocked:
        print(f"[Fail] 검토가 끝나지 않은 산출물 {len(blocked)}건: {', '.join(blocked)}")
        print("       코드를 생성하지 않았다. avreview.queue, avreview.status 로 현황을 확인한다.")
        return 3
    try:
        files = build_files(args.model, args.flow, args.spec_pkg)
    except CodegenError as exc:
        print(f"[Fail] {exc}")
        return 4
    out = Path(args.output)
    if args.check:
        differing = [name for name, text in files.items()
                     if not (out / name).exists() or (out / name).read_bytes() != text.encode("utf-8")]
        if differing:
            print(f"[Fail] 다시 생성한 것과 다른 파일: {', '.join(differing)}")
            return 1
        print(f"[Pass] {len(files)}개 파일이 다시 생성한 것과 같다")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_bytes(text.encode("utf-8"))
    manifest = json.loads(files["codegen_manifest.json"])
    print(f"files={len(files)} functions={len(manifest['trace_tags'])} model_sha256={manifest['model_sha256'][:12]}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
