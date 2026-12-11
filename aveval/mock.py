"""제출 전 확인용 모의 평가 자료. 개발용 자료를 평가용 자료의 자리(eval_data/)에 같은 형식으로 복사한다.

python -m aveval.mock --output eval_data

- queries_eval.jsonl, scenarios_eval/, plant_eval/ : 개발용 자료의 사본
- answer_key.json : outputs/trace/trace_report.json 의 세 목록으로 만든 모의 정답표
- challenge_mock/software_requirements.csv : SRS-005 ~ SRS-010 가운데 몇 행의 값을 바꾼 모의 변형 명세

eval_data/ 는 .gitignore 에 있어 저장소에 올라가지 않는다. 게이트 수와 키 형식을 확인하는 데만 쓰며,
개발용 자료의 사본이므로 이 결과는 평가 결과가 아니다.
"""
import argparse
import csv
import shutil
import sys
from pathlib import Path

from avspec.common import read_json, write_json

# 모의 변형: 요구사항 ID -> (바꿀 글자, 바꾼 글자). 충돌 하나가 사라지고 하나가 새로 생기게 골랐다.
MOCK_PATCH = {
    "SRS-009": ("25 m/s^2", "30 m/s^2"),          # SRS-008(30)과 같아져 충돌이 사라진다
    "SRS-006": ("ARM 을 수락하지 않으면", "voltage_v 가 7.2 V 미만이라 ARM 을 수락하지 않으면"),   # SRS-005(7.0)와 새 충돌
}


def main(argv=None):
    ap = argparse.ArgumentParser(description="모의 평가 자료 만들기")
    ap.add_argument("--output", default="eval_data")
    ap.add_argument("--trace", default="outputs/trace")
    args = ap.parse_args(argv)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile("data/queries_dev.jsonl", out / "queries_eval.jsonl")
    for name, src in (("scenarios_eval", "data/scenarios_dev"),):
        if (out / name).exists():
            shutil.rmtree(out / name)
        shutil.copytree(src, out / name)
    (out / "plant_eval").mkdir(exist_ok=True)
    for name in ("plant_scenarios.json", "faulty_fsm.py"):
        shutil.copyfile(Path("plant") / name, out / "plant_eval" / name)
    report = read_json(Path(args.trace) / "trace_report.json")
    write_json(out / "answer_key.json", {
        "conflicts": [{"req_a": c["req_a"], "req_b": c["req_b"]} for c in report["conflicts"]],
        "unrefined": list(report["unrefined_requirements"]),
        "interface_mismatches": [{"message_id": m["message_id"], "field": m["field"]}
                                 for m in report["interface_mismatches"]],
    })
    (out / "challenge_mock").mkdir(exist_ok=True)
    with open("spec_pkg/software_requirements.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    changed = []
    for row in rows[1:]:
        if row[0] in MOCK_PATCH:
            old, new = MOCK_PATCH[row[0]]
            if old not in row[2]:
                print(f"[Fail] {row[0]} 에 바꿀 글자 {old!r} 가 없다")
                return 1
            row[2] = row[2].replace(old, new)
            changed.append(row[0])
    with open(out / "challenge_mock" / "software_requirements.csv", "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh, lineterminator="\n").writerows(rows)
    print(f"{out}: 질의 사본, 시나리오 사본, plant 사본, 모의 정답표, 모의 변형({', '.join(changed)})")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
