"""요구사항 10, 12. 평가 게이트 계산과 변형 명세 실행.

python -m aveval.evaluate --config configs/dev.yaml --output outputs/dev
python -m aveval.evaluate --config configs/eval.yaml --output outputs/eval
python -m aveval.evaluate --config configs/eval.yaml --output outputs/challenge --challenge spec_patch:<변형 폴더>

게이트 실행
- 평가 자료(질의, 시나리오, plant 시나리오, 정답표)를 읽기 전에 코드의 Git commit 을 eval_run.json 에 적는다.
- 평가 자료에 따라 달라지는 것(검색, 열린 고리 시나리오, 폐루프)은 여기서 다시 실행하고 결과를 출력 폴더에 둔다.
- 평가 자료와 관계없는 것(추적 행렬, 모델 검사, 시험 연결)은 앞 단계의 명령어가 만든 산출물을 읽는다.

변형 명세 실행
- 변형 폴더의 파일로 spec_pkg 를 덮어쓴 사본을 만들고 avspec.parse, avspec.index, avtrace.check 를 다시 실행한다.
- 게이트를 계산하지 않는다. 기본 명세와 변형 명세의 세 목록(충돌, 누락, 불일치)을 견주어 peer_challenge_run.json 에 적는다.
"""
import argparse
import ast
import csv
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml

from avmbd import run_closed_loop, run_scenarios
from avspec import index as spec_index
from avspec import parse as spec_parse
from avspec.common import read_json, read_jsonl, write_json, write_jsonl
from avspec.search import run_search
from avtrace import check as trace_check


# ---------------------------------------------------------------- 실행 기록
def git(*args):
    proc = subprocess.run(["git", *args], capture_output=True, encoding="utf-8")
    return proc.stdout.strip() if proc.returncode == 0 else ""


def record_run(out, config_name):
    """평가 자료를 읽기 전에 부른다."""
    run = {
        "code_commit": git("rev-parse", "HEAD"),
        "recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "config": config_name,
        "worktree_dirty": bool(git("status", "--porcelain", "--untracked-files=no")),
    }
    write_json(Path(out) / "eval_run.json", run)
    return run


# ---------------------------------------------------------------- 게이트
def cond(name, count, threshold, passed):
    return {"name": name, "count": count, "threshold": threshold, "passed": bool(passed)}


def gate(name, count, value, threshold, conditions):
    """게이트 하나. passed 는 포함 조건의 논리곱이다. count, value, threshold 는 대표 조건의 값이다."""
    return {"name": name, "count": count, "value": value, "threshold": threshold,
            "passed": all(c["passed"] for c in conditions), "conditions": conditions}


def gate_retrieval(cfg, out):
    th, art = cfg["thresholds"], cfg["artifacts"]
    results, metrics = run_search(art["index"], cfg["queries"], cfg.get("top_k", 5))
    write_jsonl(Path(out) / "retrieval_results.jsonl", results)
    write_json(Path(out) / "retrieval_metrics.json", metrics)
    # 현재 산출물이 존재하지 않는 ID 나 근거 밖의 청크를 인용한 행. 검토자가 적은 행(review)은 세지 않는다.
    with open(Path(art["trace"]) / "error_log.csv", encoding="utf-8", newline="") as fh:
        bad = [r for r in csv.DictReader(fh)
               if r["detected_by"] == "rule" and r["error_type"] == "추론 오류"
               and r["evidence"].startswith("[현재 산출물/인용]")]
    return gate("retrieval", metrics["hits"], metrics["recall_at_k"], th["retrieval_hits"], [
        cond("hits", metrics["hits"], th["retrieval_hits"], metrics["hits"] >= th["retrieval_hits"]),
        cond("citation_errors", len(bad), th["citation_errors"], len(bad) <= th["citation_errors"]),
    ])


