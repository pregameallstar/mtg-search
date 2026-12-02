"""Ingest the Comprehensive Rules into the local rules SQLite database.

Usage:
    python scripts/ingest_rules.py
    python scripts/ingest_rules.py --dry-run
    python scripts/ingest_rules.py --force
    python scripts/ingest_rules.py --source-url https://.../MagicCompRules%2020260925.txt
    python scripts/ingest_rules.py --source-url /path/to/local.txt

The rules website is scraped for the newest dated .txt link; no date is
hardcoded. The database is local-only (`rules.sqlite`) and gitignored.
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mtg import rules_store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES_PAGE = "https://magic.wizards.com/en/rules"
COMMANDER_PAGE = "https://magic.wizards.com/en/formats/commander"
MANIFEST = os.path.join(ROOT, "rules_manifest.json")
UA = "mtg-search-rules/1.0"

RULE_RE = re.compile(r"^(\d{3}\.\d+[a-z]?)(?:\.\s+|\s+)(.*)$")
SECTION_RE = re.compile(r"^(\d{1,2})\.\s+([A-Z].*)$")
# Numbered subsection headings ("101. The Magic Golden Rules", "114. Emblems")
# are boundaries, not continuation text for the previous rule.
HEADING_RE = re.compile(r"^\d{3}\.\s+[A-Z].*$")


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


def latest_rules_url(html: str) -> str:
    """Find the newest MagicCompRules YYYYMMDD .txt link on the rules page.

    Return the matched href rather than rebuilding a hardcoded path, so a
    Wizards URL-layout change does not break ingest while a valid link is
    still present.
    """
    normalized = html.replace("\\/", "/").replace("&amp;", "&")
    matches = list(re.finditer(
        r"https?://[^\"'<>\s]*?MagicCompRules(?:%20|\s)(\d{8})\.txt",
        normalized,
    ))
    if not matches:
        raise SystemExit("No dated MagicCompRules .txt link found on the rules page.")
    best = max(matches, key=lambda match: match.group(1))
    return best.group(0).replace(" ", "%20")


def source_sha256(cr_bytes: bytes, commander_bytes: bytes) -> str:
    """Hash both ingested sources so a Commander-page edit triggers re-ingest."""
    return hashlib.sha256(cr_bytes + b"\0" + commander_bytes).hexdigest()


def effective_date(text: str) -> str | None:
    match = re.search(
        r"effective as of ([A-Z][a-z]+ \d{1,2}, \d{4})", text
    )
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%B %d, %Y").date().isoformat()
    except ValueError:
        return None


def parse_rules(text: str, min_rules: int = 1000) -> list[dict]:
    """Parse numbered rules, parent links, sections, and continuation text."""
    if "Comprehensive Rules" not in text[:500]:
        raise ValueError("Header does not look like the Comprehensive Rules.")
    lines = [line.replace("\xa0", " ").strip() for line in text.splitlines()]
    rules: list[dict] = []
    section = ""
    current = None

    for line in lines:
        if not line:
            continue
        if rules and line.lower() == "glossary":
            break
        section_match = SECTION_RE.match(line)
        if section_match and int(section_match.group(1)) < 10:
            section = f"{section_match.group(1)}. {section_match.group(2).strip()}"
            current = None
            continue
        if HEADING_RE.match(line):
            # A numbered subsection heading ends the previous rule; without
            # this it was appended to that rule's text.
            if current:
                rules.append(current)
            current = None
            continue
        rule_match = RULE_RE.match(line)
        if rule_match:
            if current:
                rules.append(current)
            number = rule_match.group(1)
            if number[-1].isalpha():
                parent = number[:-1]
            else:
                parent = number.rsplit(".", 1)[0]
            source = "commander" if number.startswith("903.") else "cr"
            current = {
                "number": number,
                "parent": parent,
                "section": section,
                "text": rule_match.group(2).strip(),
                "source": source,
            }
        elif current:
            current["text"] += " " + line
    if current:
        rules.append(current)

    if len(rules) < min_rules:
        raise ValueError(f"Only parsed {len(rules)} rules; refusing this parse.")
    return rules


class _CommanderParser(HTMLParser):
    """Extract headings/paragraphs from the Commander format page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self._tag = None
        self._buf: list[str] = []
        self._stop = False

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "h3", "p", "li"):
            self._tag = tag
            self._buf = []

    def handle_endtag(self, tag):
        if tag == self._tag:
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if text:
                if tag == "h2" and "footer" in text.lower():
                    self._stop = True
                if not self._stop:
                    self.blocks.append((tag, text))
            self._tag = None
            self._buf = []
            if self._stop:
                # Keep the already-collected content; ignore everything after.
                pass

    def handle_data(self, data):
        if self._tag and not self._stop:
            self._buf.append(data)


def parse_commander_page(html: str) -> list[dict]:
    parser = _CommanderParser()
    parser.feed(html)
    blocks = parser.blocks
    # Keep the format/rules/bracket content, not the product-deck marketing or
    # footer. Start at "Commander Format", stop before "Latest Products" /
    # "Commander Decklists" / footer.
    start = next(
        (i for i, (tag, text) in enumerate(blocks)
         if tag == "h2" and text.lower() == "commander format"),
        0,
    )
    stop = next(
        (i for i, (tag, text) in enumerate(blocks)
         if i > start and tag == "h2" and (
             "latest products" in text.lower()
             or "commander decklists" in text.lower()
             or "footer" in text.lower()
         )),
        len(blocks),
    )
    entries = []
    section = "Commander Format"
    index = 0
    for tag, text in blocks[start:stop]:
        if tag in ("h1", "h2", "h3"):
            section = text
            continue
        if len(text) < 20:
            continue
        index += 1
        entries.append({
            "number": f"CMDR.{index:03d}",
            "parent": "CMDR",
            "section": section,
            "text": text,
            "source": "commander",
        })
    return entries


