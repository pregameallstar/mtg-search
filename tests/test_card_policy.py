"""Administrator-managed banned list and Game Changer category tests."""

from __future__ import annotations

import json
import sqlite3

import pytest

import app as app_module
from mtg import card_policy
from mtg import shared
from mtg.bracket import estimate_bracket
from mtg.bracket_rules import (
    active_game_changer_names,
    game_changer_categories,
    game_changer_category,
    game_changer_category_order,
    is_game_changer,
)
from mtg.card_query import build_search_query, run_search
from mtg.deck_rules import validate_deck
from mtg.deck_stats import deck_fingerprint
from tests.fixtures import build_search_db


@pytest.fixture()
def policy_file(tmp_path, monkeypatch):
    path = tmp_path / "card_policy.json"
    monkeypatch.setattr(card_policy, "POLICY_FILE", str(path))
    card_policy.clear_cache()
    yield path
    card_policy.clear_cache()


@pytest.fixture()
def search_db(tmp_path):
    path = build_search_db(tmp_path / "search.sqlite")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture()
def client(tmp_path, monkeypatch, policy_file):
    db_path = build_search_db(tmp_path / "search.sqlite")
    monkeypatch.setattr(shared, "db_path", lambda *args, **kwargs: str(db_path))
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as test_client:
        yield test_client


def _card(name, *, legalities=None, legal=True, **over):
    base = {
        "name": name,
        "type": "Creature",
        "types": "Creature",
        "colorIdentity": "W",
        "supertypes": "",
        "text": "",
        "quantity": 1,
        "legalities": {"commander": "Banned" if not legal else "Legal"},
    }
    if legalities is not None:
        base["legalities"] = legalities
    base.update(over)
    return base


def _deck(cards, commander=None):
    commander = commander or {
        "name": "Test Commander",
        "type": "Legendary Creature — Human",
        "types": "Creature",
        "colorIdentity": "W",
        "supertypes": "Legendary",
        "text": "",
        "legalities": {"commander": "Legal"},
    }
    return {"name": "Policy Deck", "commander": commander, "cards": cards, "sections": {}}


def test_default_policy_matches_builtin_game_changers(policy_file):
    assert not policy_file.exists()
    assert card_policy.policy_is_authoritative() is False
    assert is_game_changer("Entomb") is True
    assert is_game_changer({"name": "Biorhythm", "isGameChanger": 1}) is False
    assert game_changer_category("Entomb") == "Tutors"
    assert "Permanent Fast Mana" in game_changer_category_order()


def test_admin_can_update_game_changers_and_categories(policy_file):
    categories = {
        "Tutors": ["Entomb"],
        "Permanent Fast Mana": ["Ancient Tomb", "Sol Ring"],
        "Future Category": ["Griselbrand"],
    }
    card_policy.save_policy({"gameChangerCategories": categories})
    assert policy_file.exists()

    assert card_policy.policy_is_authoritative() is True
    assert is_game_changer("Sol Ring") is True
    assert game_changer_categories("Sol Ring") == ("Permanent Fast Mana",)
    assert game_changer_category("Griselbrand") == "Future Category"
    # Old built-in list entries not present in the custom policy are gone.
    assert is_game_changer("Rhystic Study") is False
    assert game_changer_category_order() == (
        "Tutors", "Permanent Fast Mana", "Future Category",
    )
    assert active_game_changer_names() == {"Entomb", "Ancient Tomb", "Sol Ring", "Griselbrand"}

    # Sol Ring in the administrator's Permanent Fast Mana category now drives
    # the bracket limit even though it is exempt by default.
    result = estimate_bracket([_card("Sol Ring")], target_bracket=3)
    assert result["estimate"] >= 4
    assert any(
        signal["key"] == "permanent_fast_mana" and signal["count"] == 1
        for signal in result["signals"]
    )

    # Add/remove category and card helpers persist too.
    card_policy.add_category("New Axis", ["Mox Opal"])
    assert game_changer_categories("Mox Opal") == ("New Axis",)
    card_policy.remove_game_changer("Mox Opal")
    assert is_game_changer("Mox Opal") is False
    card_policy.remove_category("New Axis")
    assert "New Axis" not in game_changer_category_order()

    card_policy.reset_policy()
    assert card_policy.policy_is_authoritative() is False
    assert is_game_changer("Sol Ring") is False
    assert is_game_changer("Rhystic Study") is True


def test_flat_game_changer_list_updates_membership(policy_file):
    card_policy.save_policy({
        "gameChangers": ["Sol Ring", "Entomb"],
        "banned": [],
    })
    assert is_game_changer("Sol Ring") is True
    assert is_game_changer("Entomb") is True
    assert is_game_changer("Rhystic Study") is False
    assert active_game_changer_names() == {"Sol Ring", "Entomb"}


