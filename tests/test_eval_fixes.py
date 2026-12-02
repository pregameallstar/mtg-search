"""Regression tests for Commander Eval QA findings (E-1 through E-4)."""

from __future__ import annotations

import json

import pytest

import app as app_module
import mtg.blueprints.eval as eval_module
from mtg import shared
from tests.fixtures import build_search_db


@pytest.fixture()
def eval_client(tmp_path, monkeypatch):
    db_file = build_search_db(tmp_path / "search.sqlite")
    reports = tmp_path / "reports"
    reports.mkdir()
    monkeypatch.setattr(shared, "db_path", lambda *args, **kwargs: str(db_file))
    monkeypatch.setattr(eval_module, "REPORTS_PATH", str(reports))
    eval_module._eval_cache.clear()
    eval_module._progress_cache.clear()
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as client:
        yield client, reports
    eval_module._eval_cache.clear()
    eval_module._progress_cache.clear()


def _cache_for(client, set_code, number, **entry):
    key = "test-key"
    with client.session_transaction() as session:
        session["eval_key"] = key
    eval_module._eval_cache[key] = {"_card": f"{set_code}/{number}", **entry}
    return key


def test_save_rejects_cache_from_another_card(eval_client):
    client, reports = eval_client
    _cache_for(
        client,
        "2X2",
        "117",
        analysis={"strengths": ["CARD_A_ANALYSIS"]},
    )

    response = client.post("/card/LTC/1/eval/save")

    assert response.status_code == 409
    assert "different card" in response.get_json()["error"]
    assert list(reports.iterdir()) == []


def test_load_rejects_report_for_another_card(eval_client):
    client, reports = eval_client
    report = {
        "card": {"setCode": "2X2", "number": "117", "name": "Lightning Bolt"},
        "analysis": {"strengths": ["CARD_A_ANALYSIS"]},
    }
    (reports / "other.json").write_text(json.dumps(report))

    rejected = client.post(
        "/card/LTC/1/eval/load", json={"filename": "other.json"}
    )
    assert rejected.status_code == 409
    assert "different card" in rejected.get_json()["error"]

    accepted = client.post(
        "/card/2X2/117/eval/load", json={"filename": "other.json"}
    )
    assert accepted.status_code == 200
    assert accepted.get_json()["analysis"]["strengths"] == ["CARD_A_ANALYSIS"]


def test_similar_rejects_cache_from_another_card(eval_client, monkeypatch):
    client, _ = eval_client
    _cache_for(client, "2X2", "117", analysis={"strengths": []})
    monkeypatch.setattr(
        eval_module,
        "eval_similar_embed",
        lambda *args, **kwargs: ([], []),
    )

    response = client.post("/card/LTC/1/eval/similar", json={})

    assert response.status_code == 409
    assert "different card" in response.get_json()["error"]


def test_deepdive_rejects_cache_from_another_card(eval_client):
    client, _ = eval_client
    _cache_for(client, "2X2", "117", analysis={"strengths": []})

    response = client.post(
        "/card/LTC/1/eval/deepdive",
        json={"type": "strategy", "name": "Artifacts", "description": "x"},
    )

    assert response.status_code == 409
    assert "different card" in response.get_json()["error"]


def test_non_dict_cached_analysis_does_not_500(eval_client):
    client, _ = eval_client
    _cache_for(client, "LTC", "1", analysis=["not", "an", "object"])

    response = client.get("/card/LTC/1/eval/")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "not a JSON object" in body
    assert "not an object" not in body


def test_non_dict_verification_does_not_500(eval_client):
    client, _ = eval_client
    _cache_for(
        client,
        "LTC",
        "1",
        analysis={
            "strengths": ["Mana ramp"],
            "_verification": ["not", "a", "dict"],
        },
    )

    response = client.get("/card/LTC/1/eval/")

    assert response.status_code == 200
    assert "Mana ramp" in response.get_data(as_text=True)


def test_progress_uses_per_tab_key(eval_client):
    client, _ = eval_client
    with client.session_transaction() as session:
        session["eval_progress_key"] = "session-wide"
    eval_module._progress_cache["tab-a"] = {
        "step": 4,
        "total": 6,
        "label": "Analyzing",
    }
    eval_module._progress_cache["session-wide"] = {
        "step": 1,
        "total": 6,
        "label": "Session",
    }

    data = client.get(
        "/card/LTC/1/eval/progress", query_string={"progress_key": "tab-a"}
    ).get_json()

    assert data["step"] == 4
    assert data["label"] == "Analyzing"


def test_restore_rejects_non_dict_eval_data(eval_client):
    client, _ = eval_client

    response = client.post(
        "/card/LTC/1/eval/restore", json={"evalData": ["not", "a", "dict"]}
    )

    assert response.status_code == 400
    assert "JSON object" in response.get_json()["error"]


def test_eval_page_embeds_per_tab_progress_key(eval_client):
    client, _ = eval_client
    response = client.get("/card/LTC/1/eval/")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "progressKey" in body
    assert "progress_key=" in body
