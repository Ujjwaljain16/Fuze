#!/usr/bin/env python3
"""
BM25 baseline on the same BEIR corpora and with the same metrics as scripts/eval_retrieval.py.

No database or embeddings: it ranks every document with Okapi BM25 (rank_bm25, default k1=1.5, b=0.75)
over the title and text, tokenized as lowercase letters and digits. --long-docs builds the same synthetic
long-document corpus as eval_retrieval.py (same function, same seed), so the numbers compare directly.

Usage (from backend/, after `pip install -r ../requirements-dev.txt`):
    python scripts/eval_bm25.py --data-dir /path/to/scifact
    python scripts/eval_bm25.py --data-dir /path/to/scifact --long-docs 8
"""

import argparse
import json
import os
import re
import statistics
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eval_retrieval import make_long_docs, mrr_at_k, ndcg_at_k, read_jsonl, read_qrels, recall_at_k  # noqa: E402

TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text):
    return TOKEN.findall(text.lower())


def main():
    from rank_bm25 import BM25Okapi

    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--max-queries", type=int, default=0)
    ap.add_argument("--out-dir", default=os.path.join(backend_dir, "eval", "results"))
    ap.add_argument("--long-docs", type=int, default=0,
                    help="bury each document among N unrelated abstracts (0 = original corpus)")
    ap.add_argument("--long-docs-distractors", type=int, default=2000)
    args = ap.parse_args()

    corpus = read_jsonl(os.path.join(args.data_dir, "corpus.jsonl"))
    queries = {q["_id"]: q["text"] for q in read_jsonl(os.path.join(args.data_dir, "queries.jsonl"))}
    qrels = read_qrels(os.path.join(args.data_dir, "qrels", "test.tsv"))
    qids = [q for q in qrels if q in queries]
    if args.max_queries:
        qids = qids[:args.max_queries]
    variant = f"long{args.long_docs}" if args.long_docs else "orig"
    if args.long_docs:
        corpus = make_long_docs(corpus, qrels, args.long_docs, args.long_docs_distractors)

    ids = [d["_id"] for d in corpus]
    bm25 = BM25Okapi([tokenize(f"{d.get('title', '')} {d['text']}") for d in corpus])
    per_q = []
    for qid in qids:
        scores = bm25.get_scores(tokenize(queries[qid]))
        ranked = [ids[i] for i in sorted(range(len(ids)), key=lambda i: -scores[i])[:100]]
        rels = qrels[qid]
        per_q.append((ndcg_at_k(ranked, rels), recall_at_k(ranked, rels, 10),
                      recall_at_k(ranked, rels, 100), mrr_at_k(ranked, rels)))
    result = {
        "ndcg@10": statistics.mean(x[0] for x in per_q),
        "recall@10": statistics.mean(x[1] for x in per_q),
        "recall@100": statistics.mean(x[2] for x in per_q),
        "mrr@10": statistics.mean(x[3] for x in per_q),
    }
    print(f"bm25 ({variant}, {len(corpus)} documents, {len(qids)} queries) nDCG@10={result['ndcg@10']:.4f} "
          f"R@10={result['recall@10']:.4f} R@100={result['recall@100']:.4f} MRR@10={result['mrr@10']:.4f}")

    os.makedirs(args.out_dir, exist_ok=True)
    dataset = os.path.basename(os.path.normpath(args.data_dir))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = {
        "dataset": dataset, "variant": variant, "split": "test", "queries": len(qids), "documents": len(corpus),
        "method": "BM25Okapi (rank_bm25, k1=1.5, b=0.75), lowercase alphanumeric tokens over title and text",
        "generated_at": stamp, "results": {"bm25": result},
    }
    path = os.path.join(args.out_dir, f"{dataset}_{variant}_bm25_{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
