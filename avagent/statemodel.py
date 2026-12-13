"""요구사항 7. 검색 근거로 상태 전이 모델을 생성하고 모델을 검사한다.

python -m avagent.statemodel --config configs/agent.yaml --arch outputs/arch --spec outputs/spec --llm replay --output outputs/model

호출 구성
- 출발 상태(끝 상태 제외) 하나가 호출 하나이다. 그 상태에서 나가는 전이(자기 자신으로 돌아오는 전이 포함)를 만든다.
- 전이 조건(guard)과 동작(action)은 정해진 부품(아래 '조건 부품', '동작 부품')만 조합하게 한다.
  코드는 부품을 문법과 메시지, 필드 이름으로 검사하고, 어긴 전이는 모델에 넣지 않는다.
  그래서 모델을 코드 생성기가 그대로 실행할 수 있고, 수치를 요구사항 문장과 기계로 대조할 수 있다.
- 전이 ID 는 LLM 이 정하지 않는다. (출발 상태 순서, 우선순위, 도착 상태, 이벤트, 조건) 순서로 코드가 정한다.
- 전이로 나타내지 않는 동작(STATE_EVT 송신, 주기 송신, 범위 검사, 값 보관)은 behaviors 로 생성기 쪽에 둔다.
"""
import argparse
import re
import sys
from pathlib import Path

import yaml

from avagent.llm import CacheMiss, LlmError, call_llm, determinism_settings
from avspec.common import read_conflict_decisions, read_json, read_jsonl, write_json, write_jsonl
from avspec.search import TfidfIndex

SYSTEM = (
    "너는 항공전자 비행 소프트웨어의 상태 전이 모델을 만드는 엔지니어를 돕는다. 주어진 근거 청크에 적힌 내용만 쓰고, "
    "근거에 없는 요구사항 ID, 청크 ID, 메시지 ID, 필드 이름을 만들지 않는다. 조건과 동작은 정해진 부품 문법만 쓴다. "
    "응답은 지정된 JSON 스키마만 따른다."
)

# ---------------------------------------------------------------- 조건 부품과 동작 부품의 문법
_NUM = r"-?\d+(?:\.\d+)?"
_MSG = r"[A-Z][A-Z0-9_]*"
_FIELD = r"[a-z][a-z0-9_]*"
_WORD = r"[A-Z][A-Z0-9_]*"
_OP = r">=|<=|==|!=|>|<"

GUARD_TERMS = {
    "flag": re.compile(r"(not )?(armed|pyro_sent)"),
    "current": re.compile(rf"({_MSG})\.({_FIELD}) ({_OP}) ({_NUM}|{_WORD})"),
    "last": re.compile(rf"last\(({_MSG})\.({_FIELD})\) ({_OP}) ({_NUM}|{_WORD})"),
    "run": re.compile(rf"run\(({_MSG})\.({_FIELD}) ({_OP}) ({_NUM}|prev)\) >= (\d+)"),
    "run_abs": re.compile(rf"run\(abs\(({_MSG})\.({_FIELD}) - prev\) (<=|<) ({_NUM})\) >= (\d+)"),
    "since_enter": re.compile(rf"since_enter\(({_WORD})\) (>=|>) (\d+)"),
    "since_last": re.compile(rf"since_last\(({_MSG})\) (>=|>) (\d+)"),
    # 사람이 넣는 수정(configs/model_fixes.yaml)을 위한 부품이다. LLM 에게 주는 부품 설명(GUARD_HELP)에는
    # 없어서 LLM 이 쓸 일이 없지만, 검사는 누가 쓰든 똑같이 한다.
    "not_all": re.compile(r"not\((.+)\)"),
}
ACTION_TERMS = {
    "emit": re.compile(rf"emit ({_MSG})\((.*)\)"),
    "flag": re.compile(r"(set|clear) armed"),
}
_ARG = re.compile(rf"({_FIELD})=({_NUM}|{_WORD})")

