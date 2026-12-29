"""Deck Builder add paths: deduplicated printing lookup + Maybeboard overflow."""

from __future__ import annotations

import json
import sqlite3

import pytest

import app as app_module
from mtg import shared
from mtg.blueprints import decks as decks_module
from tests.fixtures import build_search_db


@pytest.fixture()
def search_db_path(tmp_path):
    return build_search_db(tmp_path / "search.sqlite")


@pytest.fixture()
def client(search_db_path, monkeypatch, tmp_path):
    monkeypatch.setattr(shared, "db_path", lambda *args, **kwargs: str(search_db_path))
    monkeypatch.setattr(decks_module, "DECKS_DIR", str(tmp_path / "decks"))
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c


def _scryfall_id(search_db_path, name):
    conn = sqlite3.connect(search_db_path)
    try:
        return conn.execute("""
            SELECT ci.scryfallId
            FROM cards c JOIN cardIdentifiers ci ON c.uuid = ci.uuid
            WHERE c.name = ?
            LIMIT 1
        """, (name,)).fetchone()[0]
    finally:
        conn.close()


def _card_uuid(search_db_path, name):
    conn = sqlite3.connect(search_db_path)
    try:
        return conn.execute(
            "SELECT uuid FROM cards WHERE name = ? LIMIT 1", (name,)
        ).fetchone()[0]
    finally:
        conn.close()


def _save_deck(client, name, cards=None, sections=None):
    return client.post("/api/deck/save", json={
        "name": name,
        "cards": cards or [],
        "sections": sections or {},
    })


def _full_main_deck():
    return [
        {"uuid": f"card-{i}", "name": f"Card {i}", "quantity": 1}
        for i in range(100)
    ]


# --------------------------------------------------------------------------- #
# Scryfall UUID lookup (deduplicated DB)
# --------------------------------------------------------------------------- #

def test_lookup_by_uuid_handles_deduplicated_printing_via_name(client, search_db_path):
    # An old-printing UUID that the deduplicated DB does not contain.
    missing_printing = "11111111-1111-1111-1111-111111111111"
    rv = client.post("/api/deck/lookup-by-uuid", json={
        "scryfallId": missing_printing,
        "name": "Lightning Bolt",
    })
    assert rv.status_code == 200
    assert rv.get_json() == {
        "setCode": "2X2",
        "number": "117",
        "uuid": rv.get_json()["uuid"],
        "name": "Lightning Bolt",
    }


def test_lookup_by_uuid_falls_back_to_scryfall_api(client, monkeypatch):
    missing_printing = "22222222-2222-2222-2222-222222222222"
    monkeypatch.setattr(
        decks_module, "_fetch_scryfall_card_name", lambda _sid: "Lightning Bolt"
    )
    rv = client.post("/api/deck/lookup-by-uuid", json={"scryfallId": missing_printing})
    assert rv.status_code == 200
    assert rv.get_json()["setCode"] == "2X2"
    assert rv.get_json()["number"] == "117"


def test_lookup_by_uuid_still_resolves_exact_local_printing(client, search_db_path):
    sid = _scryfall_id(search_db_path, "Lightning Bolt")
    rv = client.post("/api/deck/lookup-by-uuid", json={"scryfallId": sid.upper()})
    assert rv.status_code == 200
    assert rv.get_json()["name"] == "Lightning Bolt"


def test_lookup_by_uuid_unknown_card_is_404(client, monkeypatch):
    monkeypatch.setattr(decks_module, "_fetch_scryfall_card_name", lambda _sid: "")
    rv = client.post(
        "/api/deck/lookup-by-uuid",
        json={"scryfallId": "33333333-3333-3333-3333-333333333333"},
    )
    assert rv.status_code == 404
    assert "not found in database" in rv.get_json()["error"]


# --------------------------------------------------------------------------- #
# Main-deck overflow
# --------------------------------------------------------------------------- #

def test_add_card_overflows_to_new_maybeboard(client):
    assert _save_deck(client, "Full Deck", _full_main_deck()).status_code == 200

    rv = client.post("/api/deck/add-card", json={
        "deck": "Full Deck",
        "setCode": "2X2",
        "number": "117",
    })
    assert rv.status_code == 200
    data = rv.get_json()
    assert data["overflow"] is True
    assert data["section"] == "Maybeboard"
    assert data["createdSection"] is True

    saved = client.get("/api/deck/list").get_json()
    deck = next(d for d in saved if d["name"] == "Full Deck")
    assert len(deck["cards"]) == 100
    assert deck["sections"]["Maybeboard"][0]["name"] == "Lightning Bolt"


def test_add_card_honors_saved_overflow_section(client):
    assert client.post("/api/deck/save", json={
        "name": "Full Deck",
        "cards": _full_main_deck(),
        "sections": {"Sideboard": []},
        "overflowSection": "Sideboard",
    }).status_code == 200

    rv = client.post("/api/deck/add-card", json={
        "deck": "Full Deck",
        "setCode": "2X2",
        "number": "117",
    })
    assert rv.status_code == 200
    assert rv.get_json()["section"] == "Sideboard"
    assert rv.get_json()["overflow"] is True


