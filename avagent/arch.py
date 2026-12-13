"""요구사항 3. 검색 근거로 논리 아키텍처(기능, 구성요소, 연결)를 생성한다.

python -m avagent.arch --config configs/agent.yaml --index outputs/index --llm replay --output outputs/arch

호출 구성
- 기능 호출: 시스템 요구사항(SYS) 하나가 주제 하나이다. 주제마다 근거 청크를 검색해 기능을 만든다.
- 구성요소 호출: 채택된 기능과 메시지 청크를 주고 구성요소와 연결을 만든다.
요소 ID 는 LLM 이 정하지 않는다. 기능은 첫 인용 요구사항의 번호(SRS-014 -> FN-014),
구성요소는 가장 작은 기능 ID 순서로 코드가 정해, 실행마다 ID 가 달라지지 않게 한다.
"""
import argparse
import sys
from pathlib import Path

import yaml

from avagent.llm import CacheMiss, LlmError, call_llm, determinism_settings
from avspec.common import write_json, write_jsonl
from avspec.search import TfidfIndex

SYSTEM = (
    "너는 항공전자 소프트웨어 아키텍트를 돕는다. 주어진 근거 청크에 적힌 내용만 사용하고, "
    "근거에 없는 요구사항 ID, 청크 ID, 메시지 ID 를 만들지 않는다. 응답은 지정된 JSON 스키마만 따른다."
)

_STR_LIST = {"type": "array", "items": {"type": "string"}}
FUNCTION_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["functions"],
    "properties": {"functions": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["name", "req_ids", "inputs", "outputs", "evidence_chunks"],
        "properties": {
            "name": {"type": "string"},
            "req_ids": {"type": "array", "minItems": 1, "items": {"type": "string"}},
            "inputs": _STR_LIST, "outputs": _STR_LIST,
            "evidence_chunks": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        },
    }}},
}
COMPONENT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["components", "links"],
    "properties": {
        "components": {"type": "array", "minItems": 1, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["key", "name", "function_ids", "message_ids"],
            "properties": {
                "key": {"type": "string"}, "name": {"type": "string"},
                "function_ids": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                "message_ids": _STR_LIST,
            },
        }},
        "links": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["from", "to", "message_id"],
            "properties": {"from": {"type": "string"}, "to": {"type": "string"}, "message_id": {"type": "string"}},
        }},
    },
}


def _evidence_block(chunks):
    return "\n".join(f"[{c['chunk_id']}] {c['text']}" for c in chunks)


def function_prompt(topic, evidence):
    return (
        f"주제(시스템 요구사항): {topic['text']}\n\n"
        f"근거 청크(줄마다 [청크 ID] 본문):\n{_evidence_block(evidence)}\n\n"
        f"작업: 근거 가운데 본문에 '상위 {topic['ref_id']}.' 이 적힌 소프트웨어 요구사항(SRS)마다 "
        "그것을 구현하는 소프트웨어 기능을 하나씩 정의한다. 그런 SRS 가 없으면 functions 를 빈 목록으로 둔다.\n"
        "- name: 기능 이름(한국어 명사구)\n"
        "- req_ids: 이 기능이 구현하는 SRS ID 하나\n"
        "- inputs: 기능이 읽는 메시지 ID 목록, outputs: 기능이 내보내는 메시지 ID 목록. "
        "근거 본문에 나온 메시지 ID 만 쓰고 없으면 빈 목록\n"
        "- evidence_chunks: 판단에 쓴 청크 ID 목록. req_ids 의 요구사항 청크를 반드시 포함하고 위 근거에 있는 ID 만 쓴다"
    )


def component_prompt(functions, evidence):
    lines = "\n".join(
        f"{f['id']} | {f['name']} | 요구사항 {', '.join(f['req_ids'])} | "
        f"입력 {', '.join(f['inputs']) or '없음'} | 출력 {', '.join(f['outputs']) or '없음'}"
        for f in functions
    )
    return (
        f"기능 목록(ID | 이름 | 요구사항 | 입력 | 출력):\n{lines}\n\n"
        f"근거 청크(줄마다 [청크 ID] 본문):\n{_evidence_block(evidence)}\n\n"
        "작업: 기능을 논리 구성요소로 묶고 구성요소 사이의 메시지 연결을 정한다.\n"
        "- 모든 기능은 정확히 한 구성요소에 속한다. 센서 입력 처리, 상태 판정, 구동 명령, 원격 측정, "
        "이상 감시처럼 책임이 같은 기능을 한 구성요소로 묶는다.\n"
        "- key: 이 응답 안에서 구성요소를 가리키는 짧은 영문 이름, name: 구성요소 이름(한국어)\n"
        "- function_ids: 위 기능 목록의 ID, message_ids: 이 구성요소가 주고받는 메시지 ID(근거의 메시지 청크에 있는 것만)\n"
        "- links: 한 구성요소가 만든 메시지를 다른 구성요소가 쓰는 경우마다 from, to 에 key 를, message_id 에 메시지 ID 를 적는다"
    )