GUARD_HELP = """조건 부품(guard_terms 의 항목 하나가 부품 하나, 모두 참이어야 전이한다. 빈 목록이면 항상 참):
- armed | not armed | not pyro_sent : 무장 여부, PYRO_CMD 를 이미 보냈는지
- MSG.field OP 값 : 지금 받은 메시지(event 와 같은 메시지)의 필드 값. 예 GND_CMD.cmd == ARM
- last(MSG.field) OP 숫자 : 마지막으로 받은 MSG 의 필드 값. 예 last(GNSS_DATA.fix) == 3
- run(MSG.field OP 숫자) >= N : 그 조건을 만족하는 MSG 표본이 연속 N개. 예 run(IMU_DATA.accel_z >= 30) >= 5
- run(MSG.field < prev) >= N : 직전 같은 종류 표본보다 작은 표본이 연속 N개(> prev 도 됨)
- run(abs(MSG.field - prev) <= 숫자) >= N : 직전 표본과 차이가 숫자 이하인 표본이 연속 N개
- since_enter(STATE) >= 밀리초 : STATE 로 전이한 시각부터 지금 메시지 시각까지
- since_last(MSG) > 밀리초 : 지금 메시지 이전에 MSG 를 마지막으로 받은 시각부터 지금 메시지 시각까지
OP 는 >=, <=, ==, !=, >, < 가운데 하나이고 부품 안의 띄어쓰기는 예와 똑같이 한 칸이다.
run 과 지금 메시지 부품을 쓰면 event 는 그 MSG 여야 한다. 시각 조건처럼 모든 메시지에서 보는 전이는 event 를 ANY 로 둔다."""

ACTION_HELP = """동작 부품(actions 의 항목 하나가 부품 하나, 없으면 빈 목록):
- emit MSG(field=값, field=값) : 메시지를 내보낸다. 예 emit PYRO_CMD(channel=DROGUE, duration_ms=1000)
  필드 state 는 생성기가 전이한 뒤 상태로 채우므로 적지 않는다. 나머지 필드는 모두 적는다.
- set armed | clear armed : 무장, 무장 해제
상태가 바뀔 때의 STATE_EVT, 주기 송신(TELEMETRY, BEACON)은 생성기가 하므로 적지 않는다."""

SEMANTICS = {
    "order": "메시지 하나마다: 범위를 벗어난 메시지는 버린다 -> 보관 값과 연속 개수를 갱신한다 -> 현재 상태에서 "
             "event 가 이 메시지 ID 이거나 ANY 인 전이를 priority 오름차순(같으면 전이 ID 순)으로 보고 "
             "guard 가 참인 첫 전이 하나만 실행한다",
    "run": "run 의 연속 개수는 그 메시지 종류의 표본만 세고, 조건을 만족하지 않는 같은 종류 표본에서 0, "
           "상태가 바뀌면 0 에서 다시 센다. prev 는 상태와 관계없이 바로 앞에 받은 같은 종류 표본이며 없으면 거짓이다",
    "since_last": "지금 메시지로 마지막 수신 시각을 갱신하기 전의 값과 비교한다",
    "last": "그 메시지를 한 번도 받지 않았으면 last 부품은 비교 연산자와 관계없이 거짓이다",
    "not": "not(A and B) 는 괄호 안의 last 부품이 모두 참일 때만 거짓이다. 받은 적 없는 메시지의 last 부품은 "
           "거짓이므로 그때 not 은 참이다. 사람이 넣는 수정에서만 쓰는 부품이다",
    "self_loop": "from 과 to 가 같은 전이는 상태 변경이 아니다. STATE_EVT 를 내보내지 않고 연속 개수도 유지한다",
    "guard": "guard 문자열은 guard_terms 를 ' and ' 로 이은 것이며, 빈 목록이면 'true' 이다",
    "action": "action 문자열은 actions 를 '; ' 로 이은 것이며, 빈 목록이면 'none' 이다",
}

