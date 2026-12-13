"""요구사항 6. 물리 아키텍처와 메시지 처리 흐름.

python -m avagent.design --config configs/agent.yaml --arch outputs/arch --spec outputs/spec --llm replay --output outputs/design

- physical_arch.json 은 LLM 없이 만든다. 노드는 hardware.yaml 에서 읽고, 모듈 배치는 configs/agent.yaml 의
  design.modules 에 직접 정한 것을 검사해 옮긴다.
- message_flow.json 은 메시지 하나가 호출 하나이다. LLM 은 그 메시지의 생산자 모듈과 소비자 모듈을 고르고,
  코드는 인터페이스 명세(생산자, 소비자 노드)와 논리 아키텍처(구성요소의 메시지)에 맞는지 검사한다.
  어긋난 응답은 message_flow.json 에 넣지 않고 rejected_elements.jsonl 에 남긴다.
- period_ms 는 LLM 이 정하지 않는다. interfaces.yaml 의 값을 코드가 옮긴다.
"""
import argparse
import sys
from pathlib import Path

import yaml

from avagent.llm import CacheMiss, LlmError, call_llm, determinism_settings
from avspec.common import read_json, write_json, write_jsonl
from avspec.search import TfidfIndex

SYSTEM = (
    "너는 항공전자 비행 소프트웨어의 물리 아키텍처를 설계하는 엔지니어를 돕는다. 주어진 모듈 표와 근거 청크에 적힌 "
    "내용만 쓰고, 표에 없는 모듈 ID 나 근거에 없는 청크 ID 를 만들지 않는다. 응답은 지정된 JSON 스키마만 따른다."
)


def response_schema(module_ids):
    module = {"type": "string", "enum": list(module_ids)}
    return {
        "type": "object", "additionalProperties": False,
        "required": ["producer_module", "consumer_modules", "evidence_chunks"],
        "properties": {
            "producer_module": module,
            "consumer_modules": {"type": "array", "minItems": 1, "items": module},
            "evidence_chunks": {"type": "array", "minItems": 1,
                                "items": {"type": "string", "pattern": r"CH-[A-Z]+-[A-Za-z0-9_-]+"}},
        },
    }


# ---------------------------------------------------------------- 물리 아키텍처 (LLM 없음)
def load_nodes(spec_pkg):
    with open(Path(spec_pkg) / "hardware.yaml", encoding="utf-8") as fh:
        hw = yaml.safe_load(fh)
    nodes = [{"id": s["sensor_id"], "kind": "sensor"} for s in hw["sensors"]]
    nodes.append({"id": hw["processor"]["processor_id"], "kind": "processor"})
    nodes += [{"id": a["actuator_id"], "kind": "actuator"} for a in hw["actuators"]]
    nodes += [{"id": r["radio_id"], "kind": "radio"} for r in hw["radios"]]
    return nodes


def build_physical(nodes, module_cfg, components):
    """직접 정한 모듈 배치를 검사해 (physical_arch, 문제 목록)을 돌려준다."""
    node_ids = {n["id"] for n in nodes}
    comp_ids = {c["id"] for c in components}
    problems, placed, seen = [], {}, set()
    for m in module_cfg:
        if m["id"] in seen:
            problems.append(f"모듈 ID 중복: {m['id']}")
        seen.add(m["id"])
        if m["node_id"] not in node_ids:
            problems.append(f"{m['id']}: hardware.yaml 에 없는 노드 {m['node_id']}")
        for c in m["component_ids"]:
            if c not in comp_ids:
                problems.append(f"{m['id']}: architecture.json 에 없는 구성요소 {c}")
            elif c in placed:
                problems.append(f"구성요소 {c} 가 두 모듈에 있음: {placed[c]}, {m['id']}")
            placed[c] = m["id"]
    problems += [f"모듈에 배치하지 않은 구성요소: {c}" for c in sorted(comp_ids - set(placed))]
    problems += [f"모듈이 없는 노드: {n}" for n in sorted(node_ids - {m["node_id"] for m in module_cfg})]
    modules = [{"id": m["id"], "node_id": m["node_id"], "component_ids": list(m["component_ids"])}
               for m in module_cfg]
    return {"nodes": nodes, "modules": modules}, problems


