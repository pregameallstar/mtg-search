"""Deck mutations for the 2.0 API.

``POST /api/decks/{name}/cards`` adds a card to a saved deck, mirroring
``api_deck_add_card`` in the Flask 1.0 app (``mtg/blueprints/decks.py``).
Nothing is imported from ``mtg.blueprints``: the deck rules live here so the
2.0 API can evolve without touching 1.0, and the helpers below are copied from
the 1.0 blueprint so both servers produce the same saved card shape and enforce
the same rules.

Rules carried over from 1.0:

* The card is resolved against the read-only card database by uuid and saved in
  the compact deck-card shape (roles, image URL, quantity, ...).
* Section names are sanitized and prototype-pollution keys are refused (400).
* The commander can never be added to the main deck (409).
* Commander singleton rule: a second copy of a non-basic card in the main deck
  is refused (409); a named section may stack copies (quantity up).
* When the main deck is full (100 cards including the commander), an
  unsectioned add overflows into the deck's ``overflowSection`` or the
  Maybeboard (created on demand). An explicit section always wins.
* The read-modify-write runs under the deck's file lock and the result is
  written back atomically.
"""

import os
import sqlite3
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse

from mtg.images import card_image_url
from mtg.roles import ROLES_VERSION, classify_roles
from mtg.storage import (
    StorageError,
    clean_name,
    file_lock,
    read_named_json,
    resolve_json_path,
    write_json_atomic,
)

# Basenames that must never be treated as a deck: the global tag catalog and
# the history file live alongside the decks, and sanitization maps a deck
# literally named "_tags" to "_tags.json". Mirrors RESERVED_DECK_FILES in the
# 1.0 deck blueprint and in api.app.
RESERVED_DECK_FILES = ("_tags.json", "_history.json")

# The Commander 100-card cap counts the commander; a full main deck overflows
# into the Maybeboard (or the deck's saved overflowSection) instead of failing.
MAX_MAIN_DECK = 100
DEFAULT_OVERFLOW_SECTION = "Maybeboard"

_UNSAFE_SECTION_NAMES = {"__proto__", "constructor", "prototype"}


def _valid_section_name(value):
    """Validate an explicit section name from a JSON request.

    Returns the cleaned name (``""`` for "main") or ``None`` when unsafe.
    Prototype-pollution keys are rejected even though Python stores them
    safely, because the same name round-trips into JavaScript objects.
    """
    name = clean_name(value)
    if not name:
        return ""
    if name.casefold() in _UNSAFE_SECTION_NAMES:
        return None
    if len(name) > 80 or any(ord(ch) < 32 for ch in name):
        return None
    return name


def _deck_main_total(deck):
    """Count main-deck cards (including the commander) for the 100-card cap."""
    total = 0
    cards = deck.get("cards")
    if isinstance(cards, list):
        for card in cards:
            if not isinstance(card, dict):
                continue
            try:
                total += int(card.get("quantity") or 1)
            except (TypeError, ValueError):
                total += 1
    if isinstance(deck.get("commander"), dict):
        total += 1
    return total


BASIC_LAND_NAMES = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}


def _singleton_exempt(card):
    """Commander allows one copy except basic lands / explicit any-number cards."""
    if "Basic" in (card.get("supertypes") or ""):
        return True
    if card.get("name") in BASIC_LAND_NAMES:
        return True
    return "a deck can have any number of cards named" in (card.get("text") or "").lower()


def _card_to_deck_json(card):
    """Map a looked-up card row to the saved-deck card shape.

    Copied from the 1.0 deck blueprint. Mirrors `cardMapper` in
    static/deck-builder.js `Deck.prototype.toExport()`, so server-side
    additions and client-side saves produce identical card objects.
    """
    role_info = classify_roles(dict(card))
    return {
        "uuid": card["uuid"],
        "setCode": card["setCode"],
        "number": card["number"],
        "name": card["name"],
        "types": card["types"] or "",
        "manaCost": card["manaCost"] or "",
        "manaValue": card["manaValue"],
        "colors": card["colors"] or "",
        "colorIdentity": card["colorIdentity"] or "",
        "imageUrl": card_image_url(card["scryfallId"]),
        "quantity": 1,
        "text": card["text"] or "",
        "supertypes": card["supertypes"] or "",
        "tags": [],
        "markedForRemoval": False,
        "scryfallId": card["scryfallId"] or "",
        "roles": role_info["roles"],
        "rolePrimary": role_info["primary"],
        "rolesVersion": ROLES_VERSION,
    }


def _db_unavailable():
    """503 for the add-card route when the card database is missing/unusable.

    Mirrors GET /api/cards in api.app and the 1.0 blueprint's guard that keeps
    ``api_deck_add_card`` behind a seeded database.
    """
    return JSONResponse(
        {"error": "Card database is not available."}, status_code=503
    )