# 전이로 나타내지 않는 동작. 생성기(avmbd.codegen)가 구현하며 근거 요구사항을 함께 둔다.
BEHAVIORS = [
    {"id": "BH-STATE-EVT", "req_ids": ["SRS-001", "SRS-034"],
     "text": "상태가 바뀔 때마다 from_state, to_state 를 담은 STATE_EVT 를 한 번 내보낸다(SAFE 에서도)"},
    {"id": "BH-RUN-COUNT", "req_ids": ["SRS-002", "SRS-038"],
     "text": "연속 개수와 직전 표본은 semantics.run 을 따르며 메시지 종류마다 최근 64개를 넘겨 보관하지 않는다"},
    {"id": "BH-IGNORE-CMD", "req_ids": ["SRS-004", "SRS-026"],
     "text": "PAD 가 아닌 상태의 GND_CMD 는 어떤 전이에도 쓰이지 않으므로 무시된다"},
    {"id": "BH-ENTER-TIME", "req_ids": ["SRS-011"],
     "text": "상태마다 그 상태로 전이한 시각을 기록해 since_enter 에 쓴다"},
    {"id": "BH-PYRO-ONCE", "req_ids": ["SRS-015"],
     "text": "PYRO_CMD 는 한 비행에서 한 번을 넘지 않는다. 이미 보냈으면 emit PYRO_CMD 동작을 건너뛴다"},
    {"id": "BH-GNSS-HOLD", "req_ids": ["SRS-019"],
     "text": "마지막으로 받은 GNSS_DATA 의 lat_deg, lon_deg 를 보관한다"},
    {"id": "BH-BEACON", "req_ids": ["SRS-020", "SRS-021"],
     "text": "RECOVERY 에서 보관한 위치를 담은 BEACON 을 1000 ms 마다 내보내며 첫 BEACON 은 전이한 메시지에서 내보낸다"},
    {"id": "BH-RANGE", "req_ids": ["SRS-024"],
     "text": "필드 값이 interfaces.yaml 의 범위를 벗어난 입력 메시지는 상태 판단에 쓰지 않고 버린다"},
    {"id": "BH-TELEMETRY", "req_ids": ["SRS-032", "SRS-033", "SRS-034", "SRS-048"],
     "text": "TELEMETRY 를 100 ms 마다 state, altitude_m, batt_v(mV 정수)로 내보낸다(SAFE 에서도)"},
    {"id": "BH-ORDER", "req_ids": ["SRS-035", "SRS-036"],
     "text": "같은 t_ms 의 입력은 들어온 순서대로 처리하고, 처리 중 파일이나 네트워크에 접근하지 않는다"},
]

_STR_LIST = {"type": "array", "items": {"type": "string"}}


def response_schema(states, events):
    return {
        "type": "object", "additionalProperties": False, "required": ["transitions"],
        "properties": {"transitions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["to", "event", "priority", "guard_terms", "actions", "req_ids",
                         "evidence_chunks", "safety_critical"],
            "properties": {
                "to": {"type": "string", "enum": states},
                "event": {"type": "string", "enum": events},
                "priority": {"type": "integer"},
                "guard_terms": _STR_LIST, "actions": _STR_LIST,
                "req_ids": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                "evidence_chunks": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                "safety_critical": {"type": "boolean"},
            },
        }}},
    }


# ---------------------------------------------------------------- 부품 검사
def _value_ok(field, raw):
    """필드 정의(interfaces.yaml)에 값이 맞는지. 숫자는 범위 안, 열거는 목록 안."""
    rng = field.get("range")
    if field.get("unit") == "enum" and not all(isinstance(v, (int, float)) for v in rng or []):
        return raw in (rng or [])  # 문자열 열거(예 cmd: ARM, DISARM). 숫자 열거(fix: 0~3)는 아래 범위로 본다
    if not re.fullmatch(_NUM, raw):
        return False
    return not rng or rng[0] <= float(raw) <= rng[1]


