"""Benchmark find_commanders against the previous single-search path.

Before: search_cards(type_line="Legendary Creature", color_identity=...,
query=strategy) — the measured failure mode.
After: find_commanders(strategy=..., color_identity=...).

Usage:
    python scripts/bench_find_commanders.py --label strategy
    python scripts/bench_find_commanders.py --validate
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mtg import mcp_server
from mtg.shared import db_path

DATA = os.path.join("benchmarks", "strategy_commanders.json")
RESULTS_DIR = os.path.join("benchmarks", "results")


def load_queries(path=DATA):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["queries"]


def _front(name):
    return str(name).split(" // ")[0]


def _rows(payload):
    if isinstance(payload, str):
        payload = json.loads(payload)
    if isinstance(payload, dict):
        return list(payload.get("results") or [])
    return list(payload or [])


def before(strategy, color_identity, limit=8):
    payload = mcp_server.search_cards(
        type_line="Legendary Creature",
        color_identity=color_identity,
        color_identity_rule="within",
        query=strategy,
        format="commander",
        limit=limit,
        compact=True,
    )
    return [_front(row["name"]) for row in _rows(payload)]


def after(strategy, color_identity, limit=8):
    started = time.perf_counter()
    payload = mcp_server.find_commanders(
        strategy=strategy,
        color_identity=color_identity,
        color_identity_rule="within",
        limit=limit,
        legal_only=True,
        compact=True,
    )
    elapsed = time.perf_counter() - started
    return [_front(row["name"]) for row in payload.get("results") or []], elapsed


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
    rr = 0.0
    for rank, name in enumerate(retrieved, start=1):
        if _front(name) in expected_set:
            rr = 1.0 / rank
            break
    return recall, rr, hits


def summarize(rows):
    return {
        "queries": len(rows),
        "recall_at_8": round(sum(row["recall"] for row in rows) / len(rows), 4),
        "mrr": round(sum(row["rr"] for row in rows) / len(rows), 4),
        "avg_latency_ms": round(
            sum(row["latency_ms"] for row in rows) / len(rows), 1
        ),
    }


def validate(queries):
    import sqlite3

    db = sqlite3.connect(db_path("AllPrintings.sqlite"))
    db.row_factory = sqlite3.Row
    missing = []
    for query in queries:
        allowed = set(query["color_identity"])
        for name in query["expected"]:
            row = db.execute(
                """SELECT name, colorIdentity FROM cards
                   WHERE name = ? AND language = 'English'
                     AND (side IS NULL OR side = 'a') LIMIT 1""",
                (name,),
            ).fetchone()
            if row is None:
                row = db.execute(
                    """SELECT name, colorIdentity FROM cards
                       WHERE name LIKE ? AND language = 'English'
                         AND (side IS NULL OR side = 'a') LIMIT 1""",
                    (name + " // %",),
                ).fetchone()
            if row is None:
                missing.append((query["id"], name, "missing"))
                continue
            identity = {
                char for char in str(row["colorIdentity"] or "")
                if char in "WUBRG"
            }
            if not identity <= allowed:
                missing.append((query["id"], name, f"identity {row['colorIdentity']}"))
    db.close()
    if missing:
        for item in missing:
            print("INVALID", item)
        return False
    print(f"Validated {sum(len(q['expected']) for q in queries)} expected names.")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default=DATA)
    parser.add_argument("--label", default="")
    parser.add_argument("--validate", action="store_true")
    args = parser.parse_args()

    queries = load_queries(args.data)
    if args.validate:
        raise SystemExit(0 if validate(queries) else 1)

    rows = []
    for query in queries:
        expected = query["expected"]
        before_names = before(query["strategy"], query["color_identity"])
        after_names, elapsed = after(query["strategy"], query["color_identity"])
        b_recall, b_rr, b_hits = score(before_names, expected)
        a_recall, a_rr, a_hits = score(after_names, expected)
        row = {
            "id": query["id"],
            "strategy": query["strategy"],
            "color_identity": query["color_identity"],
            "expected": expected,
            "before": before_names,
            "after": after_names,
            "before_recall": round(b_recall, 4),
            "before_rr": round(b_rr, 4),
            "after_recall": round(a_recall, 4),
            "after_rr": round(a_rr, 4),
            "after_hits": a_hits,
            "latency_ms": round(elapsed * 1000, 1),
        }
        rows.append(row)
        print(
            f"{row['id']} {row['strategy']:12} {row['color_identity']:4} "
            f"before R={b_recall:.2f} RR={b_rr:.2f} | "
            f"after R={a_recall:.2f} RR={a_rr:.2f} | {row['latency_ms']:.0f} ms"
        )
        print(f"   before: {', '.join(before_names[:8])}")
        print(f"   after : {', '.join(after_names[:8])}")

    before_rows = [
        {"recall": row["before_recall"], "rr": row["before_rr"], "latency_ms": 0.0}
        for row in rows
    ]
    after_rows = [
        {"recall": row["after_recall"], "rr": row["after_rr"],
         "latency_ms": row["latency_ms"]}
        for row in rows
    ]
    summary = {
        "before": summarize(before_rows),
        "after": summarize(after_rows),
    }
    print("\n== Summary ==")
    print(
        f"before  R@8={summary['before']['recall_at_8']:.4f} "
        f"MRR={summary['before']['mrr']:.4f}"
    )
    print(
        f"after   R@8={summary['after']['recall_at_8']:.4f} "
        f"MRR={summary['after']['mrr']:.4f} "
        f"avg_latency={summary['after']['avg_latency_ms']:.0f} ms"
    )

    if args.label:
        os.makedirs(RESULTS_DIR, exist_ok=True)
        path = os.path.join(RESULTS_DIR, f"{args.label}.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(
                {"label": args.label, "summary": summary, "queries": rows},
                handle,
                indent=2,
                ensure_ascii=False,
            )
            handle.write("\n")
        print(f"Saved {path}")


if __name__ == "__main__":
    main()
