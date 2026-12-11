"""avspec 단계가 함께 쓰는 파일 입출력. 출력은 다시 실행해도 바이트가 같도록 쓴다."""
import json
from pathlib import Path


def read_jsonl(path):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


def read_conflict_decisions(report_path):
    """docs/REPORT.md 의 충돌 해소 기록 표에서 (충돌 쌍, 채택 요구사항, 채택 값) 목록을 읽는다.

    표의 머리 행에서 '채택 요구사항', '채택 값' 열을 찾고, '충돌 쌍' 열이 있으면 함께 읽는다.
    파일이나 표가 없으면 빈 목록이다.
    """
    path = Path(report_path)
    if not path.exists():
        return []
    rows, header = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            header = None  # 표가 끝나면 다음 표의 머리 행을 다시 찾는다
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            if "채택 요구사항" in cells and "채택 값" in cells:
                header = cells
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        row = dict(zip(header, cells))
        pair = [p.strip() for p in row.get("충돌 쌍", "").split("/") if p.strip()]
        rows.append({"pair": pair, "adopted": row["채택 요구사항"], "value": float(row["채택 값"])})
    for r in rows:
        if r["value"] == int(r["value"]):
            r["value"] = int(r["value"])
    return rows
