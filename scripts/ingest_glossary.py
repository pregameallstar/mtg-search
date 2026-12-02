"""Ingest the official keyword glossary into the local rules database.

Usage:
    python scripts/ingest_glossary.py
    python scripts/ingest_glossary.py --dry-run
    python scripts/ingest_glossary.py --force
    python scripts/ingest_glossary.py --source-url /path/to/glossary.html
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from mtg import rules_store

GLOSSARY_PAGE = "https://magic.wizards.com/en/keyword-glossary"
MANIFEST = os.path.join(REPO_ROOT, "glossary_manifest.json")
UA = "mtg-search-rules/1.0"


def fetch(url: str, timeout: int = 60) -> bytes:
    if url.startswith("file://"):
        with open(url[7:], "rb") as handle:
            return handle.read()
    if os.path.isfile(url):
        with open(url, "rb") as handle:
            return handle.read()
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


class _GlossaryParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.category = ""
        self.term = None
        self._tag = None
        self._buf: list[str] = []
        self.entries: list[dict] = []
        self._definition: list[str] = []

    def _commit(self):
        if not self.term:
            return
        definition = re.sub(r"\s+", " ", " ".join(self._definition)).strip()
        definition = re.sub(r"\s*Back to the Top\s*$", "", definition).strip()
        if definition:
            self.entries.append({
                "term": self.term,
                "definition": definition,
                "category": self.category,
            })
        self.term = None
        self._definition = []

    def handle_starttag(self, tag, attrs):
        if tag in ("h2", "h3", "p"):
            self._tag = tag
            self._buf = []
            if tag in ("h2", "h3"):
                self._commit()

    def handle_endtag(self, tag):
        if tag != self._tag:
            return
        text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        if tag == "h2" and text:
            self.category = text
        elif tag == "h3" and text:
            self._commit()
            self.term = text.strip()
        elif tag == "p" and text and self.term:
            self._definition.append(text)
        self._tag = None
        self._buf = []

    def handle_data(self, data):
        if self._tag:
            self._buf.append(data)

    def close(self):
        super().close()
        self._commit()


def parse_glossary(html: str, min_entries: int = 50) -> list[dict]:
    if "glossary" not in html.lower():
        raise ValueError("Page does not look like the keyword glossary.")
    parser = _GlossaryParser()
    parser.feed(html)
    parser.close()
    # Later full-glossary entries win over the "Terms For New Players" subset.
    dedup: dict[str, dict] = {}
    for entry in parser.entries:
        dedup[entry["term"].lower()] = entry
    entries = list(dedup.values())
    if len(entries) < min_entries:
        raise ValueError(f"Only parsed {len(entries)} glossary entries.")
    return entries


def _create(conn, table: str, fts: str):
    conn.execute(f"DROP TABLE IF EXISTS {fts}")
    conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.execute(
        f"""CREATE TABLE {table} (
            term TEXT PRIMARY KEY, definition TEXT NOT NULL, category TEXT
        )"""
    )
    conn.execute(
        f"CREATE VIRTUAL TABLE {fts} USING fts5(term, definition, category, tokenize='porter')"
    )


def _meta_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS glossary_meta (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            version TEXT, source_url TEXT, sha256 TEXT,
            fetched_at TEXT, entry_count INTEGER
        )"""
    )


def _current(conn):
    try:
        return conn.execute("SELECT * FROM glossary_meta WHERE id = 1").fetchone()
    except sqlite3.Error:
        return None


def _count(conn):
    try:
        return conn.execute("SELECT COUNT(*) FROM glossary").fetchone()[0]
    except sqlite3.Error:
        return 0


def store_glossary(db_path: str, entries: list[dict], meta: dict,
                   *, force: bool = False) -> bool:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        _meta_table(conn)
        current = _current(conn)
        current_count = _count(conn)
        if current and current["sha256"] == meta["sha256"] and not force:
            print("No change (sha256 identical); use --force to re-ingest.")
            return False
        if current_count and len(entries) < int(current_count * 0.95):
            raise SystemExit(
                f"Refusing shrink: parsed {len(entries)} glossary entries, "
                f"current {current_count} (<95%)."
            )
        if os.path.isfile(db_path):
            shutil.copy2(db_path, db_path + ".bak")

        conn.execute("BEGIN IMMEDIATE")
        _create(conn, "glossary_new", "glossary_fts_new")
        conn.executemany(
            "INSERT INTO glossary_new (term, definition, category) VALUES (?, ?, ?)",
            [(e["term"], e["definition"], e["category"]) for e in entries],
        )
        conn.execute(
            "INSERT INTO glossary_fts_new (rowid, term, definition, category) "
            "SELECT rowid, term, definition, category FROM glossary_new"
        )
        conn.execute("DROP TABLE IF EXISTS glossary_fts")
        conn.execute("ALTER TABLE glossary_fts_new RENAME TO glossary_fts")
        conn.execute("DROP TABLE IF EXISTS glossary")
        conn.execute("ALTER TABLE glossary_new RENAME TO glossary")
        conn.execute(
            """INSERT OR REPLACE INTO glossary_meta
               (id, version, source_url, sha256, fetched_at, entry_count)
               VALUES (1, ?, ?, ?, ?, ?)""",
            (
                meta["version"], meta["source_url"], meta["sha256"],
                meta["fetched_at"], len(entries),
            ),
        )
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-url", default=GLOSSARY_PAGE)
    parser.add_argument("--db", default=rules_store.db_file())
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    raw = fetch(args.source_url)
    html = raw.decode("utf-8", "replace")
    entries = parse_glossary(html)
    sha = hashlib.sha256(raw).hexdigest()
    meta = {
        "version": sha[:12],
        "source_url": args.source_url,
        "sha256": sha,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }
    print(f"Parsed {len(entries)} glossary entries from {args.source_url}")
    if args.dry_run:
        return
    changed = store_glossary(args.db, entries, meta, force=args.force)
    manifest = {
        "version": meta["version"],
        "source_url": args.source_url,
        "sha256": sha,
        "fetched_at": meta["fetched_at"],
        "entry_count": len(entries),
        "changed": changed,
    }
    with open(MANIFEST, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2)
        handle.write("\n")
    print(f"Wrote {MANIFEST}")


if __name__ == "__main__":
    main()
