"""요구사항 1. 명세 CSV 3개를 요구사항 ID 단위로 구조화하고 검사 8가지를 보고한다.

python -m avspec.parse --input spec_pkg --output outputs/spec
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

import yaml

from avspec.common import write_json, write_jsonl

TYPES = ("function", "interface", "performance", "safety", "state")
VERIFY_METHODS = ("test", "analysis", "inspection")
# (파일, level, ID 열, 부모가 속해야 하는 level)
CSV_FILES = (
    ("conops.csv", "con", "con_id", None),
    ("system_requirements.csv", "sys", "sys_id", "con"),
    ("software_requirements.csv", "srs", "srs_id", "sys"),
)
YAML_FILES = ("interfaces.yaml", "hardware.yaml")


def load_spec(input_dir):
    """명세 폴더를 읽어 (요구사항 행 목록, interfaces, hardware, 읽지 못한 파일 목록)을 돌려준다."""
    input_dir = Path(input_dir)
    rows, unreadable = [], []
    for name, level, id_col, _ in CSV_FILES:
        try:
            with open(input_dir / name, encoding="utf-8-sig", newline="") as fh:
                for rec in csv.DictReader(fh):
                    rows.append({
                        "id": rec[id_col].strip(),
                        "level": level,
                        "parent": (rec.get("parent") or "").strip() or None,
                        "text": rec["text"].strip(),
                        "type": (rec.get("type") or "").strip() or None,
                        "phase": (rec.get("phase") or "").strip() or None,
                        "verify_method": (rec.get("verify_method") or "").strip() or None,
                    })
        except (OSError, KeyError, csv.Error, UnicodeDecodeError) as exc:
            unreadable.append(f"{name}: {type(exc).__name__}")
    docs = {}
    for name in YAML_FILES:
        try:
            with open(input_dir / name, encoding="utf-8") as fh:
                docs[name] = yaml.safe_load(fh) or {}
        except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
            docs[name] = {}
            unreadable.append(f"{name}: {type(exc).__name__}")
    return rows, docs["interfaces.yaml"], docs["hardware.yaml"], unreadable


def run_checks(rows, interfaces, hardware, unreadable):
    """검사 8가지를 실행해 (checks, counts)를 돌려준다. checks 항목은 name, passed, detail, items."""
    checks = []

    def add(name, passed, detail, items=()):
        checks.append({"name": name, "passed": bool(passed), "detail": detail, "items": list(items)})

    total_files = len(CSV_FILES) + len(YAML_FILES)
    if unreadable:
        add("파일 읽힘", False, f"{total_files}개 중 {len(unreadable)}개 읽지 못함", unreadable)
    else:
        add("파일 읽힘", True, f"{total_files}개 모두 읽힘")

    dup = sorted(i for i, n in Counter(r["id"] for r in rows).items() if n > 1)
    add("ID 고유성", not dup, f"중복 {len(dup)}개", dup)

    level_of = {}
    for r in rows:
        level_of.setdefault(r["id"], r["level"])
    parent_level = {level: want for _, level, _, want in CSV_FILES}
    bad_parent = [
        f"{r['id']} -> {r['parent']}" for r in rows
        if parent_level[r["level"]] and level_of.get(r["parent"]) != parent_level[r["level"]]
    ]
    add("부모 연결", not bad_parent, f"존재하지 않는 부모 {len(bad_parent)}개", bad_parent)

    srs = [r for r in rows if r["level"] == "srs"]
    bad_type = [f"{r['id']}: {r['type']}" for r in srs if r["type"] not in TYPES]
    add("type 값", not bad_type, f"다섯 가지 이외의 값 {len(bad_type)}개", bad_type)

    bad_vm = [f"{r['id']}: {r['verify_method']}" for r in srs if r["verify_method"] not in VERIFY_METHODS]
    add("verify_method 값", not bad_vm, f"세 가지 이외의 값 {len(bad_vm)}개", bad_vm)

    messages = interfaces.get("messages") or []
    bad_field = []
    for msg in messages:
        for field in msg.get("fields") or []:
            lacking = [k for k in ("unit", "range") if field.get(k) in (None, "", [])]
            if lacking:
                bad_field.append(f"{msg.get('message_id')}.{field.get('name')}: {', '.join(lacking)} 없음")
    add("메시지 필드", not bad_field, f"단위나 범위가 없는 필드 {len(bad_field)}개", bad_field)

    frame_ms = (hardware.get("processor") or {}).get("frame_ms")
    sensors = hardware.get("sensors") or []
    bad_period = [
        f"{s.get('sensor_id')}: {s.get('period_ms')} ms" for s in sensors
        if not frame_ms or not isinstance(s.get("period_ms"), int)
        or s["period_ms"] <= 0 or s["period_ms"] % frame_ms
    ]
    add("센서 주기", not bad_period, f"프레임 주기의 정수배가 아닌 센서 {len(bad_period)}개", bad_period)

    counts = {
        "con": sum(r["level"] == "con" for r in rows),
        "sys": sum(r["level"] == "sys" for r in rows),
        "srs": len(srs),
        "messages": len(messages),
        "sensors": len(sensors),
    }
    add("counts", all(v > 0 for v in counts.values()), " ".join(f"{k}={v}" for k, v in counts.items()))
    return checks, counts


def format_line(check):
    mark = "[Pass]" if check["passed"] else "[Fail]"
    if check["name"] == "counts":
        return f"{mark} counts {check['detail']}"
    line = f"{mark} {check['name']}: {check['detail']}"
    if check["items"] and not check["passed"]:
        line += f" ({'; '.join(check['items'])})"
    return line


def parse_spec(input_dir, output_dir):
    """구조화 결과를 output_dir 에 쓰고 parse_report 내용을 돌려준다."""
    rows, interfaces, hardware, unreadable = load_spec(input_dir)
    checks, counts = run_checks(rows, interfaces, hardware, unreadable)
    report = {
        # 뒤 단계가 두 yaml 을 읽을 명세 폴더. 실행 위치에 따라 달라지지 않게 받은 인자를 그대로 적는다.
        "input": Path(input_dir).as_posix(),
        "counts": counts,
        "checks": checks,
        "passed": all(c["passed"] for c in checks),
    }
    write_jsonl(Path(output_dir) / "requirements.jsonl", rows)
    write_json(Path(output_dir) / "parse_report.json", report)
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description="명세 구조화와 검사")
    ap.add_argument("--input", required=True, help="명세 폴더 (예 spec_pkg)")
    ap.add_argument("--output", required=True, help="출력 폴더 (예 outputs/spec)")
    args = ap.parse_args(argv)
    report = parse_spec(args.input, args.output)
    for check in report["checks"]:
        print(format_line(check))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
