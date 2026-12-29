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


def test_search_by_name(tmp_path):
    client, _ = make(tmp_path)
    body = client.get("/api/cards", params={"name": "Sol Ring"}).json()
    assert [card["name"] for card in body["cards"]] == ["Sol Ring"]
    assert body["total"] == 1 and body["cards"][0]["imageUrl"] is not None


def test_repeated_filter(tmp_path):
    client, _ = make(tmp_path)
    body = client.get("/api/cards?rarity=mythic&rarity=uncommon&per_page=100").json()
    assert {card["rarity"] for card in body["cards"]} == {"mythic", "uncommon"}


def test_without_card_database(tmp_path):
    client = TestClient(create_app(decks_dir=str(tmp_path), db_path=str(tmp_path / "none.sqlite")))
    assert client.get("/api/cards", params={"name": "x"}).status_code == 503
    assert not (tmp_path / "none.sqlite").exists()
