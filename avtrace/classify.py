"""요구사항 5. 검색, 추적, 생성, 검토 단계에서 나온 오류를 네 유형으로 나누어 error_log.csv 에 적는다.

python -m avtrace.classify --spec outputs/spec --search outputs/search_dev --arch outputs/arch \
    --model outputs/model --review outputs/review --output outputs/trace

--model, --review 는 그 단계를 만들기 전에는 생략한다. --review 가 없으면 detected_by 가 rule 인 행만 나온다.

유형과 출처
- 검색 실패    : retrieval_results.jsonl 에서 hit 가 false 인 질의 (artifact_id = query_id)
- 요구사항 누락: 추적 행렬에서 status 가 uncovered 인 소프트웨어 요구사항 (artifact_id = 요구사항 ID)
- 추론 오류    : 인용이 어긋났거나 수치가 인용 요구사항과 다른 요소 (artifact_id = 요소 ID)
- 형식 오류    : 스키마 검증이 거부한 응답, 필수 키나 ID 형식에 어긋난 요소 (artifact_id = call_id)

추론 오류의 evidence 는 '[범위/종류]' 로 시작한다. 범위는 '현재 산출물'(architecture.json, state_model.json 에
남은 요소) 또는 '걸러 낸 요소'(rejected_elements.jsonl), 종류는 '인용' 또는 '수치' 이다.
요구사항 10 의 retrieval 게이트는 '[현재 산출물/인용]' 행만 센다.
"""
import argparse
import csv
import re
import sys
from pathlib import Path

from avagent.schema import validate
from avspec.common import read_json, read_jsonl
from avtrace.build import build_rows
from avtrace.check import find_conflicts, load_spec

COLUMNS = ("error_id", "artifact_id", "error_type", "evidence", "detected_by")
ERROR_TYPES = ("검색 실패", "요구사항 누락", "추론 오류", "형식 오류")
ADOPTED_REQ, ADOPTED_VALUE = "채택 요구사항", "채택 값"

_NUM = re.compile(r"(?<![A-Za-z0-9_.^-])-?\d+(?:\.\d+)?(?![A-Za-z0-9_]|\.\d)")
_ID_TOKEN = re.compile(r"\b(?:CON|SYS|SRS|FN|LC|TR|CH)-[A-Za-z0-9_-]+")
_SRS = re.compile(r"SRS-\d+")
_STR_LIST = {"type": "array", "items": {"type": "string"}}

# architecture.json, state_model.json 에 남은 요소가 지켜야 하는 형식(출력_규격.md 요구사항 3, 7).
ELEMENT_SCHEMAS = {
    "function": {"type": "object", "required": ["id", "call_id", "name", "req_ids", "inputs", "outputs",
                                                 "evidence_chunks"],
                 "properties": {"id": {"type": "string", "pattern": r"FN-\d+"}, "call_id": {"type": "string"},
                                "req_ids": _STR_LIST, "evidence_chunks": _STR_LIST}},
    "component": {"type": "object", "required": ["id", "call_id", "name", "function_ids", "req_ids",
                                                  "message_ids", "evidence_chunks"],
                  "properties": {"id": {"type": "string", "pattern": r"LC-\d+"}, "call_id": {"type": "string"},
                                 "req_ids": _STR_LIST, "evidence_chunks": _STR_LIST}},
    "transition": {"type": "object", "required": ["id", "call_id", "from", "to", "event", "guard", "action",
                                                   "req_ids", "evidence_chunks", "safety_critical"],
                   "properties": {"id": {"type": "string", "pattern": r"TR-\d+"}, "call_id": {"type": "string"},
                                  "req_ids": _STR_LIST, "evidence_chunks": _STR_LIST,
                                  "safety_critical": {"type": "boolean"}}},
}


def numbers_in(text):
    """문장에 적힌 수치의 집합. 'SRS-014' 같은 ID 안의 숫자는 수치로 보지 않는다."""
    return {float(m) for m in _NUM.findall(_ID_TOKEN.sub(" ", str(text)))}


def _fmt(numbers):
    return ", ".join(str(int(n)) if n == int(n) else str(n) for n in sorted(numbers))


def numeric_mismatch(element_numbers, requirement_numbers):
    """요소 값과 인용 요구사항 문장의 수치가 어긋났는지 정한다. 어긋난 수치의 집합을 돌려준다(없으면 빈 집합).

    element_numbers     : 요소의 값(전이의 guard, action)에 적힌 수치의 집합
    requirement_numbers : 그 요소가 인용한 요구사항 문장들에 적힌 수치의 집합.
                          충돌 해소 표에서 채택하지 않은 쪽 값은 이미 빠져 있다.

    비교 방향은 요소 -> 요구사항이다. 요소 값에 적힌 수치가 인용한 요구사항 문장에 없으면 어긋난 것으로 본다.
    추론 오류를 '근거에 없는 것을 쓴 경우'로 보기 때문이다. 반대 방향(요구사항의 수치가 요소에 다 있는지)은
    한 요구사항을 여러 전이가 나눠 구현할 때 오탐이 되므로 보지 않는다. 그래서 전이가 임계값을 빠뜨린 것은
    이 규칙이 아니라 시나리오와 시험이 잡는다.
    """
    return set(element_numbers) - set(requirement_numbers)