# ---------------------------------------------------------------- 메시지 처리 흐름
def module_table(modules, components, functions, notes):
    """프롬프트에 넣는 모듈 표. 구성요소가 있는 모듈은 그 기능이 읽고 내보내는 메시지를 함께 적는다."""
    comp = {c["id"]: c for c in components}
    fn = {f["id"]: f for f in functions}
    lines = []
    for m in modules:
        if not m["component_ids"]:
            lines.append(f"{m['id']} | 노드 {m['node_id']} | 장치 쪽 모듈(논리 구성요소 없음): {notes.get(m['id'], '')}")
            continue
        fns = [fn[f] for c in m["component_ids"] for f in comp[c]["function_ids"]]
        reads = sorted({x for f in fns for x in f["inputs"]})
        writes = sorted({x for f in fns for x in f["outputs"]})
        names = ", ".join(f"{c} {comp[c]['name']}" for c in m["component_ids"])
        lines.append(f"{m['id']} | 노드 {m['node_id']} | {names} | 읽는 메시지 {', '.join(reads) or '없음'} | "
                     f"내보내는 메시지 {', '.join(writes) or '없음'}")
    return "\n".join(lines)


def flow_prompt(message_id, table, evidence, ground_rx):
    block = "\n".join(f"[{c['chunk_id']}] {c['text']}" for c in evidence)
    return (
        f"모듈 표(모듈 ID | 노드 | 내용):\n{table}\n\n"
        f"근거 청크(줄마다 [청크 ID] 본문):\n{block}\n\n"
        f"작업: 메시지 {message_id} 의 생산자 모듈 하나와 소비자 모듈을 위 모듈 표에서 고른다.\n"
        "- producer_module: 이 메시지를 처음 만들어 내보내는 모듈 하나. 메시지 청크에 적힌 생산자 노드에 있는 모듈이어야 한다. "
        f"생산자가 GROUND(지상국)이면 노드가 아니므로 지상국 명령 수신 모듈 {ground_rx} 를 고른다.\n"
        "- consumer_modules: 이 메시지를 받아 읽는 모듈 전부. 메시지 청크에 적힌 소비자 노드에 있는 모듈만 고르고, "
        "소비자 노드마다 하나 이상 있어야 한다. 소비자 노드가 OBC 이면 모듈 표에서 이 메시지를 읽는 모듈을 모두 고른다.\n"
        "- evidence_chunks: 판단에 쓴 청크 ID 목록. 이 메시지의 메시지 청크를 반드시 포함하고 위 근거에 있는 ID 만 쓴다"
    )


def retrieve(index, message, dcfg):
    """메시지 청크, 생산자와 소비자 노드의 청크, 이 메시지를 다루는 SRS 청크."""
    mid = message["message_id"]
    parties = {message["producer"], *message["consumers"]}
    found = [c["chunk_id"] for c in index.chunks if c["kind"] == "msg" and c["ref_id"] == mid]
    found += [c["chunk_id"] for c in index.chunks if c["kind"] in ("sensor", "cpu") and c["ref_id"] in parties]
    for r in index.search(dcfg["query_template"].format(message_id=mid), dcfg["top_k"], kinds={"srs"}):
        if r["chunk_id"] not in found:
            found.append(r["chunk_id"])
    return found


