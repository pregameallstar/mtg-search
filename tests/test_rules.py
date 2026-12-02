"""Rules/glossary storage, parsers, and tool contracts (offline)."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from mtg import rules_store


def _load_script(name, relative):
    path = Path(__file__).resolve().parent.parent / relative
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def rules_db(tmp_path, monkeypatch):
    path = tmp_path / "rules.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE rules (
            number TEXT PRIMARY KEY, parent TEXT, section TEXT,
            text TEXT NOT NULL, source TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE rules_fts USING fts5(number, section, text);
        CREATE TABLE rules_meta (
            id INTEGER PRIMARY KEY CHECK (id = 1), version TEXT,
            effective_date TEXT, source_url TEXT, sha256 TEXT,
            fetched_at TEXT, rule_count INTEGER
        );
        CREATE TABLE glossary (
            term TEXT PRIMARY KEY, definition TEXT NOT NULL, category TEXT
        );
        CREATE VIRTUAL TABLE glossary_fts USING fts5(term, definition, category);
        CREATE TABLE glossary_meta (
            id INTEGER PRIMARY KEY CHECK (id = 1), version TEXT,
            source_url TEXT, sha256 TEXT, fetched_at TEXT, entry_count INTEGER
        );
        """
    )
    rules = [
        ("903.5", "903", "9. Casual Variants", "Commander deck construction.", "commander"),
        ("903.5a", "903.5", "9. Casual Variants", "Each deck must contain exactly 100 cards, including its commander.", "commander"),
        ("702.2b", "702.2", "7. Additional Rules", "A creature dealt damage by a source with deathtouch is destroyed.", "cr"),
    ]
    for row in rules:
        cur = conn.execute(
            "INSERT INTO rules (number,parent,section,text,source) VALUES (?,?,?,?,?)",
            row,
        )
        conn.execute(
            "INSERT INTO rules_fts (rowid,number,section,text) VALUES (?,?,?,?)",
            (cur.lastrowid, row[0], row[2], row[3]),
        )
    conn.execute(
        "INSERT INTO rules_meta VALUES (1,'20260925','2026-09-25','https://example/rules.txt','sha','now',3)"
    )
    conn.execute(
        "INSERT INTO glossary VALUES ('DEATHTOUCH','A keyword ability that destroys damaged creatures.','# - D')"
    )
    conn.execute(
        "INSERT INTO glossary_fts (rowid,term,definition,category) "
        "SELECT rowid,term,definition,category FROM glossary"
    )
    conn.execute(
        "INSERT INTO glossary_meta VALUES (1,'v1','https://example/glossary','sha2','now',1)"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(rules_store, "RULES_DB", str(path))
    return path


def test_rules_search_rule_and_version(rules_db):
    result = rules_store.search_rules("how many cards commander deck", limit=5)
    assert result["count"] >= 1
    assert "903.5a" in {row["number"] for row in result["results"]}
    assert all("score" in row for row in result["results"])

    commander_only = rules_store.search_rules(
        "cards", source="commander", number_prefix="903"
    )
    assert commander_only["count"] >= 1
    assert all(row["source"] == "commander" for row in commander_only["results"])

    rule = rules_store.get_rule("903.5")
    assert rule["found"] is True
    assert rule["subrules"][0]["number"] == "903.5a"
    assert rules_store.get_rule("999.1")["found"] is False
    assert rules_store.get_rule("CR 903.5")["found"] is True
    assert rules_store.get_rule("Rule 903.5a.")["found"] is True
    assert rules_store.get_rule("cr903.5")["found"] is True

    version = rules_store.rules_version()
    assert version["rule_count"] == 3
    assert version["glossary_count"] == 1
    assert version["effective_date"] == "2026-09-25"


def test_glossary_search_and_exact_term(rules_db):
    result = rules_store.search_glossary("deathtouch")
    assert result["count"] == 1
    assert result["results"][0]["term"] == "DEATHTOUCH"
    assert rules_store.get_term("deathtouch")["found"] is True
    assert rules_store.get_term("not-a-term")["found"] is False


def test_rules_missing_database(monkeypatch, tmp_path):
    monkeypatch.setattr(rules_store, "RULES_DB", str(tmp_path / "missing.sqlite"))
    empty = rules_store.search_rules("anything")
    assert empty["count"] == 0
    assert "ingest_rules" in empty["hint"]
    assert rules_store.get_rule("903.5a")["found"] is False
    assert rules_store.rules_version()["rule_count"] == 0


def test_rules_parsers(tmp_path):
    ingest_rules = _load_script("ingest_rules_test", "scripts/ingest_rules.py")
    text = """Magic: The Gathering Comprehensive Rules

These rules are effective as of September 25, 2026.

1. Game Concepts

100. General

100.1. First rule text.
100.1a Subrule text.
903.5a Each deck must contain exactly 100 cards.
"""
    rules = ingest_rules.parse_rules(text, min_rules=1)
    assert [row["number"] for row in rules] == ["100.1", "100.1a", "903.5a"]
    assert rules[0]["section"] == "1. Game Concepts"
    assert rules[1]["parent"] == "100.1"
    assert rules[2]["source"] == "commander"

    page = '<a href="https://media.wizards.com/2025/downloads/MagicCompRules 20250101.txt">x</a><a href="https://media.wizards.com/2026/downloads/MagicCompRules 20260925.txt">y</a>'
    assert "20260925" in ingest_rules.latest_rules_url(page)

    commander_html = """
    <h2>Commander Format</h2><h3>Color Identity</h3><p>A card's color identity is its colors.</p>
    <h2>Latest Products</h2><p>Ignore this product text.</p>
    """
    entries = ingest_rules.parse_commander_page(commander_html)
    assert entries and entries[0]["source"] == "commander"
    assert "color identity" in entries[0]["text"].lower()

    ingest_glossary = _load_script("ingest_glossary_test", "scripts/ingest_glossary.py")
    glossary_html = "<title>Keyword Glossary</title><h2># - D</h2><h3>DEATHTOUCH</h3><p>A keyword ability.</p>"
    glossary = ingest_glossary.parse_glossary(glossary_html, min_entries=1)
    assert glossary == [{
        "term": "DEATHTOUCH", "definition": "A keyword ability.",
        "category": "# - D",
    }]


def _call_tool_text(tool, arguments):
    import asyncio
    from mtg import mcp_server

    result = asyncio.run(
        mcp_server.mcp._tool_manager.call_tool(
            tool, arguments, convert_result=True
        )
    )
    if isinstance(result, tuple):
        result = result[0]
    return "\n".join(getattr(block, "text", "") for block in result)


def test_rules_tools_null_optional_and_required(rules_db):
    from mcp.server.fastmcp.exceptions import ToolError

    assert _call_tool_text(
        "search_rules",
        {"query": "commander cards", "limit": None, "source": None,
         "number_prefix": None},
    ) == _call_tool_text("search_rules", {"query": "commander cards"})

    assert _call_tool_text(
        "search_glossary", {"query": "deathtouch", "limit": None}
    ) == _call_tool_text("search_glossary", {"query": "deathtouch"})

    for tool, args in (
        ("search_rules", {"query": None}),
        ("get_rule", {"number": None}),
        ("search_glossary", {"query": None}),
        ("get_term", {"term": None}),
    ):
        with pytest.raises(ToolError, match="required parameter"):
            _call_tool_text(tool, args)


def test_get_term_missing_glossary_table_returns_install_hint(tmp_path, monkeypatch):
    path = tmp_path / "rules-only.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE rules (
            number TEXT PRIMARY KEY, parent TEXT, section TEXT,
            text TEXT NOT NULL, source TEXT NOT NULL
        );
        CREATE TABLE rules_meta (
            id INTEGER PRIMARY KEY CHECK (id = 1), version TEXT,
            effective_date TEXT, source_url TEXT, sha256 TEXT,
            fetched_at TEXT, rule_count INTEGER
        );
        """
    )
    conn.execute(
        "INSERT INTO rules VALUES ('100.1','100','1. Game Concepts','Text.','cr')"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(rules_store, "RULES_DB", str(path))

    result = rules_store.get_term("deathtouch")
    assert result["found"] is False
    assert "ingest_glossary" in result["hint"]


def test_parse_rules_numbered_heading_is_a_boundary(tmp_path):
    ingest_rules = _load_script("ingest_rules_heading_test", "scripts/ingest_rules.py")
    text = """Magic: The Gathering Comprehensive Rules

