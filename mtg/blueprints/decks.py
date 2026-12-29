import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from flask import Blueprint, request, render_template, jsonify, session

from mtg.shared import (
    get_db,
    DECKS_DIR,
    HISTORY_DIR,
    card_image,
    _db_ready,
    _list_json_files,
)
from mtg.deck_versions import deck_save_hash, write_version
from mtg.deck_brief import (
    brief_from_deck,
    brief_is_empty,
    brief_to_deck,
    normalize_brief,
)
from mtg.deep_dive import saved_report_summary
from mtg.deck_stats import DEFAULT_ROLE_TARGETS
from mtg.bracket_rules import (
    game_changer_categories,
    game_changer_category,
    is_game_changer,
)
from mtg.images import is_scryfall_id
from mtg.roles import ROLES_VERSION, classify_roles
from mtg.storage import (
    StorageError,
    clean_name,
    file_lock,
    read_json,
    read_named_json,
    resolve_json_path,
    write_json_atomic,
)

decks_bp = Blueprint("decks", __name__)

# A deck must never be allowed to take over the tag catalog's filename (or the
# history filename). Sanitization maps a deck literally named "_tags" to
# "_tags.json", which would otherwise corrupt the global tag store.
RESERVED_DECK_FILES = ("_tags.json", "_history.json")

# These endpoints resolve cards against the card database. Deck save/list/
# history routes do not, so they keep working (and can show the unseeded
# banner) before an ingest.
_DB_DEPENDENT_ENDPOINTS = {
    "decks.deck_card_lookup",
    "decks.api_deck_add_card",
    "decks.deck_lookup_by_name",
    "decks.deck_lookup_by_uuid",
    "decks.api_deck_cards_enrich",
}


@decks_bp.before_request
def _require_card_db():
    if request.endpoint in _DB_DEPENDENT_ENDPOINTS and not _db_ready():
        return jsonify({"error": "Card database not seeded."}), 503
    return None


@decks_bp.route("/deck-builder")
def deck_builder_page():
    """Deck Builder — split-panel page: search on left, deck on right."""
    pricing_store = session.get("pricing_store") or os.environ.get("PRICING_STORE", "usd")
    history_warning_days = session.get("history_warning_days", "30")
    return render_template("deck_builder.html",
                           pricing_store=pricing_store,
                           history_warning_days=history_warning_days,
                           default_roles=list(DEFAULT_ROLE_TARGETS.keys()))


@decks_bp.route("/saved-decks")
def saved_decks_page():
    """Saved Decks — grid view of all locally saved decks."""
    decks = _list_json_files(DECKS_DIR, skip_names=("_tags.json",))
    for deck in decks:
        if isinstance(deck, dict):
            try:
                deck["_deepDive"] = saved_report_summary(deck.get("name", ""), deck)
            except Exception:
                deck["_deepDive"] = {"available": False}
    return render_template("saved_decks.html", decks=decks)


