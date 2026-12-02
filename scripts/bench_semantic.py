"""Run the Commander semantic-retrieval benchmark.

Usage:
    python scripts/bench_semantic.py --label baseline
    python scripts/bench_semantic.py --split heldout --label final
    python scripts/bench_semantic.py --validate

The benchmark data is `benchmarks/semantic_retrieval.json`. Each query is sent
through the same `semantic_search` path the MCP tools use (nearest matches,
legal/paper filter, compact=false so we can read names). Recall@k and MRR are
computed against the curated expected names.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mtg import embed, mcp_server
from mtg.shared import db_path

DATA = os.path.join("benchmarks", "semantic_retrieval.json")
RESULTS_DIR = os.path.join("benchmarks", "results")


def load_queries(path=DATA):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["queries"]


def _result_rows(result):
    if isinstance(result, dict):
        return result.get("results", [])
    return result or []


def run_query(query, limit=8):
    filters = dict(query.get("filters") or {})
    result = mcp_server.semantic_search(
        query["query"],
        limit=limit,
        compact=False,
        legal_only=True,
        min_score=0.0,
        color_identity_rule="within",
        **filters,
    )
    return [row["name"] for row in _result_rows(result)]


def _front(name):
    """Compare front-face names so DFC/reversible rows match their card."""
    return str(name).split(" // ")[0]


def score(retrieved, expected):
    expected_set = {_front(name) for name in expected}
    hits = []
    seen = set()
    for name in retrieved:
        front = _front(name)
        if front in expected_set and front not in seen:
            hits.append(front)
            seen.add(front)
    recall = len(hits) / len(expected_set) if expected_set else 0.0
    reciprocal_rank = 0.0
    for rank, name in enumerate(retrieved, start=1):
        if _front(name) in expected_set:
            reciprocal_rank = 1.0 / rank
            break
    return recall, reciprocal_rank, hits


def summarize(rows):
    if not rows:
        return {"queries": 0, "recall_at_8": 0.0, "mrr": 0.0}
    return {
        "queries": len(rows),
        "recall_at_8": round(sum(row["recall"] for row in rows) / len(rows), 4),
        "mrr": round(sum(row["rr"] for row in rows) / len(rows), 4),
    }


def validate(queries):
    import sqlite3

    db = sqlite3.connect(db_path("AllPrintings.sqlite"))
    db.row_factory = sqlite3.Row
    missing = []
    for query in queries:
        for name in query["expected"]:
            row = db.execute(
                """SELECT 1 FROM cards
                   WHERE name = ? AND language = 'English'
                     AND (side IS NULL OR side = 'a') LIMIT 1""",
                (name,),
            ).fetchone()
            if row is None:
                missing.append((query["id"], name))
    db.close()
    if missing:
        for query_id, name in missing:
            print(f"MISSING {query_id}: {name}")
        return False
    print(f"All expected cards resolve ({sum(len(q['expected']) for q in queries)} names).")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default=DATA)
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--split", choices=["all", "dev", "heldout"], default="all")
    parser.add_argument("--category", choices=["all", "mechanical", "concept"], default="all")
    parser.add_argument("--label", default="", help="Save results to benchmarks/results/<label>.json")
    parser.add_argument("--validate", action="store_true", help="Only check expected names exist")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    queries = load_queries(args.data)
    if args.validate:
        raise SystemExit(0 if validate(queries) else 1)
    if args.split != "all":
        queries = [query for query in queries if query["split"] == args.split]
    if args.category != "all":
        queries = [query for query in queries if query["category"] == args.category]

    rows = []
    for query in queries:
        retrieved = run_query(query, limit=args.limit)
        recall, reciprocal_rank, hits = score(retrieved, query["expected"])
        row = {
            "id": query["id"],
            "category": query["category"],
            "split": query["split"],
            "query": query["query"],
            "expected": query["expected"],
            "retrieved": retrieved,
            "hits": hits,
            "recall": round(recall, 4),
            "rr": round(reciprocal_rank, 4),
        }
        rows.append(row)
        if not args.quiet:
            marker = "HIT " if hits else "MISS"
            print(
                f"{marker} {row['id']:4} {row['split']:7} {row['category']:10} "
                f"R@{args.limit}={row['recall']:.2f} RR={row['rr']:.2f}  {row['query']}"
            )
            if not hits:
                print(f"      got: {', '.join(retrieved[:8])}")

    print("\n== Summary ==")
    for split in ("dev", "heldout", "all"):
        subset = [row for row in rows if split == "all" or row["split"] == split]
        if not subset:
            continue
        summary = summarize(subset)
        print(
            f"{split:8} queries={summary['queries']:2} "
            f"recall@{args.limit}={summary['recall_at_8']:.4f} "
            f"mrr={summary['mrr']:.4f}"
        )
    for category in ("mechanical", "concept"):
        subset = [row for row in rows if row["category"] == category]
        if not subset:
            continue
        summary = summarize(subset)
        print(
            f"{category:10} queries={summary['queries']:2} "
            f"recall@{args.limit}={summary['recall_at_8']:.4f} "
            f"mrr={summary['mrr']:.4f}"
        )

    if args.label:
        os.makedirs(RESULTS_DIR, exist_ok=True)
        path = os.path.join(RESULTS_DIR, f"{args.label}.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "label": args.label,
                    "model": embed.MODEL_NAME,
                    "doc_version": embed.DOC_VERSION,
                    "limit": args.limit,
                    "split": args.split,
                    "category": args.category,
                    "overall": summarize(rows),
                    "by_split": {
                        split: summarize([r for r in rows if r["split"] == split])
                        for split in ("dev", "heldout")
                    },
                    "by_category": {
                        category: summarize([r for r in rows if r["category"] == category])
                        for category in ("mechanical", "concept")
                    },
                    "queries": rows,
                },
                handle,
                indent=2,
                ensure_ascii=False,
            )
            handle.write("\n")
        print(f"\nSaved {path}")


if __name__ == "__main__":
    main()