def read_matrix(trace_dir):
    with open(Path(trace_dir) / "trace_matrix.csv", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def gate_coverage(cfg):
    rows = read_matrix(cfg["artifacts"]["trace"])
    linked = sum(r["status"] != "uncovered" for r in rows)
    th = cfg["thresholds"]["coverage"]
    return gate("coverage", linked, linked / len(rows) if rows else 0.0, th,
                [cond("not_uncovered", linked, th, linked >= th)])


def gate_model(cfg):
    check = read_json(Path(cfg["artifacts"]["model"]) / "model_check.json")
    covered, total = check["state_requirements_covered"], check["state_requirements_total"]
    th = cfg["thresholds"]["state_requirements"]
    return gate("model", covered, covered / total if total else 0.0, th, [
        cond("model_check_passed", int(check["passed"]), 1, check["passed"]),
        cond("state_requirements_cited", covered, th, covered >= th),
    ])


def gate_scenarios(cfg, out):
    th, art = cfg["thresholds"], cfg["artifacts"]
    open_loop = run_scenarios.run_all(art["codegen"], cfg["scenarios"])
    write_json(Path(out) / "scenario_report.json", open_loop)
    closed = run_closed_loop.run_all(art["codegen"], art["plant"], cfg["plant_scenarios"])
    write_json(Path(out) / "closed_loop_report.json", closed)
    closed_nominal = any(r["scenario_id"] == "nominal" and r["passed"] for r in closed["results"])
    return gate("scenarios", open_loop["passed_count"],
                open_loop["passed_count"] / open_loop["total"] if open_loop["total"] else 0.0,
                th["open_loop_passed"], [
        cond("open_loop_passed", open_loop["passed_count"], th["open_loop_passed"],
             open_loop["passed_count"] >= th["open_loop_passed"]),
        cond("open_loop_nominal", int(open_loop["nominal_passed"]), 1, open_loop["nominal_passed"]),
        cond("closed_loop_passed", closed["passed_count"], th["closed_loop_passed"],
             closed["passed_count"] >= th["closed_loop_passed"]),
        cond("closed_loop_nominal", int(closed_nominal), 1, closed_nominal),
        cond("faulty_detected", int(closed["faulty_detected"]), 1, closed["faulty_detected"]),
    ])


def untraced_functions(codegen_dir):
    """생성 코드의 함수와 메서드 가운데 독스트링 첫 줄이 '@trace SRS-' 로 시작하지 않는 것."""
    missing = []
    for path in sorted(Path(codegen_dir).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node) or ""
                if not doc.splitlines() or not doc.splitlines()[0].startswith("@trace SRS-"):
                    missing.append(f"{path.name}:{node.name}")
    return missing


def gate_traceability(cfg):
    th, art = cfg["thresholds"], cfg["artifacts"]
    test_rows = [r for r in read_matrix(art["trace"]) if r["verify_method"] == "test"]
    linked = sum(bool(r["test_ids"]) for r in test_rows)
    missing = untraced_functions(art["codegen"])
    coverage = read_json(Path(art["tests"]) / "test_manifest.json")["transition_coverage"]
    return gate("traceability", linked, coverage, th["test_requirements"], [
        cond("test_requirements_linked", linked, th["test_requirements"],
             linked >= th["test_requirements"] and linked == len(test_rows)),
        cond("untraced_functions", len(missing), th["untraced_functions"], len(missing) <= th["untraced_functions"]),
        cond("transition_coverage", coverage, th["transition_coverage"], coverage >= th["transition_coverage"]),
    ])


def _pair(item, keys):
    """정답표 항목을 값 둘의 튜플로. 사전({키: 값})과 목록([값, 값]) 둘 다 받는다."""
    if isinstance(item, dict):
        return tuple(str(item[k]) for k in keys)
    return tuple(str(v) for v in item)[:2]


def challenge_detection(report, key):
    """(검출 수, 심은 문제 수, 오탐 수, 못 찾은 것, 오탐 목록)."""
    want_conf = {frozenset(_pair(c, ("req_a", "req_b"))) for c in key.get("conflicts", [])}
    want_unref = {str(u["id"] if isinstance(u, dict) else u) for u in key.get("unrefined", [])}
    want_mism = {_pair(m, ("message_id", "field")) for m in key.get("interface_mismatches", [])}
    got_conf = {frozenset((c["req_a"], c["req_b"])) for c in report["conflicts"]}
    got_unref = set(report["unrefined_requirements"])
    got_mism = {(m["message_id"], m["field"]) for m in report["interface_mismatches"]}
    detected = len(want_conf & got_conf) + len(want_unref & got_unref) + len(want_mism & got_mism)
    missed = ([" / ".join(sorted(c)) for c in want_conf - got_conf] + sorted(want_unref - got_unref)
              + [".".join(m) for m in sorted(want_mism - got_mism)])
    extra = ([" / ".join(sorted(c)) for c in got_conf - want_conf] + sorted(got_unref - want_unref)
             + [".".join(m) for m in sorted(got_mism - want_mism)])
    return detected, len(want_conf) + len(want_unref) + len(want_mism), len(extra), missed, extra


def gate_challenge(cfg):
    th = cfg["thresholds"]
    report = read_json(Path(cfg["artifacts"]["trace"]) / "trace_report.json")
    detected, total, false_pos, missed, extra = challenge_detection(report, read_json(cfg["answer_key"]))
    result = gate("challenge_detection", detected, detected / total if total else 0.0, th["challenge_detected"], [
        cond("detected", detected, th["challenge_detected"], detected >= th["challenge_detected"]),
        cond("false_positives", false_pos, th["challenge_false_positives"],
             false_pos <= th["challenge_false_positives"]),
    ])
    result["missed"], result["false_positive_items"] = missed, extra
    return result


def run_gates(cfg, out):
    gates = [gate_retrieval(cfg, out), gate_coverage(cfg), gate_model(cfg), gate_scenarios(cfg, out),
             gate_traceability(cfg)]
    if cfg.get("answer_key"):
        gates.append(gate_challenge(cfg))
    return {"config": cfg["name"], "gates": gates, "passed": all(g["passed"] for g in gates)}


# ---------------------------------------------------------------- 변형 명세 실행
def code_changed(ccfg):
    """기본 eval 실행 뒤 코드가 바뀌었는지. 커밋하지 않은 변경이 있거나 기본 실행의 commit 과 코드 폴더가 다르면 True."""
    dirs = ccfg["code_dirs"]
    if git("status", "--porcelain", "--untracked-files=all", "--", *dirs):
        return True
    base = Path(ccfg["base_run"]) / "eval_run.json"
    if base.exists():
        commit = read_json(base).get("code_commit")
        if commit and git("diff", "--name-only", commit, "HEAD", "--", *dirs):
            return True
    return False


def _items(report):
    return {
        "conflicts": sorted(" / ".join(sorted((c["req_a"], c["req_b"]))) + f" ({c['parameter']})"
                            for c in report["conflicts"]),
        "unrefined_requirements": sorted(report["unrefined_requirements"]),
        "interface_mismatches": sorted(f"{m['message_id']}.{m['field']}" for m in report["interface_mismatches"]),
    }


def run_challenge(cfg, out, patch_dir):
    ccfg, out, patch_dir = cfg["challenge"], Path(out), Path(patch_dir)
    if not patch_dir.is_dir():
        raise FileNotFoundError(f"변형 폴더가 없다: {patch_dir}")
    changed = code_changed(ccfg)
    # 1. 변형 폴더의 파일로 덮어쓴 명세 사본
    patched = out / "spec_pkg"
    if patched.exists():
        shutil.rmtree(patched)
    shutil.copytree(ccfg["spec_pkg"], patched)
    patched_files = sorted(p.name for p in patch_dir.iterdir() if p.is_file())
    for name in patched_files:
        shutil.copyfile(patch_dir / name, patched / name)
    # 2. 구조화, 색인, 추적 검사를 그대로 다시 실행한다 (--model 없이 명세 수준의 목록만)
    parse_report = spec_parse.parse_spec(patched.as_posix(), out / "spec")
    write_jsonl(out / "index" / "chunks.jsonl", spec_index.build_chunks(out / "spec"))
    challenge = trace_check.check(out / "spec", ccfg["arch"])
    write_json(out / "trace_report.json", challenge)
    base = trace_check.check(ccfg["base_spec"], ccfg["arch"])
    # 3. 기본 명세와 견주기
    base_items, new_items = _items(base), _items(challenge)
    base_text = {r["id"]: r["text"] for r in read_jsonl(Path(ccfg["base_spec"]) / "requirements.jsonl")}
    new_text = {r["id"]: r["text"] for r in read_jsonl(out / "spec" / "requirements.jsonl")}
    run = {
        "code_changed": changed,
        "base_check_summary": base["summary"],
        "challenge_check_summary": challenge["summary"],
        "summary_deltas": {k: challenge["summary"][k] - base["summary"][k] for k in base["summary"]},
        # 아래는 덧붙인 키
        "challenge": f"spec_patch:{patch_dir.as_posix()}",
        "patched_files": patched_files,
        "parse_passed": parse_report["passed"],
        "changed_requirements": sorted(k for k in set(base_text) | set(new_text)
                                       if base_text.get(k) != new_text.get(k)),
        "appeared": {k: [x for x in new_items[k] if x not in base_items[k]] for k in new_items},
        "disappeared": {k: [x for x in base_items[k] if x not in new_items[k]] for k in new_items},
    }
    write_json(out / "peer_challenge_run.json", run)
    return run


# ---------------------------------------------------------------- 명령
def main(argv=None):
    ap = argparse.ArgumentParser(description="평가 게이트 계산, 변형 명세 실행")
    ap.add_argument("--config", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--challenge", help="spec_patch:<변형 폴더>")
    args = ap.parse_args(argv)
    with open(args.config, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    run = record_run(args.output, cfg["name"])        # 평가 자료를 읽기 전에 commit 을 적는다
    print(f"code_commit={run['code_commit'][:12]} worktree_dirty={run['worktree_dirty']}")

    if args.challenge:
        kind, _, folder = args.challenge.partition(":")
        if kind != "spec_patch" or not folder:
            print("[Fail] --challenge 는 spec_patch:<변형 폴더> 꼴이다")
            return 2
        try:
            result = run_challenge(cfg, args.output, folder)
        except FileNotFoundError as exc:
            print(f"[Fail] {exc}")
            return 2
        print(f"code_changed={result['code_changed']} changed_requirements={', '.join(result['changed_requirements'])}")
        for key in ("conflicts", "unrefined_requirements", "interface_mismatches"):
            print(f"{key}: {result['base_check_summary'][_SUMMARY_KEY[key]]} -> "
                  f"{result['challenge_check_summary'][_SUMMARY_KEY[key]]}"
                  f"  새로 드러남 {result['appeared'][key] or '없음'}  사라짐 {result['disappeared'][key] or '없음'}")
        return 0 if not result["code_changed"] else 1

    missing = [str(p) for p in (cfg["queries"], cfg["scenarios"], cfg["plant_scenarios"], cfg.get("answer_key"))
               if p and not Path(p).exists()]
    if missing:
        print(f"[Fail] 평가 자료가 없다: {', '.join(missing)}")
        return 2
    metrics = run_gates(cfg, args.output)
    write_json(Path(args.output) / "eval_metrics.json", metrics)
    for g in metrics["gates"]:
        detail = " ".join(f"{c['name']}={c['count']}/{c['threshold']}" for c in g["conditions"])
        print(f"[{'Pass' if g['passed'] else 'Fail'}] {g['name']}: {detail}")
    print(f"gates={len(metrics['gates'])} passed={metrics['passed']}")
    return 0 if metrics["passed"] else 1


_SUMMARY_KEY = {"conflicts": "conflicts", "unrefined_requirements": "unrefined",
                "interface_mismatches": "interface_mismatches"}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
