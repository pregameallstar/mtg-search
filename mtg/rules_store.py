"""Read-only access to the local rules and glossary SQLite database.

The database is built by ``scripts/ingest_rules.py`` and
``scripts/ingest_glossary.py``. It is deliberately kept out of git: rules text
is copyrighted and stays local.

Tables:
    rules(number, parent, section, text, source)
    rules_fts (FTS5 over number/section/text)
    rules_meta(version, effective_date, source_url, sha256, fetched_at, rule_count)
    glossary(term, definition, category)
    glossary_fts (FTS5 over term/definition/category)
    glossary_meta(version, source_url, sha256, fetched_at, entry_count)
"""

from __future__ import annotations

import os
import re
import sqlite3

RULES_DB = os.environ.get("MTG_RULES_DB", "rules.sqlite")


def db_file() -> str:
    """Resolve the rules database path, including directory bind mounts."""
    from mtg.shared import db_path

    return db_path(RULES_DB)


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_file())
    conn.row_factory = sqlite3.Row
    return conn


def available() -> bool:
    if not os.path.isfile(db_file()):
        return False
    try:
        conn = connect()
        try:
            conn.execute("SELECT 1 FROM rules LIMIT 1").fetchone()
            return True
        finally:
            conn.close()
    except sqlite3.Error:
        return False


_STOPWORDS = {
    "a", "about", "after", "all", "also", "an", "and", "any", "are", "as",
    "at", "be", "been", "before", "but", "by", "can", "could", "did", "do",
    "does", "during", "each", "for", "from", "had", "has", "have", "how",
    "i", "if", "in", "into", "is", "it", "its", "many", "may", "me", "more",
    "most", "my", "no", "not", "of", "on", "one", "or", "our", "per", "should",
    "so", "some", "than", "that", "the", "their", "then", "there", "these",
    "they", "this", "to", "two", "under", "was", "we", "were", "what", "when",
    "where", "which", "who", "why", "will", "with", "would", "you", "your",
}


def _fts_tokens(query: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9]+", str(query or "").lower())
    seen = []
    for token in tokens:
        if len(token) < 2 or token in _STOPWORDS:
            continue
        if token not in seen:
            seen.append(token)
    return seen[:16]


def _fts_query(query: str) -> str:
    """Turn free text into a safe FTS5 OR query of quoted content tokens."""
    return " OR ".join(f'"{token}"' for token in _fts_tokens(query))


def _missing_rule_hint() -> str:
    return (
        "The local rules database is not installed. Run "
        "`python scripts/ingest_rules.py` (and `scripts/ingest_glossary.py`)."
    )


def search_rules(query: str, limit: int = 8, source: str = "",
                 number_prefix: str = "") -> dict:
    tokens = _fts_tokens(query)
    if not tokens:
        return {"count": 0, "results": [], "hint": "Enter a rules question."}
    if not available():
        return {"count": 0, "results": [], "hint": _missing_rule_hint()}

    where = []
    params: list[object] = []
    if source:
        where.append("r.source = ?")
        params.append(source)
    prefix = normalize_rule_number(number_prefix)
    if prefix:
        where.append("r.number LIKE ?")
        params.append(prefix + "%")
    tail = f" AND {' AND '.join(where)}" if where else ""
    cap = max(1, min(int(limit), 20))

    conn = connect()
    try:
        rows = []
        # Prefer a strict all-terms match; OR is the recall fallback.
        for fts in (
            " AND ".join(f'"{token}"' for token in tokens),
            " OR ".join(f'"{token}"' for token in tokens),
        ):
            rows = conn.execute(
                f"""
                SELECT r.number, r.section, r.text, r.source,
                       bm25(rules_fts) AS rank
                FROM rules_fts
                JOIN rules r ON r.rowid = rules_fts.rowid
                WHERE rules_fts MATCH ?{tail}
                ORDER BY rank
                LIMIT ?
                """,
                [fts, *params, cap],
            ).fetchall()
            if rows:
                break
    except sqlite3.Error as exc:
        return {"count": 0, "results": [], "hint": f"Rules query failed: {exc}"}
    finally:
        conn.close()

    results = [
        {
            "number": row["number"],
            "section": row["section"],
            "text": row["text"],
            "source": row["source"],
            "score": round(-float(row["rank"]), 4),
        }
        for row in rows
    ]
    if not results:
        return {
            "count": 0,
            "results": [],
            "hint": "No matching rules. Try fewer or different terms.",
        }
    return {"count": len(results), "results": results}


