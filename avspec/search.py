"""요구사항 2. TF-IDF 코사인 유사도 검색 베이스라인. 외부 서비스를 호출하지 않는다.

python -m avspec.search --index outputs/index --queries data/queries_dev.jsonl --top-k 5 --output outputs/search_dev
"""
import argparse
import re
import sys
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from avspec.common import read_jsonl, write_json, write_jsonl

_WORD = re.compile(r"[A-Za-z0-9_]+(?:-[0-9]+)?|[가-힣]+")


def tokenize(text):
    """낱말과 한글 2글자 조각을 함께 낸다.

    한국어는 조사가 붙어 '주기와'와 '주기'가 다른 낱말이 되므로, 한글 낱말은 2글자 조각도 더해
    조사가 달라도 겹치게 한다. accel_z 나 SRS-014 같은 식별자는 쪼개지 않는다.
    """
    tokens = []
    for word in _WORD.findall(text.lower()):
        tokens.append(word)
        if "가" <= word[0] <= "힣" and len(word) > 2:
            tokens.extend(word[i:i + 2] for i in range(len(word) - 1))
    return tokens


class TfidfIndex:
    """chunks.jsonl 로 만든 TF-IDF 색인. 생성 단계(avagent)도 근거 검색에 같은 색인을 쓴다."""

    def __init__(self, chunks):
        self.chunks = chunks
        self.vectorizer = TfidfVectorizer(tokenizer=tokenize, token_pattern=None, lowercase=False, sublinear_tf=True)
        self.matrix = self.vectorizer.fit_transform(c["text"] for c in chunks)

    @classmethod
    def load(cls, index_dir):
        return cls(read_jsonl(Path(index_dir) / "chunks.jsonl"))

    def search(self, query, top_k=5, kinds=None):
        """점수 내림차순, 같은 점수는 chunk_id 순으로 상위 top_k 를 돌려준다. kinds 를 주면 그 종류만 본다."""
        scores = linear_kernel(self.vectorizer.transform([query]), self.matrix)[0]
        pool = [i for i in range(len(self.chunks)) if kinds is None or self.chunks[i]["kind"] in kinds]
        order = sorted(pool, key=lambda i: (-round(float(scores[i]), 6), self.chunks[i]["chunk_id"]))
        return [
            {"rank": rank, "chunk_id": self.chunks[i]["chunk_id"], "ref_id": self.chunks[i]["ref_id"],
             "kind": self.chunks[i]["kind"], "score": round(float(scores[i]), 6)}
            for rank, i in enumerate(order[:top_k], start=1)
        ]


def run_search(index_dir, queries_path, top_k):
    """질의 파일을 검색해 (질의별 결과 목록, 지표)를 돌려준다."""
    index = TfidfIndex.load(index_dir)
    results, failures, hits = [], [], 0
    queries = read_jsonl(queries_path)
    for q in queries:
        found = index.search(q["query"], top_k)
        gold = q.get("gold_ids") or []
        hit = bool(set(gold) & {r["ref_id"] for r in found})
        hits += hit
        results.append({"query_id": q["query_id"], "query": q["query"], "gold_ids": gold, "hit": hit, "results": found})
        if not hit:
            failures.append({
                "query_id": q["query_id"], "gold_ids": gold,
                "retrieved_ids": [r["chunk_id"] for r in found],
            })
    metrics = {
        "k": top_k, "queries": len(queries), "hits": hits,
        "recall_at_k": hits / len(queries) if queries else 0.0, "failures": failures,
    }
    return results, metrics


def main(argv=None):
    ap = argparse.ArgumentParser(description="TF-IDF 검색과 적중 지표")
    ap.add_argument("--index", required=True, help="색인 폴더 (예 outputs/index)")
    ap.add_argument("--queries", required=True, help="질의 파일 (예 data/queries_dev.jsonl)")
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--output", required=True, help="출력 폴더 (예 outputs/search_dev)")
    args = ap.parse_args(argv)
    results, metrics = run_search(args.index, args.queries, args.top_k)
    write_jsonl(Path(args.output) / "retrieval_results.jsonl", results)
    write_json(Path(args.output) / "retrieval_metrics.json", metrics)
    print(f"queries={metrics['queries']} hits={metrics['hits']} recall_at_{metrics['k']}={metrics['recall_at_k']}")
    for f in metrics["failures"]:
        print(f"  miss {f['query_id']} gold={f['gold_ids']} got={f['retrieved_ids']}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
