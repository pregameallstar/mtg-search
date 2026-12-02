"""Regression tests for the search/similarity QA deep-dive fixes.

Covers findings S-1..S-8, EMB-1..EMB-4 and I-5. Each test maps to a finding in
QA_DEEP_DIVE_REPORT.md.
"""

from __future__ import annotations

import json
import sqlite3
import types

import numpy as np
import pytest

import app as app_module
import mtg.embed as embed
from mtg import shared
from mtg.blueprints import search as search_module
from mtg.blueprints.similar import _embed_candidate
from mtg.card_query import build_search_query, result_to_api, run_search
from mtg.similarity import split_csv
from tests.fixtures import build_search_db


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #

@pytest.fixture()
def search_db_path(tmp_path):
    return build_search_db(tmp_path / "search.sqlite")


@pytest.fixture()
def search_db(search_db_path):
    conn = sqlite3.connect(search_db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture()
def client(search_db_path, monkeypatch):
    monkeypatch.setattr(shared, "db_path", lambda *args, **kwargs: str(search_db_path))
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c


def _run(db, **params):
    query = build_search_query(params)
    return query, run_search(db, query)


def _names(db, **params):
    _, result = _run(db, **params)
    return [row["name"] for row in result["results"]]


def _insert_card(db, *, name, uuid="11111111-1111-1111-1111-111111111111", **overrides):
    """Insert a minimal extra card row (fixtures.py itself is not modified)."""
    columns = {
        "uuid": uuid,
        "name": name,
        "text": "",
        "type": "Artifact",
        "types": "Artifact",
        "manaValue": 1,
        "colors": "",
        "colorIdentity": "",
        "setCode": "TST",
        "number": "900",
        "language": "English",
        "rarity": "common",
        "side": None,
    }
    columns.update(overrides)
    names = ", ".join(columns)
    placeholders = ", ".join("?" * len(columns))
    db.execute(f"INSERT INTO cards ({names}) VALUES ({placeholders})", list(columns.values()))
    db.execute(
        "INSERT INTO cardIdentifiers (uuid, scryfallId) VALUES (?, ?)",
        (columns["uuid"], columns["uuid"]),
    )
    db.commit()


# --------------------------------------------------------------------------- #
# S-1 — embed mode: CI case + missing types key
# --------------------------------------------------------------------------- #

def _bolt_base():
    return {
        "name": "Lightning Bolt",
        "type": "Instant",
        "types": "Instant",
        "colorIdentity": "R",
        "manaValue": 1,
        "_t": split_csv("Instant"),
    }


def test_s1_embed_gate_accepts_on_color_meta_row():
    # Meta rows are shaped like build() output and (for older indexes) carry a
    # type line but no "types" key.
    row = {
        "uuid": "u1",
        "name": "Shock",
        "type": "Instant",
        "keywords": "",
        "colorIdentity": "R",
        "manaValue": 1,
        "scryfallId": "",
    }
    assert _embed_candidate(row, _bolt_base(), {"use_types": True}, 0, 4) is True


def test_s1_embed_gate_rejects_off_color_candidate():
    row = {
        "uuid": "u2",
        "name": "Healing Salve",
        "type": "Instant",
        "colorIdentity": "W",
        "manaValue": 1,
    }
    assert _embed_candidate(row, _bolt_base(), {"use_types": True}, 0, 4) is False


def test_s1_embed_gate_rejects_wrong_type_without_types_key():
    row = {
        "uuid": "u3",
        "name": "Rod of Ruin",
        "type": "Artifact",
        "colorIdentity": "",
        "manaValue": 1,
    }
    assert _embed_candidate(row, _bolt_base(), {"use_types": True}, 0, 4) is False


def test_s1_embed_gate_accepts_colorless_instant():
    row = {
        "uuid": "u4",
        "name": "Colorless Instant",
        "type": "Instant",
        "colorIdentity": "",
        "manaValue": 1,
    }
    assert _embed_candidate(row, _bolt_base(), {"use_types": True}, 0, 4) is True


def test_s1_embed_gate_ignores_types_when_disabled():
    row = {
        "uuid": "u5",
        "name": "Rod of Ruin",
        "type": "Artifact",
        "colorIdentity": "",
        "manaValue": 1,
    }
    assert _embed_candidate(row, _bolt_base(), {}, 0, 4) is True


def test_s1_card_types_derived_from_type_line():
    assert embed.card_types({"type": "Legendary Creature — Human Knight"}) == "Creature"
    assert embed.card_types({"type": "Artifact", "types": "Artifact, Creature"}) == (
        "Artifact, Creature"
    )


def test_s1_color_identity_comparison_is_case_insensitive():
    # split_csv produces lowercase sets; DB rows carry uppercase letters.
    assert shared.color_identity_subset("R", split_csv("R")) is True
    assert shared.color_identity_subset("W", split_csv("R")) is False


def test_s1_meta_written_by_build_contains_types():
    src = open("mtg/embed.py").read()
    assert '"types": r["types"]' in src


def test_s1_embed_route_uses_meta_shaped_hits(client, search_db, monkeypatch):
    """Regression for the live failure: on-color hits used to be filtered out."""
    _insert_card(
        search_db,
        name="Shock",
        uuid="33333333-3333-3333-3333-333333333333",
        type="Instant",
        types="Instant",
        colorIdentity="R",
        manaValue=1,
        number="903",
    )
    shock = "33333333-3333-3333-3333-333333333333"
    sol_ring = search_db.execute(
        "SELECT uuid FROM cards WHERE name = 'Sol Ring'"
    ).fetchone()["uuid"]
    bolt = search_db.execute(
        "SELECT uuid FROM cards WHERE name = 'Lightning Bolt'"
    ).fetchone()["uuid"]

    # Meta-shaped rows: no "types" key, DB-style uppercase colorIdentity.
    hits = [
        {"uuid": shock, "name": "Shock", "type": "Instant",
         "colorIdentity": "R", "manaValue": 1, "score": 0.9},
        {"uuid": sol_ring, "name": "Sol Ring", "type": "Artifact",
         "colorIdentity": "", "manaValue": 1, "score": 0.8},
        {"uuid": bolt, "name": "Lightning Bolt", "type": "Instant",
         "colorIdentity": "R", "manaValue": 1, "score": 1.0},
    ]
    monkeypatch.setattr(embed, "find", lambda *args, **kwargs: hits)

    response = client.get(
        "/card/2X2/117/similar",
        query_string={"method": "embed", "tuned": "1", "use_types": "1", "per_page": "10"},
    )
    assert response.status_code == 200
    # Still running the semantic method (not silently falling back to legacy).
    assert b"Semantic similarity uses AI embeddings" in response.data
    assert b"Shock" in response.data
    # Colorless Artifact fails the shared-type gate for an Instant base.
    assert b"Sol Ring" not in response.data


# --------------------------------------------------------------------------- #
# S-2 — unparseable mana value must not raise
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "params",
    [
        {"mv": "abc"},
        {"mv": "abc", "mv_op": "<"},
        {"mv": "1-3", "mv_op": ">"},
    ],
)
def test_s2_junk_mana_value_is_empty_not_crash(search_db, params):
    query, result = _run(search_db, **params)
    assert result["total"] == 0
    assert result["results"] == []
    assert query.warnings