def test_admin_banned_list_controls_deck_legality_and_search(policy_file, search_db):
    card_policy.save_policy({"banned": ["Sol Ring"]})
    deck = _deck([_card("Sol Ring")] + [_card(f"Card {i}") for i in range(98)])
    result = validate_deck(deck)
    assert any(
        error["code"] == "card_not_legal" and "Sol Ring" in error["message"]
        for error in result["errors"]
    )

    query = build_search_query({"format": "commander", "legality": "legal", "per_page": 50})
    legal_names = [row["name"] for row in run_search(search_db, query)["results"]]
    assert "Sol Ring" not in legal_names
    banned_query = build_search_query({"format": "commander", "legality": "banned"})
    banned_names = [row["name"] for row in run_search(search_db, banned_query)["results"]]
    assert banned_names == ["Sol Ring"]

    # Removing all custom bans restores database status; override a DB-ban to
    # prove the custom list both bans and unbans.
    search_db.execute("UPDATE cardLegalities SET commander = 'Banned' WHERE uuid = (SELECT uuid FROM cards WHERE name = 'Sol Ring')")
    search_db.commit()
    card_policy.save_policy({"banned": []})
    assert card_policy.override_commander_legality("Sol Ring", "Banned") == "Legal"
    deck = _deck([_card("Sol Ring", legalities={"commander": "Banned"})] +
                 [_card(f"Card {i}") for i in range(98)])
    result = validate_deck(deck)
    assert not any(
        error["code"] == "card_not_legal" and "Sol Ring" in error["message"]
        for error in result["errors"]
    )


def test_policy_change_invalidates_deck_fingerprint(policy_file):
    deck = _deck([_card("Sol Ring")] + [_card(f"Card {i}") for i in range(98)])
    before = deck_fingerprint(deck)
    card_policy.save_policy({"banned": ["Sol Ring"]})
    assert deck_fingerprint(deck) != before


def test_config_page_and_policy_api(client):
    page = client.get("/config/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Commander Banned List &amp; Game Changers" in html
    assert 'name="banned_cards"' in html
    assert 'name="gc_category_name"' in html
    assert "Permanent Fast Mana" in html

    with client.session_transaction() as session:
        token = session["_csrf_token"]

    get_policy = client.get("/config/card-policy")
    assert get_policy.status_code == 200
    data = get_policy.get_json()
    assert data["source"] == "builtin"
    assert "Permanent Fast Mana" in data["gameChangerCategories"]
    assert data["bannedSource"] == "database"

    # JSON API update (CSRF via header).
    response = client.post(
        "/config/card-policy",
        json={
            "banned": ["Sol Ring"],
            "gameChangerCategories": {
                "Disruption": ["Cyclonic Rift"],
                "Custom Category": ["Entomb"],
            },
        },
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["policy"]["source"] == "custom"
    assert payload["policy"]["banned"] == ["Sol Ring"]
    assert payload["policy"]["gameChangerCategories"]["Custom Category"] == ["Entomb"]
    assert is_game_changer("Cyclonic Rift") is True
    assert is_game_changer("Rhystic Study") is False

    # Form update via /config/ save_card_policy.
    response = client.post("/config/", data={
        "csrf_token": token,
        "save_card_policy": "1",
        "banned_cards": "Sol Ring\nCyclonic Rift",
        "gc_category_name": ["Disruption", "New Category"],
        "gc_category_cards": ["Cyclonic Rift", "Entomb\nGriselbrand"],
    })
    assert response.status_code == 302
    assert get_policy is not None
    data = client.get("/config/card-policy").get_json()
    assert data["banned"] == ["Cyclonic Rift", "Sol Ring"]
    assert data["gameChangerCategories"]["New Category"] == ["Entomb", "Griselbrand"]
    assert is_game_changer("Griselbrand") is True

    # Category removal via JSON action.
    response = client.post(
        "/config/card-policy",
        json={"action": "remove_category", "category": "New Category"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    assert "New Category" not in response.get_json()["policy"]["gameChangerCategories"]

    # Reset removes custom policy and restores built-ins.
    response = client.post(
        "/config/card-policy",
        json={"action": "reset"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    assert response.get_json()["policy"]["source"] == "builtin"
    assert is_game_changer("Rhystic Study") is True


def test_config_policy_requires_csrf(client):
    response = client.post("/config/card-policy", json={"banned": []})
    assert response.status_code == 403
    response = client.post("/config/", data={"save_card_policy": "1"})
    assert response.status_code == 403
