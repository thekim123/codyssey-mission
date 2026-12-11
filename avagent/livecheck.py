"""요구사항 3. live 실행들의 구조 일치율을 outputs/live_check.json 에 기록한다.

python -m avagent.livecheck --runs outputs/arch outputs/arch_live2 --output outputs/live_check.json

각 폴더의 live_run.json(avagent.arch 가 live 일 때만 씀)을 읽는다. structure_match 는 실행들에 나온
요소(ID 와 req_ids 의 쌍) 가운데 모든 실행에 똑같이 나온 것의 비율이다.
"""
import argparse
import sys
from pathlib import Path

from avspec.common import read_json, write_json


def compare(runs):
    """(structure_match, 달라진 요소 목록)을 돌려준다."""
    sets = [{(eid, tuple(reqs)) for eid, reqs in run["structure"].items()} for run in runs]
    union, common = set().union(*sets), set.intersection(*sets)
    differing = sorted({eid for eid, _ in union - common})
    return (len(common) / len(union) if union else 1.0), differing


def main(argv=None):
    ap = argparse.ArgumentParser(description="live 실행 구조 일치율")
    ap.add_argument("--runs", nargs="+", required=True, help="live 로 실행한 출력 폴더 둘 이상")
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    if len(args.runs) < 2:
        print("[Fail] live 실행 폴더가 둘 이상 필요하다")
        return 1
    runs = [read_json(Path(d) / "live_run.json") for d in args.runs]
    match, differing = compare(runs)
    write_json(args.output, {
        "runs": len(runs), "settings": runs[0]["settings"],
        "schema_failures": sum(r["schema_failures"] for r in runs),
        "structure_match": match, "differing_elements": differing,
        "run_dirs": [Path(d).as_posix() for d in args.runs],
    })
    print(f"runs={len(runs)} structure_match={match} differing={differing}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