def accept_flow(raw, message, call_id, retrieved, modules, components, functions, ground_rx, rejected):
    """검사를 통과하면 message_flow 의 한 항목을, 아니면 None 을 돌려주고 이유를 rejected 에 남긴다."""
    mid = message["message_id"]
    mod = {m["id"]: m for m in modules}
    comp = {c["id"]: c for c in components}
    fn = {f["id"]: f for f in functions}

    def fns_of(module_id):
        return [fn[f] for c in mod[module_id]["component_ids"] for f in comp[c]["function_ids"]]

    from_ground = message["producer"] == "GROUND"
    producer_node = mod[ground_rx]["node_id"] if from_ground else message["producer"]
    producer, consumers = raw["producer_module"], raw["consumer_modules"]
    covered = {mod[c]["node_id"] for c in consumers}
    reason = None
    if [c for c in raw["evidence_chunks"] if c not in retrieved]:
        reason = "이 호출의 검색 결과에 없는 청크 인용: " + ", ".join(
            c for c in raw["evidence_chunks"] if c not in retrieved)
    elif f"CH-MSG-{mid}" not in raw["evidence_chunks"]:
        reason = f"이 메시지의 청크 CH-MSG-{mid} 를 근거에 넣지 않음"
    elif from_ground != (producer == ground_rx):
        reason = f"지상국 명령 수신 모듈 {ground_rx} 는 GROUND 가 생산자인 메시지의 생산자로만 쓴다 (생산자 {producer})"
    elif ground_rx in consumers:
        reason = f"지상국 명령 수신 모듈 {ground_rx} 는 소비자가 될 수 없음"
    elif mod[producer]["node_id"] != producer_node:
        reason = f"생산자 모듈 {producer} 의 노드가 {mod[producer]['node_id']} (명세의 생산자 노드는 {producer_node})"
    elif mod[producer]["component_ids"] and not any(mid in f["outputs"] for f in fns_of(producer)):
        reason = f"생산자 모듈 {producer} 에 {mid} 를 내보내는 기능이 없음"
    elif len(set(consumers)) != len(consumers):
        reason = "소비자 모듈 중복"
    elif producer in consumers:
        reason = f"생산자 모듈 {producer} 가 소비자에도 있음"
    elif covered - set(message["consumers"]):
        reason = "명세의 소비자 노드가 아닌 노드의 모듈: " + ", ".join(sorted(covered - set(message["consumers"])))
    elif set(message["consumers"]) - covered:
        reason = "소비자 모듈이 없는 소비자 노드: " + ", ".join(sorted(set(message["consumers"]) - covered))
    else:
        idle = [c for c in consumers
                if mod[c]["component_ids"] and not any(mid in f["inputs"] for f in fns_of(c))]
        if idle:
            reason = f"{mid} 를 읽는 기능이 없는 소비자 모듈: {', '.join(idle)}"
    if reason:
        rejected.append({"kind": "message", "call_id": call_id, "reason": reason, "element": {"message_id": mid, **raw}})
        return None
    return {"message_id": mid, "call_id": call_id, "producer_module": producer,
            "consumer_modules": sorted(consumers), "period_ms": message["period_ms"],
            "evidence_chunks": sorted(set(raw["evidence_chunks"]))}


def check_flow(flow, messages):
    """출력 규격의 조건: 메시지 10개가 한 번씩, 생산자 하나, 소비자 하나 이상, 주기는 명세와 같음."""
    got = [m["message_id"] for m in flow["messages"]]
    spec = {m["message_id"]: m for m in messages}
    return {
        "missing_messages": [m for m in spec if m not in got],
        "duplicate_messages": sorted({m for m in got if got.count(m) > 1}),
        "without_consumer": [m["message_id"] for m in flow["messages"] if not m["consumer_modules"]],
        "period_mismatch": [m["message_id"] for m in flow["messages"]
                            if m["period_ms"] != spec[m["message_id"]]["period_ms"]],
    }