# ---------------------------------------------------------------- 유형별 수집

def search_failures(search_dir):
    rows = []
    for r in read_jsonl(Path(search_dir) / "retrieval_results.jsonl"):
        if not r["hit"]:
            top = ", ".join(x["chunk_id"] for x in r["results"])
            rows.append((r["query_id"], "검색 실패",
                         f"정답 {', '.join(r['gold_ids'])} 가 상위 {len(r['results'])}개에 없음 (검색 결과: {top})"))
    return rows


def uncovered_requirements(spec_dir, arch_dir, model_dir):
    return [(row["req_id"], "요구사항 누락", f"{row['req_type']} 요구사항을 인용한 기능, 구성요소, 전이가 없음")
            for row in build_rows(spec_dir, arch_dir, model_dir) if row["status"] == "uncovered"]


def load_elements(arch_dir, model_dir):
    """(종류, 요소, 그 요소가 든 폴더) 목록. 현재 산출물에 남은 요소이다."""
    arch = read_json(Path(arch_dir) / "architecture.json")
    elements = [("function", e, arch_dir) for e in arch["functions"]]
    elements += [("component", e, arch_dir) for e in arch["components"]]
    if model_dir and (Path(model_dir) / "state_model.json").exists():
        model = read_json(Path(model_dir) / "state_model.json")
        elements += [("transition", e, model_dir) for e in model["transitions"]]
    return elements


def _retrieved_by_call(folder):
    path = Path(folder) / "generation_log.jsonl"
    return {r["call_id"]: set(r["retrieved_ids"]) for r in read_jsonl(path)} if path.exists() else {}


def citation_errors(element, known_ids, retrieved):
    """요소 하나의 인용이 어긋난 곳을 문장 목록으로 돌려준다. 생성 단계가 거를 때 쓴 세 규칙을 다시 본다."""
    problems = []
    req_ids, evidence = element.get("req_ids") or [], element.get("evidence_chunks") or []
    if not req_ids:
        problems.append("인용한 요구사항이 없음")
    unknown = [r for r in req_ids if r not in known_ids]
    if unknown:
        problems.append(f"존재하지 않는 요구사항 ID 인용: {', '.join(unknown)}")
    outside = [r for r in req_ids if r in known_ids and f"CH-{r}" not in evidence]
    if outside:
        problems.append(f"인용한 요구사항이 evidence_chunks 의 근거 안에 없음: {', '.join(outside)}")
    call_id = element.get("call_id")
    if call_id not in retrieved:
        problems.append(f"generation_log 에 없는 호출: {call_id}")
    else:
        stray = [c for c in evidence if c not in retrieved[call_id]]
        if stray:
            problems.append(f"호출 {call_id} 의 retrieved_ids 에 없는 청크 인용: {', '.join(stray)}")
    return problems


def excluded_values(report_path, conflicts):
    """충돌 해소 표에서 채택하지 않은 쪽 값. 요구사항 ID -> 수치 비교에서 뺄 값의 집합.

    표의 행마다 '채택 요구사항' 이 낀 충돌 가운데 채택한 쪽 값이 '채택 값' 과 같은 것을 찾아 상대 요구사항의 값을 뺀다.
    행에 다른 SRS ID 가 적혀 있으면 그 요구사항과의 충돌만 본다. 표가 아직 없으면 빼는 값이 없다.
    """
    excluded = {}
    if not report_path or not Path(report_path).exists():
        return excluded
    header = None
    for line in Path(report_path).read_text(encoding="utf-8").splitlines():
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if not line.strip().startswith("|"):
            header = None
        elif ADOPTED_REQ in cells and ADOPTED_VALUE in cells:
            header = cells
        elif header and len(cells) == len(header) and not set(line) <= set("|-: "):
            adopted = cells[header.index(ADOPTED_REQ)]
            try:
                value = float(cells[header.index(ADOPTED_VALUE)])
            except ValueError:
                continue
            others = set(_SRS.findall(line)) - {adopted}
            for c in conflicts:
                for mine, theirs in (("a", "b"), ("b", "a")):
                    partner = c[f"req_{theirs}"]
                    if (c[f"req_{mine}"] == adopted and float(c[f"value_{mine}"]) == value
                            and (not others or partner in others)):
                        excluded.setdefault(partner, set()).add(float(c[f"value_{theirs}"]))
    return excluded


