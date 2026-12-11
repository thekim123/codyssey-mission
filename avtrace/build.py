"""요구사항 4. 요구사항에서 기능, 구성요소, 전이, 코드, 시험까지의 추적 행렬을 만든다.

python -m avtrace.build --spec outputs/spec --arch outputs/arch --model outputs/model --codegen generated \
    --tests generated_tests --test-results outputs/tests/junit.xml --output outputs/trace

--model, --codegen, --tests, --test-results 는 그 단계를 만들기 전에는 생략한다(그 열은 빈 값).
"""
import argparse
import csv
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from avspec.common import read_json, read_jsonl

COLUMNS = ("req_id", "req_type", "verify_method", "function_ids", "component_ids",
           "transition_ids", "code_symbols", "test_ids", "status")
_REQ_ID = re.compile(r"SRS-\d+")
_DEF = re.compile(r"^\s*def\s+(\w+)")


def load_elements(arch_dir, model_dir=None):
    """요구사항 ID -> 그 요구사항을 인용한 기능, 구성요소, 전이의 ID 목록."""
    links = {"function_ids": {}, "component_ids": {}, "transition_ids": {}}
    arch = read_json(Path(arch_dir) / "architecture.json")
    sources = [("function_ids", arch["functions"]), ("component_ids", arch["components"])]
    if model_dir and (Path(model_dir) / "state_model.json").exists():
        sources.append(("transition_ids", read_json(Path(model_dir) / "state_model.json")["transitions"]))
    for column, elements in sources:
        for element in elements:
            for req_id in element["req_ids"]:
                links[column].setdefault(req_id, []).append(element["id"])
    return links


def scan_trace_tags(folder):
    """폴더의 .py 파일에서 @trace 표시가 붙은 함수를 찾아 요구사항 ID -> 함수 이름 목록을 돌려준다.

    @trace 가 def 바로 다음 줄(독스트링 첫 줄)에 있으면 그 함수에 건다. 출력 규격이 정한 자리다.
    그 밖의 자리(def 앞의 주석)에 있으면 다음에 나오는 def 에 건다.
    """
    found = {}

    def link(req_ids, name):
        for req_id in req_ids:
            names = found.setdefault(req_id, [])
            if name not in names:
                names.append(name)

    if not folder or not Path(folder).is_dir():
        return found
    for path in sorted(Path(folder).rglob("*.py")):
        pending, last_def, last_def_line = [], None, -2
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            if "@trace" in line:
                if last_def and number == last_def_line + 1:
                    link(_REQ_ID.findall(line), last_def)
                else:
                    pending.extend(_REQ_ID.findall(line))
                continue
            match = _DEF.match(line)
            if match:
                last_def, last_def_line = match.group(1), number
                if pending:
                    link(pending, last_def)
                    pending = []
    return found


def load_test_results(junit_path):
    """junit.xml 에서 시험 이름 -> 'passed' 또는 'failed'. 건너뛴 시험은 결과가 없는 것으로 둔다."""
    results = {}
    if not junit_path or not Path(junit_path).exists():
        return results
    for case in ET.parse(junit_path).getroot().iter("testcase"):
        if case.find("skipped") is not None:
            continue
        failed = case.find("failure") is not None or case.find("error") is not None
        results[case.get("name")] = "failed" if failed else "passed"
    return results


def row_status(linked, verify_method, test_ids, results):
    if not linked:
        return "uncovered"
    if verify_method != "test":
        return "linked"
    if not test_ids or any(t not in results for t in test_ids):
        return "untested"
    return "failed" if any(results[t] == "failed" for t in test_ids) else "verified"


def build_rows(spec_dir, arch_dir, model_dir=None, codegen_dir=None, tests_dir=None, junit_path=None,
               designed_dir=None):
    """소프트웨어 요구사항마다 한 행인 추적 행렬을 돌려준다."""
    links = load_elements(arch_dir, model_dir)
    symbols, tests = scan_trace_tags(codegen_dir), scan_trace_tags(tests_dir)
    for req_id, names in scan_trace_tags(designed_dir).items():      # 직접 작성한 시험도 같은 결과 파일로 판정한다
        tests.setdefault(req_id, []).extend(n for n in names if n not in tests.get(req_id, []))
    results = load_test_results(junit_path)
    rows = []
    for req in read_jsonl(Path(spec_dir) / "requirements.jsonl"):
        if req["level"] != "srs":
            continue
        ids = {col: sorted(links[col].get(req["id"], [])) for col in links}
        test_ids = sorted(tests.get(req["id"], []))
        rows.append({
            "req_id": req["id"], "req_type": req["type"], "verify_method": req["verify_method"],
            **{col: ";".join(v) for col, v in ids.items()},
            "code_symbols": ";".join(sorted(symbols.get(req["id"], []))),
            "test_ids": ";".join(test_ids),
            "status": row_status(any(ids.values()), req["verify_method"], test_ids, results),
        })
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="추적 행렬 생성")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--model")
    ap.add_argument("--codegen")
    ap.add_argument("--tests")
    ap.add_argument("--test-results")
    ap.add_argument("--designed-tests", default="designed_tests", help="직접 작성한 시험 폴더(있으면 함께 읽는다)")
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    rows = build_rows(args.spec, args.arch, args.model, args.codegen, args.tests, args.test_results,
                      args.designed_tests if args.tests else None)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "trace_matrix.csv", "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print(f"rows={len(rows)} " + " ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