def test_s2_junk_mana_value_route_is_200(client):
    response = client.get("/api/search", query_string={"mv": "abc"})
    assert response.status_code == 200
    data = response.get_json()
    assert data["total"] == 0
    assert any("mana value" in warning.lower() for warning in data["warnings"])


def test_s2_valid_mana_value_still_works(search_db):
    assert "Sol Ring" in _names(search_db, mv="1")


# --------------------------------------------------------------------------- #
# S-3 — role filter is no longer a silent no-op
# --------------------------------------------------------------------------- #

def test_s3_role_filter_returns_classified_cards(search_db):
    query, result = _run(search_db, role="Card Draw")
    assert query.has_filters is True
    kept = [row["name"] for row in result["results"]]
    assert "Rhystic Study" in kept
    assert result["total"] == len(result["results"])


def test_s3_role_filter_is_echoed_in_api_filters(search_db):
    query = build_search_query({"role": "Ramp"})
    payload = result_to_api(query, run_search(search_db, query))
    assert payload["filters"].get("role") == "Ramp"


def test_s3_unknown_role_warns_and_returns_empty(search_db):
    _, result = _run(search_db, role="Nonexistent Role")
    assert result["total"] == 0
    assert any("Unknown role" in warning for warning in result["warnings"])


def test_s3_role_route_and_html(client):
    data = client.get("/api/search", query_string={"role": "Ramp"}).get_json()
    assert data["total"] > 0
    assert "Cultivate" in {card["name"] for card in data["cards"]}

    page = client.get("/search", query_string={"role": "Ramp"})
    assert page.status_code == 200
    assert b"Cultivate" in page.data
    assert b"Lightning Bolt" not in page.data


