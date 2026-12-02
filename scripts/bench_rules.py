"""Benchmark the local rules/glossary tools.

Usage:
    python scripts/bench_rules.py --label rules
    python scripts/bench_rules.py --validate
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mtg import rules_store

DATA = os.path.join("benchmarks", "rules_questions.json")
RESULTS_DIR = os.path.join("benchmarks", "results")


def load_questions(path=DATA):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["questions"]


def score(retrieved, expected):
    if any(name in expected for name in retrieved):
        recall = 1.0
    else:
        recall = 0.0
    rr = 0.0
    for rank, name in enumerate(retrieved, start=1):
        if name in expected:
            rr = 1.0 / rank
            break
    return recall, rr


def validate(questions):
    bad = []
    for question in questions:
        if not rules_store.get_rule(question["expected"][0]).get("found"):
            bad.append((question["id"], question["expected"][0]))
    if bad:
        for item in bad:
            print("INVALID", item)
        return False
    print(f"Validated {len(questions)} expected rules.")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default=DATA)
    parser.add_argument("--label", default="")
    parser.add_argument("--validate", action="store_true")
    args = parser.parse_args()

    questions = load_questions(args.data)
    if args.validate:
        raise SystemExit(0 if validate(questions) else 1)

    rows = []
    for question in questions:
        result = rules_store.search_rules(question["question"], limit=5)
        retrieved = [item["number"] for item in result["results"]]
        recall, rr = score(retrieved, question["expected"])
        exact = bool(rules_store.get_rule(question["expected"][0]).get("found"))
        row = {
            "id": question["id"],
            "question": question["question"],
            "expected": question["expected"],
            "retrieved": retrieved,
            "recall_at_5": recall,
            "rr": round(rr, 4),
            "exact_hit": exact,
        }
        rows.append(row)
        print(
            f"{question['id']} R@5={recall:.0f} RR={rr:.2f} "
            f"exact={exact} | {question['question']} | {retrieved}"
        )

    summary = {
        "questions": len(rows),
        "recall_at_5": round(sum(row["recall_at_5"] for row in rows) / len(rows), 4),
        "mrr": round(sum(row["rr"] for row in rows) / len(rows), 4),
        "exact_hit_rate": round(
            sum(1 for row in rows if row["exact_hit"]) / len(rows), 4
        ),
    }
    print("\n== Summary ==")
    print(
        f"search_rules R@5={summary['recall_at_5']:.4f} "
        f"MRR={summary['mrr']:.4f} | get_rule exact={summary['exact_hit_rate']:.4f}"
    )
    if args.label:
        os.makedirs(RESULTS_DIR, exist_ok=True)
        path = os.path.join(RESULTS_DIR, f"{args.label}.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"label": args.label, "summary": summary, "questions": rows},
                      handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        print(f"Saved {path}")


if __name__ == "__main__":
    main()