@decks_bp.route("/api/deck/save", methods=["POST"])
def api_deck_save():
    """Save deck to disk as JSON.

    ponytail: no server-side validation of the card list, commander legality,
    or color-identity compliance — validation is client-side (deck-builder.js).
    Downstream consumers (pricing, sectioning, history) tolerate malformed
    decks defensively, so a hand-crafted body just produces a "broken" deck
    rather than a crash.
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Deck body must be a JSON object."}), 400
    # The client sends its last successfully saved name so a rename can be
    # distinguished from an accidental collision with another deck.
    previous_name = clean_name(body.pop("previousName", ""))
    # Optimistic concurrency: the builder sends the hash of the deck it loaded.
    # A mismatch means another tab/page changed the deck (including a
    # server-side add-card) and we refuse to silently overwrite it.
    base_hash = body.pop("baseHash", None)
    if not isinstance(base_hash, str):
        base_hash = ""
    header_match = request.headers.get("If-Match", "").strip().strip('"')
    if not base_hash and header_match and header_match != "*":
        base_hash = header_match
    name = clean_name(body.get("name", ""))
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    try:
        fpath = resolve_json_path(DECKS_DIR, name, reserved=RESERVED_DECK_FILES)
        saved_hash = ""
        with file_lock(fpath):
            # Refuse to overwrite a different display name that sanitizes to
            # the same filename (e.g. "Alela, Artful" vs "Alela Artful"),
            # unless the caller is renaming the deck it last saved.
            existing = None
            try:
                existing = read_named_json(fpath, name)
            except StorageError:
                if not previous_name:
                    raise
                existing = read_named_json(fpath, previous_name)
            if existing is None and previous_name:
                # A rename writes a new filename; carry the brief over from the
                # previous file if the new one does not exist yet.
                try:
                    old_path = resolve_json_path(
                        DECKS_DIR, previous_name, reserved=RESERVED_DECK_FILES
                    )
                    existing = read_named_json(old_path, previous_name)
                except (StorageError, OSError):
                    existing = None
            if base_hash:
                current_hash = deck_save_hash(existing) if isinstance(existing, dict) else None
                if current_hash != base_hash:
                    return jsonify({
                        "error": "This deck changed since it was loaded. Reload it before saving.",
                        "code": "conflict",
                        "hash": current_hash,
                        "deck": existing,
                    }), 409
            # The Deck Brief and the latest goldfish are written by their own
            # endpoints, not the builder. A builder tab opened before either was
            # written would otherwise send a stale copy and erase it.
            if isinstance(existing, dict):
                for key in ("reviewNotes", "reviewNotesUpdatedAt", "deckBrief", "goldfish"):
                    if key in existing:
                        body[key] = existing[key]
                    else:
                        body.pop(key, None)
            # Enforce the commander/main-deck invariant server-side too: a
            # stale client or API caller must not persist the same card in both
            # places (which double-counts the deck).
            _strip_commander_from_main(body)
            write_json_atomic(fpath, body)
            saved_hash = deck_save_hash(body)
            # Baseline/first snapshot, then at most one automatic snapshot per
            # 10 minutes. The History tab can force an explicit snapshot.
            try:
                write_version(os.path.join(DECKS_DIR, "_versions"), body,
                              min_interval=600)
            except Exception:
                # Versioning is best-effort; never fail the deck save for it.
                pass
    except StorageError as e:
        return jsonify({"error": str(e)}), e.status_code
    except OSError as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({"success": True, "hash": saved_hash})


@decks_bp.route("/api/deck/brief", methods=["POST"])
def api_deck_brief_save():
    """Persist only the intent fields on an existing saved deck.

    The full-deck save route deliberately preserves the on-disk brief so a
    stale builder tab cannot erase Deck Doctor's work. The Power tab needs to
    write intent from the builder, so it uses this narrower endpoint and sends
    the brief timestamp it loaded as an optimistic-concurrency token.
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400
    name = clean_name(body.get("name", ""))
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    raw = body.get("brief")
    if not isinstance(raw, dict):
        raw = body.get("briefData")
    if not isinstance(raw, dict):
        raw = body.get("deckBrief")
    if not isinstance(raw, dict):
        return jsonify({"error": "A brief object is required."}), 400
    base_updated = body.get("baseBriefUpdatedAt")
    if not isinstance(base_updated, str):
        base_updated = None
    try:
        fpath = resolve_json_path(DECKS_DIR, name, reserved=RESERVED_DECK_FILES)
    except StorageError as exc:
        return jsonify({"error": str(exc)}), exc.status_code
    try:
        with file_lock(fpath):
            deck = read_named_json(fpath, name)
            if not isinstance(deck, dict):
                return jsonify({"error": "Deck not found."}), 404
            current_updated = str(deck.get("reviewNotesUpdatedAt") or "")
            if base_updated is not None and base_updated != current_updated:
                return jsonify({
                    "error": (
                        "The deck brief changed elsewhere. Reload the deck "
                        "before saving intent."
                    ),
                    "code": "conflict",
                    "briefUpdatedAt": current_updated,
                    "brief": brief_from_deck(deck),
                }), 409
            notes = str(
                raw.get("notes") or deck.get("reviewNotes") or ""
            ).strip()
            brief = normalize_brief(raw, notes=notes)
            changed = False
            if brief_is_empty(brief):
                for key in ("deckBrief", "reviewNotes", "reviewNotesUpdatedAt"):
                    if key in deck:
                        deck.pop(key, None)
                        changed = True
            elif brief_from_deck(deck) != brief:
                brief_to_deck(deck, brief)
                deck["reviewNotesUpdatedAt"] = datetime.now(timezone.utc).isoformat()
                changed = True
            if changed:
                write_json_atomic(fpath, deck)
            return jsonify({
                "success": True,
                "brief": brief_from_deck(deck),
                "briefUpdatedAt": str(deck.get("reviewNotesUpdatedAt") or ""),
                "hash": deck_save_hash(deck),
            })
    except StorageError as exc:
        return jsonify({"error": str(exc)}), exc.status_code
    except OSError as exc:
        return jsonify({"error": str(exc)}), 500


