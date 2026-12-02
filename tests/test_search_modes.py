from __future__ import annotations

import json

from mtg import mcp_server
from tests.fixtures import build_search_db


def _fixture(tmp_path, monkeypatch):
    path = build_search_db(tmp_path / "search.sqlite")
    monkeypatch.setattr(mcp_server, "db_path", lambda *a, **k: str(path))
    return path


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


def test_search_cards_count_and_facets(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    count = _json(mcp_server.search_cards(oracle="draw a card", mode="count"))
    assert count["mode"] == "count"
    assert count["count"] >= 1

    facets = _json(mcp_server.search_cards(oracle="draw a card", mode="facets"))
    assert facets["mode"] == "facets"
    assert facets["facets"]["types"]
    assert facets["facets"]["colors"]
    assert facets["facets"]["manaValues"]


def test_search_cards_pages(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    first = _json(mcp_server.search_cards(oracle="draw a card", limit=1, page=1))
    second = _json(mcp_server.search_cards(oracle="draw a card", limit=1, page=2))
    assert first["page"] == 1
    assert second["page"] == 2
    assert first["total"] == second["total"] >= 2
    assert first["results"][0]["name"] != second["results"][0]["name"]


def test_get_cards_batches_and_reports_missing(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    payload = _json(mcp_server.get_cards(["Sol Ring", "Definitely Not A Card"]))
    assert payload["count"] == 1
    assert payload["cards"][0]["name"] == "Sol Ring"
    assert payload["missing"] == ["Definitely Not A Card"]
