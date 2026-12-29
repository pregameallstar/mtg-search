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


def deck(**extra):
    return {"name": "Alpha", "commander": {"name": "Alela", "uuid": uid(2)}, "cards": [], **extra}


def add(client, n, **extra):
    return client.post("/api/decks/Alpha/cards", json={"uuid": uid(n), **extra})


def saved(folder):
    return json.loads((folder / "Alpha.json").read_text())


def test_adds_the_saved_card_shape(tmp_path):
    client, folder = make(tmp_path, deck())
    response = add(client, 1)
    assert response.json() == {"name": "Sol Ring", "section": "Main Deck",
                               "overflow": False, "createdSection": False}
    card = saved(folder)["cards"][0]
    assert card["uuid"] == uid(1) and card["quantity"] == 1 and card["tags"] == []
    assert card["markedForRemoval"] is False and card["rolePrimary"] and card["rolesVersion"]


def test_singleton_and_commander_are_refused(tmp_path):
    client, folder = make(tmp_path, deck())
    assert add(client, 1).status_code == 200
    assert add(client, 1).status_code == 409
    assert add(client, 2).status_code == 409
    assert len(saved(folder)["cards"]) == 1


def test_named_section_counts_up(tmp_path):
    client, folder = make(tmp_path, deck(sections=[]))
    assert add(client, 1, section="Sideboard").json()["createdSection"] is True
    assert add(client, 1, section="Sideboard").status_code == 200
    assert saved(folder)["sections"]["Sideboard"][0]["quantity"] == 2


def test_full_deck_overflows(tmp_path):
    client, folder = make(tmp_path, deck(cards=[{"uuid": "x", "quantity": 99}]))
    body = add(client, 1).json()
    assert body["overflow"] is True and body["section"] == "Maybeboard"
    assert saved(folder)["sections"]["Maybeboard"][0]["uuid"] == uid(1)


def test_bad_requests(tmp_path):
    client, _ = make(tmp_path, deck())
    assert add(client, 999).status_code == 404
    assert add(client, 1, section="__proto__").status_code == 400
    missing = client.post("/api/decks/Nope/cards", json={"uuid": uid(1)})
    assert missing.status_code == 404