@decks_bp.route("/api/deck/goldfish", methods=["POST"])
def api_deck_goldfish_save():
    """Store the latest turn-goldfish result on a saved deck.

    There is deliberately no history: a second run replaces the first. The
    result is derived data, so it is also excluded from version snapshots and
    from the optimistic-concurrency hash.
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400
    name = clean_name(body.get("name", ""))
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    if "goldfish" not in body:
        return jsonify({"error": "goldfish is required (an object or null)."}), 400
    raw = body.get("goldfish")
    if raw is not None and not isinstance(raw, dict):
        return jsonify({"error": "goldfish must be an object or null."}), 400
    goldfish = None
    if isinstance(raw, dict):
        result = raw.get("result")
        if not isinstance(result, dict):
            return jsonify({"error": "goldfish.result must be an object."}), 400
        try:
            encoded = json.dumps(result)
        except (TypeError, ValueError):
            return jsonify({"error": "goldfish.result is not serializable."}), 400
        if len(encoded) > 256_000:
            return jsonify({"error": "goldfish.result is too large."}), 400
        goldfish = {
            "signature": str(raw.get("signature") or "")[:32000],
            "updatedAt": datetime.now(timezone.utc).isoformat(),
            "result": result,
        }
    try:
        fpath = resolve_json_path(DECKS_DIR, name, reserved=RESERVED_DECK_FILES)
    except StorageError as exc:
        return jsonify({"error": str(exc)}), exc.status_code
    try:
        with file_lock(fpath):
            deck = read_named_json(fpath, name)
            if not isinstance(deck, dict):
                return jsonify({"error": "Deck not found."}), 404
            if goldfish is None:
                deck.pop("goldfish", None)
            else:
                goldfish["deckHash"] = deck_save_hash(deck)
                deck["goldfish"] = goldfish
            write_json_atomic(fpath, deck)
            return jsonify({
                "success": True,
                "goldfish": goldfish,
                "hash": deck_save_hash(deck),
            })
    except StorageError as exc:
        return jsonify({"error": str(exc)}), exc.status_code
    except OSError as exc:
        return jsonify({"error": str(exc)}), 500


def _game_changer_fields(card):
    """Current policy Game Changer metadata for a card mapping or DB row."""
    data = card if isinstance(card, dict) else dict(card)
    return {
        "isGameChanger": is_game_changer(data),
        "gameChangerCategory": game_changer_category(data),
        "gameChangerCategories": list(game_changer_categories(data)),
    }


def _annotate_card_game_changer(card):
    if isinstance(card, dict):
        card.update(_game_changer_fields(card))


def _annotate_deck_game_changers(deck):
    """Annotate saved-deck cards in memory using the current card policy.

    Saved deck files store a compact card shape and may predate the current
    Game Changer list, so status is resolved at read time instead of persisted.
    """
    if not isinstance(deck, dict):
        return deck
    _annotate_card_game_changer(deck.get("commander"))
    for card in deck.get("cards") or []:
        _annotate_card_game_changer(card)
    sections = deck.get("sections")
    if isinstance(sections, dict):
        for cards in sections.values():
            if isinstance(cards, list):
                for card in cards:
                    _annotate_card_game_changer(card)
    outline = deck.get("outline")
    if isinstance(outline, list):
        for section in outline:
            if isinstance(section, dict):
                for card in section.get("cards") or []:
                    _annotate_card_game_changer(card)
    return deck


@decks_bp.route("/api/deck/list", methods=["GET"])
def api_deck_list():
    """List all saved decks."""
    decks = _list_json_files(DECKS_DIR, skip_names=("_tags.json",))
    for deck in decks:
        # In-memory annotation only; never written back to the deck file. The
        # builder echoes this as baseHash on save for optimistic concurrency.
        # Hash before adding derived Game Changer fields so they do not change
        # the optimistic-concurrency token.
        deck["_contentHash"] = deck_save_hash(deck)
        _annotate_deck_game_changers(deck)
    return jsonify(decks)


@decks_bp.route("/api/deck/delete", methods=["POST"])
def api_deck_delete():
    """Delete a saved deck by name."""
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Deck body must be a JSON object."}), 400
    name = clean_name(body.get("name", ""))
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    try:
        fpath = resolve_json_path(DECKS_DIR, name, reserved=RESERVED_DECK_FILES)
        with file_lock(fpath):
            if read_named_json(fpath, name) is None:
                return jsonify({"error": "Deck not found."}), 404
            os.unlink(fpath)
        return jsonify({"success": True})
    except StorageError as e:
        return jsonify({"error": str(e)}), e.status_code
    except FileNotFoundError:
        return jsonify({"error": "Deck not found."}), 404
    except OSError as e:
        return jsonify({"error": str(e)}), 500


def _lookup_card(set_code="", number="", uuid_val=""):
    """Return the primary English card row (with scryfallId + set info) by
    setCode+number or by uuid. Single source of truth for card lookups in deck
    routes (card-lookup, add-card)."""
    db = get_db()
    if uuid_val:
        return db.execute("""
            SELECT c.*, ci.scryfallId, s.name as setName, s.releaseDate
            FROM cards c
            JOIN cardIdentifiers ci ON c.uuid = ci.uuid
            JOIN sets s ON c.setCode = s.code
            WHERE c.uuid = ? AND c.language = 'English'
              AND (c.side IS NULL OR c.side = 'a')
        """, [uuid_val]).fetchone()
    if set_code and number:
        return db.execute("""
            SELECT c.*, ci.scryfallId, s.name as setName, s.releaseDate
            FROM cards c
            JOIN cardIdentifiers ci ON c.uuid = ci.uuid
            JOIN sets s ON c.setCode = s.code
            WHERE c.setCode = ? AND c.number = ? AND c.language = 'English'
              AND (c.side IS NULL OR c.side = 'a')
        """, [set_code, number]).fetchone()
    return None


def _lookup_card_by_name(name):
    """Return the latest printing for an exact card name (or DFC front face).

    The local database is deduplicated to one row per unique English card, so
    this is the fallback when a Scryfall image UUID belongs to a printing that
    was not kept (see mtg/dedup.py).
    """
    if not name:
        return None
    db = get_db()
    return db.execute("""
        SELECT c.*, ci.scryfallId, s.name as setName, s.releaseDate
        FROM cards c
        JOIN cardIdentifiers ci ON c.uuid = ci.uuid
        JOIN sets s ON c.setCode = s.code
        WHERE (
            LOWER(c.name) = LOWER(?)
            OR LOWER(
                CASE WHEN instr(c.name, ' // ') > 0
                     THEN substr(c.name, 1, instr(c.name, ' // ') - 1)
                     ELSE c.name END
            ) = LOWER(?)
        )
          AND c.language = 'English'
          AND (c.side IS NULL OR c.side = 'a')
        ORDER BY
            CASE WHEN LOWER(c.name) = LOWER(?) THEN 0 ELSE 1 END,
            s.releaseDate DESC
        LIMIT 1
    """, [name, name, name]).fetchone()


SCRYFALL_CARD_API = "https://api.scryfall.com/cards"
# Scryfall name resolutions are cached, including negative results: repeated
# drops of the same deduplicated/unknown UUID must not block a worker or hammer
# Scryfall's rate limit.
_SCRYFALL_NAME_TTL = 24 * 60 * 60
_SCRYFALL_NEGATIVE_TTL = 60 * 60
_SCRYFALL_ERROR_TTL = 60
_scryfall_name_cache: dict[str, tuple[float, str, str]] = {}
_scryfall_cache_lock = threading.Lock()
_scryfall_last_status: dict[str, str] = {}


def _request_scryfall_card_name(scryfall_id: str) -> tuple[str, str]:
    """Return ``(name, status)`` for one UUID; status is ok/not_found/error."""
    try:
        req = Request(
            f"{SCRYFALL_CARD_API}/{quote(scryfall_id)}",
            headers={"User-Agent": "mtg-search/1.0", "Accept": "application/json"},
        )
        with urlopen(req, timeout=4) as resp:
            payload = json.load(resp)
    except HTTPError as exc:
        return "", ("not_found" if exc.code == 404 else "error")
    except (URLError, TimeoutError, OSError, ValueError):
        return "", "error"
    name = payload.get("name") if isinstance(payload, dict) else ""
    return (name if isinstance(name, str) else ""), "ok"


def _fetch_scryfall_card_name(scryfall_id: str) -> str:
    """Resolve a Scryfall printing UUID to its card name (cached).

    Used only when the UUID is not in the deduplicated local database.
    Network/HTTP status is recorded in ``_scryfall_last_status`` so callers can
    distinguish "not found" from "Scryfall unreachable"; the return value stays
    a plain string for backward compatibility.
    """
    if not is_scryfall_id(scryfall_id):
        return ""
    now = time.monotonic()
    with _scryfall_cache_lock:
        cached = _scryfall_name_cache.get(scryfall_id)
        if cached and cached[0] > now:
            _scryfall_last_status[scryfall_id] = cached[2]
            return cached[1]
    name, status = _request_scryfall_card_name(scryfall_id)
    ttl = (
        _SCRYFALL_NAME_TTL if status == "ok"
        else _SCRYFALL_NEGATIVE_TTL if status == "not_found"
        else _SCRYFALL_ERROR_TTL
    )
    with _scryfall_cache_lock:
        _scryfall_name_cache[scryfall_id] = (now + ttl, name, status)
        _scryfall_last_status[scryfall_id] = status
    return name


def _resolve_scryfall_name(scryfall_id: str) -> tuple[str, str]:
    name = _fetch_scryfall_card_name(scryfall_id)
    if name:
        return name, "ok"
    return "", _scryfall_last_status.get(scryfall_id, "not_found")


def _is_v4_uuid(value: str) -> bool:
    try:
        return uuid.UUID(str(value)).version == 4
    except (TypeError, ValueError, AttributeError):
        return False


_UNSAFE_SECTION_NAMES = {"__proto__", "constructor", "prototype"}


def _valid_section_name(value) -> str | None:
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


MAX_MAIN_DECK = 100
DEFAULT_OVERFLOW_SECTION = "Maybeboard"


def _strip_commander_from_main(deck):
    """Drop a stale 99 copy of the commander from a deck (in place).

    Older Deck Builder saves could contain the same card both in the commander
    slot and the main deck, which made the UI list it as a creature and count
    the deck twice. Returns True when a card was removed.
    """
    if not isinstance(deck, dict):
        return False
    commander = deck.get("commander")
    if not isinstance(commander, dict):
        return False
    commander_uuid = str(commander.get("uuid") or "")
    cards = deck.get("cards")
    if not commander_uuid or not isinstance(cards, list):
        return False
    kept = [
        card for card in cards
        if not (isinstance(card, dict) and str(card.get("uuid") or "") == commander_uuid)
    ]
    if len(kept) == len(cards):
        return False
    deck["cards"] = kept
    return True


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

    Mirrors `cardMapper` in static/deck-builder.js `Deck.prototype.toExport()`,
    so server-side additions and client-side saves produce identical card
    objects.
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
        "imageUrl": card_image(card["scryfallId"]),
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


@decks_bp.route("/api/deck/card-lookup", methods=["POST"])
def deck_card_lookup():
    """Look up a card by setCode+number or uuid. Returns card JSON."""
    body = request.get_json(silent=True) or {}

    set_code = clean_name(body.get("setCode", ""))
    number = clean_name(body.get("number", ""))
    uuid_val = clean_name(body.get("uuid", ""))

    if not uuid_val and not (set_code and number):
        return jsonify({"error": "Provide setCode+number or uuid."}), 400

    card = _lookup_card(set_code, number, uuid_val)
    if not card:
        return jsonify({"error": "Card not found."}), 404

    return jsonify({
        "uuid": card["uuid"],
        "name": card["name"],
        "setCode": card["setCode"],
        "number": card["number"],
        "scryfallId": card["scryfallId"],
        "manaCost": card["manaCost"] or "",
        "manaValue": card["manaValue"],
        "type": card["type"] or "",
        "types": card["types"] or "",
        "subtypes": card["subtypes"] or "",
        "supertypes": card["supertypes"] or "",
        "colors": card["colors"] or "",
        "colorIdentity": card["colorIdentity"] or "",
        "text": card["text"] or "",
        "power": card["power"],
        "toughness": card["toughness"],
        "loyalty": card["loyalty"],
        "rarity": card["rarity"] or "",
        "imageUrl": card_image(card["scryfallId"]),
        "isLegendary": "Legendary" in (card["type"] or ""),
        "isCreature": "Creature" in (card["type"] or ""),
        **_game_changer_fields(card),
    })


@decks_bp.route("/api/deck/add-card", methods=["POST"])
def api_deck_add_card():
    """Add a card to a saved deck's main list or a named section.

    Body: {"deck": "<name>", "section": "<optional>", "setCode": "...", "number": "..."}
       or {"deck": "<name>", "section": "<optional>", "uuid": "..."}

    ponytail: server-side read-modify-write of the deck JSON so the standalone
    Search/Similarity pages (which don't load deck-builder.js) can add a card
    without shipping whole decks over the wire. If the card's uuid already
    exists in the target, its quantity is incremented (matching addToSection).

    When the main deck is full (100 cards including the commander) and no
    explicit section was requested, the card overflows into the Maybeboard
    (created on demand). An explicit ``section`` always wins. Callers that need
    the old hard-failure semantics (Deck Doctor's replace-then-retry flow) can
    pass ``"allowOverflow": false``.
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400
    deck_name = clean_name(body.get("deck", ""))
    section = _valid_section_name(body.get("section"))
    if section is None:
        return jsonify({"error": "Invalid section name."}), 400
    set_code = clean_name(body.get("setCode", ""))
    number = clean_name(body.get("number", ""))
    uuid_val = clean_name(body.get("uuid", ""))
    allow_overflow = body.get("allowOverflow", True) is not False

    if not deck_name:
        return jsonify({"error": "Deck name is required."}), 400
    if not uuid_val and not (set_code and number):
        return jsonify({"error": "Provide setCode+number or uuid."}), 400

    card = _lookup_card(set_code, number, uuid_val)
    if not card:
        return jsonify({"error": "Card not found."}), 404

    overflow = False
    created_section = False
    try:
        fpath = resolve_json_path(DECKS_DIR, deck_name, reserved=RESERVED_DECK_FILES)
        with file_lock(fpath):
            deck = read_named_json(fpath, deck_name)
            if deck is None:
                return jsonify({"error": "Deck not found."}), 404

            # Main-deck adds overflow to the Maybeboard once the deck is full.
            # Explicit section adds (drag onto Sideboard, context-menu section
            # choice, etc.) are never redirected.
            if not section and _deck_main_total(deck) >= MAX_MAIN_DECK:
                if not allow_overflow:
                    return jsonify({"error": "Deck is full (100 cards)."}), 409
                # Honor the deck's saved overflow target (set in the Deck
                # Builder), then the Maybeboard default.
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

            # The commander is not part of the 99. Refuse to add its uuid to
            # the main deck, or the card is listed as a creature and counted
            # a second time.
            commander = deck.get("commander")
            if (
                not section
                and isinstance(commander, dict)
                and str(commander.get("uuid") or "") == str(deck_card.get("uuid") or "")
            ):
                return jsonify({
                    "error": "This card is already your commander.",
                }), 409

            if section:
                sections = deck.get("sections")
                if not isinstance(sections, dict):
                    # Older saves may store [] for "no sections"; normalize in place.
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
                (c for c in target if isinstance(c, dict) and c.get("uuid") == deck_card["uuid"]),
                None,
            )
            if not section and existing and not _singleton_exempt(deck_card):
                return jsonify({
                    "error": "Only one copy of this card is allowed in a Commander deck."
                }), 409
            if existing:
                existing["quantity"] = existing.get("quantity", 1) + 1
            else:
                target.append(deck_card)

            write_json_atomic(fpath, deck)
    except StorageError as e:
        return jsonify({"error": str(e)}), e.status_code
    except OSError as e:
        return jsonify({"error": str(e)}), 500

    return jsonify({
        "success": True,
        "name": card["name"],
        "section": section or "Main Deck",
        "overflow": overflow,
        "createdSection": created_section,
    })


@decks_bp.route("/api/deck/remove-card", methods=["POST"])
def api_deck_remove_card():
    """Remove a card from a saved deck's main list or a named section.

    Body: {"deck": "<name>", "name": "<card name>", "section": "<optional>",
           "quantity": <optional>}
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400
    deck_name = clean_name(body.get("deck", ""))
    name = clean_name(body.get("name", ""))
    uuid_val = clean_name(body.get("uuid", ""))
    section = _valid_section_name(body.get("section"))
    if section is None:
        return jsonify({"error": "Invalid section name."}), 400
    if not deck_name:
        return jsonify({"error": "Deck name is required."}), 400
    if not name and not uuid_val:
        return jsonify({"error": "Provide a card name or uuid."}), 400
    try:
        qty = int(body.get("quantity") or 0)
    except (TypeError, ValueError):
        qty = 0

    try:
        fpath = resolve_json_path(DECKS_DIR, deck_name, reserved=RESERVED_DECK_FILES)
        with file_lock(fpath):
            deck = read_named_json(fpath, deck_name)
            if deck is None:
                return jsonify({"error": "Deck not found."}), 404
            if section:
                sections = deck.get("sections")
                target = sections.get(section) if isinstance(sections, dict) else None
                if not isinstance(target, list):
                    return jsonify({"error": "Section not found."}), 404
            else:
                target = deck.get("cards")
                if not isinstance(target, list):
                    target = []
                    deck["cards"] = target

            def matches(card):
                if not isinstance(card, dict):
                    return False
                if uuid_val:
                    return card.get("uuid") == uuid_val
                return (
                    str(card.get("name") or "").lower() == name.lower()
                    or str(card.get("name") or "").split(" // ", 1)[0].lower() == name.lower()
                )

            found = next((card for card in target if matches(card)), None)
            if found is None:
                return jsonify({"error": "Card not found in deck."}), 404

            if qty and qty > 0:
                try:
                    current = max(1, int(found.get("quantity") or 1))
                except (TypeError, ValueError):
                    current = 1
                if qty >= current:
                    target.remove(found)
                else:
                    found["quantity"] = current - qty
            else:
                target.remove(found)
            write_json_atomic(fpath, deck)
    except StorageError as e:
        return jsonify({"error": str(e)}), e.status_code
    except OSError as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({"success": True, "name": name})


@decks_bp.route("/api/deck/lookup-by-name", methods=["POST"])
def deck_lookup_by_name():
    """Look up a card by exact name (case-insensitive). Returns latest printing."""
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get("name", ""))
    if not name:
        return jsonify({"error": "No card name provided."}), 400

    card = _lookup_card_by_name(name)
    if not card:
        return jsonify({"error": f"Card not found: {name}"}), 404

    return jsonify({
        "uuid": card["uuid"],
        "name": card["name"],
        "setCode": card["setCode"],
        "number": card["number"],
        "scryfallId": card["scryfallId"],
        "manaCost": card["manaCost"] or "",
        "manaValue": card["manaValue"],
        "type": card["type"] or "",
        "types": card["types"] or "",
        "subtypes": card["subtypes"] or "",
        "supertypes": card["supertypes"] or "",
        "colors": card["colors"] or "",
        "colorIdentity": card["colorIdentity"] or "",
        "text": card["text"] or "",
        "power": card["power"],
        "toughness": card["toughness"],
        "loyalty": card["loyalty"],
        "rarity": card["rarity"] or "",
        "imageUrl": card_image(card["scryfallId"]),
        "isLegendary": "Legendary" in (card["type"] or ""),
        "isCreature": "Creature" in (card["type"] or ""),
        **_game_changer_fields(card),
    })


@decks_bp.route("/api/deck/lookup-by-uuid", methods=["POST"])
def deck_lookup_by_uuid():
    """Resolve a Scryfall printing UUID to a local setCode + number.

    The local database keeps only one (latest) printing per card, so the UUID
    from a Scryfall image often belongs to a printing that was deduplicated
    away. In that case:
      1. ask Scryfall for the authoritative name when the UUID is a canonical
         Scryfall v4 id (a client-supplied dropped-name hint is untrusted), then
      2. use the dropped-name hint only as a fallback, and look it up locally.

    This resolves the card without requiring the exact printing to exist.
    """
    body = request.get_json(silent=True) or {}
    scryfall_id = clean_name(body.get("scryfallId", "")).lower()
    dropped_name = clean_name(body.get("name", ""))
    if not scryfall_id and not dropped_name:
        return jsonify({"error": "No scryfallId provided."}), 400

    card = None
    resolved_status = "not_found"
    if scryfall_id:
        db = get_db()
        card = db.execute("""
            SELECT c.setCode, c.number, c.uuid, c.name
            FROM cards c
            JOIN cardIdentifiers ci ON c.uuid = ci.uuid
            WHERE LOWER(ci.scryfallId) = ? AND c.language = 'English'
              AND (c.side IS NULL OR c.side = 'a')
            LIMIT 1
        """, [scryfall_id]).fetchone()

    # For synthetic/foreign UUIDs (not a canonical Scryfall v4 id) the hint is
    # the only useful signal, so keep the old cheap path. For real Scryfall ids
    # the server-side name is authoritative and wins over the hint.
    if not card and dropped_name and not (scryfall_id and _is_v4_uuid(scryfall_id)):
        card = _lookup_card_by_name(dropped_name)

    if not card and scryfall_id:
        resolved_name, resolved_status = _resolve_scryfall_name(scryfall_id)
        if resolved_name:
            card = _lookup_card_by_name(resolved_name)

    if not card and dropped_name:
        card = _lookup_card_by_name(dropped_name)

    if not card:
        if resolved_status == "error":
            return jsonify({
                "error": "Could not reach Scryfall to resolve that card.",
                "code": "scryfall_unavailable",
            }), 502
        return jsonify({"error": "Card not found in database."}), 404

    return jsonify({
        "setCode": card["setCode"],
        "number": card["number"],
        "uuid": card["uuid"],
        "name": card["name"],
    })


@decks_bp.route("/api/deck/cards/enrich", methods=["POST"])
def api_deck_cards_enrich():
    """Batch enrich cards with scryfallId from the database.

    Body: {"cards": [{"setCode": "...", "number": "..."}, ...]}
    Returns enriched cards with scryfallId, uuid, name.
    """
    body = request.get_json(silent=True) or {}
    cards = body.get("cards", [])
    if not cards or not isinstance(cards, list):
        return jsonify({"error": "cards array required."}), 400
    if len(cards) > 300:
        return jsonify({"error": "Maximum 300 cards per request."}), 400

    # Build IN clauses from setCode/number pairs
    pairs = [
        (clean_name(c.get("setCode", "")), clean_name(c.get("number", "")))
        for c in cards if isinstance(c, dict)
    ]
    pairs = [(sc, n) for sc, n in pairs if sc and n]

    if not pairs:
        return jsonify({"enriched": []})

    db = get_db()
    placeholders = ", ".join(["(?, ?)"] * len(pairs))
    flat = [v for p in pairs for v in p]

    rows = db.execute(f"""
        SELECT DISTINCT c.uuid, c.name, c.setCode, c.number, ci.scryfallId
        FROM cards c
        JOIN cardIdentifiers ci ON c.uuid = ci.uuid
        WHERE (c.setCode, c.number) IN ({placeholders})
          AND c.language = 'English'
          AND (c.side IS NULL OR c.side = 'a')
    """, flat).fetchall()

    return jsonify({
        "enriched": [{
            "uuid": r["uuid"],
            "name": r["name"],
            "setCode": r["setCode"],
            "number": r["number"],
            "scryfallId": r["scryfallId"],
        } for r in rows],
    })


# --- Deck History ---

@decks_bp.route("/api/deck/history", methods=["GET"])
def api_deck_history():
    """Return history array for a deck."""
    name = clean_name(request.args.get("deck", ""))
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    try:
        fpath = resolve_json_path(HISTORY_DIR, name, reserved=RESERVED_DECK_FILES)
    except StorageError as e:
        return jsonify({"error": str(e)}), e.status_code
    if not os.path.exists(fpath):
        return jsonify({"success": True, "history": []})
    history = read_json(fpath, default=None)
    if not isinstance(history, list):
        return jsonify({"error": "History file is unreadable."}), 500
    return jsonify({"success": True, "history": history})


@decks_bp.route("/api/deck/history/save", methods=["POST"])
def api_deck_history_save():
    """Append events to a deck's history file."""
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get("name", ""))
    events = body.get("events", [])
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    if not isinstance(events, list) or len(events) == 0:
        return jsonify({"error": "events array required."}), 400
    if not all(isinstance(e, dict) for e in events):
        return jsonify({"error": "Each event must be an object."}), 400
    try:
        fpath = resolve_json_path(HISTORY_DIR, name, reserved=RESERVED_DECK_FILES)
    except StorageError as e:
        return jsonify({"error": str(e)}), e.status_code
    try:
        with file_lock(fpath):
            existing = read_json(fpath, default=[]) if os.path.exists(fpath) else []
            if not isinstance(existing, list):
                return jsonify({"error": "History file is unreadable."}), 500
            existing.extend(events)
            write_json_atomic(fpath, existing)
    except OSError as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({"success": True, "count": len(existing)})


