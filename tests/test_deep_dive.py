"""Deck Deep Dive manifest, HTML, storage, and route tests."""

from __future__ import annotations

import json
import os

import pytest

import app as app_module
import mtg.deep_dive as deep_dive
from mtg import shared
from mtg.blueprints import deep_dive as deep_dive_bp
from mtg.deck_brief import brief_fingerprint, normalize_brief
from mtg.deck_versions import deck_save_hash
from mtg.deep_dive_html import render_html
from mtg.storage import write_json_atomic
from tests.fixtures import build_search_db


@pytest.fixture()
def search_db_path(tmp_path):
    return build_search_db(tmp_path / "search.sqlite")


@pytest.fixture()
def client(search_db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(shared, "db_path", lambda *a, **k: str(search_db_path))
    decks = tmp_path / "decks"
    decks.mkdir()
    reports = tmp_path / "deep_dives"
    reports.mkdir()
    monkeypatch.setattr(deep_dive, "DECKS_DIR", str(decks))
    monkeypatch.setattr(deep_dive, "DEEP_DIVE_DIR", str(reports))
    monkeypatch.setattr(deep_dive, "db_path", lambda *a, **k: str(search_db_path))
    monkeypatch.setattr(deep_dive_bp, "DECKS_DIR", str(decks))
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c


def _deck():
    return {
        "name": "Deep Dive Test",
        "commander": {"name": "Alela, Artful Provocateur"},
        "cards": [
            {"name": "Sol Ring", "quantity": 1},
            {"name": "Rhystic Study", "quantity": 1},
            {"name": "Wrath of God", "quantity": 1},
        ],
        "sections": {},
        "deckBrief": {
            "version": 1,
            "archetype": "control",
            "win_plans": ["combat"],
            "commander_role": "engine",
        },
    }


def _minimal_manifest():
    return {
        "version": 1,
        "generatedAt": "2026-01-01T00:00:00+00:00",
        "deck": {
            "name": "Test Deck",
            "commander": {"name": "Test Commander"},
            "cards": [
                {"name": "Sol Ring", "quantity": 1, "type": "Artifact",
                 "manaCost": "{1}", "manaValue": 1},
            ],
        },
        "brief": {},
        "audit": {
            "health": {"score": 70},
            "bracket": {"estimate": 3, "signals": [], "salt": {}},
            "curve": {"buckets": {"1": 1}, "averageMv": 2.5, "landCount": 36, "rampCount": 8},
            "counts": {"total": 2},
            "roleGaps": [],
            "warnings": [],
        },
        "profile": {"version": 1, "axes": [], "commentary": [], "caveats": []},
        "review": {"usedLlm": False, "analysis": None, "candidates": {}, "cuts": []},
        "commanderEval": None,
        "images": {"commander": "", "keyCards": []},
        "provenance": {"deckHash": "abc", "briefHash": "def"},
    }


def test_render_html_contains_core_sections():
    html = render_html(_minimal_manifest())
    assert "Test Deck" in html
    assert "Executive summary" in html
    assert "Power profile" in html
    assert "Deck Doctor" in html
    assert "Decklist" not in html
    assert "Method and provenance" in html
    assert "How to read this report" in html
    assert "How to read Mana Development" in html
    assert "dashed shape" not in html
    assert "per-turn number" in html
    assert "best-case mana test" in html
    assert "id='theme-toggle'" in html
    assert 'data-theme="dark"' in html
    assert "prefers-color-scheme" in html
    assert "http://" not in html.replace("http://www.w3.org", "")


def test_save_load_and_staleness(tmp_path, monkeypatch):
    monkeypatch.setattr(deep_dive, "DEEP_DIVE_DIR", str(tmp_path / "reports"))
    deck = {"name": "Test", "cards": [], "commander": {}, "deckBrief": {}}
    manifest = {
        "version": 1,
        "generatedAt": "2026-01-01T00:00:00+00:00",
        "deck": {"name": "Test"},
        "provenance": {
            "deckHash": deck_save_hash(deck),
            "briefHash": brief_fingerprint(normalize_brief({})),
            "goldfishSignature": "",
        },
    }
    deep_dive.save_report("Test", manifest, "<html>ok</html>")
    loaded = deep_dive.load_report("Test")
    assert loaded["deck"]["name"] == "Test"
    stale, _ = deep_dive.report_is_stale(loaded, deck)
    assert stale is False

    changed = dict(deck)
    changed["cards"] = [{"name": "Sol Ring", "quantity": 1}]
    stale, reason = deep_dive.report_is_stale(loaded, changed)
    assert stale is True
    assert "deck list" in reason


def test_generate_report_builds_a_manifest(client, tmp_path, monkeypatch):
    write_json_atomic(tmp_path / "decks" / "Deep_Dive_Test.json", _deck())
    monkeypatch.setattr(
        deep_dive,
        "candidate_adds",
        lambda db, deck, audit, options: {
            "Ramp": [{"name": "Sol Ring", "manaValue": 1, "type": "Artifact"}],
        },
    )
    summary = deep_dive.generate_report(
        "Deep Dive Test", options={"use_llm": False}
    )
    assert summary["deck"] == "Deep Dive Test"
    manifest = deep_dive.load_report("Deep Dive Test")
    assert manifest["deck"]["name"] == "Deep Dive Test"
    assert "cards" not in manifest["deck"]
    assert manifest["review"]["candidates"]["Ramp"][0]["name"] == "Sol Ring"
    assert manifest["profile"]["readiness"]["simulationRan"] is False
    assert manifest["provenance"]["deckHash"]


def test_deep_dive_routes_generate_status_and_export(client, tmp_path, monkeypatch):
    write_json_atomic(tmp_path / "decks" / "Deep_Dive_Test.json", _deck())
    monkeypatch.setattr(
        deep_dive,
        "candidate_adds",
        lambda db, deck, audit, options: {},
    )
    response = client.post(
        "/api/deck/deep-dive/generate",
        json={"name": "Deep Dive Test", "use_llm": False},
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["report"]["deck"] == "Deep Dive Test"

    status = client.get("/api/deck/deep-dive/status?deck=Deep%20Dive%20Test")
    assert status.status_code == 200
    data = status.get_json()
    assert data["available"] is True
    assert data["stale"] is False

    html = client.get("/api/deck/deep-dive/export?deck=Deep%20Dive%20Test&format=html&inline=1")
    assert html.status_code == 200
    assert b"Deep Dive" in html.data
    assert b"Executive summary" in html.data

    manifest = client.get("/api/deck/deep-dive/export?deck=Deep%20Dive%20Test&format=json")
    assert manifest.status_code == 200
    assert json.loads(manifest.data)["deck"]["name"] == "Deep Dive Test"


def test_ai_review_failure_still_produces_a_report(client, tmp_path, monkeypatch):
    write_json_atomic(tmp_path / "decks" / "Deep_Dive_Test.json", _deck())
    monkeypatch.setattr(deep_dive, "candidate_adds", lambda *a, **k: {})
    summary = deep_dive.generate_report(
        "Deep Dive Test",
        options={"use_llm": True, "llm": {"api_key": ""}},
    )
    assert summary["deck"] == "Deep Dive Test"
    manifest = deep_dive.load_report("Deep Dive Test")
    assert manifest["review"]["usedLlm"] is False
    assert "API key" in (manifest["review"]["llmError"] or "")


def test_ai_route_runs_as_a_progress_job(client, tmp_path, monkeypatch):
    import time

    write_json_atomic(tmp_path / "decks" / "Deep_Dive_Test.json", _deck())

    def fake_generate(name, *, options=None, progress=None):
        if progress:
            progress(1, "Working…")
        return {
            "deck": name,
            "generatedAt": "2026-01-01T00:00:00+00:00",
            "usedLlm": False,
        }

    monkeypatch.setattr(deep_dive_bp, "generate_report", fake_generate)
    response = client.post(
        "/api/deck/deep-dive/generate",
        json={"name": "Deep Dive Test", "use_llm": True},
    )
    assert response.status_code == 202
    job_id = response.get_json()["jobId"]

    data = None
    for _ in range(100):
        data = client.get(f"/api/deck/deep-dive/progress?jobId={job_id}").get_json()
        if data["status"] in ("done", "error"):
            break
        time.sleep(0.02)
    assert data["status"] == "done"
    result = client.get(f"/api/deck/deep-dive/result?jobId={job_id}").get_json()
    assert result["report"]["deck"] == "Deep Dive Test"


def test_saved_decks_shows_a_deep_dive_badge(client, tmp_path, monkeypatch):
    from mtg.blueprints import decks as decks_bp

    monkeypatch.setattr(decks_bp, "DECKS_DIR", str(tmp_path / "decks"))
    write_json_atomic(tmp_path / "decks" / "Deep_Dive_Test.json", _deck())
    monkeypatch.setattr(deep_dive, "candidate_adds", lambda *a, **k: {})
    deep_dive.generate_report("Deep Dive Test", options={"use_llm": False})
    response = client.get("/saved-decks")
    assert response.status_code == 200
    assert b"Deep Dive" in response.data


def test_stale_goldfish_is_excluded_from_the_manifest(client, tmp_path, monkeypatch):
    deck = _deck()
    deck["goldfish"] = {
        "signature": "old-signature",
        "deckHash": "old-deck-hash",
        "updatedAt": "2026-01-01T00:00:00+00:00",
        "result": {
            "simulations": 2000,
            "commander": {"medianTurn": 2, "pCastableBy4": 0.99},
            "metrics": {"keepRate": 0.99},
        },
    }
    write_json_atomic(tmp_path / "decks" / "Deep_Dive_Test.json", deck)
    monkeypatch.setattr(deep_dive, "candidate_adds", lambda *a, **k: {})
    deep_dive.generate_report("Deep Dive Test", options={"use_llm": False})
    manifest = deep_dive.load_report("Deep Dive Test")
    assert manifest["provenance"]["goldfishStale"] is True
    assert manifest["profile"]["sim"] is None


def test_readiness_lists_recommended_and_automatic_steps():
    deck = _deck()
    deck["deckBrief"] = {}
    readiness = deep_dive.deep_dive_readiness(deck)
    items = {item["key"]: item for item in readiness["items"]}
    assert items["deck"]["status"] == "done"
    assert items["brief"]["status"] == "recommended"
    assert items["goldfish"]["status"] == "recommended"
    assert items["deck_doctor"]["status"] == "auto"
    assert items["ai"]["status"] == "optional"
    assert readiness["complete"] is False
    assert "Saved goldfish" in readiness["recommended"]


def test_status_endpoint_includes_readiness(client, tmp_path):
    write_json_atomic(tmp_path / "decks" / "Deep_Dive_Test.json", _deck())
    data = client.get(
        "/api/deck/deep-dive/status?deck=Deep%20Dive%20Test"
    ).get_json()
    assert "readiness" in data
    assert any(item["key"] == "deck_doctor" for item in data["readiness"]["items"])


def test_radar_svg_reserves_space_for_long_axis_labels():
    from mtg.deep_dive_html import _radar_svg

    axes = [
        {"label": label, "value": 0.5, "bracketReference": 0.4}
        for label in (
            "Speed", "Consistency", "Interaction",
            "Engine", "Resilience", "Warp",
        )
    ]
    html = _radar_svg(axes)
    assert 'viewBox="0 0 480 420"' in html
    assert "radar-median" not in html
    for label in ("Consistency", "Interaction", "Resilience"):
        assert label in html


def test_upgrade_candidates_link_to_scryfall():
    manifest = _minimal_manifest()
    manifest["review"]["candidates"] = {
        "Ramp": [{
            "name": "Sol Ring", "setCode": "LTC", "number": "1",
            "manaValue": 1, "type": "Artifact",
        }],
    }
    html = render_html(manifest)
    assert "https://scryfall.com/card/ltc/1" in html
    assert "rel='noopener noreferrer'" in html


def test_scryfall_falls_back_to_an_exact_name_search():
    from mtg.deep_dive_html import _scryfall_url

    url = _scryfall_url({"name": "Sol Ring"})
    assert url.startswith("https://scryfall.com/search?q=")
    assert "Sol+Ring" in url


def test_report_defines_each_axis_and_does_not_draw_a_reference_shape():
    manifest = _minimal_manifest()
    manifest["profile"]["axes"] = [
        {
            "key": "warp", "label": "Warp", "value": 0.3,
            "description": "How much the deck bends the table.",
            "feeds": "Game Changers, fast mana, stax, extra turns, land denial, and tutors.",
            "source": "measured", "status": "ok",
        },
    ]
    html = render_html(manifest)
    assert "What each axis means" in html
    assert "Game Changers, fast mana" in html
    assert "radar-median" not in html
    assert "dashed shape" not in html
