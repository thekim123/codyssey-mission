"""요구사항 4의 판정 규칙. 요구사항 문장에서 값과 인터페이스 주장을 뽑고, 충돌 여부를 정한다.

문장에서 뽑는 부분(extract_*)은 형태 규칙이고, 두 값이 충돌인지 정하는 is_conflict 는 판단 규칙이다.
"""
import re

NUM = r"-?\d+(?:\.\d+)?"
UNIT = r"[A-Za-z%][A-Za-z0-9/^%]*"
OPS = ("이상", "이하", "미만", "초과")


def _number(text):
    value = float(text)
    return int(value) if value == int(value) else value


def field_index(messages):
    """필드 이름 -> 그 필드를 가진 메시지 목록(명세 순서)."""
    index = {}
    for msg in messages:
        for field in msg.get("fields") or []:
            index.setdefault(field["name"], []).append(msg)
    return index


def resolve_message(field, text, fields):
    """문장의 필드가 어느 메시지의 것인지 정한다.

    문장에 이름이 나온 메시지를 먼저 보고, 없으면 OBC 가 받는 입력 메시지를, 그래도 없으면 첫 메시지를 쓴다.
    """
    owners = fields.get(field) or []
    for msg in owners:
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(msg['message_id'])}(?![A-Za-z0-9_])", text):
            return msg
    for msg in owners:
        if msg.get("producer") != "OBC":
            return msg
    return owners[0] if owners else None


def extract_constraints(req, messages):
    """요구사항 문장에서 '필드 [가] 숫자 [단위] [이상|이하|미만|초과]' 꼴의 값을 뽑는다.

    돌려주는 항목: req_id, parent, phase, message_id, field, parameter(메시지.필드), value, unit, op.
    op 는 비교 낱말이 없으면 '같음'. '-500 m 부터 12000 m 까지' 같은 범위 표현은 값으로 보지 않는다.
    """
    fields = field_index(messages)
    found = []
    for field in sorted(fields, key=len, reverse=True):
        pattern = (
            rf"(?<![A-Za-z0-9_]){re.escape(field)}(?![A-Za-z0-9_])\s*(?:가|는|은|이)?\s*(?:기준값은\s*)?"
            rf"({NUM})(?:\s+({UNIT}))?\s*(\S+)?"
        )
        for m in re.finditer(pattern, req["text"]):
            tail = m.group(3) or ""
            if tail.startswith("부터"):
                continue
            msg = resolve_message(field, req["text"], fields)
            found.append({
                "req_id": req["id"], "parent": req["parent"], "phase": req["phase"],
                "message_id": msg["message_id"], "field": field, "parameter": f"{msg['message_id']}.{field}",
                "value": _number(m.group(1)), "unit": m.group(2),
                "op": next((op for op in OPS if tail.startswith(op)), "같음"),
            })
    return found


def extract_interface_claims(req, messages):
    """요구사항 문장이 메시지의 주기, 필드의 단위, 필드의 범위에 대해 말한 것을 뽑는다.

    돌려주는 항목: req_id, message_id, field(주기는 'period_ms'), aspect(period|unit|range), value.
    """
    text, claims = req["text"], []
    fields = field_index(messages)
    for msg in messages:
        mid = re.escape(msg["message_id"])
        head = rf"(?<![A-Za-z0-9_]){mid}(?![A-Za-z0-9_])"
        period = (re.search(rf"{head}\s*(?:는|은)\s[^.]*?({NUM})\s*ms\s*주기", text)
                  or re.search(rf"{head}\s*(?:을|를)\s*({NUM})\s*ms\s*마다", text))
        if period:
            claims.append((msg["message_id"], "period_ms", "period", _number(period.group(1))))
        elif re.search(rf"{head}\s*(?:는|은)\s[^.]*?주기 없이", text):
            claims.append((msg["message_id"], "period_ms", "period", 0))
        for field in msg.get("fields") or []:
            name = rf"{head}\s*의\s*{re.escape(field['name'])}(?![A-Za-z0-9_])\s*(?:는|은)\s*"
            unit = re.search(name + rf"({UNIT})\s*단위", text)
            if unit:
                claims.append((msg["message_id"], field["name"], "unit", unit.group(1)))
            rng = re.search(name + rf"({NUM})\s*(?:{UNIT})?\s*부터\s*({NUM})\s*(?:{UNIT})?\s*까지", text)
            if rng:
                claims.append((msg["message_id"], field["name"], "range",
                               [_number(rng.group(1)), _number(rng.group(2))]))
    # 값 옆에 붙여 쓴 단위(예 'accel_z 가 30 m/s^2 이상')도 단위 주장으로 본다.
    for c in extract_constraints(req, messages):
        if c["unit"]:
            claims.append((c["message_id"], c["field"], "unit", c["unit"]))
    seen, result = set(), []
    for message_id, field, aspect, value in claims:
        key = (message_id, field, aspect, str(value))
        if key not in seen:
            seen.add(key)
            result.append({"req_id": req["id"], "message_id": message_id, "field": field,
                           "aspect": aspect, "value": value})
    return result


def is_conflict(a, b):
    """같은 변수(parameter)에 다른 값을 정한 두 항목 a, b 가 충돌인지 정한다.

    a, b 는 extract_constraints 의 항목이다(req_id, parent, phase, parameter, value, unit, op).
    이 함수는 parameter 가 같고 value 가 다르며 요구사항이 서로 다른 쌍에 대해서만 불린다.

    같은 상위 요구사항(parent)을 구체화한 두 요구사항이 같은 변수에 다른 값을 정했을 때만 충돌로 본다.
    부모가 같으면 같은 판단(예 이륙 감지 기준)을 두 값으로 적은 것이고, 부모가 다르면 같은 변수를
    다른 목적(예 무장 허가와 비행 중 저전압 전환)에 쓰는 정상 설계로 본다.
    비교 낱말(op)은 보지 않는다: 'fix 가 3' 과 'fix 가 2 이상' 처럼 낱말이 달라도 같은 조건의 충돌이다.
    """
    return bool(a["parent"]) and a["parent"] == b["parent"]
