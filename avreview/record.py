"""요구사항 11. 검토 행 추가 도우미. 판정은 검토자가 내리고, 이 도구는 해시와 시각을 실수 없이 채운다.

python -m avreview.record --output outputs/review --reviewer <이름> --verdict accept --error-type 없음 --note "<본 것>" TR-05 TR-09

content_sha256 은 review_queue.csv 의 현재 값(검토자가 지금 본 판)을 적는다. 대기열에 없는 ID 가 하나라도 있으면
아무 행도 쓰지 않는다.
"""
import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

from avreview.status import ERROR_TYPES, RECORD_COLUMNS, VERDICTS, read_csv


def main(argv=None):
    ap = argparse.ArgumentParser(description="검토 행 추가")
    ap.add_argument("--output", required=True, help="review_queue.csv 와 review_records.csv 가 있는 폴더")
    ap.add_argument("--reviewer", required=True)
    ap.add_argument("--verdict", required=True, choices=VERDICTS)
    ap.add_argument("--error-type", required=True, choices=ERROR_TYPES)
    ap.add_argument("--note", required=True)
    ap.add_argument("artifact_ids", nargs="+")
    args = ap.parse_args(argv)
    out = Path(args.output)
    current = {q["artifact_id"]: q["content_sha256"] for q in read_csv(out / "review_queue.csv")}
    unknown = [a for a in args.artifact_ids if a not in current]
    if unknown:
        print(f"[Fail] 대기열에 없는 artifact_id: {', '.join(unknown)}")
        return 2
    if args.verdict == "accept" and args.error_type != "없음":
        print("[Fail] accept 는 error_type 이 없음 이어야 한다. 고칠 곳이 있으면 modify 나 reject 로 적는다.")
        return 2
    path = out / "review_records.csv"
    new_file = not path.exists()
    if not new_file and not path.read_bytes().endswith(b"\n"):
        with open(path, "a", encoding="utf-8", newline="") as fh:
            fh.write("\n")
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with open(path, "a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=RECORD_COLUMNS, lineterminator="\n")
        if new_file:
            writer.writeheader()
        for art_id in args.artifact_ids:
            writer.writerow({"artifact_id": art_id, "reviewer": args.reviewer, "verdict": args.verdict,
                             "error_type": args.error_type, "note": args.note, "reviewed_at": now,
                             "content_sha256": current[art_id]})
    print(f"추가 {len(args.artifact_ids)}행: {', '.join(args.artifact_ids)} ({args.verdict})")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
