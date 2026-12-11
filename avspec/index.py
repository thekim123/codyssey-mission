"""요구사항 2. 운용 개념, 요구사항, 메시지, 센서, 프로세서 한 건마다 청크 하나를 만든다(모두 91개).

python -m avspec.index --input outputs/spec --output outputs/index
"""
import argparse
import sys
from pathlib import Path

import yaml

from avspec.common import read_json, read_jsonl, write_jsonl


def _fmt_range(rng):
    if isinstance(rng, list) and len(rng) == 2 and all(isinstance(v, (int, float)) for v in rng):
        return f"{rng[0]} 부터 {rng[1]} 까지"
    return ", ".join(str(v) for v in rng or [])


def requirement_text(req):
    """요구사항 청크의 text. ID 와 분류를 앞에 두어 ID 나 상태 이름으로 묻는 질의에도 걸리게 한다."""
    tags = [t for t in (req["type"], req["phase"], req["verify_method"]) if t]
    head = f"{req['id']} ({' '.join(tags)})" if tags else req["id"]
    parent = f" 상위 {req['parent']}." if req["parent"] else ""
    return f"{head}{parent} {req['text']}"


def message_text(msg):
    fields = "; ".join(
        f"{f['name']} ({f.get('type', '')}, 단위 {f.get('unit', '없음')}, 범위 {_fmt_range(f.get('range'))})"
        for f in msg.get("fields") or []
    )
    period = msg.get("period_ms")
    period_txt = f"주기 {period} ms" if period else "주기 없음"
    return (
        f"메시지 {msg['message_id']}: {msg.get('description', '')}. "
        f"생산자 {msg.get('producer')}, 소비자 {', '.join(msg.get('consumers') or [])}, {period_txt}. "
        f"필드 {fields}"
    )


def build_chunks(spec_out_dir):
    """구조화 출력 폴더(requirements.jsonl, parse_report.json)에서 청크 목록을 만든다. 순서는 입력 파일 순서."""
    spec_out_dir = Path(spec_out_dir)
    spec_dir = Path(read_json(spec_out_dir / "parse_report.json")["input"])
    chunks = []
    for req in read_jsonl(spec_out_dir / "requirements.jsonl"):
        chunks.append({
            "chunk_id": f"CH-{req['id']}", "kind": req["level"],
            "ref_id": req["id"], "text": requirement_text(req),
        })
    with open(spec_dir / "interfaces.yaml", encoding="utf-8") as fh:
        interfaces = yaml.safe_load(fh)
    with open(spec_dir / "hardware.yaml", encoding="utf-8") as fh:
        hardware = yaml.safe_load(fh)
    for msg in interfaces["messages"]:
        chunks.append({
            "chunk_id": f"CH-MSG-{msg['message_id']}", "kind": "msg",
            "ref_id": msg["message_id"], "text": message_text(msg),
        })
    for s in hardware["sensors"]:
        chunks.append({
            "chunk_id": f"CH-SENSOR-{s['sensor_id']}", "kind": "sensor", "ref_id": s["sensor_id"],
            "text": f"센서 {s['sensor_id']}: {s.get('description', '')}. "
                    f"주기 {s['period_ms']} ms, 출력 메시지 {s['output_message']}",
        })
    cpu = hardware["processor"]
    chunks.append({
        "chunk_id": f"CH-CPU-{cpu['processor_id']}", "kind": "cpu", "ref_id": cpu["processor_id"],
        "text": f"프로세서 {cpu['processor_id']}: {cpu.get('description', '')}. 프레임 주기 {cpu['frame_ms']} ms",
    })
    return chunks


def main(argv=None):
    ap = argparse.ArgumentParser(description="검색 지식베이스 청크 생성")
    ap.add_argument("--input", required=True, help="구조화 출력 폴더 (예 outputs/spec)")
    ap.add_argument("--output", required=True, help="출력 폴더 (예 outputs/index)")
    args = ap.parse_args(argv)
    chunks = build_chunks(args.input)
    write_jsonl(Path(args.output) / "chunks.jsonl", chunks)
    by_kind = {}
    for c in chunks:
        by_kind[c["kind"]] = by_kind.get(c["kind"], 0) + 1
    print(f"chunks={len(chunks)} " + " ".join(f"{k}={v}" for k, v in by_kind.items()))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
