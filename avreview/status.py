"""요구사항 11. 검토 현황. 대기열과 검토 기록을 맞춰 보고 코드 생성에 써도 되는지 판정한다.

python -m avreview.status --output outputs/review

판정 (출력 규격 요구사항 11)
- 검토 기록은 그 행의 content_sha256 이 대기열의 현재 해시와 같은 것만 센다. 산출물이 바뀌면 앞 판의 검토는 세지 않는다.
- pending : 검토 필수인데 현재 판의 검토가 없거나, 현재 판의 마지막 검토가 reject 인 산출물.
- invalid : 현재 판을 그 산출물을 만든 호출의 실행자(operator)가 검토한 산출물. 정책의 reviewer_must_differ 가
            true 일 때만 본다. 한 번 오르면 그 판에 대해서는 다른 사람이 다시 검토해도 남는다.
- reviewed: 검토 필수 가운데 pending 도 invalid 도 아닌 건수.
- passed  : pending 과 invalid 가 모두 비었을 때 true.
"""
import argparse
import csv
import sys
from pathlib import Path

import yaml

from avspec.common import write_json

VERDICTS = ("accept", "modify", "reject")
ERROR_TYPES = ("검색 실패", "요구사항 누락", "추론 오류", "형식 오류", "없음")
RECORD_COLUMNS = ["artifact_id", "reviewer", "verdict", "error_type", "note", "reviewed_at", "content_sha256"]


def read_csv(path):
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def judge(queue, records, reviewer_must_differ):
    """(review_status 내용, 검토 기록의 문제 목록)."""
    known = {q["artifact_id"] for q in queue}
    problems, by_artifact = [], {}
    for line, rec in enumerate(records, start=2):
        where = f"review_records.csv {line}행 {rec.get('artifact_id', '')}"
        if rec.get("artifact_id") not in known:
            problems.append(f"{where}: 대기열에 없는 artifact_id")
        elif rec.get("verdict") not in VERDICTS:
            problems.append(f"{where}: verdict 는 {', '.join(VERDICTS)} 가운데 하나 ({rec.get('verdict')!r})")
        elif rec.get("error_type") not in ERROR_TYPES:
            problems.append(f"{where}: error_type 은 {', '.join(ERROR_TYPES)} 가운데 하나 ({rec.get('error_type')!r})")
        elif not rec.get("reviewer"):
            problems.append(f"{where}: reviewer 가 비어 있음")
        else:
            by_artifact.setdefault(rec["artifact_id"], []).append(rec)

    pending, invalid, reviewed, stale = [], [], 0, []
    for q in queue:
        mine = by_artifact.get(q["artifact_id"], [])
        current = [r for r in mine if r["content_sha256"] == q["content_sha256"]]
        if mine and not current:
            stale.append(q["artifact_id"])
        if reviewer_must_differ and any(r["reviewer"] == q["operator"] for r in current):
            invalid.append(q["artifact_id"])
        if q["required"] != "true":
            continue
        if not current or current[-1]["verdict"] == "reject":
            pending.append(q["artifact_id"])
        elif q["artifact_id"] not in invalid:
            reviewed += 1
    status = {
        "required": sum(q["required"] == "true" for q in queue), "reviewed": reviewed,
        "pending": pending, "invalid": invalid, "passed": not pending and not invalid,
        # 아래는 판정에 쓰지 않는 참고 기록
        "reviewer_must_differ": reviewer_must_differ,
        "stale_reviews": stale,          # 검토 기록이 있지만 모두 앞 판(해시가 다른 판)의 것인 산출물
        "record_problems": problems,     # 읽지 못해 세지 않은 검토 행
    }
    return status, problems


def blocking(status, queue):
    """코드 생성을 막는 산출물: 검토 필수인데 pending 이거나 invalid 인 것."""
    required = {q["artifact_id"] for q in queue if q["required"] == "true"}
    return [a for a in dict.fromkeys(status["pending"] + status["invalid"]) if a in required]


def main(argv=None):
    ap = argparse.ArgumentParser(description="검토 현황 판정")
    ap.add_argument("--output", required=True, help="review_queue.csv 와 review_records.csv 가 있는 폴더")
    ap.add_argument("--policy", default="configs/review_policy.yaml")
    args = ap.parse_args(argv)
    out = Path(args.output)
    queue = read_csv(out / "review_queue.csv")
    if not queue:
        print(f"[Fail] {out / 'review_queue.csv'} 가 없거나 비었다. avreview.queue 를 먼저 실행한다.")
        return 2
    with open(args.policy, encoding="utf-8") as fh:
        must_differ = bool(yaml.safe_load(fh).get("reviewer_must_differ", True))
    status, problems = judge(queue, read_csv(out / "review_records.csv"), must_differ)
    write_json(out / "review_status.json", status)
    for p in problems:
        print(f"[Fail] {p}")
    print(f"required={status['required']} reviewed={status['reviewed']} pending={len(status['pending'])} "
          f"invalid={len(status['invalid'])} reviewer_must_differ={must_differ} passed={status['passed']}")
    if status["pending"]:
        print("pending: " + ", ".join(status["pending"]))
    if status["invalid"]:
        print("invalid: " + ", ".join(status["invalid"]))
    return 0 if status["passed"] and not problems else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