def reasoning_errors(spec_dir, arch_dir, model_dir, report_path):
    reqs, messages, _ = load_spec(spec_dir)
    text_of = {r["id"]: r["text"] for r in reqs}
    excluded = excluded_values(report_path, find_conflicts(reqs, messages))
    rows = []
    # 생성 단계가 걸러 낸 요소. 요소 ID 를 받기 전이라 호출 ID 와 순번으로 가리킨다.
    for folder in filter(None, (arch_dir, model_dir)):
        path = Path(folder) / "rejected_elements.jsonl"
        for n, rej in enumerate(read_jsonl(path) if path.exists() else [], start=1):
            rows.append((f"{rej['call_id']}#{rej['kind']}-{n}", "추론 오류", f"[걸러 낸 요소/인용] {rej['reason']}"))
    retrieved = {}
    for kind, element, folder in load_elements(arch_dir, model_dir):
        if folder not in retrieved:
            retrieved[folder] = _retrieved_by_call(folder)
        element_id = element.get("id") or f"{element.get('call_id')}#{kind}"
        for problem in citation_errors(element, text_of, retrieved[folder]):
            rows.append((element_id, "추론 오류", f"[현재 산출물/인용] {problem}"))
        values = numbers_in(f"{element.get('guard', '')} {element.get('action', '')}")
        cited = set()
        for req_id in element.get("req_ids") or []:
            cited |= numbers_in(text_of.get(req_id, "")) - excluded.get(req_id, set())
        wrong = numeric_mismatch(values, cited)
        if wrong:
            rows.append((element_id, "추론 오류",
                         f"[현재 산출물/수치] 인용 요구사항과 다른 수치: {_fmt(wrong)} "
                         f"(요소 {_fmt(values) or '없음'} / 요구사항 {_fmt(cited) or '없음'})"))
    return rows


def format_errors(arch_dir, model_dir):
    rows = []
    for folder in filter(None, (arch_dir, model_dir)):
        path = Path(folder) / "schema_rejects.jsonl"
        for rej in read_jsonl(path) if path.exists() else []:
            rows.append((rej["call_id"], "형식 오류",
                         f"스키마 검증 거부 (시도 {rej['attempt']}): {'; '.join(rej['errors'][:3])}"))
    for kind, element, _ in load_elements(arch_dir, model_dir):
        errors = validate(element, ELEMENT_SCHEMAS[kind]) if isinstance(element, dict) else ["요소가 객체가 아님"]
        if errors:
            call_id = element.get("call_id") if isinstance(element, dict) else None
            rows.append((call_id or f"{kind}:{element.get('id', '?')}", "형식 오류",
                         f"{kind} {element.get('id', '?')}: {'; '.join(errors[:3])}"))
    return rows


def review_errors(review_dir):
    """사람 검토 기록에서 error_type 이 '없음' 이 아닌 행."""
    path = Path(review_dir) / "review_records.csv" if review_dir else None
    if not path or not path.exists():
        return []
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for rec in csv.DictReader(fh):
            error_type = (rec.get("error_type") or "").strip()
            if error_type in ERROR_TYPES:
                rows.append((rec["artifact_id"], error_type,
                             f"검토자 {rec.get('reviewer', '')} 판정 {rec.get('verdict', '')}: {rec.get('note', '')}"))
    return rows


def classify(spec_dir, search_dir, arch_dir, model_dir=None, review_dir=None, report_path=None):
    """error_log.csv 의 행 목록. 순서는 유형(규칙) 다음 검토이며, 같은 입력이면 같은 error_id 가 나온다."""
    rule_rows = (search_failures(search_dir) + uncovered_requirements(spec_dir, arch_dir, model_dir)
                 + reasoning_errors(spec_dir, arch_dir, model_dir, report_path)
                 + format_errors(arch_dir, model_dir))
    tagged = [(*r, "rule") for r in rule_rows] + [(*r, "review") for r in review_errors(review_dir)]
    return [{"error_id": f"ERR-{n:03d}", "artifact_id": a, "error_type": t, "evidence": e, "detected_by": d}
            for n, (a, t, e, d) in enumerate(tagged, start=1)]


def main(argv=None):
    ap = argparse.ArgumentParser(description="오류 유형 분류")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--search", required=True)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--model")
    ap.add_argument("--review")
    ap.add_argument("--report", default="docs/REPORT.md", help="충돌 해소 기록 표가 있는 보고서")
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    rows = classify(args.spec, args.search, args.arch, args.model, args.review, args.report)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "error_log.csv", "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    counts = {t: sum(r["error_type"] == t for r in rows) for t in ERROR_TYPES}
    by_review = sum(r["detected_by"] == "review" for r in rows)
    print(f"errors={len(rows)} " + " ".join(f"{t}={n}" for t, n in counts.items())
          + f" (rule={len(rows) - by_review} review={by_review})")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