def _reject(rejected, kind, call_id, reason, element):
    rejected.append({"kind": kind, "call_id": call_id, "reason": reason, "element": element})


def accept_functions(raw_functions, call_id, retrieved, chunk_ref, req_ids_known, taken, rejected):
    """인용 규칙을 지킨 기능만 돌려준다. 어긴 것은 rejected 에 이유와 함께 남긴다."""
    accepted = []
    for raw in raw_functions:
        reason = None
        bad_chunks = [c for c in raw["evidence_chunks"] if c not in retrieved]
        unknown = [r for r in raw["req_ids"] if r not in req_ids_known]
        refs = {chunk_ref[c] for c in raw["evidence_chunks"] if c in chunk_ref}
        if unknown:
            reason = f"존재하지 않는 요구사항 ID 인용: {', '.join(unknown)}"
        elif bad_chunks:
            reason = f"이 호출의 검색 결과에 없는 청크 인용: {', '.join(bad_chunks)}"
        elif [r for r in raw["req_ids"] if r not in refs]:
            reason = "인용한 요구사항이 evidence_chunks 의 근거 안에 없음: " + ", ".join(
                r for r in raw["req_ids"] if r not in refs)
        fn_id = "FN-" + raw["req_ids"][0].split("-")[-1]
        if not reason and fn_id in taken:
            reason = f"같은 요구사항의 기능이 이미 있음: {fn_id}"
        if reason:
            _reject(rejected, "function", call_id, reason, raw)
            continue
        taken.add(fn_id)
        accepted.append({
            "id": fn_id, "call_id": call_id, "name": raw["name"], "req_ids": sorted(set(raw["req_ids"])),
            "inputs": raw["inputs"], "outputs": raw["outputs"],
            "evidence_chunks": sorted(set(raw["evidence_chunks"])),
        })
    return accepted


def accept_components(response, call_id, functions, message_ids, retrieved, rejected):
    """구성요소와 연결을 검증해 (components, links)를 돌려준다."""
    by_id = {f["id"]: f for f in functions}
    used, kept = set(), []
    for raw in response["components"]:
        unknown_fn = [f for f in raw["function_ids"] if f not in by_id]
        unknown_msg = [m for m in raw["message_ids"] if m not in message_ids]
        reused = [f for f in raw["function_ids"] if f in used]
        if unknown_fn:
            _reject(rejected, "component", call_id, f"존재하지 않는 기능 ID: {', '.join(unknown_fn)}", raw)
        elif unknown_msg:
            _reject(rejected, "component", call_id, f"존재하지 않는 메시지 ID: {', '.join(unknown_msg)}", raw)
        elif reused:
            _reject(rejected, "component", call_id, f"다른 구성요소에 이미 속한 기능: {', '.join(reused)}", raw)
        else:
            used.update(raw["function_ids"])
            kept.append(raw)
    kept.sort(key=lambda c: min(c["function_ids"]))
    key_to_id, components = {}, []
    for n, raw in enumerate(kept, start=1):
        comp_id = f"LC-{n:02d}"
        key_to_id[raw["key"]] = comp_id
        fn_ids = sorted(set(raw["function_ids"]))
        msgs = sorted(set(raw["message_ids"]))
        # 구성요소의 인용은 속한 기능의 인용과 주고받는 메시지 청크를 합친 것이다.
        evidence = {c for f in fn_ids for c in by_id[f]["evidence_chunks"]} | {f"CH-MSG-{m}" for m in msgs}
        components.append({
            "id": comp_id, "call_id": call_id, "name": raw["name"], "function_ids": fn_ids,
            "req_ids": sorted({r for f in fn_ids for r in by_id[f]["req_ids"]}),
            "message_ids": msgs, "evidence_chunks": sorted(evidence & retrieved),
        })
    links = []
    for raw in response["links"]:
        src, dst = key_to_id.get(raw["from"]), key_to_id.get(raw["to"])
        if not src or not dst or src == dst or raw["message_id"] not in message_ids:
            _reject(rejected, "link", call_id, "연결의 구성요소나 메시지가 없거나 자기 자신을 가리킴", raw)
            continue
        link = {"from": src, "to": dst, "message_id": raw["message_id"]}
        if link not in links:
            links.append(link)
    links.sort(key=lambda l: (l["from"], l["to"], l["message_id"]))
    return components, links