def _lookup_card_by_uuid(db_path, uuid_val):
    """Return the primary English card row for a uuid, or ``None``.

    Copied from the uuid branch of the 1.0 blueprint's ``_lookup_card``: the
    card must exist in ``cards`` and ``cardIdentifiers`` (the Scryfall id backs
    the saved image URL), and its set must exist (the join adds set info).
    Opens one read-only connection per call, like GET /api/cards, so a missing
    or corrupt database can never be created or written here.
    """
    conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute("""
            SELECT c.*, ci.scryfallId, s.name as setName, s.releaseDate
            FROM cards c
            JOIN cardIdentifiers ci ON c.uuid = ci.uuid
            JOIN sets s ON c.setCode = s.code
            WHERE c.uuid = ? AND c.language = 'English'
              AND (c.side IS NULL OR c.side = 'a')
        """, [uuid_val]).fetchone()
    finally:
        conn.close()


def register_deck_routes(app):
    """Attach the deck-mutation routes to ``app`` (called by api.app.create_app).

    ``POST /api/decks/{name}/cards``
        Body ``{"uuid": "...", "section": "<optional>"}``. Adds the card to
        the deck's main list (``section`` omitted) or a named section, under
        the deck's file lock and with an atomic write. Returns
        ``{"name", "section", "overflow", "createdSection"}`` — ``section`` is
        ``"Main Deck"`` for the main list. 404 for an unknown deck or card,
        409 for the commander/singleton refusals, 400 for an invalid section
        name or body, 503 without a usable card database.
    """

    @app.post("/api/decks/{name}/cards")
    async def add_deck_card(name: str, request: Request):
        db_path = app.state.db_path
        if not db_path or not os.path.exists(db_path):
            return _db_unavailable()

        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return JSONResponse(
                {"error": "Request body must be a JSON object."}, status_code=400
            )

        section = _valid_section_name(body.get("section"))
        if section is None:
            return JSONResponse({"error": "Invalid section name."}, status_code=400)
        uuid_val = clean_name(body.get("uuid", ""))
        if not uuid_val:
            return JSONResponse(
                {"error": "A card uuid is required."}, status_code=400
            )

        try:
            card = _lookup_card_by_uuid(db_path, uuid_val)
        except sqlite3.Error:
            # The file exists but is not a usable card database (unseeded or
            # corrupt): the 1.0 app guards this endpoint behind a seeded DB
            # with a 503 rather than a 500.
            return _db_unavailable()
        if not card:
            return JSONResponse({"error": "Card not found."}, status_code=404)

        overflow = False
        created_section = False
        try:
            fpath = resolve_json_path(
                app.state.decks_dir, name, reserved=RESERVED_DECK_FILES
            )
            with file_lock(fpath):
                deck = read_named_json(fpath, name)
                if deck is None:
                    return JSONResponse(
                        {"error": "Deck not found."}, status_code=404
                    )

                # Main-deck adds overflow once the deck is full (100 cards
                # including the commander). Explicit section adds are never
                # redirected. Honor the body's overflowSection first, then the
                # deck's saved overflow target (set in the Deck Builder), then
                # the Maybeboard default.
                if not section and _deck_main_total(deck) >= MAX_MAIN_DECK:
                    section = ""
                    for candidate in (
                        body.get("overflowSection"),
                        deck.get("overflowSection"),
                    ):
                        resolved = _valid_section_name(candidate)
                        if resolved:
                            section = resolved
                            break
                    if not section:
                        section = DEFAULT_OVERFLOW_SECTION
                    overflow = True

                deck_card = _card_to_deck_json(card)

                # The commander is not part of the 99. Refuse to add its uuid
                # to the main deck, or the card is listed as a creature and
                # counted a second time.
                commander = deck.get("commander")
                if (
                    not section
                    and isinstance(commander, dict)
                    and str(commander.get("uuid") or "") == str(deck_card.get("uuid") or "")
                ):
                    return JSONResponse(
                        {"error": "This card is already your commander."},
                        status_code=409,
                    )

                if section:
                    sections = deck.get("sections")
                    if not isinstance(sections, dict):
                        # Older saves may store [] for "no sections"; normalize
                        # in place.
                        sections = {}
                        deck["sections"] = sections
                    target = sections.get(section)
                    if not isinstance(target, list):
                        target = []
                        sections[section] = target
                        created_section = True
                else:
                    target = deck.get("cards")
                    if not isinstance(target, list):
                        target = []
                        deck["cards"] = target

                existing = next(
                    (c for c in target
                     if isinstance(c, dict) and c.get("uuid") == deck_card["uuid"]),
                    None,
                )
                if not section and existing and not _singleton_exempt(deck_card):
                    return JSONResponse(
                        {
                            "error": "Only one copy of this card is allowed in "
                            "a Commander deck."
                        },
                        status_code=409,
                    )
                if existing:
                    existing["quantity"] = existing.get("quantity", 1) + 1
                else:
                    target.append(deck_card)

                write_json_atomic(fpath, deck)
        except StorageError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status_code)
        except OSError as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

        return JSONResponse({
            "name": card["name"],
            "section": section or "Main Deck",
            "overflow": overflow,
            "createdSection": created_section,
        })

    return app