def check_guard_term(term, event, messages, states):
    """부품 하나를 검사해 어긋난 이유를 돌려준다. 맞으면 None."""
    kind = next((k for k, rx in GUARD_TERMS.items() if rx.fullmatch(term)), None)
    if kind is None:
        return f"조건 부품 문법에 맞지 않음: {term!r}"
    m = GUARD_TERMS[kind].fullmatch(term)
    if kind == "not_all":
        for inner in m.group(1).split(" and "):
            if not GUARD_TERMS["last"].fullmatch(inner):
                return f"not( ) 안에는 last 부품만 쓴다: {inner!r}"
            error = check_guard_term(inner, event, messages, states)
            if error:
                return error
        return None
    if kind == "flag":
        if term in ("armed", "pyro_sent", "not armed", "not pyro_sent"):
            return None
        return f"쓸 수 없는 플래그: {term!r}"
    if kind == "since_enter":
        return None if m.group(1) in states else f"없는 상태: {m.group(1)}"
    msg_id = m.group(1)
    if msg_id not in messages:
        return f"없는 메시지: {msg_id}"
    if kind == "since_last":
        return None
    fields = {f["name"]: f for f in messages[msg_id]["fields"]}
    if m.group(2) not in fields:
        return f"{msg_id} 에 없는 필드: {m.group(2)}"
    if kind in ("current", "run", "run_abs") and event != msg_id:
        return f"{kind} 부품의 메시지 {msg_id} 와 event {event} 가 다름"
    if kind in ("current", "last") and fields[m.group(2)].get("unit") == "enum" and not _value_ok(fields[m.group(2)], m.group(4)):
        return f"{msg_id}.{m.group(2)} 에 없는 값: {m.group(4)}"
    return None


def check_action(action, messages):
    kind = next((k for k, rx in ACTION_TERMS.items() if rx.fullmatch(action)), None)
    if kind is None:
        return f"동작 부품 문법에 맞지 않음: {action!r}"
    if kind == "flag":
        return None
    m = ACTION_TERMS["emit"].fullmatch(action)
    msg_id, args_text = m.group(1), m.group(2)
    if msg_id not in messages or messages[msg_id].get("producer") != "OBC":
        return f"비행 제어기가 내보내는 메시지가 아님: {msg_id}"
    if msg_id in ("STATE_EVT", "TELEMETRY", "BEACON"):
        return f"{msg_id} 는 생성기가 내보내므로 동작에 적지 않음"
    fields = {f["name"]: f for f in messages[msg_id]["fields"]}
    args = {}
    for part in [p.strip() for p in args_text.split(",") if p.strip()]:
        am = _ARG.fullmatch(part)
        if not am:
            return f"인자 형식이 field=값 이 아님: {part!r}"
        args[am.group(1)] = am.group(2)
    need = {name for name in fields if name != "state"}
    if set(args) != need:
        return f"{msg_id} 의 필드는 {sorted(need)} 이어야 함 (적은 것 {sorted(args)})"
    bad = [k for k, v in args.items() if not _value_ok(fields[k], v)]
    return f"{msg_id} 필드 값이 명세 범위 밖: {', '.join(bad)}" if bad else None


# ---------------------------------------------------------------- 프롬프트
def _evidence_block(chunks):
    return "\n".join(f"[{c['chunk_id']}] {c['text']}" for c in chunks)


def _message_catalog(messages):
    lines = []
    for m in messages.values():
        fields = ", ".join(f"{f['name']}({f.get('unit')}, {f.get('range')})" for f in m["fields"])
        lines.append(f"{m['message_id']} ({m['producer']} -> {', '.join(m['consumers'])}): {fields}")
    return "\n".join(lines)


