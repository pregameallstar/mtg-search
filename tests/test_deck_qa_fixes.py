"""Regressions for the Deck Builder / Deck Doctor QA deep-dive items."""

from __future__ import annotations

import json
import os
import sqlite3

import pytest

import app as app_module
import mtg.deck_versions as deck_versions
import mtg.review_cache as review_cache
from mtg import shared
from mtg.blueprints import deck_versions as versions_module
from mtg.blueprints import decks as decks_module
from mtg.deck_versions import (
    _version_files,
    compare_decks,
    list_versions,
    load_version,
    write_version,
)
from mtg.storage import write_json_atomic
from tests.fixtures import build_search_db


@pytest.fixture()
def search_db_path(tmp_path):
    return build_search_db(tmp_path / "search.sqlite")


@pytest.fixture()
def client(search_db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(shared, "db_path", lambda *args, **kwargs: str(search_db_path))
    monkeypatch.setattr(decks_module, "DECKS_DIR", str(tmp_path / "decks"))
    monkeypatch.setattr(versions_module, "DECKS_DIR", str(tmp_path / "decks"))
    (tmp_path / "decks").mkdir()
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c


def _card(name, uuid=None, qty=1, **over):
    base = {
        "uuid": uuid or name.lower().replace(" ", "-"),
        "name": name,
        "setCode": "TST",
        "number": "1",
        "quantity": qty,
        "manaValue": 2,
        "types": "Creature",
        "type": "Creature",
        "text": "",
        "colorIdentity": "W",
        "supertypes": "",
        "legalities": {"commander": "Legal"},
    }
    base.update(over)
    return base


def _deck(name="Deck A", cards=None, sections=None, **over):
    data = {
        "name": name,
        "commander": {
            "uuid": "cmdr",
            "name": "Commander",
            "type": "Legendary Creature — Human",
            "types": "Creature",
            "colorIdentity": "W",
            "manaValue": 4,
            "supertypes": "Legendary",
            "legalities": {"commander": "Legal"},
        },
        "cards": cards if cards is not None else [_card("Sol Ring")],
        "sections": sections or {},
    }
    data.update(over)
    return data


# --------------------------------------------------------------------------- #
# D-2 / D-3: restore policy and cross-deck ownership
# --------------------------------------------------------------------------- #

def test_restore_preserves_deck_doctor_brief_fields(client, tmp_path):
    decks = tmp_path / "decks"
    write_json_atomic(decks / "Deck_A.json", _deck("Deck A", [_card("Sol Ring")]))
    filename = client.post(
        "/api/deck/versions/snapshot", json={"name": "Deck A"}
    ).get_json()["filename"]

    # Deck Doctor later writes the brief and the builder adds a card.
    current = _deck("Deck A", [_card("Sol Ring"), _card("Cultivate")])
    current["reviewNotes"] = "Rule 0: no extra turns."
    current["reviewNotesUpdatedAt"] = "2026-01-01T00:00:00+00:00"
    current["deckBrief"] = {"version": 1, "notes": "Rule 0: no extra turns."}
    write_json_atomic(decks / "Deck_A.json", current)

    response = client.post("/api/deck/versions/restore", json={
        "deck": "Deck A", "filename": filename,
    })
    assert response.status_code == 200
    saved = json.loads((decks / "Deck_A.json").read_text())
    assert saved["reviewNotes"] == "Rule 0: no extra turns."
    assert saved["deckBrief"]["notes"] == "Rule 0: no extra turns."
    assert len(saved["cards"]) == 1  # cards still rolled back


def test_versions_from_another_deck_are_rejected(client, tmp_path):
    decks = tmp_path / "decks"
    write_json_atomic(decks / "Deck_A.json", _deck("Deck A"))
    write_json_atomic(decks / "Deck_B.json", _deck("Deck B", [_card("Wrath of God")]))
    filename = client.post(
        "/api/deck/versions/snapshot", json={"name": "Deck A"}
    ).get_json()["filename"]

    assert client.get(
        f"/api/deck/version?deck=Deck B&filename={filename}"
    ).status_code == 404
    assert client.post("/api/deck/versions/restore", json={
        "deck": "Deck B", "filename": filename,
    }).status_code == 404
    assert client.get(
        f"/api/deck/version/diff?deck=Deck B&filename={filename}"
    ).status_code == 404
    # Deck B was not touched.
    still_b = json.loads((decks / "Deck_B.json").read_text())
    assert still_b["name"] == "Deck B"

    directory = str(tmp_path / "snapshots")
    assert write_version(directory, _deck("Deck A"), force=True)[0]
    only_a = _version_files(directory, "Deck B")
    assert only_a == []
    assert load_version(directory, _version_files(directory, "Deck A")[0], "Deck B") is None


# --------------------------------------------------------------------------- #
# D-6: optimistic concurrency on full-deck saves
# --------------------------------------------------------------------------- #

def test_stale_deck_save_returns_conflict_with_current_deck(client, tmp_path):
    decks = tmp_path / "decks"
    response = client.post("/api/deck/save", json=_deck("Deck A"))
    assert response.status_code == 200
    first_hash = response.get_json()["hash"]
    assert first_hash

    # Another tab/page changes the deck server-side.
    changed = _deck("Deck A", [_card("Sol Ring"), _card("Cultivate")])
    write_json_atomic(decks / "Deck_A.json", changed)

    stale = _deck("Deck A", [_card("Sol Ring")])
    stale["baseHash"] = first_hash
    conflict = client.post("/api/deck/save", json=stale)
    assert conflict.status_code == 409
    payload = conflict.get_json()
    assert payload["code"] == "conflict"
    assert payload["hash"] != first_hash
    assert [card["name"] for card in payload["deck"]["cards"]] == ["Sol Ring", "Cultivate"]

    # Retrying with the fresh hash succeeds and returns a new token.
    fresh = client.get("/api/deck/list").get_json()[0]["_contentHash"]
    stale["baseHash"] = fresh
    saved = client.post("/api/deck/save", json=stale)
    assert saved.status_code == 200
    assert saved.get_json()["hash"] != fresh


def test_deck_save_accepts_if_match_header(client, tmp_path, monkeypatch):
    response = client.post("/api/deck/save", json=_deck("Deck A"))
    base_hash = response.get_json()["hash"]
    stale = _deck("Deck A", [_card("Sol Ring"), _card("Cultivate")])
    write_json_atomic(tmp_path / "decks" / "Deck_A.json", stale)
    mismatch = client.post(
        "/api/deck/save",
        json=_deck("Deck A"),
        headers={"If-Match": base_hash},
    )
    assert mismatch.status_code == 409


# --------------------------------------------------------------------------- #
# D-8 / D-1: section-name validation
# --------------------------------------------------------------------------- #

def test_add_card_rejects_prototype_section_names(client, tmp_path):
    assert client.post("/api/deck/save", json=_deck("Deck A")).status_code == 200
    for section in ("__proto__", "constructor", "prototype"):
        response = client.post("/api/deck/add-card", json={
            "deck": "Deck A", "section": section,
            "setCode": "2X2", "number": "117",
        })
        assert response.status_code == 400
    saved = json.loads((tmp_path / "decks" / "Deck_A.json").read_text())
    assert "__proto__" not in saved.get("sections", {})


# --------------------------------------------------------------------------- #
# D-9 / D-15 / D-16: version robustness, retention, richer diffs
# --------------------------------------------------------------------------- #

def test_malformed_quantity_does_not_break_versions_or_diff(client, tmp_path):
    deck = _deck("Deck A", [_card("Sol Ring", qty="2x")])
    write_json_atomic(tmp_path / "decks" / "Deck_A.json", deck)
    snapshot = client.post("/api/deck/versions/snapshot", json={"name": "Deck A"})
    assert snapshot.status_code == 200
    filename = snapshot.get_json()["filename"]
    assert client.get("/api/deck/versions?deck=Deck A").status_code == 200
    assert client.get(
        f"/api/deck/version/diff?deck=Deck A&filename={filename}"
    ).status_code == 200


def test_version_listing_filters_by_deck_and_prunes_to_retention(tmp_path, monkeypatch):
    directory = str(tmp_path / "versions")
    os.makedirs(directory)
    write_json_atomic(os.path.join(directory, "Other_Deck__20200101T000000Z__deadbeef.json"), {
        "deck": "Other Deck", "createdAt": "2020-01-01T00:00:00+00:00",
        "contentHash": "deadbeef", "snapshot": {"name": "Other Deck"},
    })
    assert _version_files(directory, "Deck A") == []

    monkeypatch.setattr(deck_versions, "RETENTION_PER_DECK", 2)
    for index in range(4):
        deck = _deck("Deck A", [_card(f"Card {index}")])
        filename, reason = write_version(directory, deck, force=True)
        assert reason == "created" and filename
    versions = list_versions(directory, "Deck A")
    assert len(versions) == 2
    # The other deck's snapshot survives pruning.
    assert os.path.exists(os.path.join(directory, "Other_Deck__20200101T000000Z__deadbeef.json"))


def test_compare_decks_reports_moves_marks_tags_notes_and_printing_swaps():
    a = _deck("A", [
        _card("Move Me", uuid="move"),
        _card("Mark Me", uuid="mark"),
        _card("Tag Me", uuid="tag"),
        _card("Note Me", uuid="note"),
        _card("Print Me", uuid="old-print", setCode="OLD", number="1"),
    ])
    b = _deck("B", [
        _card("Mark Me", uuid="mark", markedForRemoval=True),
        _card("Tag Me", uuid="tag", tags=["Ramp", "Core"]),
        _card("Note Me", uuid="note", note="Keep an eye on this."),
        _card("Print Me", uuid="new-print", setCode="NEW", number="9"),
    ], sections={"Sideboard": [_card("Move Me", uuid="move")]})

    comparison = compare_decks(a, b)
    summary = comparison["summary"]
    assert summary["moved"] == 1
    assert summary["marked"] == 1
    assert summary["retagged"] == 1
    assert summary["notes"] == 1
    assert summary["printing"] == 1
    assert summary["added"] == 0
    assert summary["removed"] == 0
    assert comparison["moves"][0]["from"] == "main"
    assert comparison["moves"][0]["to"] == "Sideboard"
    assert comparison["marked"][0]["to"] is True
    assert comparison["retagged"][0]["to"] == ["core", "ramp"]
    assert comparison["notes"][0]["to"] == "Keep an eye on this."
    assert comparison["printing"][0]["from"]["setCode"] == "OLD"
    assert comparison["printing"][0]["to"]["setCode"] == "NEW"


# --------------------------------------------------------------------------- #
# D-10 / D-14: authoritative Scryfall resolution and TTL cache
# --------------------------------------------------------------------------- #

V4_ID = "8f9b1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d"


def test_lookup_by_uuid_prefers_scryfall_over_dropped_name_hint(client, monkeypatch):
    monkeypatch.setattr(decks_module, "_fetch_scryfall_card_name", lambda _sid: "Lightning Bolt")
    response = client.post("/api/deck/lookup-by-uuid", json={
        "scryfallId": V4_ID,
        "name": "Sol Ring",
    })
    assert response.status_code == 200
    assert response.get_json()["name"] == "Lightning Bolt"


def test_scryfall_name_cache_stores_negative_results(client, monkeypatch):
    decks_module._scryfall_name_cache.clear()
    decks_module._scryfall_last_status.clear()
    calls = []

    def missing(_sid):
        calls.append(_sid)
        return "", "not_found"

    monkeypatch.setattr(decks_module, "_request_scryfall_card_name", missing)
    first = decks_module._fetch_scryfall_card_name(V4_ID)
    second = decks_module._fetch_scryfall_card_name(V4_ID)
    assert first == second == ""
    assert calls == [V4_ID]

    other = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
    monkeypatch.setattr(
        decks_module, "_request_scryfall_card_name",
        lambda _sid: ("Lightning Bolt", "ok"),
    )
    assert decks_module._fetch_scryfall_card_name(other) == "Lightning Bolt"


def test_lookup_by_uuid_distinguishes_network_failure(client, monkeypatch):
    decks_module._scryfall_name_cache.clear()
    decks_module._scryfall_last_status.clear()
    monkeypatch.setattr(
        decks_module, "_request_scryfall_card_name",
        lambda _sid: ("", "error"),
    )
    response = client.post("/api/deck/lookup-by-uuid", json={"scryfallId": V4_ID})
    assert response.status_code == 502
    assert response.get_json()["code"] == "scryfall_unavailable"


# --------------------------------------------------------------------------- #
# R-10: review cache eviction policy
# --------------------------------------------------------------------------- #

@pytest.fixture()
def clean_review_cache():
    review_cache._jobs.clear()
    yield
    review_cache._jobs.clear()


def test_review_cache_evicts_terminal_jobs_before_running(clean_review_cache):
    ids = [review_cache.create_job() for _ in range(review_cache._CAP)]
    review_cache.update(ids[0], status="running")
    review_cache.update(ids[1], status="done")
    new_id = review_cache.create_job()
    assert review_cache.get(ids[1]) is None
    assert review_cache.get(ids[0]) is not None
    assert review_cache.get(new_id) is not None


def test_review_cache_expires_stale_terminal_jobs(clean_review_cache):
    job_id = review_cache.create_job()
    review_cache.update(job_id, status="done",
                        createdAt="2000-01-01T00:00:00+00:00")
    review_cache.create_job()
    assert review_cache.get(job_id) is None


# --------------------------------------------------------------------------- #
# Power intent persistence (builder -> /api/deck/brief)
# --------------------------------------------------------------------------- #

def test_deck_brief_endpoint_persists_intent_without_touching_cards(client, tmp_path):
    assert client.post("/api/deck/save", json=_deck()).get_json()["success"] is True
    path = tmp_path / "decks" / "Deck_A.json"
    before = json.loads(path.read_text())

    response = client.post("/api/deck/brief", json={
        "name": "Deck A",
        "brief": {
            "version": 1,
            "archetype": "combo",
            "win_plans": ["combo"],
            "commander_role": "engine",
            "plan_cards": ["Sol Ring"],
        },
        "baseBriefUpdatedAt": "",
    })
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["brief"]["commander_role"] == "engine"
    assert payload["briefUpdatedAt"]

    after = json.loads(path.read_text())
    assert after["deckBrief"]["archetype"] == "combo"
    assert after["deckBrief"]["plan_cards"] == ["Sol Ring"]
    assert after["cards"] == before["cards"]
    assert after["commander"] == before["commander"]


def test_deck_brief_endpoint_uses_timestamp_as_conflict_token(client):
    client.post("/api/deck/save", json=_deck())
    first = client.post("/api/deck/brief", json={
        "name": "Deck A",
        "brief": {"version": 1, "archetype": "control", "win_plans": ["combat"]},
        "baseBriefUpdatedAt": "",
    }).get_json()
    token = first["briefUpdatedAt"]
    assert token

    stale = client.post("/api/deck/brief", json={
        "name": "Deck A",
        "brief": {"version": 1, "archetype": "aggro", "win_plans": ["combat"]},
        "baseBriefUpdatedAt": "",
    })
    assert stale.status_code == 409
    assert stale.get_json()["code"] == "conflict"

    fresh = client.post("/api/deck/brief", json={
        "name": "Deck A",
        "brief": {"version": 1, "archetype": "aggro", "win_plans": ["combat"]},
        "baseBriefUpdatedAt": token,
    })
    assert fresh.status_code == 200


def test_deck_brief_endpoint_validation_and_missing_deck(client):
    assert client.post("/api/deck/brief", json={}).status_code == 400
    assert client.post("/api/deck/brief", json={"name": "Deck A"}).status_code == 400
    missing = client.post("/api/deck/brief", json={
        "name": "Missing",
        "brief": {"version": 1, "archetype": "combo"},
    })
    assert missing.status_code == 404


# --------------------------------------------------------------------------- #
# Latest goldfish run (replace-only, no history)
# --------------------------------------------------------------------------- #

def _goldfish(seed=1, signature="sig-1"):
    return {
        "signature": signature,
        "result": {"simulations": 2000, "turns": 8, "seed": seed},
    }


def test_deck_goldfish_endpoint_saves_and_replaces(client, tmp_path):
    save = client.post("/api/deck/save", json=_deck()).get_json()
    assert save["success"] is True
    saved_hash = save["hash"]
    path = tmp_path / "decks" / "Deck_A.json"

    first = client.post("/api/deck/goldfish", json={
        "name": "Deck A",
        "goldfish": _goldfish(seed=1),
    })
    assert first.status_code == 200
    saved = json.loads(path.read_text())
    assert saved["goldfish"]["signature"] == "sig-1"
    assert saved["goldfish"]["result"]["seed"] == 1
    assert saved["goldfish"]["updatedAt"]
    assert saved["goldfish"]["deckHash"] == saved_hash

    second = client.post("/api/deck/goldfish", json={
        "name": "Deck A",
        "goldfish": _goldfish(seed=2, signature="sig-2"),
    })
    assert second.status_code == 200
    saved = json.loads(path.read_text())
    assert saved["goldfish"]["signature"] == "sig-2"
    assert saved["goldfish"]["result"]["seed"] == 2
    assert "goldfishHistory" not in saved


def test_deck_goldfish_endpoint_clear_and_validation(client, tmp_path):
    client.post("/api/deck/save", json=_deck())
    client.post("/api/deck/goldfish", json={
        "name": "Deck A",
        "goldfish": _goldfish(),
    })
    cleared = client.post("/api/deck/goldfish", json={
        "name": "Deck A",
        "goldfish": None,
    })
    assert cleared.status_code == 200
    saved = json.loads((tmp_path / "decks" / "Deck_A.json").read_text())
    assert "goldfish" not in saved

    assert client.post("/api/deck/goldfish", json={}).status_code == 400
    assert client.post("/api/deck/goldfish", json={"name": "Deck A"}).status_code == 400
    assert client.post("/api/deck/goldfish", json={
        "name": "Deck A", "goldfish": {"result": "nope"},
    }).status_code == 400
    missing = client.post("/api/deck/goldfish", json={
        "name": "Missing", "goldfish": _goldfish(),
    })
    assert missing.status_code == 404


def test_full_deck_save_preserves_the_saved_goldfish(client, tmp_path):
    client.post("/api/deck/save", json=_deck())
    client.post("/api/deck/goldfish", json={
        "name": "Deck A",
        "goldfish": _goldfish(seed=3, signature="current"),
    })
    stale = _deck()
    stale["goldfish"] = _goldfish(seed=99, signature="stale")
    assert client.post("/api/deck/save", json=stale).status_code == 200
    saved = json.loads((tmp_path / "decks" / "Deck_A.json").read_text())
    assert saved["goldfish"]["signature"] == "current"
    assert saved["goldfish"]["result"]["seed"] == 3


def test_goldfish_run_does_not_change_the_deck_save_hash(client):
    first = client.post("/api/deck/save", json=_deck()).get_json()["hash"]
    client.post("/api/deck/goldfish", json={
        "name": "Deck A",
        "goldfish": _goldfish(),
    })
    listed = client.get("/api/deck/list").get_json()[0]
    assert listed["_contentHash"] == first


def test_version_snapshot_omits_the_goldfish(tmp_path):
    deck = _deck()
    deck["goldfish"] = _goldfish()
    directory = str(tmp_path / "versions")
    filename, reason = write_version(directory, deck, force=True)
    assert reason == "created"
    payload = json.loads((tmp_path / "versions" / filename).read_text())
    assert "goldfish" not in payload["snapshot"]


def test_deck_goldfish_keeps_a_long_deck_signature(client, tmp_path):
    client.post("/api/deck/save", json=_deck())
    signature = "x" * 6000
    response = client.post("/api/deck/goldfish", json={
        "name": "Deck A",
        "goldfish": {"signature": signature, "result": {"simulations": 1}},
    })
    assert response.status_code == 200
    saved = json.loads((tmp_path / "decks" / "Deck_A.json").read_text())
    assert saved["goldfish"]["signature"] == signature
