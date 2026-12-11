"""요구사항 9. 제공 plant 와의 폐루프 실행. 기록에 안전 속성(불변식)을 모두 적용한다.

python -m avmbd.run_closed_loop --codegen generated --plant plant --scenarios plant/plant_scenarios.json --output outputs/closed_loop

- 시나리오마다 새 FlightFsm 으로 plant.run_scenario 를 실행하고 avmbd/invariants.py 의 inv_ 함수를 모두 적용한다.
- 결함 변형(--scenarios 파일과 같은 폴더의 faulty_fsm.py)은 faulty_checks 가 정한 시나리오로만 실행한다.
  그 결과는 results 에 넣지 않고 faulty 와 by_invariant 에 적는다.
"""
import argparse
import inspect
import sys
from pathlib import Path

from avmbd import invariants
from avmbd.harness import load_fsm_class, load_module
from avspec.common import read_json, write_json


def invariant_functions():
    """(이름, 함수) 목록. 이름순."""
    return sorted((name, fn) for name, fn in inspect.getmembers(invariants, inspect.isfunction)
                  if name.startswith("inv_"))


def violations_of(records, checks):
    return [{"invariant_id": name, "t_ms": t} for name, fn in checks for t in fn(records)]


def run_all(codegen_dir, plant_dir, scenarios_path):
    fsm_class = load_fsm_class(codegen_dir)
    plant = load_module(Path(plant_dir) / "plant.py", "avmbd_plant")
    faulty = load_module(Path(scenarios_path).parent / "faulty_fsm.py", "avmbd_faulty_fsm")
    scenarios = plant.load_scenarios(scenarios_path)
    faulty_checks = read_json(scenarios_path).get("faulty_checks", {})
    by_id = {sc["scenario_id"]: sc for sc in scenarios}
    checks = invariant_functions()

    results = []
    for sc in scenarios:
        found = violations_of(plant.run_scenario(fsm_class(), sc), checks)
        results.append({"scenario_id": sc["scenario_id"], "violations": found, "passed": not found})

    faulty_rows, caught = [], {name: [] for name, _fn in checks}
    for defect in faulty.FAULTY_DEFECTS:
        scenario = by_id.get(faulty_checks.get(defect))
        detected_by = []
        if scenario is not None:
            found = violations_of(plant.run_scenario(faulty.FaultyFsm(defect), scenario), checks)
            detected_by = sorted({v["invariant_id"] for v in found})
        for name in detected_by:
            caught[name].append(defect)
        faulty_rows.append({"defect": defect, "detected_by": detected_by, "detected": bool(detected_by)})

    return {
        "results": results, "faulty": faulty_rows,
        "by_invariant": [{"invariant_id": name, "defects": caught[name]} for name, _fn in checks],
        "faulty_detected": bool(faulty_rows) and all(f["detected"] for f in faulty_rows),
        "passed_count": sum(r["passed"] for r in results), "total": len(results),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="plant 와의 폐루프 실행")
    ap.add_argument("--codegen", required=True)
    ap.add_argument("--plant", required=True, help="plant.py 가 든 폴더")
    ap.add_argument("--scenarios", required=True, help="plant_scenarios.json 파일")
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    report = run_all(args.codegen, args.plant, args.scenarios)
    write_json(Path(args.output) / "closed_loop_report.json", report)
    for r in report["results"]:
        first = "" if r["passed"] else f" 위반 {len(r['violations'])}건, 첫 위반 {r['violations'][0]}"
        print(f"[{'Pass' if r['passed'] else 'Fail'}] {r['scenario_id']}{first}")
    for f in report["faulty"]:
        print(f"[{'Pass' if f['detected'] else 'Fail'}] 결함 {f['defect']} 검출: {', '.join(f['detected_by']) or '없음'}")
    print(f"passed={report['passed_count']}/{report['total']} faulty_detected={report['faulty_detected']}")
    ok = report["passed_count"] == report["total"] and report["faulty_detected"]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