def transition_prompt(state, scfg, states, messages, evidence, functions, decisions):
    decided = "\n".join(
        f"- {' / '.join(d['pair'])} 충돌: {d['adopted']} 를 채택하고 값 {d['value']} 를 쓴다" for d in decisions
    ) or "- 없음"
    fn_lines = "\n".join(f"- {f['id']} {f['name']} (요구사항 {', '.join(f['req_ids'])})" for f in functions) or "- 없음"
    return (
        f"출발 상태: {state}\n"
        f"상태 목록: {', '.join(states)} (초기 상태 {scfg['initial_state']}, 끝 상태 {', '.join(scfg['terminal'])}, "
        f"안전 상태 {', '.join(scfg['safety'])})\n\n"
        f"메시지 목록(ID (생산 -> 소비): 필드(단위, 범위)):\n{_message_catalog(messages)}\n\n"
        f"근거 청크(줄마다 [청크 ID] 본문):\n{_evidence_block(evidence)}\n\n"
        f"참고, 논리 아키텍처의 관련 기능:\n{fn_lines}\n\n"
        f"사람이 내린 충돌 해소 결정(이 값을 쓴다):\n{decided}\n\n"
        f"{GUARD_HELP}\n\n{ACTION_HELP}\n\n"
        f"작업: 근거의 소프트웨어 요구사항(SRS)이 정한, {state} 에서 나가는 전이를 모두 만든다. "
        f"{state} 에 머물면서 동작만 하는 경우(예 무장, 무장 해제, 거부 알림, 안전 상태의 사출)는 to 를 {state} 로 둔다. "
        f"{state} 에서 시작하지 않는 전이는 만들지 않는다.\n"
        "- to, event: 도착 상태, 전이를 일으키는 메시지 ID(시각 조건은 ANY)\n"
        "- priority: 같은 메시지에서 둘 이상의 전이가 동시에 참일 수 있을 때의 순서. 작은 수가 먼저이다. "
        "안전 상태로 가는 전이를 먼저 두고, 같은 event 에서 조건이 더 많은(더 구체적인) 전이를 먼저 둔다\n"
        "- guard_terms, actions: 위 부품 문법만 쓴다. 수치는 요구사항 문장의 값을 그대로 옮긴다\n"
        "- req_ids: 이 전이를 정한 SRS ID(조건, 동작, 도착 상태의 근거가 된 SRS 를 모두)\n"
        "- evidence_chunks: req_ids 의 요구사항 청크를 반드시 포함하고 위 근거에 있는 청크 ID 만 쓴다\n"
        "- safety_critical: 도착 상태가 안전 상태이거나 동작이 PYRO_CMD 를 내보내면 true"
    )


# ---------------------------------------------------------------- 검증과 ID
def _reject(rejected, call_id, reason, element):
    rejected.append({"kind": "transition", "call_id": call_id, "reason": reason, "element": element})


def accept_transitions(raw_list, state, call_id, retrieved, chunk_ref, req_known, messages, states, rejected):
    accepted = []
    for raw in raw_list:
        bad_chunks = [c for c in raw["evidence_chunks"] if c not in retrieved]
        unknown = [r for r in raw["req_ids"] if r not in req_known]
        refs = {chunk_ref[c] for c in raw["evidence_chunks"] if c in chunk_ref}
        reason = None
        if unknown:
            reason = f"존재하지 않는 요구사항 ID 인용: {', '.join(unknown)}"
        elif bad_chunks:
            reason = f"이 호출의 검색 결과에 없는 청크 인용: {', '.join(bad_chunks)}"
        elif [r for r in raw["req_ids"] if r not in refs]:
            reason = "인용한 요구사항이 evidence_chunks 의 근거 안에 없음: " + ", ".join(
                r for r in raw["req_ids"] if r not in refs)
        if not reason:
            reason = next((e for e in (check_guard_term(t, raw["event"], messages, states)
                                       for t in raw["guard_terms"]) if e), None)
        if not reason:
            reason = next((e for e in (check_action(a, messages) for a in raw["actions"]) if e), None)
        if reason:
            _reject(rejected, call_id, reason, raw)
            continue
        accepted.append({
            "call_id": call_id, "from": state, "to": raw["to"], "event": raw["event"],
            "priority": raw["priority"],
            "guard": " and ".join(raw["guard_terms"]) or "true", "guard_terms": raw["guard_terms"],
            "action": "; ".join(raw["actions"]) or "none", "actions": raw["actions"],
            "req_ids": sorted(set(raw["req_ids"])), "evidence_chunks": sorted(set(raw["evidence_chunks"])),
            "safety_critical": raw["safety_critical"],
        })
    return accepted


