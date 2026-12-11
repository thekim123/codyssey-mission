"""요구사항 9. 열린 고리 비행 시나리오. 입력 열을 생성 코드에 넣고 기대 상태, 기대 출력과 비교한다.

python -m avmbd.run_scenarios --codegen generated --scenarios data/scenarios_dev --output outputs/scenarios_dev

판정 (출력 규격 요구사항 9)
- input.csv 를 t_ms 순서로(같은 시각은 파일 순서로) FlightFsm.step 에 넣는다.
- state_at 의 시각마다, 그 시각 이하의 입력을 모두 처리한 뒤의 state 가 기대와 같아야 한다.
- emitted 의 메시지마다, message_id 와 match 의 필드 값이 같은 메시지가 기대 시각의 20 ms 이내에 나와야 한다.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

from avmbd.harness import load_fsm_class
from avspec.common import read_json, write_json

EMIT_TOLERANCE_MS = 20


def read_inputs(path):
    with open(path, encoding="utf-8", newline="") as fh:
        rows = [{"t_ms": int(r["t_ms"]), "message_id": r["message_id"], "payload": json.loads(r["payload_json"])}
                for r in csv.DictReader(fh)]
    return sorted(rows, key=lambda r: r["t_ms"])      # sorted 는 같은 시각의 파일 순서를 지킨다


def run_one(fsm, inputs, expected):
    """(state_mismatches, emitted_mismatches)."""
    checks = sorted(expected.get("state_at", []), key=lambda c: c["t_ms"])
    state_mismatches, emitted, ci = [], [], 0

    def settle(up_to):
        nonlocal ci
        while ci < len(checks) and checks[ci]["t_ms"] < up_to:
            if fsm.state != checks[ci]["state"]:
                state_mismatches.append({"t_ms": checks[ci]["t_ms"], "expected": checks[ci]["state"],
                                         "actual": fsm.state})
            ci += 1

    for msg in inputs:
        settle(msg["t_ms"])                           # 이 메시지보다 앞선 시각의 확인을 먼저 끝낸다
        for out in fsm.step(msg):
            emitted.append((msg["t_ms"], out))
    settle(float("inf"))

    emitted_mismatches = []
    for want in expected.get("emitted", []):
        hit = any(
            abs(t - want["t_ms"]) <= EMIT_TOLERANCE_MS and out["message_id"] == want["message_id"]
            and all(out["payload"].get(k) == v for k, v in want.get("match", {}).items())
            for t, out in emitted)
        if not hit:
            emitted_mismatches.append({"t_ms": want["t_ms"], "message_id": want["message_id"],
                                       "match": want.get("match", {})})
    return state_mismatches, emitted_mismatches


def run_all(codegen_dir, scenarios_dir):
    fsm_class = load_fsm_class(codegen_dir)
    results = []
    for folder in sorted(p for p in Path(scenarios_dir).iterdir() if (p / "input.csv").exists()):
        states, emits = run_one(fsm_class(), read_inputs(folder / "input.csv"), read_json(folder / "expected.json"))
        times = [m["t_ms"] for m in states + emits]
        results.append({"scenario_id": folder.name, "passed": not states and not emits,
                        "state_mismatches": states, "emitted_mismatches": emits,
                        "first_diff_t_ms": min(times) if times else None})
    return {
        "scenario_set": Path(scenarios_dir).name, "results": results,
        "passed_count": sum(r["passed"] for r in results), "total": len(results),
        "nominal_passed": any(r["scenario_id"] == "nominal" and r["passed"] for r in results),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="열린 고리 시나리오 실행")
    ap.add_argument("--codegen", required=True)
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    report = run_all(args.codegen, args.scenarios)
    write_json(Path(args.output) / "scenario_report.json", report)
    for r in report["results"]:
        detail = "" if r["passed"] else (f" 상태 불일치 {len(r['state_mismatches'])} 출력 불일치 "
                                         f"{len(r['emitted_mismatches'])} 첫 차이 {r['first_diff_t_ms']} ms")
        print(f"[{'Pass' if r['passed'] else 'Fail'}] {r['scenario_id']}{detail}")
    print(f"passed={report['passed_count']}/{report['total']} nominal_passed={report['nominal_passed']}")
    return 0 if report["passed_count"] == report["total"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
