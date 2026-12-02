"""Audit saved deck card types against the canonical card table.

Deck JSON stores a per-deck copy of ``types``/``supertypes`` (and no
``subtypes``). The card database is deduplicated to one printing per card, so a
deck may reference a printing the database no longer keeps. This script reports
which deck rows disagree with the canonical card record, which rows reference a
dropped printing, and how many Equipment rows exist canonically vs. in the
stored type fields.

Usage:
    python scripts/audit_deck_types.py
    python scripts/audit_deck_types.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mtg.shared import db_path, DECKS_DIR


def _csv(value: str | None) -> set[str]:
    return {part.strip().lower() for part in str(value or "").split(",") if part.strip()}


def _load_decks(decks_dir: str):
    for fname in sorted(os.listdir(decks_dir)):
        if not fname.endswith(".json") or fname == "_tags.json":
            continue
        with open(os.path.join(decks_dir, fname), encoding="utf-8") as handle:
            deck = json.load(handle)
        if isinstance(deck, dict):
            yield deck


def _boards(deck: dict):
    yield "main", [c for c in deck.get("cards") or [] if isinstance(c, dict)]
    for name, cards in (deck.get("sections") or {}).items():
        if isinstance(cards, list):
            yield name, [c for c in cards if isinstance(c, dict)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=db_path("AllPrintings.sqlite"))
    parser.add_argument("--decks-dir", default=DECKS_DIR)
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    args = parser.parse_args()

    db = sqlite3.connect(args.db)
    db.row_factory = sqlite3.Row

    def canonical(name: str):
        row = db.execute(
            """SELECT name, type, types, subtypes, supertypes, setCode, number
               FROM cards
               WHERE name = ? AND language = 'English'
                 AND (side IS NULL OR side = 'a')
               LIMIT 1""",
            (name,),
        ).fetchone()
        if row:
            return row
        return db.execute(
            """SELECT name, type, types, subtypes, supertypes, setCode, number
               FROM cards
               WHERE name = ? AND language = 'English'
                 AND (side IS NULL OR side = 'a')
               LIMIT 1""",
            (name.split(" // ")[0],),
        ).fetchone()

    report = []
    totals = {
        "rows": 0,
        "stale_printings": 0,
        "types_mismatch": 0,
        "supertypes_mismatch": 0,
        "canonical_subtypes_missing": 0,
        "equipment_canonical": 0,
        "equipment_stored_types": 0,
        "unresolved": 0,
    }

    for deck in _load_decks(args.decks_dir):
        for board, cards in _boards(deck):
            if not cards:
                continue
            counts = {key: 0 for key in totals}
            for card in cards:
                counts["rows"] += 1
                row = canonical(str(card.get("name") or ""))
                if not row:
                    counts["unresolved"] += 1
                    continue
                if (row["setCode"], row["number"]) != (
                    card.get("setCode"), card.get("number")
                ):
                    counts["stale_printings"] += 1
                if _csv(card.get("types")) != _csv(row["types"]):
                    counts["types_mismatch"] += 1
                if _csv(card.get("supertypes")) != _csv(row["supertypes"]):
                    counts["supertypes_mismatch"] += 1
                if _csv(row["subtypes"]) and not _csv(card.get("subtypes")):
                    counts["canonical_subtypes_missing"] += 1
                if "equipment" in str(row["type"] or "").lower():
                    counts["equipment_canonical"] += 1
                if "equipment" in str(card.get("types") or "").lower():
                    counts["equipment_stored_types"] += 1
            entry = {
                "deck": deck.get("name", ""),
                "board": board,
                **counts,
            }
            report.append(entry)
            for key in totals:
                totals[key] += counts[key]

    if args.json:
        print(json.dumps({"boards": report, "totals": totals}, indent=2))
        return

    header = (
        f"{'deck':35} {'board':22} {'rows':>4} {'stale':>5} {'type':>4} "
        f"{'super':>5} {'sub*':>4} {'equip':>5} {'eq_stored':>9}"
    )
    print(header)
    for entry in report:
        print(
            f"{entry['deck'][:35]:35} {entry['board'][:22]:22} "
            f"{entry['rows']:4} {entry['stale_printings']:5} "
            f"{entry['types_mismatch']:4} {entry['supertypes_mismatch']:5} "
            f"{entry['canonical_subtypes_missing']:4} "
            f"{entry['equipment_canonical']:5} "
            f"{entry['equipment_stored_types']:9}"
        )
    print(
        "\nTotals: "
        + ", ".join(f"{key}={value}" for key, value in totals.items())
    )
    print("sub* = canonical subtypes absent from the deck row (deck schema omits subtypes)")
    db.close()


if __name__ == "__main__":
    main()