def apply_fixes(transitions, fixes, retrieved_by_call, chunk_ref, req_known, messages, states):
    """사람이 정한 수정 목록을 적용한다. (전이 목록, 적용 기록)을 돌려주고, 맞지 않는 수정은 LlmError 로 알린다."""
    applied = []
    for fix in fixes:
        removed = []
        for target in fix.get("remove", []):
            hit = [t for t in transitions
                   if (t["from"], t["event"], t["guard"]) == (target["from"], target["event"], target["guard"])]
            if len(hit) != 1:
                raise LlmError(f"{fix['id']}: 없앨 전이를 찾지 못함 ({target['from']} {target['event']} {target['guard']!r}). "
                               "모델이 바뀌었으면 수정 목록을 다시 정한다")
            removed.append(hit[0])
            transitions = [t for t in transitions if t is not hit[0]]
        calls = sorted({t["call_id"] for t in removed})
        if fix.get("add") and len(calls) != 1:
            raise LlmError(f"{fix['id']}: 넣을 전이가 물려받을 호출이 하나가 아님 ({calls})")
        for raw in fix.get("add", []):
            raw = {**raw, "evidence_chunks": sorted({c for t in removed for c in t["evidence_chunks"]})}
            from_state = raw.pop("from")
            rejected = []
            got = accept_transitions([raw], from_state, calls[0], retrieved_by_call[calls[0]], chunk_ref, req_known,
                                     messages, states, rejected)
            if rejected:
                raise LlmError(f"{fix['id']}: 넣을 전이가 검사에 걸림 ({rejected[0]['reason']})")
            transitions.append({**got[0], "fix_id": fix["id"]})
        applied.append({"id": fix["id"], "review": fix.get("review"), "reason": fix.get("reason", ""),
                        "removed": [{"from": t["from"], "event": t["event"], "guard": t["guard"]} for t in removed],
                        "added": len(fix.get("add", []))})
    return transitions, applied


def assign_ids(transitions, states):
    order = {s: i for i, s in enumerate(states)}
    transitions.sort(key=lambda t: (order[t["from"]], t["priority"], order[t["to"]], t["event"], t["guard"]))
    return [{"id": f"TR-{n:02d}", **t} for n, t in enumerate(transitions, start=1)]