def test_s3_name_exact_is_echoed_in_api_filters(search_db):
    query = build_search_query({"name": "Sol Ring", "name_exact": "1"})
    payload = result_to_api(query, run_search(search_db, query))
    assert payload["filters"].get("name_exact") is True


# --------------------------------------------------------------------------- #
# S-4 — power/toughness/loyalty validation
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "param, op_key",
    [("pow", "pow_op"), ("tou", "tou_op"), ("loy", "loy_op")],
)
def test_s4_junk_stats_return_empty_with_warning(search_db, param, op_key):
    query, result = _run(search_db, **{param: "abc", op_key: "<"})
    assert result["total"] == 0
    assert any("Unparseable" in warning for warning in result["warnings"])


def test_s4_star_power_is_not_treated_as_zero(search_db):
    # CAST('*' AS REAL) is 0.0 in SQLite; the guard must exclude '*' instead.
    assert "Aeve, Progenitor Ooze" not in _names(search_db, pow="3", pow_op="<")
    assert _names(search_db, pow="*") == ["Aeve, Progenitor Ooze"]


def test_s4_star_toughness_is_not_treated_as_zero(search_db):
    assert "Aeve, Progenitor Ooze" not in _names(search_db, tou="3", tou_op="<")


def test_s4_star_loyalty_is_supported(search_db):
    _insert_card(
        search_db,
        name="Star Walker",
        type="Legendary Planeswalker — Star",
        types="Planeswalker",
        loyalty="*",
        manaValue=3,
        number="901",
    )
    assert _names(search_db, loy="*") == ["Star Walker"]
    assert "Star Walker" not in _names(search_db, loy="2", loy_op="<")


def test_s4_invalid_operator_warns_instead_of_silently_ignoring(search_db):
    query, result = _run(search_db, pow="2", pow_op="!!")
    assert result["total"] == 0
    assert any("Invalid power operator" in warning for warning in result["warnings"])


# --------------------------------------------------------------------------- #
# S-5 — LIKE escaping for keywords/produced mana/games
# --------------------------------------------------------------------------- #

def test_s5_keywords_like_wildcards_are_escaped(search_db):
    assert _names(search_db, keywords="Flying") == ["Alela, Artful Provocateur"]
    assert _names(search_db, keywords="F_ying") == []


def test_s5_produced_mana_and_games_wildcards_are_escaped(search_db):
    assert _names(search_db, produced_mana="C") == ["Sol Ring"]
    assert _names(search_db, produced_mana="%") == []
    assert _names(search_db, game="arena") == ["Test 100% Card"]
    assert _names(search_db, game="%") == []


# --------------------------------------------------------------------------- #
# S-6 — duplicate color letters in exact filters
# --------------------------------------------------------------------------- #

def test_s6_duplicate_color_identity_letters_are_deduped(search_db):
    assert _names(search_db, ci="W", ci_rule="exact") == _names(
        search_db, ci="WW", ci_rule="exact"
    )


def test_s6_duplicate_color_letters_are_deduped(search_db):
    assert _names(search_db, color="W", color_rule="exact") == _names(
        search_db, color="WW", color_rule="exact"
    )


def test_m14_color_identity_rule_aliases_do_not_invert(search_db):
    at_most = _names(search_db, ci="WU", ci_rule="at_most_inclusive")
    within = _names(search_db, ci="WU", ci_rule="within")
    assert at_most == within
    assert _names(search_db, ci="WU", ci_rule="not-a-rule") == []
    _, result = _run(search_db, ci="W", ci_rule="not-a-rule")
    assert any("Unknown color identity rule" in w for w in result["warnings"])


# --------------------------------------------------------------------------- #
# S-7 — missing database returns a clean 503, not a 500
# --------------------------------------------------------------------------- #

@pytest.fixture()
def missing_db(monkeypatch, tmp_path):
    missing = tmp_path / "missing.sqlite"
    monkeypatch.setattr(shared, "db_path", lambda *args, **kwargs: str(missing))
    return missing


def test_s7_card_detail_returns_503_without_db(client, missing_db):
    response = client.get("/card/TST/100")
    assert response.status_code == 503
    assert b"No card database" not in response.data  # not the seeded banner path
    assert b"not seeded" in response.data.lower()


def test_s7_deck_lookup_returns_503_without_db(client, missing_db):
    response = client.post("/api/deck/lookup-by-name", json={"name": "Sol Ring"})
    assert response.status_code == 503
    assert "not seeded" in response.get_json()["error"].lower()


def test_s7_autocomplete_returns_503_without_db(client, missing_db):
    response = client.get("/card-autocomplete", query_string={"q": "Sol"})
    assert response.status_code == 503
    assert response.get_json() == []