def normalize_rule_number(number: str) -> str:
    """Accept "CR 702.21a", "Rule 702.21a", or "702.21a." as 702.21a."""
    value = str(number or "").strip()
    match = re.match(
        r"^(?:(?:CR|rule)\s*)?(\d{3}(?:\.\d+[a-z]?)?)\s*\.?$", value, re.I
    )
    return match.group(1) if match else value


def get_rule(number: str) -> dict:
    number = normalize_rule_number(number)
    if not available():
        return {"found": False, "requested": number, "hint": _missing_rule_hint()}
    conn = connect()
    try:
        row = conn.execute(
            "SELECT number, parent, section, text, source FROM rules WHERE number = ?",
            (number,),
        ).fetchone()
        if row is None:
            suggestions = [
                item["number"]
                for item in conn.execute(
                    "SELECT number FROM rules WHERE number LIKE ? ORDER BY number LIMIT 5",
                    (f"{number}%",),
                )
            ]
            return {
                "found": False,
                "requested": number,
                "hint": "No rule with that exact number.",
                "suggestions": suggestions,
            }
        subrules = conn.execute(
            "SELECT number, text FROM rules WHERE parent = ? ORDER BY number",
            (number,),
        ).fetchall()
    finally:
        conn.close()
    return {
        "found": True,
        "number": row["number"],
        "parent": row["parent"],
        "section": row["section"],
        "source": row["source"],
        "text": row["text"],
        "subrules": [
            {"number": item["number"], "text": item["text"]} for item in subrules
        ],
    }


def rules_version() -> dict:
    if not available():
        return {
            "version": None,
            "effective_date": None,
            "source_url": None,
            "fetched_at": None,
            "rule_count": 0,
            "glossary_count": 0,
            "hint": _missing_rule_hint(),
        }
    conn = connect()
    try:
        meta = conn.execute("SELECT * FROM rules_meta WHERE id = 1").fetchone()
        glossary_count = 0
        try:
            glossary_count = conn.execute(
                "SELECT COUNT(*) FROM glossary"
            ).fetchone()[0]
        except sqlite3.Error:
            pass
    finally:
        conn.close()
    if meta is None:
        return {
            "version": None, "effective_date": None, "source_url": None,
            "fetched_at": None, "rule_count": 0,
            "glossary_count": glossary_count,
            "hint": _missing_rule_hint(),
        }
    return {
        "version": meta["version"],
        "effective_date": meta["effective_date"],
        "source_url": meta["source_url"],
        "fetched_at": meta["fetched_at"],
        "rule_count": meta["rule_count"],
        "glossary_count": glossary_count,
    }


def search_glossary(query: str, limit: int = 8) -> dict:
    fts = _fts_query(query)
    if not fts:
        return {"count": 0, "results": [], "hint": "Enter a term to look up."}
    if not available():
        return {"count": 0, "results": [], "hint": _missing_rule_hint()}
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT g.term, g.definition, g.category,
                   bm25(glossary_fts) AS rank
            FROM glossary_fts
            JOIN glossary g ON g.rowid = glossary_fts.rowid
            WHERE glossary_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (fts, max(1, min(int(limit), 20))),
        ).fetchall()
    except sqlite3.Error as exc:
        return {"count": 0, "results": [], "hint": f"Glossary query failed: {exc}"}
    finally:
        conn.close()
    results = [
        {
            "term": row["term"],
            "definition": row["definition"],
            "category": row["category"],
            "score": round(-float(row["rank"]), 4),
        }
        for row in rows
    ]
    if not results:
        return {
            "count": 0,
            "results": [],
            "hint": "No glossary entry matched. Try a shorter term.",
        }
    return {"count": len(results), "results": results}


def get_term(term: str) -> dict:
    if not available():
        return {"found": False, "requested": term, "hint": _missing_rule_hint()}
    conn = connect()
    try:
        row = conn.execute(
            "SELECT term, definition, category FROM glossary WHERE LOWER(term) = LOWER(?)",
            (term,),
        ).fetchone()
        if row is None:
            suggestions = [
                item["term"]
                for item in conn.execute(
                    "SELECT term FROM glossary WHERE LOWER(term) LIKE LOWER(?) "
                    "ORDER BY term LIMIT 5",
                    (f"{term}%",),
                )
            ]
            return {
                "found": False,
                "requested": term,
                "hint": "No exact glossary term.",
                "suggestions": suggestions,
            }
    except sqlite3.Error:
        # The rules DB may have been built by ingest_rules.py alone; the
        # glossary table then does not exist yet. Return the install hint
        # instead of leaking a raw OperationalError through MCP.
        return {"found": False, "requested": term, "hint": _missing_rule_hint()}
    finally:
        conn.close()
    return {
        "found": True,
        "term": row["term"],
        "definition": row["definition"],
        "category": row["category"],
    }