100.7. A rule that must not absorb the next heading.
101. The Magic Golden Rules
101.1. This is the first rule of the next subsection.
104.3f If a player would both win and lose, that player loses.
114. Emblems
114.1. Emblems are markers.
"""
    rules = {row["number"]: row for row in ingest_rules.parse_rules(text, min_rules=1)}
    assert rules["100.7"]["text"] == "A rule that must not absorb the next heading."
    assert rules["101.1"]["text"].startswith("This is the first rule")
    assert "Emblems" not in rules["104.3f"]["text"]


def test_ingest_hashes_both_rules_sources_and_keeps_matched_url(tmp_path):
    ingest_rules = _load_script("ingest_rules_sha_test", "scripts/ingest_rules.py")

    cr = b"Comprehensive Rules\r\n"
    commander_a = b"<h2>Commander Format</h2><p>A</p>"
    commander_b = b"<h2>Commander Format</h2><p>B</p>"
    assert ingest_rules.source_sha256(cr, commander_a) != \
        ingest_rules.source_sha256(cr, commander_b)

    page = (
        '<a href="https://example.test/files/'
        'MagicCompRules%2020260925.txt">rules</a>'
    )
    assert ingest_rules.latest_rules_url(page) == (
        "https://example.test/files/MagicCompRules%2020260925.txt"
    )
    repo_root = Path(__file__).resolve().parent.parent
    assert Path(ingest_rules.MANIFEST) == repo_root / "rules_manifest.json"


def test_store_rules_reingests_when_combined_sha_changes(tmp_path):
    ingest_rules = _load_script("ingest_rules_store_test", "scripts/ingest_rules.py")
    db_path = str(tmp_path / "rules.sqlite")
    cr = [{
        "number": "100.1", "parent": "100", "section": "1. Game Concepts",
        "text": "CR text.", "source": "cr",
    }]

    def meta(sha):
        return {
            "version": "20260925", "effective_date": "2026-09-25",
            "source_url": "https://example/rules.txt", "sha256": sha,
            "fetched_at": "now",
        }

    commander_a = dict(cr[0], number="CMDR.001", parent="CMDR",
                       text="Commander page A", source="commander")
    assert ingest_rules.store_rules(
        db_path, cr + [commander_a], meta("sha-a")
    ) is True
    assert ingest_rules.store_rules(
        db_path, cr + [commander_a], meta("sha-a")
    ) is False

    commander_b = dict(commander_a, text="Commander page B")
    assert ingest_rules.store_rules(
        db_path, cr + [commander_b], meta("sha-b")
    ) is True
    conn = sqlite3.connect(db_path)
    try:
        text = conn.execute(
            "SELECT text FROM rules WHERE number = 'CMDR.001'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert text == "Commander page B"