def test_s7_similar_routes_return_503_without_db(client, missing_db):
    assert client.get("/card/TST/100/similar").status_code == 503
    assert client.get("/similar").status_code == 503
    assert client.post("/similar", data={"scryfall_id": "x"}).status_code == 503


# --------------------------------------------------------------------------- #
# S-8 — name_exact case folding for non-ASCII names
# --------------------------------------------------------------------------- #

def test_s8_name_exact_matches_non_ascii_case_variants(search_db):
    _insert_card(
        search_db,
        name="Æther Vial",
        uuid="22222222-2222-2222-2222-222222222222",
        number="902",
    )
    assert _names(search_db, name="æther vial", name_exact="1") == ["Æther Vial"]
    assert _names(search_db, name="ÆTHER VIAL", name_exact="1") == ["Æther Vial"]
    assert _names(search_db, name="Aether Vial", name_exact="1") == []


# --------------------------------------------------------------------------- #
# EMB-1 — stale model/doc_version is rejected
# --------------------------------------------------------------------------- #

@pytest.fixture()
def index_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(embed, "INDEX_DIR", str(tmp_path))
    np.save(tmp_path / "vectors.npy", np.array([[1.0, 0.0]]))
    (tmp_path / "meta.json").write_text(json.dumps([{"uuid": "u1", "name": "Card"}]))
    return tmp_path


def _write_build_info(index_dir, **overrides):
    info = {
        "cards": 1,
        "built_at": "2026-01-01T00:00:00+00:00",
        "doc_version": embed.DOC_VERSION,
        "model": embed.MODEL_NAME,
    }
    info.update(overrides)
    (index_dir / "build_info.json").write_text(json.dumps(info))


def test_emb1_matching_model_loads_index(index_dir):
    _write_build_info(index_dir)
    vectors, meta = embed._load_index()
    assert vectors is not None
    assert len(meta) == 1


def test_emb1_model_mismatch_rejects_index(index_dir):
    _write_build_info(index_dir, model="some-other-model")
    assert embed._load_index() == (None, None)
    status = embed.status()
    assert status["stale"] is True
    assert status["built"] is False
    assert "some-other-model" in status["error"]


def test_emb1_doc_version_mismatch_rejects_index(index_dir):
    _write_build_info(index_dir, doc_version=embed.DOC_VERSION + 1)
    assert embed._load_index() == (None, None)
    assert embed.status()["stale"] is True


# --------------------------------------------------------------------------- #
# EMB-2 — generation pointer keeps the vector/meta pair consistent
# --------------------------------------------------------------------------- #

def _write_generation(index_dir, generation, meta):
    v_path, m_path = embed._generation_paths(generation)
    np.save(v_path, np.ones((len(meta), 2)))
    with open(m_path, "w") as handle:
        json.dump(meta, handle)
    (index_dir / "current.json").write_text(json.dumps({
        "generation": generation,
        "model": embed.MODEL_NAME,
        "doc_version": embed.DOC_VERSION,
        "cards": len(meta),
    }))


def test_emb2_load_index_uses_pointer_generation(index_dir):
    # A leftover legacy pair with mismatched lengths must not shadow a valid
    # generation pair.
    (index_dir / "vectors.npy").write_text("not a numpy file")
    _write_generation(index_dir, "gen-a", [{"uuid": "u1", "name": "Card"}])
    vectors, meta = embed._load_index()
    assert vectors is not None
    assert [row["uuid"] for row in meta] == ["u1"]


def test_emb2_pointer_swap_is_consistent(index_dir):
    _write_generation(index_dir, "gen-a", [{"uuid": "old", "name": "Old"}])
    _write_generation(index_dir, "gen-b", [
        {"uuid": "new-1", "name": "New One"},
        {"uuid": "new-2", "name": "New Two"},
    ])
    vectors, meta = embed._load_index()
    assert [row["uuid"] for row in meta] == ["new-1", "new-2"]
    assert len(vectors) == 2


def test_emb2_status_counts_current_generation(index_dir):
    _write_generation(index_dir, "gen-a", [
        {"uuid": "u1", "name": "One"},
        {"uuid": "u2", "name": "Two"},
    ])
    _write_build_info(index_dir, cards=0)
    status = embed.status()
    assert status["built"] is True
    assert status["cards"] == 2