def test_explicit_section_overrides_overflow(client):
    assert _save_deck(
        client,
        "Full Deck",
        _full_main_deck(),
        sections={"Sideboard": []},
    ).status_code == 200

    rv = client.post("/api/deck/add-card", json={
        "deck": "Full Deck",
        "section": "Sideboard",
        "setCode": "2X2",
        "number": "117",
    })
    assert rv.status_code == 200
    data = rv.get_json()
    assert data["overflow"] is False
    assert data["section"] == "Sideboard"

    saved = client.get("/api/deck/list").get_json()
    deck = next(d for d in saved if d["name"] == "Full Deck")
    assert deck["sections"]["Sideboard"][0]["name"] == "Lightning Bolt"
    assert "Maybeboard" not in deck["sections"]


def test_allow_overflow_false_keeps_full_deck_error(client):
    assert _save_deck(client, "Full Deck", _full_main_deck()).status_code == 200

    rv = client.post("/api/deck/add-card", json={
        "deck": "Full Deck",
        "setCode": "2X2",
        "number": "117",
        "allowOverflow": False,
    })
    assert rv.status_code == 409
    assert "full" in rv.get_json()["error"].lower()


# --------------------------------------------------------------------------- #
# Commander must not also be in the main deck
# --------------------------------------------------------------------------- #

def test_add_card_rejects_current_commander(client, search_db_path):
    commander_uuid = _card_uuid(search_db_path, "Lightning Bolt")
    assert client.post("/api/deck/save", json={
        "name": "Commander Deck",
        "commander": {
            "uuid": commander_uuid,
            "setCode": "2X2",
            "number": "117",
            "name": "Lightning Bolt",
        },
        "cards": [],
        "sections": {},
    }).status_code == 200

    rv = client.post("/api/deck/add-card", json={
        "deck": "Commander Deck",
        "setCode": "2X2",
        "number": "117",
    })
    assert rv.status_code == 409
    assert "already your commander" in rv.get_json()["error"]

    deck = next(
        d for d in client.get("/api/deck/list").get_json()
        if d["name"] == "Commander Deck"
    )
    assert deck["cards"] == []


def test_save_strips_stale_commander_copy_from_main(client):
    assert client.post("/api/deck/save", json={
        "name": "Legacy Commander Deck",
        "commander": {
            "uuid": "cmdr-uuid",
            "name": "The General",
            "isLegendary": True,
            "isCreature": True,
        },
        "cards": [
            {"uuid": "cmdr-uuid", "name": "The General", "quantity": 1},
            {"uuid": "sol-ring", "name": "Sol Ring", "quantity": 1},
        ],
        "sections": {},
    }).status_code == 200

    deck = next(
        d for d in client.get("/api/deck/list").get_json()
        if d["name"] == "Legacy Commander Deck"
    )
    assert [c["name"] for c in deck["cards"]] == ["Sol Ring"]


# --------------------------------------------------------------------------- #
# Saved deck Game Changer annotations
# --------------------------------------------------------------------------- #

def test_saved_deck_list_annotates_game_changers_without_changing_hash(
    client, tmp_path
):
    cards = [
        {"uuid": "gc-1", "name": "Rhystic Study", "quantity": 1},
        {"uuid": "gc-2", "name": "Ancient Tomb", "quantity": 1},
        {"uuid": "gc-3", "name": "Sol Ring", "quantity": 1},
    ]
    response = _save_deck(client, "GC Deck", cards=cards)
    assert response.status_code == 200
    saved_hash = response.get_json()["hash"]

    listed = next(
        d for d in client.get("/api/deck/list").get_json()
        if d["name"] == "GC Deck"
    )
    assert listed["_contentHash"] == saved_hash
    by_name = {card["name"]: card for card in listed["cards"]}
    assert by_name["Rhystic Study"]["isGameChanger"] is True
    assert by_name["Rhystic Study"]["gameChangerCategory"] == "Resource Advantage"
    assert by_name["Rhystic Study"]["gameChangerCategories"] == ["Resource Advantage"]
    assert by_name["Ancient Tomb"]["gameChangerCategories"] == ["Permanent Fast Mana"]
    assert by_name["Sol Ring"]["isGameChanger"] is False
    assert by_name["Sol Ring"]["gameChangerCategories"] == []

    # Derived annotations are in-memory only and never written back to disk.
    disk = json.loads((tmp_path / "decks" / "GC_Deck.json").read_text())
    assert all("isGameChanger" not in card for card in disk["cards"])


def test_card_lookup_responses_include_game_changer_metadata(client):
    lookup = client.post("/api/deck/card-lookup", json={
        "setCode": "PCY", "number": "45",
    })
    assert lookup.status_code == 200
    payload = lookup.get_json()
    assert payload["isGameChanger"] is True
    assert payload["gameChangerCategories"] == ["Resource Advantage"]

    by_name = client.post("/api/deck/lookup-by-name", json={"name": "Sol Ring"})
    assert by_name.status_code == 200
    payload = by_name.get_json()
    assert payload["isGameChanger"] is False
    assert payload["gameChangerCategories"] == []
