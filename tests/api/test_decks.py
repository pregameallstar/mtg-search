import json

from fastapi.testclient import TestClient

from api.app import create_app
from tests.fixtures import build_search_db


def uid(n):
    return f"00000000-0000-0000-0000-{n:012d}"


def make(tmp_path, *decks):
    folder = tmp_path / "decks"
    folder.mkdir()
    for deck in decks:
        (folder / (deck["name"] + ".json")).write_text(json.dumps(deck))
    database = build_search_db(tmp_path / "cards.sqlite")
    return TestClient(create_app(decks_dir=str(folder), db_path=str(database))), folder


def test_list(tmp_path):
    client, folder = make(
        tmp_path,
        {"name": "Zed", "cards": [{"name": "Island", "quantity": 3}]},
        {"name": "Alpha", "commander": {"name": "Alela"}, "cards": [{"name": "Opt"}]},
    )
    (folder / "_tags.json").write_text(json.dumps({"tags": []}))
    (folder / "broken.json").write_text("{")
    assert client.get("/api/decks").json() == {"decks": [
        {"name": "Alpha", "commander": "Alela", "count": 2},
        {"name": "Zed", "commander": None, "count": 3},
    ]}


def test_open(tmp_path):
    deck = {"name": "Alpha", "cards": [], "sections": {"Sideboard": []}, "extra": 1}
    client, _ = make(tmp_path, deck)
    assert client.get("/api/decks/Alpha").json() == deck
    assert client.get("/api/decks/Missing").status_code == 404
    assert client.get("/api/decks/_tags").status_code >= 400
