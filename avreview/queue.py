"""요구사항 11. 검토 대기열. AI 가 만든 요소마다 한 줄을 두고 검토 필수 여부를 정책으로 정한다.

python -m avreview.queue --arch outputs/arch --design outputs/design --model outputs/model --policy configs/review_policy.yaml --output outputs/review
"""
import argparse
import csv
import sys
from pathlib import Path

import yaml

from avreview import content_sha256
from avspec.common import read_json, read_jsonl

COLUMNS = ["artifact_id", "artifact_type", "reason", "required", "content_sha256", "call_id", "operator"]


def _conditions(model, safety_reqs):
    safety_states = {s["id"] for s in model["states"] if s["safety"]}
    return {
        "safety_critical": lambda e: bool(e.get("safety_critical")),
        "to_safety_state": lambda e: e.get("to") in safety_states,
        "emits_pyro": lambda e: any(a.startswith("emit PYRO_CMD") for a in e.get("actions", [])),
        "cites_safety_req": lambda e: bool(set(e.get("req_ids", [])) & safety_reqs),
        "always": lambda e: True,
    }


def build_queue(arch, flow, model, policy, safety_reqs, operators):
    """(대기열 행 목록, 문제 목록). 문제는 만든 호출을 generation_log 에서 찾지 못한 산출물이다."""
    conds = _conditions(model, safety_reqs)
    for rule in policy["rules"]:
        if rule["when"] not in conds:
            raise ValueError(f"정책의 when 을 알 수 없음: {rule['when']}")
    artifacts = (
        [("function", e["id"], e) for e in arch["functions"]]
        + [("component", e["id"], e) for e in arch["components"]]
        + [("transition", e["id"], e) for e in model["transitions"]]
        + [("message", e["message_id"], e) for e in flow["messages"]]
    )
    rows, problems = [], []
    for kind, art_id, element in artifacts:
        reasons = [r["reason"] for r in policy["rules"] if kind in r["artifact_type"] and conds[r["when"]](element)]
        if element["call_id"] not in operators:
            problems.append(f"{art_id}: call_id {element['call_id']} 가 generation_log.jsonl 에 없음")
        rows.append({
            "artifact_id": art_id, "artifact_type": kind,
            "reason": "; ".join(reasons) or policy["not_required_reason"],
            "required": "true" if reasons else "false",
            "content_sha256": content_sha256(element),
            "call_id": element["call_id"], "operator": operators.get(element["call_id"], ""),
        })
    return rows, problems


def main(argv=None):
    ap = argparse.ArgumentParser(description="검토 대기열 생성")
    ap.add_argument("--arch", required=True)
    ap.add_argument("--design", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--policy", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--spec", default="outputs/spec", help="안전 유형 요구사항을 읽을 구조화 명세 폴더")
    args = ap.parse_args(argv)
    with open(args.policy, encoding="utf-8") as fh:
        policy = yaml.safe_load(fh)
    arch = read_json(Path(args.arch) / "architecture.json")
    flow = read_json(Path(args.design) / "message_flow.json")
    model = read_json(Path(args.model) / "state_model.json")
    safety_reqs = {r["id"] for r in read_jsonl(Path(args.spec) / "requirements.jsonl") if r["type"] == "safety"}
    operators = {}
    for folder in (args.arch, args.design, args.model):
        for row in read_jsonl(Path(folder) / "generation_log.jsonl"):
            operators[row["call_id"]] = row["operator"]
    rows, problems = build_queue(arch, flow, model, policy, safety_reqs, operators)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "review_queue.csv", "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for p in problems:
        print(f"[Fail] {p}")
    by_type = {}
    for r in rows:
        total, req = by_type.get(r["artifact_type"], (0, 0))
        by_type[r["artifact_type"]] = (total + 1, req + (r["required"] == "true"))
    print(" ".join(f"{k}={req}/{total}" for k, (total, req) in by_type.items()),
          f"required={sum(r['required'] == 'true' for r in rows)} total={len(rows)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