# ---------------------------------------------------------------- 모델 검사
def check_model(model, requirements):
    states = [s["id"] for s in model["states"]]
    terminal = {s["id"] for s in model["states"] if s["terminal"]}
    safety = {s["id"] for s in model["states"] if s["safety"]}
    trs = model["transitions"]
    reach, frontier = {model["initial_state"]}, [model["initial_state"]]
    while frontier:
        cur = frontier.pop()
        for t in trs:
            if t["from"] == cur and t["to"] not in reach:
                reach.add(t["to"])
                frontier.append(t["to"])
    unreachable = [s for s in states if s not in reach]
    dead_ends = [s for s in states if s not in terminal and not any(t["from"] == s and t["to"] != s for t in trs)]
    nondet = []
    for i, a in enumerate(trs):
        for b in trs[i + 1:]:
            if (a["from"], a["event"], a["guard"]) == (b["from"], b["event"], b["guard"]):
                nondet.append([a["id"], b["id"]])
    req_ids = {r["id"] for r in requirements}
    without_req = [t["id"] for t in trs if not t["req_ids"] or any(r not in req_ids for r in t["req_ids"])]
    unmarked = [t["id"] for t in trs
                if (t["to"] in safety or any(a.startswith("emit PYRO_CMD") for a in t["actions"]))
                and not t["safety_critical"]]
    state_reqs = [r["id"] for r in requirements if r["level"] == "srs" and r["type"] == "state"]
    cited = {r for t in trs for r in t["req_ids"]}
    return {
        "unreachable_states": unreachable, "dead_ends": dead_ends, "nondeterministic_pairs": nondet,
        "transitions_without_req": without_req, "safety_unmarked": unmarked,
        "state_requirements_covered": sum(1 for r in state_reqs if r in cited),
        "state_requirements_total": len(state_reqs),
        "state_requirements_uncovered": [r for r in state_reqs if r not in cited],
        "passed": not (unreachable or dead_ends or nondet or without_req),
    }


# ---------------------------------------------------------------- 생성
def retrieve(index, state, scfg, chunk_by_ref):
    """두 질의의 상위 SRS 청크와, 그 문장이 가리키는 SRS 청크(한 단계), 메시지 청크 전부."""
    found = []
    for template in scfg["query_templates"]:
        for r in index.search(template.format(state=state), scfg["top_k"], kinds={"srs"}):
            if r["chunk_id"] not in found:
                found.append(r["chunk_id"])
    by_id = {c["chunk_id"]: c for c in index.chunks}
    for cid in list(found):
        for ref in re.findall(r"SRS-\d{3}", by_id[cid]["text"]):
            target = chunk_by_ref.get(ref)
            if target and target not in found:
                found.append(target)
    found += [c["chunk_id"] for c in index.chunks if c["kind"] == "msg" and c["chunk_id"] not in found]
    return found


def generate(config, index_dir, spec_dir, arch_dir, spec_pkg, report, mode, cache_dir, fixes_path=None):
    scfg = config["statemodel"]
    index = TfidfIndex.load(index_dir)
    requirements = read_jsonl(Path(spec_dir) / "requirements.jsonl")
    with open(Path(spec_pkg) / "interfaces.yaml", encoding="utf-8") as fh:
        messages = {m["message_id"]: m for m in yaml.safe_load(fh)["messages"]}
    states = list(next(f for f in messages["STATE_EVT"]["fields"] if f["name"] == "from_state")["range"])
    arch_path = Path(arch_dir) / "architecture.json"
    functions = read_json(arch_path)["functions"] if arch_path.exists() else []
    decisions = read_conflict_decisions(report)

    chunk_by_id = {c["chunk_id"]: c for c in index.chunks}
    chunk_ref = {c["chunk_id"]: c["ref_id"] for c in index.chunks}
    chunk_by_ref = {c["ref_id"]: c["chunk_id"] for c in index.chunks}
    req_known = {r["id"] for r in requirements}
    schema = response_schema(states, sorted(messages) + ["ANY"])
    log_rows, rejected, schema_rejects, transitions, retrieved_by_call = [], [], [], [], {}

    for state in states:
        if state in scfg["terminal"]:
            continue
        retrieved_ids = retrieve(index, state, scfg, chunk_by_ref)
        refs = {chunk_ref[c] for c in retrieved_ids}
        related = [f for f in functions if set(f["req_ids"]) & refs]
        call_id = f"MODEL-TR-{state}"
        retrieved_by_call[call_id] = set(retrieved_ids)
        response, row, rejects = call_llm(
            call_id=call_id, purpose=f"{state} 에서 나가는 전이 생성", system=SYSTEM,
            prompt=transition_prompt(state, scfg, states, messages, [chunk_by_id[c] for c in retrieved_ids],
                                     related, decisions),
            schema=schema, retrieved_ids=retrieved_ids, config=config, mode=mode, cache_dir=cache_dir,
        )
        log_rows.append(row)
        schema_rejects.extend(rejects)
        transitions.extend(accept_transitions(
            response["transitions"], state, call_id, set(retrieved_ids), chunk_ref, req_known, messages, states,
            rejected))

    fixes = []
    if fixes_path and Path(fixes_path).exists():
        with open(fixes_path, encoding="utf-8") as fh:
            fixes = (yaml.safe_load(fh) or {}).get("fixes") or []
    transitions, applied = apply_fixes(transitions, fixes, retrieved_by_call, chunk_ref, req_known, messages, states)

    model = {
        "initial_state": scfg["initial_state"],
        "states": [{"id": s, "terminal": s in scfg["terminal"], "safety": s in scfg["safety"]} for s in states],
        "transitions": assign_ids(transitions, states),
        "semantics": SEMANTICS,
        "behaviors": BEHAVIORS,
        "conflict_decisions": decisions,
        "applied_fixes": applied,
    }
    return model, check_model(model, requirements), log_rows, rejected, schema_rejects