def generate(config, index_dir, arch_dir, spec_pkg, mode, cache_dir):
    dcfg = config["design"]
    index = TfidfIndex.load(index_dir)
    arch = read_json(Path(arch_dir) / "architecture.json")
    with open(Path(spec_pkg) / "interfaces.yaml", encoding="utf-8") as fh:
        messages = yaml.safe_load(fh)["messages"]
    physical, problems = build_physical(load_nodes(spec_pkg), dcfg["modules"], arch["components"])
    if problems:
        return physical, {"messages": []}, problems, [], [], []

    modules = physical["modules"]
    table = module_table(modules, arch["components"], arch["functions"],
                         {m["id"]: m.get("note", "") for m in dcfg["modules"]})
    schema = response_schema([m["id"] for m in modules])
    chunk_by_id = {c["chunk_id"]: c for c in index.chunks}
    log_rows, rejected, schema_rejects, flow = [], [], [], []
    for message in messages:
        retrieved_ids = retrieve(index, message, dcfg)
        call_id = f"DESIGN-MSG-{message['message_id']}"
        response, row, rejects = call_llm(
            call_id=call_id, purpose=f"{message['message_id']} 의 생산자, 소비자 모듈 생성", system=SYSTEM,
            prompt=flow_prompt(message["message_id"], table, [chunk_by_id[c] for c in retrieved_ids],
                               dcfg["ground_rx_module"]),
            schema=schema, retrieved_ids=retrieved_ids, config=config, mode=mode, cache_dir=cache_dir,
        )
        log_rows.append(row)
        schema_rejects.extend(rejects)
        item = accept_flow(response, message, call_id, set(retrieved_ids), modules, arch["components"],
                           arch["functions"], dcfg["ground_rx_module"], rejected)
        if item:
            flow.append(item)
    return physical, {"messages": flow}, problems, log_rows, rejected, schema_rejects


def main(argv=None):
    ap = argparse.ArgumentParser(description="물리 아키텍처와 메시지 처리 흐름 생성")
    ap.add_argument("--config", required=True)
    ap.add_argument("--arch", required=True, help="논리 아키텍처 폴더 (예 outputs/arch)")
    ap.add_argument("--spec", required=True,
                    help="구조화 명세 폴더 (예 outputs/spec). 출력 규격의 인자라 받지만 이 단계는 읽지 않는다. "
                         "요구사항 문장은 --index 의 청크에서, 메시지와 노드는 --spec-pkg 의 yaml 에서 읽는다")
    ap.add_argument("--llm", required=True, choices=("live", "replay"))
    ap.add_argument("--output", required=True, help="출력 폴더 (예 outputs/design)")
    ap.add_argument("--index", default="outputs/index", help="검색 색인 폴더 (요구사항 청크)")
    ap.add_argument("--spec-pkg", default="spec_pkg", help="interfaces.yaml 과 hardware.yaml 이 있는 폴더")
    ap.add_argument("--cache-dir", default="llm_cache")
    args = ap.parse_args(argv)
    with open(args.config, encoding="utf-8") as fh:
        config = yaml.safe_load(fh)
    try:
        physical, flow, problems, log_rows, rejected, schema_rejects = generate(
            config, args.index, args.arch, args.spec_pkg, args.llm, args.cache_dir)
    except CacheMiss as miss:
        print(f"[Fail] replay 캐시에 없는 프롬프트: call_id={miss.call_id} prompt_sha256={miss.prompt_sha256}")
        return 2
    except LlmError as exc:
        print(f"[Fail] {exc}")
        return 3
    if problems:
        for p in problems:
            print(f"[Fail] 모듈 배치: {p}")
        return 1
    with open(Path(args.spec_pkg) / "interfaces.yaml", encoding="utf-8") as fh:
        check = check_flow(flow, yaml.safe_load(fh)["messages"])
    out = Path(args.output)
    write_json(out / "physical_arch.json", physical)
    write_json(out / "message_flow.json", flow)
    write_jsonl(out / "generation_log.jsonl", log_rows)
    write_jsonl(out / "rejected_elements.jsonl", rejected)
    write_jsonl(out / "schema_rejects.jsonl", schema_rejects)
    if args.llm == "live":
        write_json(out / "live_run.json", {
            "settings": determinism_settings(config["llm"]), "calls": len(log_rows),
            "schema_failures": len(schema_rejects),
            "structure": {m["message_id"]: [m["producer_module"], *m["consumer_modules"]] for m in flow["messages"]},
        })
    for key, value in check.items():
        print(f"[{'Pass' if not value else 'Fail'}] {key}={value}")
    passed = not any(check.values())
    print(f"nodes={len(physical['nodes'])} modules={len(physical['modules'])} messages={len(flow['messages'])} "
          f"calls={len(log_rows)} rejected={len(rejected)} schema_failures={len(schema_rejects)} passed={passed}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
