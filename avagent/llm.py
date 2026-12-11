"""LLM 호출 경계. 이 저장소의 모든 LLM 호출은 call_llm 하나를 거친다.

live   : LLM 을 부르고 응답을 <cache_dir>/<prompt_sha256>.json 에 기록한다.
replay : 기록한 응답만 읽는다. 기록이 없으면 부르지 않고 CacheMiss 를 낸다.

LLM 은 Claude Code CLI 의 비대화 모드(claude -p)로 부른다. 로그인은 CLI 가 가진 것을 쓰므로
이 저장소에는 키가 없다.
"""
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from avagent.schema import validate
from avspec.common import read_json, write_json


class CacheMiss(Exception):
    """replay 에서 기록에 없는 프롬프트를 만났다."""

    def __init__(self, call_id, prompt_sha256):
        super().__init__(f"{call_id}: 캐시에 없는 prompt_sha256 {prompt_sha256}")
        self.call_id = call_id
        self.prompt_sha256 = prompt_sha256


class LlmError(Exception):
    """live 호출이 실패했거나 스키마에 맞는 응답을 끝내 받지 못했다."""


def sha256_json(obj):
    text = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def determinism_settings(llm_cfg):
    """live_check.json 의 settings 에 적는 결정성 설정."""
    return {
        "provider": llm_cfg["provider"],
        "model": llm_cfg["model"],
        "effort": llm_cfg["effort"],
        "structured_output": "json_schema",
        "tools": "none",
        "temperature": "설정 불가(이 모델과 CLI 는 temperature 인자를 받지 않음)",
        "element_ids": "인용 요구사항 ID 에서 코드로 정함",
    }


def _invoke_claude_cli(system, prompt, schema, llm_cfg):
    """claude -p 를 한 번 부르고 (응답 객체, 실제 모델 이름)을 돌려준다."""
    exe = shutil.which("claude")
    if not exe:
        raise LlmError("claude 명령을 찾을 수 없다. Claude Code 를 설치하고 로그인한 뒤 다시 실행한다.")
    cmd = [
        exe, "-p", "--output-format", "json",
        "--json-schema", json.dumps(schema, ensure_ascii=False),
        "--system-prompt", system,
        "--model", llm_cfg["model"], "--effort", llm_cfg["effort"],
        # 도구, 사용자 설정, MCP, 세션 기록을 모두 꺼서 프롬프트만으로 답하게 한다.
        "--tools", "", "--strict-mcp-config", "--disable-slash-commands",
        "--setting-sources", "", "--no-session-persistence",
    ]
    with tempfile.TemporaryDirectory() as cwd:
        proc = subprocess.run(
            cmd, input=prompt, capture_output=True, encoding="utf-8",
            cwd=cwd, timeout=llm_cfg.get("timeout_s", 300),
        )
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise LlmError(f"claude -p 출력이 JSON 이 아님: {proc.stdout[:200]!r} {proc.stderr[:200]!r}") from exc
    if out.get("is_error"):
        raise LlmError(f"claude -p 오류: {out.get('result')}")
    response = out.get("structured_output")
    if response is None:
        try:
            response = json.loads(out.get("result") or "")
        except json.JSONDecodeError:
            response = out.get("result")
    models = sorted(out.get("modelUsage") or {})
    return response, (models[0] if models else llm_cfg["model"])


def call_llm(*, call_id, purpose, system, prompt, schema, retrieved_ids, config, mode, cache_dir):
    """LLM 호출 한 번. (응답 객체, generation_log 한 줄, 스키마 거부 기록 목록)을 돌려준다.

    스키마에 맞지 않는 응답은 돌려주지 않는다. live 에서는 거부를 세고 다시 부르며,
    거부 기록은 캐시에 함께 남겨 replay 에서도 같은 기록이 나오게 한다.
    """
    llm_cfg = config["llm"]
    key = {"model": llm_cfg["model"], "effort": llm_cfg["effort"], "system": system, "prompt": prompt, "schema": schema}
    prompt_sha256 = sha256_json(key)
    cache_path = Path(cache_dir) / f"{prompt_sha256}.json"

    if mode == "replay":
        if not cache_path.exists():
            raise CacheMiss(call_id, prompt_sha256)
        record = read_json(cache_path)
    elif mode == "live":
        failures, response, model = [], None, llm_cfg["model"]
        for attempt in range(1, llm_cfg.get("max_schema_retries", 2) + 2):
            candidate, model = _invoke_claude_cli(system, prompt, schema, llm_cfg)
            errors = validate(candidate, schema)
            if not errors:
                response = candidate
                break
            failures.append({"attempt": attempt, "errors": errors[:10]})
        record = {
            "prompt_sha256": prompt_sha256, "call_id": call_id, "model": model,
            "params": {"effort": llm_cfg["effort"], "structured_output": "json_schema"},
            "system": system, "prompt": prompt, "schema": schema,
            "schema_failures": failures, "response": response,
        }
        write_json(cache_path, record)
        if response is None:
            raise LlmError(f"{call_id}: 스키마에 맞는 응답을 받지 못함 ({failures[-1]['errors'][0]})")
    else:
        raise ValueError(f"--llm 은 live 또는 replay 이다: {mode}")

    # 캐시를 손으로 고쳤을 때도 스키마 밖의 응답이 생성물에 들어가지 않게 다시 검증한다.
    errors = validate(record["response"], schema)
    if errors:
        raise LlmError(f"{call_id}: 기록한 응답이 스키마에 맞지 않음 ({errors[0]})")
    log_row = {
        "call_id": call_id, "prompt_sha256": prompt_sha256, "retrieved_ids": list(retrieved_ids),
        "response_sha256": sha256_json(record["response"]), "mode": mode, "operator": config["operator"],
        "purpose": purpose, "model": record["model"], "params": record["params"],
    }
    schema_rejects = [
        {"call_id": call_id, "attempt": f["attempt"], "errors": f["errors"]} for f in record["schema_failures"]
    ]
    return record["response"], log_row, schema_rejects
