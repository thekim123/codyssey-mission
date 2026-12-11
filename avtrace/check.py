"""요구사항 4. 연결되지 않은 요구사항, 하위가 없는 상위 요구사항, 충돌, 인터페이스 불일치를 찾는다.

python -m avtrace.check --spec outputs/spec --arch outputs/arch --model outputs/model --output outputs/trace
"""
import argparse
import sys
from pathlib import Path

import yaml

from avspec.common import read_json, read_jsonl, write_json
from avtrace.build import build_rows
from avtrace.rules import extract_constraints, extract_interface_claims, is_conflict


def load_spec(spec_dir):
    """(요구사항 목록, 메시지 목록, 센서 목록). 두 yaml 은 parse_report 가 적어 둔 명세 폴더에서 읽는다."""
    spec_dir = Path(spec_dir)
    src = Path(read_json(spec_dir / "parse_report.json")["input"])
    with open(src / "interfaces.yaml", encoding="utf-8") as fh:
        messages = yaml.safe_load(fh)["messages"]
    with open(src / "hardware.yaml", encoding="utf-8") as fh:
        sensors = yaml.safe_load(fh).get("sensors") or []
    return read_jsonl(spec_dir / "requirements.jsonl"), messages, sensors


def find_unrefined(reqs):
    """하위 소프트웨어 요구사항이 하나도 없는 시스템 요구사항."""
    parents = {r["parent"] for r in reqs if r["level"] == "srs"}
    return [r["id"] for r in reqs if r["level"] == "sys" and r["id"] not in parents]


def find_conflicts(reqs, messages):
    """같은 변수에 다른 값을 정한 요구사항 쌍 가운데 is_conflict 가 충돌로 본 것."""
    constraints = [c for r in reqs if r["level"] == "srs" for c in extract_constraints(r, messages)]
    conflicts, seen = [], set()
    for i, a in enumerate(constraints):
        for b in constraints[i + 1:]:
            key = (a["req_id"], b["req_id"], a["parameter"])
            if (a["req_id"] == b["req_id"] or a["parameter"] != b["parameter"]
                    or a["value"] == b["value"] or key in seen or not is_conflict(a, b)):
                continue
            seen.add(key)
            conflicts.append({"req_a": a["req_id"], "req_b": b["req_id"], "parameter": a["parameter"],
                              "value_a": a["value"], "value_b": b["value"]})
    return conflicts


def find_interface_mismatches(reqs, messages, sensors):
    """인터페이스 명세와 요구사항 문장, 인터페이스 명세와 센서 사양이 다른 곳. (메시지, 필드)마다 한 건."""
    by_msg = {m["message_id"]: m for m in messages}
    found = {}

    def add(message_id, field, source_b, detail):
        item = found.setdefault((message_id, field), {
            "message_id": message_id, "field": field, "source_a": "interfaces.yaml",
            "source_b": source_b, "detail": detail,
        })
        if item["detail"] != detail and detail not in item["detail"]:
            item["detail"] += f"; {source_b}: {detail}"

    for sensor in sensors:
        msg = by_msg.get(sensor.get("output_message"))
        if msg and msg.get("period_ms") != sensor.get("period_ms"):
            add(msg["message_id"], "period_ms", "hardware.yaml",
                f"주기 {msg.get('period_ms')} ms 와 센서 {sensor['sensor_id']} 주기 {sensor.get('period_ms')} ms")
    for req in (r for r in reqs if r["level"] == "srs"):
        for claim in extract_interface_claims(req, messages):
            msg = by_msg[claim["message_id"]]
            if claim["aspect"] == "period":
                spec_value, label = msg.get("period_ms"), "주기(ms)"
            else:
                field = next(f for f in msg["fields"] if f["name"] == claim["field"])
                spec_value, label = (field.get("unit"), "단위") if claim["aspect"] == "unit" \
                    else (field.get("range"), "범위")
            if spec_value != claim["value"]:
                add(claim["message_id"], claim["field"], req["id"],
                    f"{label} {spec_value} 와 {claim['value']}")
    return [found[k] for k in sorted(found)]


def check(spec_dir, arch_dir, model_dir=None):
    reqs, messages, sensors = load_spec(spec_dir)
    rows = build_rows(spec_dir, arch_dir, model_dir)
    uncovered = [r["req_id"] for r in rows if r["status"] == "uncovered"]
    unrefined = find_unrefined(reqs)
    conflicts = find_conflicts(reqs, messages)
    mismatches = find_interface_mismatches(reqs, messages, sensors)
    return {
        "summary": {
            "requirements": len(rows), "linked": len(rows) - len(uncovered), "uncovered": len(uncovered),
            "unrefined": len(unrefined), "conflicts": len(conflicts), "interface_mismatches": len(mismatches),
        },
        "uncovered_requirements": uncovered, "unrefined_requirements": unrefined,
        "conflicts": conflicts, "interface_mismatches": mismatches,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="추적 검증")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--model")
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    report = check(args.spec, args.arch, args.model)
    write_json(Path(args.output) / "trace_report.json", report)
    print(" ".join(f"{k}={v}" for k, v in report["summary"].items()))
    for c in report["conflicts"]:
        print(f"  충돌 {c['req_a']} / {c['req_b']} {c['parameter']}: {c['value_a']} / {c['value_b']}")
    for m in report["interface_mismatches"]:
        print(f"  불일치 {m['message_id']}.{m['field']} ({m['source_b']}): {m['detail']}")
    print(f"  누락 {', '.join(report['unrefined_requirements'])}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