def main(argv=None):
    ap = argparse.ArgumentParser(description="상태 전이 모델 생성")
    ap.add_argument("--config", required=True)
    ap.add_argument("--arch", required=True, help="논리 아키텍처 폴더 (예 outputs/arch)")
    ap.add_argument("--spec", required=True, help="구조화 명세 폴더 (예 outputs/spec)")
    ap.add_argument("--llm", required=True, choices=("live", "replay"))
    ap.add_argument("--output", required=True, help="출력 폴더 (예 outputs/model)")
    ap.add_argument("--index", default="outputs/index")
    ap.add_argument("--spec-pkg", default="spec_pkg")
    ap.add_argument("--report", default="docs/REPORT.md", help="충돌 해소 기록 표를 읽을 보고서")
    ap.add_argument("--cache-dir", default="llm_cache")
    ap.add_argument("--fixes", default="configs/model_fixes.yaml", help="사람 검토 뒤 정한 수정 목록")
    args = ap.parse_args(argv)
    with open(args.config, encoding="utf-8") as fh:
        config = yaml.safe_load(fh)
    try:
        model, check, log_rows, rejected, schema_rejects = generate(
            config, args.index, args.spec, args.arch, args.spec_pkg, args.report, args.llm, args.cache_dir,
            args.fixes)
    except CacheMiss as miss:
        print(f"[Fail] replay 캐시에 없는 프롬프트: call_id={miss.call_id} prompt_sha256={miss.prompt_sha256}")
        return 2
    except LlmError as exc:
        print(f"[Fail] {exc}")
        return 3
    out = Path(args.output)
    write_json(out / "state_model.json", model)
    write_json(out / "model_check.json", check)
    write_jsonl(out / "generation_log.jsonl", log_rows)
    write_jsonl(out / "rejected_elements.jsonl", rejected)
    write_jsonl(out / "schema_rejects.jsonl", schema_rejects)
    if args.llm == "live":
        write_json(out / "live_run.json", {
            "settings": determinism_settings(config["llm"]), "calls": len(log_rows),
            "schema_failures": len(schema_rejects),
            "structure": {t["id"]: t["req_ids"] for t in model["transitions"]},
        })
    for key in ("unreachable_states", "dead_ends", "nondeterministic_pairs", "transitions_without_req",
                "safety_unmarked"):
        print(f"[{'Pass' if not check[key] else 'Fail'}] {key}={check[key]}")
    print(f"transitions={len(model['transitions'])} calls={len(log_rows)} rejected={len(rejected)} "
          f"schema_failures={len(schema_rejects)} state_requirements="
          f"{check['state_requirements_covered']}/{check['state_requirements_total']} "
          f"fixes={len(model['applied_fixes'])} passed={check['passed']}")
    return 0 if check["passed"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