def generate(config, index_dir, mode, cache_dir):
    """아키텍처를 만들어 (architecture, log_rows, rejected, schema_rejects)를 돌려준다."""
    index = TfidfIndex.load(index_dir)
    chunk_by_id = {c["chunk_id"]: c for c in index.chunks}
    chunk_ref = {c["chunk_id"]: c["ref_id"] for c in index.chunks}
    req_ids_known = {c["ref_id"] for c in index.chunks if c["kind"] in ("con", "sys", "srs")}
    message_ids = {c["ref_id"] for c in index.chunks if c["kind"] == "msg"}
    rcfg = config["retrieval"]
    log_rows, rejected, schema_rejects, functions, taken = [], [], [], [], set()

    def call(**kwargs):
        response, row, rejects = call_llm(system=SYSTEM, config=config, mode=mode, cache_dir=cache_dir, **kwargs)
        log_rows.append(row)
        schema_rejects.extend(rejects)
        return response

    for topic in (c for c in index.chunks if c["kind"] == "sys"):
        query = rcfg["query_template"].format(id=topic["ref_id"], text=topic["text"])
        found = index.search(query, rcfg["top_k"], kinds=set(rcfg["kinds"]))
        retrieved_ids = [r["chunk_id"] for r in found]
        call_id = f"ARCH-FN-{topic['ref_id']}"
        response = call(
            call_id=call_id, purpose=f"{topic['ref_id']} 의 기능 생성", schema=FUNCTION_SCHEMA,
            prompt=function_prompt(topic, [chunk_by_id[c] for c in retrieved_ids]), retrieved_ids=retrieved_ids,
        )
        functions.extend(accept_functions(
            response["functions"], call_id, set(retrieved_ids), chunk_ref, req_ids_known, taken, rejected))
    functions.sort(key=lambda f: f["id"])

    # 구성요소 호출의 retrieved_ids: 채택된 기능이 인용한 청크와 메시지 청크 전부.
    # 프롬프트에는 기능 목록(ID, 이름, 요구사항, 입출력)과 메시지 청크의 본문만 넣는다. 기능이 인용한 청크는
    # 본문을 다시 넣지 않는다. 구성요소의 evidence_chunks 를 LLM 이 고르지 않고 속한 기능의 인용에서
    # 코드로 정하므로(accept_components), 그 청크들도 이 호출의 근거 목록에 함께 적는다.
    retrieved_ids = sorted({c for f in functions for c in f["evidence_chunks"]}
                           | {c["chunk_id"] for c in index.chunks if c["kind"] == "msg"})
    call_id = "ARCH-LC"
    response = call(
        call_id=call_id, purpose="구성요소와 연결 생성", schema=COMPONENT_SCHEMA,
        prompt=component_prompt(functions, [chunk_by_id[c] for c in retrieved_ids if chunk_by_id[c]["kind"] == "msg"]),
        retrieved_ids=retrieved_ids,
    )
    components, links = accept_components(response, call_id, functions, message_ids, set(retrieved_ids), rejected)
    return {"functions": functions, "components": components, "links": links}, log_rows, rejected, schema_rejects


def structure_of(architecture):
    """구조 일치율 비교에 쓰는 요소 ID -> req_ids."""
    return {e["id"]: e["req_ids"] for kind in ("functions", "components") for e in architecture[kind]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="논리 아키텍처 생성")
    ap.add_argument("--config", required=True)
    ap.add_argument("--index", required=True, help="색인 폴더 (예 outputs/index)")
    ap.add_argument("--llm", required=True, choices=("live", "replay"))
    ap.add_argument("--output", required=True, help="출력 폴더 (예 outputs/arch)")
    ap.add_argument("--cache-dir", default="llm_cache")
    args = ap.parse_args(argv)
    with open(args.config, encoding="utf-8") as fh:
        config = yaml.safe_load(fh)
    try:
        architecture, log_rows, rejected, schema_rejects = generate(config, args.index, args.llm, args.cache_dir)
    except CacheMiss as miss:
        print(f"[Fail] replay 캐시에 없는 프롬프트: call_id={miss.call_id} prompt_sha256={miss.prompt_sha256}")
        return 2
    except LlmError as exc:
        print(f"[Fail] {exc}")
        return 3
    out = Path(args.output)
    write_json(out / "architecture.json", architecture)
    write_jsonl(out / "generation_log.jsonl", log_rows)
    # 인용 규칙이나 스키마 검증에서 걸러 낸 것. avtrace.classify 가 추론 오류, 형식 오류로 읽는다.
    write_jsonl(out / "rejected_elements.jsonl", rejected)
    write_jsonl(out / "schema_rejects.jsonl", schema_rejects)
    if args.llm == "live":
        # replay 로 다시 실행해도 지워지지 않는 live 실행 기록. avagent.livecheck 가 읽는다.
        write_json(out / "live_run.json", {
            "settings": determinism_settings(config["llm"]), "calls": len(log_rows),
            "schema_failures": len(schema_rejects), "structure": structure_of(architecture),
        })
    print(f"functions={len(architecture['functions'])} components={len(architecture['components'])} "
          f"links={len(architecture['links'])} calls={len(log_rows)} "
          f"rejected={len(rejected)} schema_failures={len(schema_rejects)}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