def test_emb2_stale_lock_is_reported_not_deleted(index_dir):
    lock = index_dir / ".build.lock"
    lock.write_text("2026-01-01T00:00:00+00:00")
    import os
    import time

    old = time.time() - embed.LOCK_STALE_SECONDS - 60
    os.utime(lock, (old, old))
    status = embed.status()
    assert status["staleLock"] is True
    assert status["building"] is False
    assert lock.exists()


def test_emb2_build_refuses_while_a_fresh_lock_exists(index_dir):
    lock = index_dir / ".build.lock"
    lock.write_text("building")
    assert embed.build("unused.sqlite") == 0
    assert lock.exists()


# --------------------------------------------------------------------------- #
# EMB-3 — filter stripping keeps mechanic/card-name phrases
# --------------------------------------------------------------------------- #

def test_emb3_keeps_battle_cry_phrase():
    assert "battle" in embed.strip_filter_terms("battle cry anthem", "", "Battle")


def test_emb3_keeps_proper_noun_color_word():
    stripped = embed.strip_filter_terms("White Sun's Twilight style token maker", "W")
    assert stripped.lower().startswith("white sun")


def test_emb3_still_strips_redundant_filter_runs():
    stripped = embed.strip_filter_terms("blue black green voltron", "UBG")
    assert "blue" not in stripped.lower()
    assert "voltron" in stripped


# --------------------------------------------------------------------------- #
# EMB-4 — lazy caches / connection cleanup
# --------------------------------------------------------------------------- #

def test_emb4_jargon_failure_is_retried(monkeypatch, tmp_path):
    monkeypatch.setattr(embed, "_jargon_cache", None)
    monkeypatch.setattr(embed, "_jargon_failed_at", 0.0)
    monkeypatch.setattr(embed, "JARGON_FILE", str(tmp_path / "missing.json"))
    assert embed._jargon() == {}

    jargon = tmp_path / "jargon.json"
    jargon.write_text(json.dumps({"voltron": "equipment"}))
    monkeypatch.setattr(embed, "JARGON_FILE", str(jargon))
    monkeypatch.setattr(embed, "_jargon_failed_at", 0.0)
    assert embed._jargon() == {"voltron": "equipment"}


def test_emb4_find_closes_db_on_exception(monkeypatch):
    vectors = np.array([[1.0, 0.0]])
    meta = [{"uuid": "u1", "name": "Card", "type": "Instant"}]
    monkeypatch.setattr(embed, "_load_index", lambda: (vectors, meta))
    monkeypatch.setattr(embed, "_get_model", lambda: types.SimpleNamespace(
        encode=lambda texts, normalize_embeddings=True: np.array([[1.0, 0.0]])
    ))

    class _BrokenConnection:
        closed = False
        row_factory = None

        def execute(self, *args, **kwargs):
            raise sqlite3.OperationalError("boom")

        def close(self):
            self.closed = True

    connection = _BrokenConnection()
    monkeypatch.setattr(embed.sqlite3, "connect", lambda *a, **k: connection)
    with pytest.raises(sqlite3.OperationalError):
        embed.find("unused.sqlite", "draw a card")
    assert connection.closed is True


# --------------------------------------------------------------------------- #
# I-5 — image route validates c1/c2 against the UUID
# --------------------------------------------------------------------------- #

def test_i5_image_route_rejects_mismatched_prefix(monkeypatch):
    calls = []

    def fake_fetch(image_dir, scryfall_id, size, face):
        calls.append(scryfall_id)
        return None

    monkeypatch.setattr(search_module, "fetch_scryfall_image", fake_fetch)
    app_module.app.config["TESTING"] = True
    client = app_module.app.test_client()
    uuid = "d1f0a1b2-0000-0000-0000-000000000000"

    response = client.get(f"/img/normal/front/z/z/{uuid}.jpg")
    assert response.status_code == 404
    assert calls == []

    client.get(f"/img/normal/front/d/1/{uuid}.jpg")
    assert calls == [uuid]


def test_i5_image_route_serves_matching_prefix(monkeypatch, tmp_path):
    image = tmp_path / "card.jpg"
    image.write_bytes(b"jpeg")
    monkeypatch.setattr(
        search_module, "fetch_scryfall_image",
        lambda image_dir, scryfall_id, size, face: str(image),
    )
    app_module.app.config["TESTING"] = True
    client = app_module.app.test_client()
    uuid = "d1f0a1b2-0000-0000-0000-000000000000"

    response = client.get(f"/img/normal/front/d/1/{uuid}.jpg")
    assert response.status_code == 200
    # Uppercase path segments are accepted too (hex is case-insensitive).
    assert client.get(f"/img/normal/front/D/1/{uuid}.jpg").status_code == 200