@decks_bp.route("/api/deck/history/delete", methods=["POST"])
def api_deck_history_delete():
    """Delete the history file for a deck."""
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get("name", ""))
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    try:
        fpath = resolve_json_path(HISTORY_DIR, name, reserved=RESERVED_DECK_FILES)
        with file_lock(fpath):
            os.unlink(fpath)
        return jsonify({"success": True})
    except StorageError as e:
        return jsonify({"error": str(e)}), e.status_code
    except FileNotFoundError:
        return jsonify({"error": "History not found."}), 404
    except OSError as e:
        return jsonify({"error": str(e)}), 500


@decks_bp.route("/api/deck/history/check", methods=["GET"])
def api_deck_history_check():
    """Check if any deck needs a history cleanup reminder.

    Query param: threshold_days (default 30).
    Returns decks whose last history event is >= threshold_days ago.
    """
    try:
        threshold = int(request.args.get("threshold_days", "30"))
    except ValueError:
        threshold = 30

    reminders = []
    if not os.path.isdir(HISTORY_DIR):
        return jsonify({"reminders": []})

    now = datetime.now(timezone.utc)
    for fname in os.listdir(HISTORY_DIR):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(HISTORY_DIR, fname)
        history = read_json(fpath, default=None)
        if not isinstance(history, list) or not history:
            continue
        events = [e for e in history if isinstance(e, dict) and e.get("timestamp")]
        if not events:
            continue
        last_event = max(events, key=lambda e: e.get("timestamp", ""))
        last_ts = last_event.get("timestamp", "")
        try:
            last_dt = datetime.fromisoformat(str(last_ts).replace("Z", "+00:00"))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            days = (now - last_dt).days
        except (TypeError, ValueError):
            continue
        if days >= threshold:
            # Use the deck's real display name, not the sanitized filename.
            # Sanitizing strips punctuation ("Alela, Artful" -> "Alela_Artful"),
            # which used to make the client's exact-name comparison fail.
            deck_data = read_json(os.path.join(DECKS_DIR, fname), default=None)
            deck_name = deck_data.get("name") if isinstance(deck_data, dict) else ""
            if not deck_name:
                deck_name = os.path.splitext(fname)[0].replace("_", " ")
            reminders.append({"deck": deck_name, "days": days})

    return jsonify({"reminders": reminders})
