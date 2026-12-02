"""Compact MCP responses: size caps, deck queries, and empty-result handling."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from mtg import mcp_server
from mtg.mcp_compact import (
    equip_cost_value,
    fit_response,
    max_response_chars,
    parse_equip_cost,
    serialized_len,
)
from tests.fixtures import build_search_db


REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_DB = REPO_ROOT / "AllPrintings.sqlite"
REAL_CLOUD_DECK = REPO_ROOT / "decks" / "Cloud_Ex-Soldier.json"


@pytest.fixture()
def search_db_path(tmp_path):
    return build_search_db(tmp_path / "search.sqlite")


def _card(name, **overrides):
    card = {
        "name": name,
        "quantity": 1,
        "types": "Artifact",
        "supertypes": "",
        "manaCost": "{1}",
        "manaValue": 1,
        "colors": "",
        "colorIdentity": "",
        "text": "",
        "setCode": "TST",
        "number": "1",
        "scryfallId": f"id-{name}",
    }
    card.update(overrides)
    return card


def _write_deck(tmp_path, name, cards, sections=None, commander=None):
    deck = {
        "name": name,
        "commander": commander or {"name": "Alela, Artful Provocateur"},
        "cards": cards,
        "sections": sections or {},
        "guideline": "",
    }
    (tmp_path / f"{name.replace(' ', '_')}.json").write_text(json.dumps(deck))
    return deck


# ── equip cost ───────────────────────────────────────────────────────────


def test_parse_equip_cost_variants():
    assert parse_equip_cost("Equip {3}") == 3
    assert parse_equip_cost("Equipped creature gets +2/+2.\nEquip {0}") == 0
    assert parse_equip_cost("Equip {3}{W}") == "{3}{W}"
    assert parse_equip_cost("Equip {B/P}{B/P}") == "{B/P}{B/P}"
    assert parse_equip_cost("Equip legendary creature {3}\nEquip {7}") == 7
    assert parse_equip_cost("Equip—Pay 2 life") == "Pay 2 life"
    assert parse_equip_cost("Equip—{T}, Pay 2 life") is None
    assert parse_equip_cost("no equip here") is None
    assert parse_equip_cost("") is None


def test_equip_cost_value_normalization():
    assert equip_cost_value(3) == 3
    assert equip_cost_value(0) == 0
    assert equip_cost_value("3W") == 4
    assert equip_cost_value("2UU") == 4
    assert equip_cost_value("0") == 0
    assert equip_cost_value("10W") == 11
    assert equip_cost_value("{2}{U}{U}") == 4
    assert equip_cost_value("{X}") == 0
    assert equip_cost_value("{B/P}{B/P}") == 2
    assert equip_cost_value("{2/W}{2/W}") == 4
    assert equip_cost_value("B/PB/P") == 2
    assert equip_cost_value("{T}") is None
    assert equip_cost_value("Pay 2 life") is None
    assert equip_cost_value("—") is None
    assert equip_cost_value(None) is None


# ── guardrail ────────────────────────────────────────────────────────────


def test_fit_response_caps_lists_with_marker():
    payload = [{"name": "x" * 200} for _ in range(200)]
    result = fit_response(payload, hint="narrow it", limit=2000)
    assert result["truncated"] is True
    assert result["returned"] < 200
    assert result["hint"] == "narrow it"
    assert serialized_len(result) <= 2000


def test_fit_response_caps_dicts_and_text():
    payload = {"name": "deck", "cards": [{"name": "x" * 100} for _ in range(200)]}
    result = fit_response(payload, hint="use compact", limit=2000)
    assert result["truncated"] is True
    assert result["originalChars"] > 2000
    assert serialized_len(result) <= 2000

    text = "\n".join(f"card {i} " + "x" * 100 for i in range(100))
    capped = fit_response(text, hint="narrow", limit=2000)
    assert capped.endswith("narrow")
    assert "[truncated: true]" in capped
    assert len(capped) <= 2000


def test_fit_response_trims_json_string_structurally():
    payload = json.dumps(
        {"count": 200, "results": [{"name": "x" * 100} for _ in range(200)]},
        separators=(",", ":"),
    )
    capped = fit_response(payload, hint="lower limit", limit=2000)
    parsed = json.loads(capped)  # still valid JSON
    assert parsed["truncated"] is True
    assert len(capped) <= 2000


# ── get_deck ─────────────────────────────────────────────────────────────


def test_get_deck_compact_is_one_line_per_card(search_db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    cards = [_card(f"Card {i:03d}", setCode="LTC", number=str(i)) for i in range(100)]
    _write_deck(tmp_path, "Compact Deck", cards)
    monkeypatch.setattr(
        mcp_server, "_deck_meta",
        lambda db, cards: {
            card["scryfallId"]: {
                "type": "Artifact", "keywords": "", "setName": "Test Set",
            }
            for card in cards if card.get("scryfallId")
        },
    )

    out = mcp_server.get_deck("Compact Deck")
    assert isinstance(out, str)
    assert len(out) <= 6000
    lines = out.splitlines()
    assert lines[0] == "Deck: Compact Deck"
    assert any(line.startswith("Columns: qty|name|type|mv|ci|set") for line in lines)
    assert sum(1 for line in lines if line.startswith("1|Card ")) == 100
    assert "Sets: LTC=" in out
    assert "scryfallId" not in out
    assert "imageUrl" not in out


def test_get_deck_compact_options(search_db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    _write_deck(
        tmp_path,
        "Options Deck",
        [_card("Sol Ring", text="{T}: Add {C}{C}.", setCode="LTC", number="1")],
        sections={"Maybeboard": [_card("Wrath of God", types="Sorcery")]},
    )

    plain = mcp_server.get_deck("Options Deck")
    assert "|text" not in plain.splitlines()[3]
    assert "Maybeboard=1" in plain
    assert "[Maybeboard]" not in plain

    with_oracle = mcp_server.get_deck("Options Deck", include_oracle=True)
    assert with_oracle.splitlines()[3].endswith("|text")
    assert "Add {C}{C}" in with_oracle

    with_sections = mcp_server.get_deck("Options Deck", include_sections=True)
    assert "[Maybeboard] 1 cards" in with_sections

    fields = mcp_server.get_deck("Options Deck", fields=["name", "quantity", "setName"])
    assert fields.splitlines()[3] == "Columns: name|qty|setName"


def test_get_deck_legacy_shape_is_available(search_db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    _write_deck(tmp_path, "Legacy Deck", [_card("Sol Ring")])

    result = mcp_server.get_deck("Legacy Deck", compact=False)
    assert result["name"] == "Legacy Deck"
    assert result["cards"][0]["setCode"] == "TST"
    assert "text" in result["cards"][0]


# ── review_deck ──────────────────────────────────────────────────────────


def test_review_deck_compact_has_no_per_card_detail(search_db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    _write_deck(tmp_path, "Review Compact", [
        {"name": "Sol Ring", "quantity": 1},
        {"name": "Wrath of God", "quantity": 1},
        {"name": "Rhystic Study", "quantity": 1},
        {"name": "Cultivate", "quantity": 1},
    ])

    result = mcp_server.review_deck("Review Compact")
    audit = result["audit"]
    assert "cardRoles" not in audit
    assert audit["counts"]["total"] == 5
    assert all(isinstance(value, int) for value in audit["roles"].values())
    assert "roleGaps" in audit and "bracket" in audit and "health" in audit
    assert all(isinstance(value, str) for value in audit["roleGaps"].values())
    assert "candidates" not in result
    assert serialized_len(result) < 12000

    legacy = mcp_server.review_deck("Review Compact", compact=False)
    assert "cardRoles" in legacy["audit"]
    assert "roles" in legacy["audit"]


# ── search tools ─────────────────────────────────────────────────────────


def test_search_cards_compact_rows_and_set_filter(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    out = mcp_server.search_cards(name="Sol", compact=True)
    assert isinstance(out, str)
    payload = json.loads(out)
    assert payload["count"] == 1
    row = payload["results"][0]
    assert row["name"] == "Sol Ring"
    assert row["setCode"] == "LTC"
    assert row["setName"] == "Commander: The Lord of the Rings: Tales of Middle-earth"
    assert "text" in row and "imageUrl" not in row and "scryfallId" not in row

    by_set = json.loads(mcp_server.search_cards(name="Sol", set_code="LTC"))
    assert by_set["count"] == 1
    empty_raw = mcp_server.search_cards(name="Sol", set_code="ZZZ")
    empty = json.loads(empty_raw) if isinstance(empty_raw, str) else empty_raw
    assert empty["count"] == 0
    assert "hint" in empty

    legacy = mcp_server.search_cards(name="Sol", compact=False)
    assert isinstance(legacy, list) and legacy[0]["types"] == "Artifact"


def test_search_cards_fields_projection(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    payload = json.loads(
        mcp_server.search_cards(name="Sol", fields=["name", "text", "setName"])
    )
    assert set(payload["results"][0]) == {"name", "text", "setName"}


def test_mv_range_inversion_returns_error(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    out = mcp_server.search_cards(mana_value_min=5, mana_value_max=3)
    payload = json.loads(out) if isinstance(out, str) else out
    assert "error" in payload
    assert "cannot exceed" in payload["error"]


def test_ci_rule_alias_does_not_invert(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    at_most = json.loads(
        mcp_server.search_cards(
            color_identity="WU", color_identity_rule="at_most_inclusive"
        )
    )
    within = json.loads(
        mcp_server.search_cards(color_identity="WU", color_identity_rule="within")
    )
    assert at_most["count"] == within["count"]


def test_search_cards_oracle_literal_matching(search_db_path, monkeypatch):
    """search_cards(oracle=...) is the supported literal-text path."""
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    payload = json.loads(mcp_server.search_cards(oracle="draw a card", limit=10))
    assert payload["count"] >= 1
    assert all("draw a card" in row["text"].lower() for row in payload["results"])

    empty_raw = mcp_server.search_cards(oracle="definitely not a card")
    empty = json.loads(empty_raw) if isinstance(empty_raw, str) else empty_raw
    assert empty["count"] == 0
    assert empty["results"] == []
    assert "hint" in empty

    within = json.loads(mcp_server.search_cards(
        oracle="draw a card", color_identity="U",
        color_identity_rule="within", limit=10,
    ))
    assert within["count"] >= 1
    for row in within["results"]:
        colors = {c for c in row["colorIdentity"].replace(",", "").replace(" ", "")}
        assert colors <= {"U"}


def _sem(name, *, uuid, ci="", type_line="Instant", score=0.5,
         set_code="TST", set_name="Test Set", mv=1, text="Draw a card."):
    return {
        "uuid": uuid,
        "name": name,
        "manaValue": mv,
        "type": type_line,
        "colorIdentity": ci,
        "text": text,
        "keywords": "",
        "score": score,
        "setCode": set_code,
        "setName": set_name,
        "number": "1",
    }


def _patch_semantic(monkeypatch, results, legality=None):
    import mtg.embed as embed

    monkeypatch.setattr(embed, "find", lambda *a, **k: results)
    index = legality or {
        item["uuid"]: {"legal": True, "paper": True, "setCode": item["setCode"]}
        for item in results
    }
    monkeypatch.setattr(mcp_server, "_legality_index", lambda db, uuids, fmt: index)


def test_semantic_search_compact_set_filter(monkeypatch):
    fake = [
        _sem("Blue Draw", uuid="blue", ci="U", set_code="FIC",
             set_name="Final Fantasy Commander"),
        _sem("Red Draw", uuid="red", ci="R", set_code="FIN",
             set_name="Final Fantasy"),
    ]
    _patch_semantic(monkeypatch, fake)

    raw = mcp_server.semantic_search("draw", set_code="FIC")
    payload = json.loads(raw) if isinstance(raw, str) else raw
    assert payload["count"] == 1
    assert payload["results"][0]["name"] == "Blue Draw"
    assert payload["results"][0]["score"] == 0.5
    assert "not exhaustive" in payload["note"]

    legacy = mcp_server.semantic_search("draw", compact=False)
    assert legacy[0]["oracle_text"] == "Draw a card."


def test_semantic_search_legal_only_excludes_vanguard_and_digital(monkeypatch):
    fake = [
        _sem("Legal Rock", uuid="legal", type_line="Artifact", set_code="TST"),
        _sem("Sisay", uuid="vanguard", type_line="Vanguard", set_code="PVAN"),
        _sem("Arena Rock", uuid="arena", type_line="Artifact", set_code="HBG"),
        _sem("Not Legal", uuid="illegal", type_line="Artifact", set_code="TST"),
    ]
    _patch_semantic(monkeypatch, fake, legality={
        "legal": {"legal": True, "paper": True, "setCode": "TST"},
        "vanguard": {"legal": True, "paper": True, "setCode": "PVAN"},
        "arena": {"legal": True, "paper": False, "setCode": "HBG"},
        "illegal": {"legal": False, "paper": True, "setCode": "TST"},
    })

    payload = json.loads(mcp_server.semantic_search("rock"))
    assert payload["count"] == 1
    assert payload["results"][0]["name"] == "Legal Rock"

    unfiltered = json.loads(mcp_server.semantic_search("rock", legal_only=False))
    assert {row["name"] for row in unfiltered["results"]} == {
        "Legal Rock", "Sisay", "Arena Rock", "Not Legal",
    }


def test_semantic_search_color_identity_defaults_to_within(monkeypatch):
    fake = [
        _sem("Mono U", uuid="u", ci="U"),
        _sem("Dimir", uuid="ub", ci="B, U"),
        _sem("Esper", uuid="ubw", ci="B, U, W"),
        _sem("Colorless", uuid="c", ci=""),
    ]
    _patch_semantic(monkeypatch, fake)

    within = json.loads(
        mcp_server.semantic_search("x", color_identity="U,B")
    )
    assert {row["name"] for row in within["results"]} == {
        "Mono U", "Dimir", "Colorless",
    }

    at_least = json.loads(
        mcp_server.semantic_search(
            "x", color_identity="U,B", color_identity_rule="at_least"
        )
    )
    assert {row["name"] for row in at_least["results"]} == {"Dimir", "Esper"}

    exact = json.loads(
        mcp_server.semantic_search(
            "x", color_identity="U,B", color_identity_rule="exact"
        )
    )
    assert {row["name"] for row in exact["results"]} == {"Dimir"}


def test_semantic_search_min_score_and_default_limit(monkeypatch):
    fake = [
        _sem(f"Card {i}", uuid=f"c{i}", score=0.9 - i * 0.05)
        for i in range(10)
    ]
    _patch_semantic(monkeypatch, fake)

    default = json.loads(mcp_server.semantic_search("x"))
    assert default["count"] == 8  # limit defaults to 8
    assert [row["name"] for row in default["results"]] == [
        f"Card {i}" for i in range(8)
    ]

    filtered = json.loads(mcp_server.semantic_search("x", min_score=0.61))
    assert {row["name"] for row in filtered["results"]} == {
        "Card 0", "Card 1", "Card 2", "Card 3", "Card 4", "Card 5",
    }


# ── deck_cards ───────────────────────────────────────────────────────────


def test_deck_cards_filters_and_equip_cost(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    equipment = _card(
        "Test Sword",
        types="Artifact",
        manaValue=2,
        text="Equipped creature gets +1/+1.\nEquip {2}",
    )
    ramp = _card(
        "Cultivate",
        types="Sorcery",
        manaValue=3,
        text=(
            "Search your library for up to two basic land cards, put one onto "
            "the battlefield tapped and the other into your hand."
        ),
    )
    expensive = _card("Blightsteel Colossus", types="Artifact Creature", manaValue=12)
    _write_deck(
        tmp_path,
        "Query Deck",
        [equipment, ramp, expensive],
        sections={
            "Maybeboard": [
                _card(
                    "Spare Sword",
                    types="Artifact",
                    manaValue=3,
                    text="Equipped creature gets +2/+2.\nEquip {3}{W}",
                )
            ]
        },
    )

    monkeypatch.setattr(mcp_server, "_deck_meta", lambda db, cards: {
        "id-Test Sword": {
            "type": "Artifact — Equipment",
            "keywords": "",
            "setName": "Test Set",
        },
        "id-Spare Sword": {
            "type": "Artifact — Equipment",
            "keywords": "",
            "setName": "Test Set",
        },
        "id-Cultivate": {"type": "Sorcery", "keywords": "", "setName": "Test Set"},
        "id-Blightsteel Colossus": {
            "type": "Artifact Creature — Golem",
            "keywords": "",
            "setName": "Test Set",
        },
    })

    equip = json.loads(mcp_server.deck_cards("Query Deck", type_line="Equipment"))
    assert equip["scope"] == ["main"]
    assert equip["count"] == 1
    assert equip["totalMatched"] == 1
    assert equip["sections"] == {"Maybeboard": 1}
    row = equip["cards"][0]
    assert row["name"] == "Test Sword"
    assert row["equip_cost"] == 2
    assert row["equip_cost_value"] == 2
    assert row["type"] == "Artifact — Equipment"
    assert "text" in row

    all_boards = json.loads(
        mcp_server.deck_cards("Query Deck", type_line="Equipment", include_sections=True)
    )
    assert all_boards["scope"] == ["main", "Maybeboard"]
    assert all_boards["count"] == 2
    assert all_boards["totalMatched"] == 2
    assert all_boards["main"]["count"] == 1
    assert all_boards["sections"]["Maybeboard"]["count"] == 1
    spare = all_boards["sections"]["Maybeboard"]["cards"][0]
    assert spare["name"] == "Spare Sword"
    assert spare["equip_cost"] == "{3}{W}"
    assert spare["equip_cost_value"] == 4

    no_oracle = json.loads(
        mcp_server.deck_cards("Query Deck", type_line="Equipment", include_oracle=False)
    )
    assert "text" not in no_oracle["cards"][0]

    ramp_rows = json.loads(mcp_server.deck_cards("Query Deck", role="Ramp"))
    assert [card["name"] for card in ramp_rows["cards"]] == ["Cultivate"]

    cheap = json.loads(mcp_server.deck_cards("Query Deck", mana_value_max=3))
    assert cheap["count"] == 2

    limited = json.loads(mcp_server.deck_cards("Query Deck", limit=1))
    assert limited["count"] == 3
    assert limited["returnedCount"] == 1
    assert limited["totalMatched"] == 3
    assert limited["stats"]["count"] == 1
    assert limited["stats"]["totalCount"] == 3
    assert "Only 1 of 3" in limited["hint"]


# ── canonical type resolution ────────────────────────────────────────────


def _insert_canonical(db_path, *, name, type_line, types, subtypes="",
                      supertypes="", scryfall_id, side=None, number="900"):
    conn = sqlite3.connect(db_path)
    uuid = f"test-{name}-{side or 'a'}"
    conn.execute(
        """INSERT INTO cards
           (uuid, name, text, type, types, subtypes, supertypes, manaValue,
            language, setCode, number, side)
           VALUES (?, ?, '', ?, ?, ?, ?, 1, 'English', 'TST', ?, ?)""",
        (uuid, name, type_line, types, subtypes, supertypes, number, side),
    )
    conn.execute(
        "INSERT INTO cardIdentifiers (uuid, scryfallId) VALUES (?, ?)",
        (uuid, scryfall_id),
    )
    conn.commit()
    conn.close()


def test_deck_meta_falls_back_to_name_for_dropped_printing(
    search_db_path, tmp_path, monkeypatch
):
    """A deck printing missing from the dedup DB must still resolve its type."""
    _insert_canonical(
        search_db_path,
        name="Test Sword",
        type_line="Artifact — Equipment",
        types="Artifact",
        subtypes="Equipment",
        scryfall_id="canonical-sword",
        number="901",
    )
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    _write_deck(
        tmp_path,
        "Stale Printing",
        [_card(
            "Test Sword",
            types="Artifact",
            scryfallId="printing-not-in-db",
            setCode="TST",
            number="999",
            text="Equipped creature gets +1/+1.\nEquip {2}",
        )],
    )

    payload = json.loads(
        mcp_server.deck_cards("Stale Printing", type_line="Equipment")
    )
    assert payload["count"] == 1
    assert payload["cards"][0]["name"] == "Test Sword"
    assert payload["cards"][0]["type"] == "Artifact — Equipment"
    assert payload["cards"][0]["setCode"] == "TST"


def test_deck_meta_uses_front_face_for_double_faced_card(
    search_db_path, tmp_path, monkeypatch
):
    _insert_canonical(
        search_db_path,
        name="Front // Back",
        type_line="Artifact — Equipment",
        types="Artifact",
        subtypes="Equipment",
        scryfall_id="dfc-1",
        side="a",
    )
    _insert_canonical(
        search_db_path,
        name="Front // Back",
        type_line="Creature — Horror",
        types="Creature",
        subtypes="Horror",
        scryfall_id="dfc-1",
        side="b",
    )
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    _write_deck(
        tmp_path,
        "DFC Deck",
        [_card("Front // Back", types="Artifact", scryfallId="dfc-1")],
    )

    payload = json.loads(mcp_server.deck_cards("DFC Deck", type_line="Equipment"))
    assert payload["count"] == 1
    assert payload["cards"][0]["type"] == "Artifact — Equipment"


@pytest.mark.skipif(
    not (REAL_DB.exists() and REAL_CLOUD_DECK.exists()),
    reason="real AllPrintings.sqlite / Cloud deck not present",
)
def test_cloud_equipment_count_includes_skullclamp():
    """Regression: Skullclamp's deck printing (MSC 210) is dropped by dedup.

    The card is still an Equipment in the canonical record, so the count must
    be 19, not 18.
    """
    payload = json.loads(
        mcp_server.deck_cards(
            "Cloud, Ex-Soldier", type_line="Equipment", include_oracle=False
        )
    )
    assert payload["count"] == 19
    assert payload["totalMatched"] == 19
    names = {card["name"] for card in payload["cards"]}
    assert "Skullclamp" in names
    skullclamp = next(c for c in payload["cards"] if c["name"] == "Skullclamp")
    assert skullclamp["type"] == "Artifact — Equipment"
    assert skullclamp["setCode"] == "MSC"
    assert skullclamp["setName"] == "Marvel Super Heroes Commander"


@pytest.mark.skipif(
    not (REAL_DB.exists() and REAL_CLOUD_DECK.exists()),
    reason="real AllPrintings.sqlite / Cloud deck not present",
)
def test_tome_of_legends_matches_canonical_card_record():
    """The canonical record wins over the stale per-deck copy.

    Scryfall's API reports ``"type_line": "Artifact — Book"`` for MSC 223 (and
    every other printing of Tome of Legends), so "Book" is not invented by the
    import; this test pins the tool to the canonical record.
    """
    payload = json.loads(
        mcp_server.deck_cards("Cloud, Ex-Soldier", type_line="Book",
                              include_oracle=False)
    )
    assert payload["count"] == 1
    row = payload["cards"][0]
    canonical = mcp_server.get_card("Tome of Legends")
    assert row["name"] == "Tome of Legends"
    assert row["type"] == canonical["type"] == "Artifact — Book"


@pytest.mark.skipif(
    not (REAL_DB.exists() and REAL_CLOUD_DECK.exists()),
    reason="real AllPrintings.sqlite / Cloud deck not present",
)
def test_plain_artifact_does_not_gain_a_subtype():
    payload = json.loads(
        mcp_server.deck_cards("Cloud, Ex-Soldier", type_line="Artifact",
                              include_oracle=False, limit=60)
    )
    sol_ring = next(c for c in payload["cards"] if c["name"] == "Sol Ring")
    assert sol_ring["type"] == "Artifact"


@pytest.mark.skipif(
    not REAL_CLOUD_DECK.exists(), reason="Cloud deck not present"
)
def test_deck_json_does_not_store_a_book_subtype():
    """The deck schema never stores subtypes; nothing writes "Book" into it."""
    deck = json.loads(REAL_CLOUD_DECK.read_text())
    row = next(c for c in deck["cards"] if c["name"] == "Tome of Legends")
    assert "subtypes" not in row or not row["subtypes"]
    assert row["types"] == "Artifact"


# ── aliases, coercion, and server-side stats ─────────────────────────────


def test_search_cards_accepts_alias_parameters(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    payload = json.loads(mcp_server.search_cards(
        card_type="Artifact", mv_min="1", mv_max="3", limit=10,
    ))
    assert payload["count"] >= 1
    assert all("artifact" in row["type"].lower() for row in payload["results"])
    assert all(1 <= row["manaValue"] <= 3 for row in payload["results"])

    oracle_alias = json.loads(mcp_server.search_cards(
        oracle_text="draw a card", limit=5,
    ))
    assert oracle_alias["count"] >= 1
    assert all("draw a card" in row["text"].lower() for row in oracle_alias["results"])


def test_semantic_search_accepts_type_line_alias_and_string_mv(monkeypatch):
    fake = [
        _sem("Cheap Rock", uuid="cheap", type_line="Artifact", mv=2),
        _sem("Pricey Rock", uuid="pricey", type_line="Artifact", mv=5),
        _sem("Cheap Spell", uuid="spell", type_line="Instant", mv=1),
    ]
    _patch_semantic(monkeypatch, fake)

    payload = json.loads(mcp_server.semantic_search(
        "rock", type_line="Artifact", mana_value_max="2",
    ))
    assert [row["name"] for row in payload["results"]] == ["Cheap Rock"]


def test_deck_stats_round_half_up_and_omit_equip_when_incomplete(tmp_path, monkeypatch):
    rows = [
        {"manaValue": 2, "equip_cost_value": 2},
        {"manaValue": 3, "equip_cost_value": 4},
    ]
    stats = mcp_server._deck_stats(rows, ["main"])
    assert stats == {
        "scope": ["main"], "count": 2, "rows": 2, "totalManaValue": 5,
        "averageManaValue": 2.5, "roundedManaValue": 3,
        "averageEquipCost": 3.0, "roundedEquipCost": 3,
    }

    no_equip = mcp_server._deck_stats([{"manaValue": 2}], ["main"])
    assert "averageEquipCost" not in no_equip
    assert "roundedEquipCost" not in no_equip

    mixed = mcp_server._deck_stats([
        {"manaValue": 2, "equip_cost_value": 2},
        {"manaValue": 3, "equip_cost_value": None},
    ], ["main"])
    assert "averageEquipCost" not in mixed


@pytest.mark.skipif(
    not (REAL_DB.exists() and REAL_CLOUD_DECK.exists()),
    reason="real AllPrintings.sqlite / Cloud deck not present",
)
def test_cloud_equipment_stats_are_computed_server_side():
    payload = json.loads(mcp_server.deck_cards(
        "Cloud, Ex-Soldier", type_line="Equipment", include_oracle=False,
    ))
    assert payload["stats"] == {
        "scope": ["main"],
        "count": 19,
        "rows": 19,
        "totalCount": 19,
        "totalManaValue": 47,
        "averageManaValue": 2.47,
        "roundedManaValue": 2,
        "averageEquipCost": 2.84,
        "roundedEquipCost": 3,
    }


def test_empty_result_hints_are_actionable(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    empty_raw = mcp_server.search_cards(oracle="token any time I draw a card")
    empty = json.loads(empty_raw) if isinstance(empty_raw, str) else empty_raw
    assert empty["count"] == 0
    assert "exact" in empty["hint"]
    assert "semantic_search" in empty["hint"]

    _patch_semantic(monkeypatch, [
        _sem("Legal Rock", uuid="legal", type_line="Artifact"),
    ])
    semantic_raw = mcp_server.semantic_search("x", min_score=2.0)
    semantic_empty = json.loads(semantic_raw) if isinstance(semantic_raw, str) else semantic_raw
    assert semantic_empty["count"] == 0
    assert "nearest-match" in semantic_empty["hint"]
    assert "search_cards" in semantic_empty["hint"]


# ── retrieval prep and role filter ───────────────────────────────────────


def test_jargon_expansion_and_filter_stripping():
    from mtg.embed import expand_query, strip_filter_terms

    expanded = expand_query("voltron commander blue black green")
    assert "equipment" in expanded
    assert "commander damage" in expanded

    stripped = strip_filter_terms("blue black green voltron", "UBG")
    assert "blue" not in stripped.lower()
    assert "black" not in stripped.lower()
    assert "green" not in stripped.lower()
    assert "voltron" in stripped

    assert strip_filter_terms(
        "green deathtouch creatures", "G", "Creature"
    ) == "deathtouch"


def test_search_cards_role_filter(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    ramp = json.loads(mcp_server.search_cards(role="Ramp", limit=10))
    assert "Cultivate" in {row["name"] for row in ramp["results"]}

    draw = json.loads(mcp_server.search_cards(role="Card Draw", limit=10))
    assert "Rhystic Study" in {row["name"] for row in draw["results"]}

    empty_raw = mcp_server.search_cards(role="Win Condition", limit=10)
    empty = json.loads(empty_raw) if isinstance(empty_raw, str) else empty_raw
    assert empty["count"] == 0


# ── soft query and colorless notes ───────────────────────────────────────


def test_search_cards_query_is_soft_but_oracle_is_exact(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    payload = json.loads(mcp_server.search_cards(
        type_line="Artifact", query="mana rock with utility", limit=10,
    ))
    assert payload["count"] >= 1
    assert payload["queryIgnored"] is True
    assert "ranking only" in payload["hint"]
    assert all("artifact" in row["type"].lower() for row in payload["results"])

    exact = mcp_server.search_cards(
        type_line="Artifact", oracle="mana rock with utility", limit=10,
    )
    exact = json.loads(exact) if isinstance(exact, str) else exact
    assert exact["count"] == 0
    assert "oracle" in exact["hint"]

    # A query with no structured filters is not softened into "all cards".
    query_only = mcp_server.search_cards(query="mana rock with utility", limit=10)
    query_only = json.loads(query_only) if isinstance(query_only, str) else query_only
    assert query_only["count"] == 0

    legacy = mcp_server.search_cards(
        type_line="Artifact", query="mana rock with utility",
        compact=False, limit=10,
    )
    assert isinstance(legacy, dict)
    assert legacy["queryIgnored"] is True
    assert legacy["results"]


def test_semantic_search_notes_and_orders_colorless_last(monkeypatch):
    fake = [
        _sem("Colorless Rock", uuid="c", ci=""),
        _sem("Mono Blue", uuid="u", ci="U"),
        _sem("Dimir Card", uuid="ub", ci="B, U"),
        _sem("Esper Card", uuid="ubw", ci="B, U, W"),
    ]
    _patch_semantic(monkeypatch, fake)

    payload = json.loads(
        mcp_server.semantic_search("x", color_identity="U,B")
    )
    names = [row["name"] for row in payload["results"]]
    assert "Esper Card" not in names
    assert names.index("Dimir Card") < names.index("Mono Blue")
    assert names.index("Mono Blue") < names.index("Colorless Rock")
    assert "colorless cards" in payload["note"]
    assert "at_least" in payload["note"]

    at_least = json.loads(
        mcp_server.semantic_search(
            "x", color_identity="U,B", color_identity_rule="at_least"
        )
    )
    assert "colorless cards" not in at_least["note"]


# ── explicit null optional arguments at the MCP boundary ─────────────────


def _call_tool_text(tool, arguments):
    import asyncio

    result = asyncio.run(
        mcp_server.mcp._tool_manager.call_tool(
            tool, arguments, convert_result=True
        )
    )
    if isinstance(result, tuple):
        result = result[0]
    return "\n".join(getattr(block, "text", "") for block in result)


def test_null_optional_arguments_equal_omitted(
    search_db_path, tmp_path, monkeypatch
):
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))
    _write_deck(tmp_path, "Null Deck", [_card("Sol Ring")])

    # deck_cards
    deck_null = {
        "name": "Null Deck",
        "type_line": None,
        "role": None,
        "mana_value_min": None,
        "mana_value_max": None,
        "include_oracle": None,
        "limit": None,
        "include_sections": None,
    }
    assert _call_tool_text("deck_cards", deck_null) == _call_tool_text(
        "deck_cards", {"name": "Null Deck"}
    )

    # get_deck
    get_null = {
        "name": "Null Deck",
        "compact": None,
        "include_oracle": None,
        "fields": None,
        "include_sections": None,
    }
    assert _call_tool_text("get_deck", get_null) == _call_tool_text(
        "get_deck", {"name": "Null Deck"}
    )

    # review_deck
    review_null = {
        "name": "Null Deck",
        "include_candidates": None,
        "compact": None,
    }
    assert _call_tool_text("review_deck", review_null) == _call_tool_text(
        "review_deck", {"name": "Null Deck"}
    )

    # list_decks
    assert _call_tool_text("list_decks", {"name": None}) == _call_tool_text(
        "list_decks", {}
    )

    # search_cards
    search_null = {
        "query": None, "name": None, "oracle": None, "type_line": "Artifact",
        "color_identity": None, "color_identity_rule": None,
        "mana_value_min": None, "mana_value_max": None, "rarity": None,
        "format": None, "game_changer": None, "edhrec_max": None,
        "salt_max": None, "sort": None, "limit": None, "set_code": None,
        "compact": None, "fields": None, "card_type": None,
        "oracle_text": None, "mv_min": None, "mv_max": None, "role": None,
    }
    assert _call_tool_text("search_cards", search_null) == _call_tool_text(
        "search_cards", {"type_line": "Artifact"}
    )

    # semantic_search (fake index results; legality patched)
    fake = [_sem("Blue Draw", uuid="blue", ci="U")]
    _patch_semantic(monkeypatch, fake)
    semantic_null = {
        "query": "draw", "color_identity": None, "card_type": None,
        "mana_value_max": None, "mana_value_min": None, "limit": None,
        "set_code": None, "compact": None, "fields": None,
        "color_identity_rule": None, "legal_only": None, "format": None,
        "min_score": None, "type_line": None,
    }
    assert _call_tool_text("semantic_search", semantic_null) == _call_tool_text(
        "semantic_search", {"query": "draw"}
    )


def test_required_null_arguments_still_fail():
    from mcp.server.fastmcp.exceptions import ToolError

    for tool, arguments in (
        ("deck_cards", {"name": None}),
        ("get_deck", {"name": None}),
        ("review_deck", {"name": None}),
        ("semantic_search", {"query": None}),
        ("get_card", {"name": None}),
        ("find_cards_by_effect", {"effect": None}),
    ):
        with pytest.raises(ToolError, match="required parameter"):
            _call_tool_text(tool, arguments)


def test_find_commanders_null_strategy_returns_a_hint():
    result = json.loads(
        _call_tool_text("find_commanders", {"strategy": None, "color_identity": "WUBRG"})
    )
    assert "strategy" in result["error"]
    assert "search_cards" in result["hint"]


# ── color identity defaults ──────────────────────────────────────────────


def test_search_tools_default_to_within_color_identity(search_db_path, monkeypatch):
    import inspect

    assert inspect.signature(
        mcp_server.search_cards
    ).parameters["color_identity_rule"].default == "within"
    assert inspect.signature(
        mcp_server.semantic_search
    ).parameters["color_identity_rule"].default == "within"

    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    # Alela is B/U/W; a W-only "within" query must exclude her, while the
    # explicit at_least rule still includes her.
    within = json.loads(mcp_server.search_cards(
        type_line="Legendary Creature", color_identity="W", limit=20,
    ))
    within_names = {row["name"] for row in within["results"]}
    assert "Alela, Artful Provocateur" not in within_names
    assert "Thalia, Guardian of Thraben" in within_names

    at_least = json.loads(mcp_server.search_cards(
        type_line="Legendary Creature", color_identity="W",
        color_identity_rule="at_least", limit=20,
    ))
    assert "Alela, Artful Provocateur" in {
        row["name"] for row in at_least["results"]
    }


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_search_cards_ubg_default_excludes_five_color_commanders():
    payload = json.loads(mcp_server.search_cards(
        color_identity="UBG", type_line="Legendary Creature", limit=50,
    ))
    assert payload["count"] > 0
    allowed = {"U", "B", "G"}
    for row in payload["results"]:
        identity = {
            char for char in row["colorIdentity"].replace(",", "").replace(" ", "")
        }
        assert identity <= allowed, (row["name"], row["colorIdentity"])
    assert not any("Atraxa" in row["name"] for row in payload["results"])


def test_web_search_builder_keeps_at_least_default(search_db_path):
    import sqlite3

    from mtg.card_query import build_search_query, run_search

    conn = sqlite3.connect(search_db_path)
    conn.row_factory = sqlite3.Row
    query = build_search_query({
        "ci": "B", "type_line": "Legendary Creature", "per_page": "50",
    })
    assert query.values["ci_rule"] == "at_least"
    names = {row["name"] for row in run_search(conn, query)["results"]}
    conn.close()
    assert "Alela, Artful Provocateur" in names


# ── find_commanders ──────────────────────────────────────────────────────


def test_strategy_matching_is_specific():
    assert mcp_server._match_strategies("voltron") == ["voltron"]
    assert "counters" not in mcp_server._match_strategies("voltron")
    assert mcp_server._match_strategies("sacrifice tokens") == [
        "aristocrats", "tokens",
    ]
    assert mcp_server._match_strategies("definitely not a strategy") == []


def test_find_commanders_unknown_strategy_falls_back(monkeypatch):
    monkeypatch.setattr(
        mcp_server, "semantic_search",
        lambda *a, **k: {
            "count": 1,
            "results": [{
                "name": "Fallback Commander",
                "colorIdentity": "U",
                "manaValue": 3,
                "type": "Legendary Creature",
                "text": "Flying",
            }],
        },
    )
    result = mcp_server.find_commanders("goad chaos", color_identity="U")
    assert result["strategyUnmatched"] is True
    assert result["matchedFragments"] == []
    assert result["results"][0]["name"] == "Fallback Commander"
    assert "Known strategies" in result["hint"]


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_find_commanders_voltron_ubg():
    result = mcp_server.find_commanders(
        "voltron", color_identity="UBG", limit=8,
    )
    assert result["matchedStrategies"] == ["voltron"]
    assert result["count"] == 8
    names = {row["name"] for row in result["results"]}
    assert "Swordsman, Sharp Scoundrel" in names
    assert "Hakim, Loreweaver" in names
    for row in result["results"]:
        identity = {
            char for char in row["colorIdentity"].replace(",", "").replace(" ", "")
        }
        assert identity <= {"U", "B", "G"}
        assert row["matchedOn"]


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_find_commanders_null_arguments_equal_omitted():
    nulls = {
        "strategy": "voltron",
        "color_identity": "UBG",
        "color_identity_rule": None,
        "limit": None,
        "legal_only": None,
        "compact": None,
    }
    assert _call_tool_text("find_commanders", nulls) == _call_tool_text(
        "find_commanders", {"strategy": "voltron", "color_identity": "UBG"}
    )


# ── find_cards_by_effect ─────────────────────────────────────────────────


def test_effect_matching_and_derived_fragments():
    assert "artifact_cost" in mcp_server._match_effect_families(
        "cards that reduce the cost of casting artifacts"
    )
    families = mcp_server._match_effect_families(
        "Black and White legendary creatures that reanimate or return a card "
        "from the graveyard"
    )
    assert "reanimate" in families
    assert "return_to_hand" in families
    assert any(
        "artifact" in fragment
        for fragment in mcp_server._derive_effect_fragments(
            "reduce the cost of casting artifacts"
        )
    )


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_find_cards_by_effect_artifact_cost():
    result = mcp_server.find_cards_by_effect(
        "cards that reduce the cost of casting artifacts", limit=8,
    )
    names = {row["name"] for row in result["results"]}
    for expected in (
        "Foundry Inspector", "Etherium Sculptor",
        "Enthusiastic Mechanaut", "Voyager Quickwelder",
    ):
        assert expected in names
    assert result["matchedFamilies"] == ["artifact_cost"]
    assert all(row["matchedOn"] for row in result["results"])


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_find_cards_by_effect_bw_reanimation():
    result = mcp_server.find_cards_by_effect(
        "Black and White legendary creatures that reanimate or return a card "
        "from the graveyard",
        color_identity="BW",
        type_line="Legendary Creature",
        limit=8,
    )
    names = {row["name"] for row in result["results"]}
    for expected in (
        "Sheoldred, Whispering One", "Teshar, Ancestor's Apostle",
        "Bruna, the Fading Light", "Carmen, Cruel Skymarcher",
    ):
        assert expected in names


def test_find_cards_by_effect_unknown_falls_back(monkeypatch):
    monkeypatch.setattr(
        mcp_server, "semantic_search",
        lambda *a, **k: {
            "count": 1,
            "results": [{
                "name": "Fallback Effect Card",
                "colorIdentity": "U",
                "manaValue": 2,
                "type": "Instant",
                "text": "Draw a card.",
            }],
        },
    )
    result = mcp_server.find_cards_by_effect("zzz qqq no such family")
    assert result["effectUnmatched"] is True
    assert result["results"][0]["name"] == "Fallback Effect Card"
    assert "Known effect families" in result["hint"]


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_find_cards_by_effect_null_arguments_equal_omitted():
    nulls = {
        "effect": "reduce the cost of casting artifacts",
        "color_identity": None,
        "color_identity_rule": None,
        "type_line": None,
        "mana_value_max": None,
        "limit": None,
        "legal_only": None,
        "compact": None,
    }
    assert _call_tool_text("find_cards_by_effect", nulls) == _call_tool_text(
        "find_cards_by_effect",
        {"effect": "reduce the cost of casting artifacts"},
    )


# ── missing deck handling ────────────────────────────────────────────────


def test_missing_deck_returns_structured_result(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(tmp_path / "x.sqlite"))
    _write_deck(tmp_path, "Known Deck", [_card("Sol Ring")])

    for tool, call in (
        ("get_deck", lambda: mcp_server.get_deck("Known Dec")),
        ("deck_cards", lambda: mcp_server.deck_cards("Known Dec")),
        ("review_deck", lambda: mcp_server.review_deck("Known Dec")),
    ):
        result = call()
        assert result["found"] is False, tool
        assert result["requested"] == "Known Dec"
        assert "Known Deck" in result["hint"]
        assert "Known Deck" in result["suggestions"]


# ── effect synonym coverage ──────────────────────────────────────────────


def test_effect_family_natural_language_coverage():
    cases = {
        "artifact_cost": [
            "reduces the cost of casting artifacts",
            "cost reduction for artifacts",
            "cheaper artifacts",
            "artifact spells cost less",
            "discount on artifacts",
            "artifacts cost less to cast",
        ],
        "activated_ability_cost": [
            "reduce the cost of activated abilities",
            "make abilities cheaper",
            "discount on activated abilities",
            "lower activation costs",
        ],
        "reanimate": [
            "bring back a creature from the graveyard",
            "resurrect a creature",
            "return a creature from the graveyard to the battlefield",
        ],
        "return_to_hand": [
            "return a card from the graveyard to my hand",
            "bring back to hand",
            "recur from the graveyard",
        ],
        "haste": [
            "give my creatures haste",
            "creatures have haste",
            "haste enablers",
        ],
        "scry_trigger": [
            "when I scry",
            "whenever I scry",
            "trigger when scrying",
        ],
        "token_on_draw": [
            "make a token when I draw",
            "create tokens whenever I draw",
            "tokens on draw",
        ],
        "cost_reduction": [
            "make spells cheaper",
            "reduce spell costs",
            "discount on spells",
        ],
        "asymmetric_wipe": [
            "wipe only my opponents' creatures",
            "destroy only their creatures",
            "one-sided board wipe",
        ],
    }
    for family, phrases in cases.items():
        for phrase in phrases:
            assert family in mcp_server._match_effect_families(phrase), phrase


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_reduces_artifact_cost_phrase_matches_and_returns_reducers():
    result = mcp_server.find_cards_by_effect(
        "reduces the cost of casting artifacts", limit=8,
    )
    assert result["matchedFamilies"] == ["artifact_cost"]
    names = {row["name"] for row in result["results"]}
    for expected in (
        "Foundry Inspector", "Etherium Sculptor",
        "Enthusiastic Mechanaut", "Voyager Quickwelder",
    ):
        assert expected in names


# ── contract normalization ───────────────────────────────────────────────


def test_normalize_color_identity_accepts_names_and_slashes():
    assert mcp_server._normalize_ci("Jund") == ("BRG", None)
    assert mcp_server._normalize_ci("G/R/B") == ("BRG", None)
    assert mcp_server._normalize_ci("Blue/Red") == ("UR", None)
    assert mcp_server._normalize_ci("mono red") == ("R", None)
    assert mcp_server._normalize_ci("five-color") == ("WUBRG", None)
    assert mcp_server._normalize_ci("C") == ("C", None)
    assert mcp_server._normalize_ci("") == ("", None)


def test_normalize_color_identity_rejects_unknown_instead_of_widening():
    canonical, error = mcp_server._normalize_ci("Nonsense")
    assert canonical == ""
    assert error and "Unknown color_identity" in error


def test_deck_cards_counts_quantities_not_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "DECKS_DIR", str(tmp_path))
    plains = _card(
        "Plains",
        quantity=4,
        types="Land",
        manaValue=0,
        text="({T}: Add {W}.)",
    )
    spell = _card("Test Spell", quantity=1, types="Instant", manaValue=2)
    _write_deck(tmp_path, "Quantity Deck", [plains, spell])
    monkeypatch.setattr(mcp_server, "_deck_meta", lambda db, cards: {
        "id-Plains": {"type": "Basic Land — Plains", "keywords": "", "setName": "Test Set"},
        "id-Test Spell": {"type": "Instant", "keywords": "", "setName": "Test Set"},
    })

    payload = json.loads(mcp_server.deck_cards("Quantity Deck", type_line="Land"))
    assert payload["count"] == 4
    assert payload["returnedCount"] == 4
    assert payload["rows"] == 1
    assert payload["totalMatched"] == 4
    assert payload["stats"]["count"] == 4
    assert payload["stats"]["totalCount"] == 4
    assert payload["stats"]["rows"] == 1
    assert payload["cards"][0]["quantity"] == 4


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_search_cards_exact_name_wins_over_color_filter():
    payload = json.loads(mcp_server.search_cards(
        name="Groundbreaker", color_identity="UB", limit=5,
    ))
    assert payload["count"] == 1
    assert payload["exactName"] is True
    assert payload["colorIdentityMatch"] is False
    assert payload["outsideColorIdentity"] is True
    assert payload["results"][0]["name"] == "Groundbreaker"
    assert payload["results"][0]["colorIdentity"] == "G"

    legal = json.loads(mcp_server.search_cards(
        name="Groundbreaker", color_identity="G", limit=5,
    ))
    assert legal["exactName"] is True
    assert legal["colorIdentityMatch"] is True
    assert "outsideColorIdentity" not in legal


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_find_commanders_accepts_shard_names():
    result = mcp_server.find_commanders(
        "lands", color_identity="Jund", limit=5,
    )
    assert result["count"] > 0
    for row in result["results"]:
        identity = {
            char for char in row["colorIdentity"].replace(",", "").replace(" ", "")
        }
        assert identity <= {"B", "R", "G"}, (row["name"], row["colorIdentity"])


# ── QA deep-dive regressions ─────────────────────────────────────────────


def test_search_cards_role_rows_report_filtered_total(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    rows = json.loads(mcp_server.search_cards(role="Ramp", limit=5))
    count = json.loads(mcp_server.search_cards(role="Ramp", mode="count"))
    assert rows["total"] == count["count"]
    assert rows["total"] > 0
    expected_pages = (rows["total"] + rows["per_page"] - 1) // rows["per_page"]
    assert rows["total_pages"] == expected_pages


def test_get_card_and_get_cards_resolve_dfc_front_face(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    card = mcp_server.get_card("Cecil, Dark Knight")
    assert card["name"] == "Cecil, Dark Knight // Cecil, Redeemed Paladin"

    batch = mcp_server.get_cards(["Cecil, Dark Knight"])
    assert batch["missing"] == []
    assert batch["cards"][0]["name"].startswith("Cecil, Dark Knight")


def test_soft_query_deep_page_keeps_compact_return_type(
    search_db_path, monkeypatch
):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    payload = mcp_server.search_cards(
        type_line="Artifact", query="zzz no such phrase", limit=2, page=50,
    )
    assert isinstance(payload, str)
    parsed = json.loads(payload)
    assert parsed["count"] == 0

    ranked = json.loads(mcp_server.search_cards(
        type_line="Artifact", query="mana rock", limit=2,
    ))
    assert ranked["queryIgnored"] is True
    assert ranked["total"] <= 10  # bounded candidate pool, not the full DB
    expected_pages = (ranked["total"] + ranked["per_page"] - 1) // ranked["per_page"]
    assert ranked["total_pages"] == expected_pages


def test_get_cards_is_response_capped(monkeypatch):
    def fake_card(name):
        return {
            "name": name,
            "manaCost": "{1}",
            "manaValue": 1,
            "type": "Artifact",
            "text": "x" * 3000,
            "colorIdentity": "",
            "keywords": "",
            "legalities": {},
        }

    monkeypatch.setattr(mcp_server, "get_card", fake_card)
    result = mcp_server.get_cards([f"Card {i}" for i in range(20)])
    assert serialized_len(result) <= max_response_chars()
    assert result.get("truncated") is True


def test_edhrec_lookup_escapes_like_metacharacters(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    assert mcp_server._edhrec_ranks(["%"]) == {}
    assert mcp_server._edhrec_ranks(["_____"]) == {}
    ranks = mcp_server._edhrec_ranks(["Cecil, Dark Knight"])
    assert "Cecil, Dark Knight" in ranks


def test_search_cards_facets_with_exact_name(search_db_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(search_db_path))

    payload = json.loads(mcp_server.search_cards(name="Sol Ring", mode="facets"))
    assert payload["mode"] == "facets"
    assert payload["facets"] is not None
    assert payload["facets"]["types"]


def test_missing_database_returns_friendly_error(tmp_path, monkeypatch):
    missing = tmp_path / "missing.sqlite"
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(missing))

    raw = mcp_server.search_cards(name="Sol Ring")
    payload = json.loads(raw) if isinstance(raw, str) else raw
    assert "database" in payload["error"].lower()
    assert "hint" in payload
    assert not missing.exists()

    card = mcp_server.get_card("Sol Ring")
    assert "database" in card["error"].lower()
    assert not missing.exists()


def test_normalize_ci_none_means_colorless():
    assert mcp_server._normalize_ci("none") == ("C", None)
    assert mcp_server._normalize_ci("no filter") == ("", None)


@pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="real AllPrintings.sqlite not present",
)
def test_internal_composition_bypasses_50_row_clamp(monkeypatch):
    real_file = (
        REAL_DB if REAL_DB.is_file() else next(REAL_DB.glob("*.sqlite"))
    )
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(real_file))
    rows = mcp_server._compose_fragment_rows("draw a card", limit=60)
    assert len(rows) == 60
