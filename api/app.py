"""FastAPI read surface for saved MTG decks (the 2.0 API).

The Flask 1.0 code under ``mtg/`` is intentionally left untouched and nothing
is imported from ``mtg.blueprints``. This module reuses the dependency-light
:mod:`mtg.storage` helpers so deck names are sanitized and resolved exactly as
the 1.0 app does — a display name can never escape the decks folder.

Endpoints
---------
``GET /api/decks``
    ``{"decks": [{"name", "commander", "count"}, ...]}`` sorted by name.
``GET /api/decks/{name}``
    The saved deck JSON, unchanged; 404 when there is none.
``GET /api/cards``
    Card search via :mod:`mtg.card_query`; query parameters (including
    repeated ones such as ``?rarity=mythic&rarity=uncommon``) are passed
    through unchanged. 503 when the card database file is missing.
``POST /api/decks/{name}/cards``
    Add a card (``{"uuid": ..., "section": optional}``) to the deck's main
    list or a named section, with the 1.0 rules: commander refusal, the
    Commander singleton, and overflow to the deck's ``overflowSection`` (or
    the Maybeboard) when the main deck is full. Registered from
    :mod:`api.decks`; 404 unknown deck or card, 409 rule refusals, 400 bad
    body/section, 503 without a usable card database.
"""

import os
import sqlite3
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from api.decks import register_deck_routes
from mtg.card_query import search_cards

from mtg.storage import (
    StorageError,
    clean_name,
    read_json,
    resolve_json_path,
)

# Basenames that must never be treated as a deck. The global tag catalog and the
# history file live alongside the decks, and sanitization maps a deck literally
# named "_tags" to "_tags.json" (and "_history" to "_history.json"). Mirrors
# RESERVED_DECK_FILES in the 1.0 deck blueprint.
RESERVED_DECK_FILES = ("_tags.json", "_history.json")


def _commander_name(deck):
    """Commander display name for a deck, or ``None`` when it has no commander.

    Saved decks store the commander as an object (``{"name": ..., ...}``); any
    other shape is treated as "no commander" so a malformed slot can't crash the
    list.
    """
    commander = deck.get("commander")
    if isinstance(commander, dict):
        return commander.get("name")
    return None


def _card_quantity(card):
    """Quantity for one card mapping, defaulting to 1 when missing/invalid."""
    try:
        return int(card.get("quantity") or 1)
    except (TypeError, ValueError):
        return 1


def _deck_count(deck):
    """Total cards in a deck: main-deck quantities plus one for the commander.

    Mirrors the 1.0 ``_deck_main_total`` counting rule (sections such as the
    Maybeboard are not part of the deck count), so the API and the builder agree
    on what "count" means.
    """
    total = 0
    cards = deck.get("cards")
    if isinstance(cards, list):
        for card in cards:
            if not isinstance(card, dict):
                continue
            total += _card_quantity(card)
    if isinstance(deck.get("commander"), dict):
        total += 1
    return total


def _list_decks(decks_dir):
    """Summaries for every readable deck file, sorted by name.

    Skips the reserved tag/history files and anything unreadable or not a JSON
    object (a deck store is always an object, matching 1.0's ``_list_json_files``).
    A missing or unlistable directory degrades to an empty list rather than
    surfacing a storage error as a 500.
    """
    decks = []
    if not os.path.isdir(decks_dir):
        return decks
    try:
        fnames = sorted(os.listdir(decks_dir))
    except OSError:
        # Permission denied or another storage failure while listing: report no
        # decks instead of crashing the request.
        return decks
    for fname in fnames:
        if not fname.endswith(".json") or fname in RESERVED_DECK_FILES:
            continue
        data = read_json(os.path.join(decks_dir, fname), default=None)
        if not isinstance(data, dict):
            continue
        decks.append({
            # clean_name coerces a non-string "name" (null, number, ...) — or a
            # missing key — to "", so the sort below only ever compares strings.
            "name": clean_name(data.get("name")),
            "commander": _commander_name(data),
            "count": _deck_count(data),
        })
    decks.sort(key=lambda deck: deck["name"])
    return decks


def create_app(decks_dir, db_path=None):
    """Build the FastAPI app rooted at ``decks_dir``.

    ``db_path`` is the card database used by ``GET /api/cards``; the deck
    list/open endpoints are pure file reads and never touch it.
    """
    app = FastAPI(title="MTG Deck API")
    app.state.decks_dir = decks_dir
    app.state.db_path = db_path
    # The deck-mutation routes (POST /api/decks/{name}/cards) live in
    # api.decks so this module stays the read surface.
    register_deck_routes(app)

    @app.get("/api/decks")
    def list_decks():
        return {"decks": _list_decks(app.state.decks_dir)}

    @app.get("/api/decks/{name}")
    def get_deck(name: str):
        # Resolve through mtg.storage exactly as 1.0 does: the name is sanitized
        # (path separators and dots stripped) and reserved basenames are refused,
        # so a crafted name cannot read outside the decks folder.
        try:
            fpath = resolve_json_path(
                app.state.decks_dir, name, reserved=RESERVED_DECK_FILES
            )
        except StorageError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status_code)
        deck = read_json(fpath, default=None)
        if not isinstance(deck, dict):
            # Missing file, or one that exists but can't be parsed as a deck.
            return JSONResponse({"error": "Deck not found."}, status_code=404)
        return deck

    @app.get("/api/cards")
    def list_cards(request: Request):
        db_path = app.state.db_path
        if not db_path or not os.path.exists(db_path):
            # Never create the database: a missing card store is a 503, not an
            # empty (or newly written) file.
            return JSONResponse(
                {"error": "Card database is not available."}, status_code=503
            )
        # One read-only connection per request. The file: URI with mode=ro
        # refuses to create or write the database; as_uri() percent-encodes the
        # path so odd filenames can't corrupt the URI.
        conn = sqlite3.connect(
            f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True
        )
        conn.row_factory = sqlite3.Row
        try:
            # request.query_params is a MultiDict-like mapping, so repeated
            # parameters (e.g. ?rarity=mythic&rarity=uncommon) reach
            # build_search_query's getlist() intact.
            return search_cards(conn, request.query_params)
        finally:
            conn.close()

    return app