def _create_rules(conn, table: str, fts: str):
    conn.execute(f"DROP TABLE IF EXISTS {fts}")
    conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.execute(
        f"""CREATE TABLE {table} (
            number TEXT PRIMARY KEY, parent TEXT, section TEXT,
            text TEXT NOT NULL, source TEXT NOT NULL
        )"""
    )
    conn.execute(
        f"CREATE VIRTUAL TABLE {fts} USING fts5(number, section, text, tokenize='porter')"
    )


def _create_meta(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS rules_meta (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            version TEXT, effective_date TEXT, source_url TEXT,
            sha256 TEXT, fetched_at TEXT, rule_count INTEGER
        )"""
    )


def _current(conn):
    try:
        return conn.execute("SELECT * FROM rules_meta WHERE id = 1").fetchone()
    except sqlite3.Error:
        return None


def _count(conn):
    try:
        return conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0]
    except sqlite3.Error:
        return 0


def store_rules(db_path: str, rules: list[dict], meta: dict,
                *, force: bool = False) -> bool:
    """Build temp tables and swap them in one transaction; keep a .bak."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        _create_meta(conn)
        current = _current(conn)
        current_count = _count(conn)
        if current and current["sha256"] == meta["sha256"] and not force:
            print("No change (sha256 identical); use --force to re-ingest.")
            return False
        if current_count and len(rules) < int(current_count * 0.95):
            raise SystemExit(
                f"Refusing shrink: parsed {len(rules)} rules, current "
                f"{current_count} (<95%)."
            )
        if os.path.isfile(db_path):
            shutil.copy2(db_path, db_path + ".bak")

        conn.execute("BEGIN IMMEDIATE")
        _create_rules(conn, "rules_new", "rules_fts_new")
        rows = [
            (r["number"], r["parent"], r["section"], r["text"], r["source"])
            for r in rules
        ]
        conn.executemany(
            "INSERT INTO rules_new (number, parent, section, text, source) "
            "VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        conn.execute(
            "INSERT INTO rules_fts_new (rowid, number, section, text) "
            "SELECT rowid, number, section, text FROM rules_new"
        )
        conn.execute("DROP TABLE IF EXISTS rules_fts")
        conn.execute("ALTER TABLE rules_fts_new RENAME TO rules_fts")
        conn.execute("DROP TABLE IF EXISTS rules")
        conn.execute("ALTER TABLE rules_new RENAME TO rules")
        conn.execute(
            """INSERT OR REPLACE INTO rules_meta
               (id, version, effective_date, source_url, sha256, fetched_at, rule_count)
               VALUES (1, ?, ?, ?, ?, ?, ?)""",
            (
                meta["version"], meta["effective_date"], meta["source_url"],
                meta["sha256"], meta["fetched_at"], len(rules),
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
    parser.add_argument("--source-url", default="",
                        help="Override the rules .txt URL or local path")
    parser.add_argument("--db", default=rules_store.db_file())
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.source_url:
        url = args.source_url
    else:
        page = fetch(RULES_PAGE).decode("utf-8", "replace")
        url = latest_rules_url(page)
    print(f"Rules source: {url}")
    raw = fetch(url)
    text = raw.decode("utf-8-sig", "replace")
    rules = parse_rules(text)
    commander_raw = fetch(COMMANDER_PAGE)
    commander = parse_commander_page(
        commander_raw.decode("utf-8", "replace")
    )
    rules.extend(commander)
    version_match = re.search(r"MagicCompRules(?:%20|\s)(\d{8})", url)
    version = version_match.group(1) if version_match else "local"
    # Hash both sources: Wizards can update the Commander/bracket page without
    # publishing a new CR file, and a CR-only sha would skip that update.
    source_sha = source_sha256(raw, commander_raw)
    meta = {
        "version": version,
        "effective_date": effective_date(text),
        "source_url": url,
        "sha256": source_sha,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }
    print(
        f"Parsed {len(rules)} rules "
        f"({len([r for r in rules if r['source'] == 'cr'])} CR, "
        f"{len([r for r in rules if r['source'] == 'commander'])} commander); "
        f"effective {meta['effective_date']}"
    )
    if args.dry_run:
        return
    changed = store_rules(args.db, rules, meta, force=args.force)
    manifest = {
        "version": version,
        "effective_date": meta["effective_date"],
        "source_url": url,
        "sha256": meta["sha256"],
        "fetched_at": meta["fetched_at"],
        "rule_count": len(rules),
        "counts": {
            "cr": len([r for r in rules if r["source"] == "cr"]),
            "commander": len([r for r in rules if r["source"] == "commander"]),
        },
        "changed": changed,
    }
    with open(MANIFEST, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2)
        handle.write("\n")
    print(f"Wrote {MANIFEST}")


if __name__ == "__main__":
    main()
