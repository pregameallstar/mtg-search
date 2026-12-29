"""ponytail: MCP server — semantic card search for LLM agents.

Thin wrapper over embed.find() and SQLite. No Flask, no auth, read-only.

Two-pass retrieval: the LLM translates user slang → mechanics, embed model
returns candidates with oracle text, the LLM re-ranks against original intent.

Usage:
    python mcp_server.py                          # stdio (local MCP client)
    python mcp_server.py --transport sse --port 8765  # SSE (remote agents)
"""

import argparse
import difflib
import functools
import json
import math
import os
import re
import socket
import sqlite3
import sys

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from mtg import rules_store
from mtg.bracket_rules import (
    game_changer_categories,
    game_changer_category,
    is_game_changer,
)
from mtg.card_policy import override_commander_legality
from mtg.mcp_compact import (
    DEFAULT_SEARCH_FIELDS,
    dump_compact,
    equip_cost_value,
    fit_response,
    parse_equip_cost,
    project_row,
    resolve_fields,
)
from mtg.shared import (
    VALID_FORMATS,
    db_path,
    sanitize_filename,
    DECKS_DIR,
    _list_json_files,
)

DATABASE = os.environ.get("MTG_DATABASE", "AllPrintings.sqlite")
STRATEGY_FILE = os.path.join(os.path.dirname(__file__), "strategy_patterns.json")
EFFECT_FILE = os.path.join(os.path.dirname(__file__), "effect_patterns.json")
_strategy_cache = None
_effect_cache = None


# ponytail: db_path(DATABASE) lives in shared.db_path — imported above

mcp = FastMCP(
    "mtg-search",
    instructions="""Magic: The Gathering card search engine with fifteen tools:
semantic_search, search_cards, find_commanders, find_cards_by_effect, get_card,
get_cards, list_decks, get_deck, review_deck, deck_cards, search_rules,
get_rule, rules_version, search_glossary, and get_term.

CRITICAL — NO HALLUCINATION:
- Every card name, mana value, color identity, type, and oracle text you
  report MUST come from a tool result. Never fill in card details from
  training data — the tools are the only source of truth.
- If a tool returns nothing, say so. Never invent cards to satisfy a query.
- When building a table or list, copy each field verbatim from the tool
  response. Do not paraphrase, summarize, or "correct" oracle text.
- If you didn't call a tool for a card, you cannot know anything about it.

TOOL SELECTION — pick based on query SHAPE, not just content:

Query is about WHAT a card DOES (mechanics, gameplay concepts):
  → semantic_search. Describe the mechanic literally:
    "Aristocrats" → "sacrifice a creature to drain opponents"
    "Voltron"     → "equip and aura synergy, combat damage trigger"
    "Landfall"    → "whenever a land enters the battlefield"
    "Wheels"      → "each player discards their hand and draws seven cards"
    "Stax"        → "opponents' spells cost more, permanents enter tapped"
    "Group Hug"   → "each player draws additional cards"
    "Group Slug"  → "whenever an opponent does something, they lose life"
    "Superfriends"→ "planeswalker synergy and proliferate"
    "Spellslinger"→ "whenever you cast an instant or sorcery"
    "Reanimator"  → "return target creature card from graveyard to battlefield"
    "Blink"       → "exile target creature then return it to the battlefield"
    "Go-wide"     → "create multiple creature tokens"
    "Go-tall"     → "put +1/+1 counters on target creature, double power"
    "Mill"        → "target player puts cards from library into graveyard"
    "+1/+1 counters" → "put a +1/+1 counter on target creature"

  semantic_search returns the NEAREST matches, NOT an exhaustive list. Do not
  use it to answer "how many" or "list all"; use search_cards for enumerable
  criteria. It defaults to Commander-legal paper cards (legal_only=true) and
  to color_identity_rule="within": color_identity="U,B" means the card's
  identity is a subset of {U,B}.

Query is about card ATTRIBUTES (colors, type, MV, name, exact oracle text):
  → search_cards, which scans the whole database:
    ✓ "artifacts MV <= 3"      → search_cards(type_line="Artifact", mana_value_max=3)
    ✓ "named 'Sword of'"       → search_cards(name="Sword of")
    ✓ "whenever you draw"      → search_cards(oracle="whenever you draw")
    ✓ "exactly 3 colors"       → search_cards(color_identity="WUB",
                                              color_identity_rule="exact")
  In search_cards, query= is a soft relevance hint (it cannot zero out a valid
  structured filter set); oracle= is the exact substring filter and can return
  zero. Explicit filters take precedence over query ranking.
  Both search_cards and semantic_search default to color_identity_rule="within"
  (the card identity is a subset of the requested colors). Use "at_least" to
  require the card to contain all requested colors, or "exact" for equality.
  search_cards also accepts role=... (Ramp, Card Draw, Targeted
  Removal, Board Wipe, Tutor, Protection, Recursion, Win Condition) for
  enumerable strategy queries.
  For "how many" or a breakdown, use search_cards(mode="count") or
  (mode="facets") instead of paging through rows. Use page= for more rows.
  When a question names several cards, use get_cards(names=[...]) instead of
  repeated get_card calls.

STRATEGY COMMANDERS — when the question is "which commanders suit a <strategy>
  deck in these colours?", use find_commanders(strategy="voltron",
  color_identity="UBG"). It composes oracle-fragment searches for known
  strategies and explains each match in "matchedOn"; do not try to express a
  strategy as a single search_cards filter. If the strategy is unknown it falls
  back to semantic_search and sets strategyUnmatched=true.

EFFECT QUERIES — for "cards that reduce artifact costs", "reanimate in BW",
  "grant haste", "token on draw" and similar, use find_cards_by_effect(effect=...,
  color_identity=..., type_line=...). One exact oracle substring is not an
  existence proof: find_cards_by_effect composes effect families plus derived
  fragments, reports matchedOn, and falls back to semantic_search with
  effectUnmatched=true only when nothing matches. It accepts mana_value_min,
  mana_value_max, type_line and role filters.

RULES & TERMS — for "how does X work", timing, priority, combat, or format
  rules, use search_rules(query=...); fetch an exact rule and its subrules with
  get_rule(number). Use search_glossary/get_term for keyword definitions and
  rules_version for the installed version/date. Do not guess rules from training
  data: the local rules database is the source of truth. Use source="commander"
  for Commander format/bracket material, source="cr" for general rules.

Query mixes mechanics + attributes (most common):
  → semantic_search with card_type/color_identity/mana_value filters set:
    "mana rocks <= 3 MV" →
       semantic_search(query="mana rock with utility beyond mana",
                       card_type="Artifact", mana_value_max=3)
    "+1/+1 counter commander, MV ≤ 3" →
       semantic_search(query="+1/+1 counter synergy commander",
                       card_type="Legendary Creature", mana_value_max=3)
    "3-color +1/+1 counter commander, MV ≤ 4" →
       semantic_search(query="+1/+1 counter synergy commander",
                       color_identity="WUB"/"UBR"/etc., mana_value_max=4)
    Tip: for "exactly N colors", use search_cards with
    color_identity_rule="exact" instead of guessing combinations.

SETS — every search tool accepts set_code (e.g. "FIC") to restrict results to a
  set, and compact results include setCode / setName / number. Use this for
  "what new cards from set XYZ help my deck?" instead of scanning client-side.

COMPACT RESPONSES — search tools, get_deck, review_deck and deck_cards default
  to compact output sized for a small context window. Compact search rows carry
  name, manaValue, type, colorIdentity, oracle text, setCode, setName, number
  (and score for semantic_search); use fields=[...] to drop columns. Every tool
  has a hard response cap and returns an explicit "truncated": true marker with
  a hint when a query is too broad.

DECKS — get_deck(compact=true) returns one line per card
  (qty|name|type|mv|ci|set) plus a set-code legend; pass include_oracle=true
  to append oracle text, or include_sections=true to list maybeboard/sideboard
  cards. review_deck(compact=true) returns only the audit summary. Use
  deck_cards for targeted questions ("how many Equipment do I have?", "which
  cards cost 2 or less?") instead of pulling the whole deck. deck_cards counts
  the main board by default but always reports other boards in "sections";
  include_sections=true returns their rows too. Top-level count/totalMatched
  are the full matched quantity and returnedCount is the page; stats.count is
  the returned page and stats.totalCount is the full match. If returnedCount is
  smaller than count, narrow with type_line/role or raise limit before
  averaging. Equipment rows include equip_cost (raw) and equip_cost_value
  (numeric, safe to average).

get_card — fetch full details (rulings, legalities, P/T, loyalty, set info)
  by exact English name. Use after identifying candidates.

FILTERS — apply during semantic_search/search_cards; do not post-filter:
- color_identity: short form "W", "UG", "UBR", "WUBRG"; empty = any color.
  Both search_cards and semantic_search default to "within" (subset): "cards
  in U/B" means identity is a subset of {U,B}. Colorless cards are included
  (they are legal in any deck) and a semantic_search note says so; colored
  matches are ordered first. Use color_identity_rule="at_least" to require the
  card to contain all requested colors, or "exact" for equality.
- card_type: substring match against the full type line (case-insensitive).
  "Legendary Creature" matches "Legendary Creature — Human Warrior", etc.
- mana_value_min / mana_value_max: mana value range (inclusive). Defaults
  are 0–99 (no filter).
- legal_only (semantic_search): default true excludes cards that are not
  Commander-legal paper cards (Vanguard, Mystery Booster playtest, un-sets,
  Arena/MTGO-only). Set false to opt out; use format="modern" etc. to change
  the legality check.
- min_score (semantic_search): results below this similarity score are dropped.
  The default is 0.0.

IMPORTANT BEHAVIORS:
- semantic_search returns oracle_text for every card. ALWAYS read it — do not
  rely on card names alone. The embedding model catches mechanical cousins,
  which means a searched-for name might not appear in the text.
- If semantic_search returns nothing useful, broaden the mechanical description
  (fewer specifics, wider concept), then use search_cards(oracle=...) for exact
  text or search_cards for attribute queries.
- The database covers ~35,000 unique English cards across all of Magic's
  history. Be thorough before concluding a card does not exist.
- When suggesting cards for a Commander deck, always verify color_identity
  compatibility. Cards in the 99 must have a color identity that is a subset
  of the commander's color identity.
- semantic_search default limit is 8. Raise it only when you intend to re-rank
  a larger candidate pool yourself; the results are still not exhaustive.
""",
)


# ── helpers ──────────────────────────────────────────────────────────────


def _get_db():
    path = db_path(DATABASE)
    if not os.path.isfile(path):
        # sqlite3.connect would silently create an empty file here, leaving a
        # stray DB that later fails with "no such table: cards".
        raise sqlite3.OperationalError(f"card database not found: {path}")
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        # The MCP server only reads cards/decks; mirror Flask's read-only
        # connection so a bug cannot mutate the shared database.
        db.execute("PRAGMA query_only = ON")
    except sqlite3.Error:
        db.close()
        raise
    return db


def _db_error_payload(exc: sqlite3.Error) -> dict:
    """Friendly response for a missing/unseeded card database."""
    message = str(exc)
    return {
        "error": "The card database is unavailable or not seeded.",
        "detail": message,
        "hint": (
            "Ingest AllPrintings.sqlite via the Configuration page or run "
            "scripts/ingest.py; then retry."
        ),
    }


def _db_error_guard(fn):
    """Turn raw sqlite errors into an actionable tool response."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except sqlite3.Error as exc:
            return _db_error_payload(exc)
    return wrapper


def _http_transport_security(host: str):
    """Build DNS-rebinding settings that still permit documented LAN access.

    Protection stays enabled. ``MCP_ALLOWED_HOSTS`` /
    ``MCP_ALLOWED_ORIGINS`` (comma-separated) override the defaults; otherwise
    loopback and the machine's own hostnames/IPs are allowed. Docker users who
    publish the port on a LAN address should add that address, for example
    ``MCP_ALLOWED_HOSTS=192.168.1.20:8765``.
    """
    from mcp.server.fastmcp.server import TransportSecuritySettings

    def env_list(name: str) -> list[str]:
        return [
            item.strip() for item in os.environ.get(name, "").split(",")
            if item.strip()
        ]

    hosts = env_list("MCP_ALLOWED_HOSTS")
    if not hosts:
        bases = {"127.0.0.1", "localhost", "[::1]"}
        if host and host not in {"0.0.0.0", "::", "[::]"}:
            bases.add(host.strip("[]") if host.startswith("[") else host)
        try:
            hostname = socket.gethostname()
            if hostname:
                bases.add(hostname)
        except OSError:
            hostname = ""
        try:
            for info in socket.getaddrinfo(hostname or None, None):
                address = info[4][0]
                if address:
                    bases.add(address)
        except OSError:
            pass
        hosts = [f"{base}:*" for base in sorted(bases)]

    origins = env_list("MCP_ALLOWED_ORIGINS") or env_list("MCP_CORS_ORIGINS")
    if not origins:
        origins = [
            f"{scheme}://{base}:*"
            for scheme in ("http", "https")
            for base in ("localhost", "127.0.0.1", "[::1]")
        ]

    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )


_COLOR_MAP = {
    "W": "W", "WHITE": "W",
    "U": "U", "BLUE": "U",
    "B": "B", "BLACK": "B",
    "R": "R", "RED": "R",
    "G": "G", "GREEN": "G",
    "C": "C", "COLORLESS": "C",
    # Guilds, shards, wedges, and common shorthands. Models pass these even
    # when the schema says WUBRG letters; treating them as "no filter" silently
    # returns off-color cards, which is worse than an error.
    "AZORIUS": "WU", "DIMIR": "UB", "RAKDOS": "BR", "GRUUL": "RG",
    "SELESNYA": "GW", "ORZHOV": "WB", "IZZET": "UR", "GOLGARI": "BG",
    "BOROS": "RW", "SIMIC": "GU",
    "ESPER": "WUB", "GRIXIS": "UBR", "JUND": "BRG", "NAYA": "RGW",
    "BANT": "GWU",
    "ABZAN": "WBG", "JESKAI": "URW", "SULTAI": "BGU", "MARDU": "RWB",
    "TEMUR": "RGU",
    "FIVE-COLOR": "WUBRG", "FIVECOLOR": "WUBRG", "5C": "WUBRG",
    "ALL": "WUBRG",
    "MONO-WHITE": "W", "MONO-BLUE": "U", "MONO-BLACK": "B",
    "MONO-RED": "R", "MONO-GREEN": "G",
}


def _parse_ci(raw: str) -> set[str]:
    """'GW' → {'G','W'}, 'Blue/Red' → {'U','R'}, 'Jund' → {'B','R','G'}"""
    if not raw:
        return set()
    chars: list[str] = []
    raw = raw.upper().strip()
    # ponytail: split on slash/comma/space, then also split bare letter strings
    for part in re.split(r"[/, ]+", raw):
        part = part.strip()
        if not part:
            continue
        if part in _COLOR_MAP:
            chars.extend(_COLOR_MAP[part])
        elif all(c in "WUBRGC" for c in part):
            chars.extend(part)  # "GW" → 'G', 'W'
    return set(chars)


def _normalize_ci(raw: str) -> tuple[str, str | None]:
    """Return a canonical WUBRG string, or an error for an unusable filter.

    Empty input means "any color". A non-empty value that parses to nothing is
    an error, not "no filter": silently dropping an unknown color name returns
    off-color cards and makes the tool look grounded when it is not.
    """
    text = str(raw or "").strip()
    if text.lower() in {"none", "no colors", "no colour"}:
        return "C", None
    if not text or text.lower() in {"any", "all colors", "no filter"}:
        return "", None
    parsed = _parse_ci(text)
    if not parsed:
        return "", (
            f"Unknown color_identity {raw!r}. Use WUBRG letters (e.g. 'BRG'), "
            "a guild or shard name (e.g. 'Jund'), 'mono red', or 'five-color'."
        )
    colors = "".join(c for c in "WUBRG" if c in parsed)
    if colors:
        return colors, None
    return "C", None


def _escape_like(value: str) -> str:
    """Escape LIKE metacharacters for a pattern used with ESCAPE '\\'."""
    return (
        str(value).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )


def _format_ci(raw: str) -> str:
    """Normalize a stored color identity ("G, R, W") to WUBRG order ("GRW")."""
    colors = _parse_ci(raw)
    text = "".join(c for c in "WUBRG" if c in colors)
    return text or "-"


# Sets whose entries are not Commander deck cards even when a legality row is
# missing or permissive: Vanguard avatars, MTGO avatars, Mystery Booster
# playtest cards, un-sets, Planechase/Unknown planes, and Unfinity sticker
# sheets. The legality/paper filter handles most of these; this is a backstop.
_NON_DECK_SET_CODES = frozenset({
    "PVAN", "PMOA", "CMB2", "UGL", "UNH", "UND", "PUNK", "SUNF",
})


def _color_identity_matches(card_ci: str, allowed: set[str], rule: str,
                            want_colorless: bool = False) -> bool:
    """Apply a color-identity rule.

    ``within``/``at_most``: the card identity is a subset of the requested
    colors (the semantic_search default). ``at_least``: the card contains all
    requested colors (search_cards' default). ``exact``: identical sets.
    Colorless is the empty set; ``color_identity="C"`` means colorless.
    """
    card = _parse_ci(card_ci) - {"C"}
    normalized = (rule or "within").strip().lower()
    if normalized in ("within", "at_most", "subset", "at_most_inclusive"):
        if want_colorless and not allowed:
            return not card
        return card <= allowed
    if normalized in ("at_least", "superset", "contains"):
        if want_colorless and not allowed:
            return not card
        return allowed <= card
    if normalized == "exact":
        return card == allowed
    # Unknown rule: use the safe subset meaning rather than silently widening.
    return card <= allowed


def _ci_overlap(card_ci: str, allowed: set[str]) -> int:
    """Number of requested colors present in a card's identity (colorless = 0)."""
    return len((_parse_ci(card_ci) - {"C"}) & allowed)


def _has_structured_filters(args: dict) -> bool:
    """True when search_cards has an explicit filter besides free-text ``q``."""
    keys = (
        "name", "oracle", "type_line", "ci", "rarity", "format", "set",
        "game_changer", "game_changer_category", "edhrec_max", "salt_max",
        "mv", "role",
    )
    return any(args.get(key) not in (None, "", [], False) for key in keys)


def _rank_search_rows(rows, query_text: str, color_identity: str,
                      card_type: str):
    """Rank structured rows by semantic similarity to the free-text query."""
    scores = {}
    try:
        from mtg.embed import find

        hits = find(
            db_path(DATABASE), query_text, top_k=800, expand=True,
            color_identity=color_identity, card_type=card_type,
        )
        scores = {
            str(hit.get("name", "")).split(" // ")[0].lower():
                float(hit.get("score") or 0.0)
            for hit in hits
        }
    except Exception:
        scores = {}

    def key(row):
        name = str(row["name"] or "")
        front = name.split(" // ")[0].lower()
        rank = row["edhrecRank"]
        return (
            -scores.get(front, 0.0),
            rank if rank is not None else 10 ** 9,
            front,
        )

    return sorted(rows, key=key)


def _execute_search(
    db,
    query,
    role_filter: str,
    limit: int | None = None,
    offset: int = 0,
):
    """Execute a built search, applying the optional role classifier."""
    from mtg.card_query import run_search

    if role_filter:
        from mtg.roles import classify_roles

        total = db.execute(query.count_sql, query.params).fetchone()[0]
        scanned = db.execute(
            query.data_sql,
            list(query.params) + [max(1, total), 0],
        ).fetchall()
        matched = [
            row for row in scanned
            if _match_role(role_filter, classify_roles(row))
        ]
        return matched if limit is None else matched[offset : offset + limit]
    if limit is None:
        return run_search(db, query)["results"]
    return db.execute(
        query.data_sql, list(query.params) + [limit, offset]
    ).fetchall()


def _legality_index(db, uuids, fmt: str) -> dict[str, dict]:
    """Batch lookup of format legality, paper availability, and set code."""
    ids = sorted({str(uuid) for uuid in uuids if uuid})
    if not ids:
        return {}
    fmt = fmt if fmt in VALID_FORMATS else "commander"
    placeholders = ",".join("?" * len(ids))
    rows = db.execute(
        f"""SELECT c.uuid, c.setCode, c.availability, cl.{fmt} AS legality
            FROM cards c
            LEFT JOIN cardLegalities cl ON c.uuid = cl.uuid
            WHERE c.uuid IN ({placeholders})""",
        ids,
    ).fetchall()
    return {
        row["uuid"]: {
            "legal": row["legality"] == "Legal",
            "paper": "paper" in str(row["availability"] or "").lower(),
            "setCode": row["setCode"] or "",
        }
        for row in rows
    }


def guarded(hint: str):
    """Apply the hard response-size cap to a tool's return value.

    ``functools.wraps`` keeps the signature and annotations visible to FastMCP,
    so tool schemas are unchanged by this wrapper.
    """
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            return fit_response(fn(*args, **kwargs), hint=hint)
        return wrapper
    return decorator


def _compact_search_row(row: dict, fields=None, *, default=DEFAULT_SEARCH_FIELDS) -> dict:
    """Project a search result onto the compact field set."""
    resolved = resolve_fields(fields, default)
    return project_row(row, resolved)


def _empty_search_result(hint: str) -> dict:
    """Explicit empty payload.

    FastMCP drops an empty list from the response entirely, which looks like a
    transport failure to an agent. Returning a small object makes "no matches"
    unambiguous.
    """
    return {"count": 0, "results": [], "hint": hint}


def _compose_fragment_rows(
    fragment: str,
    *,
    type_line: str = "",
    color_identity: str = "",
    color_identity_rule: str = "within",
    mana_value_min: float = 0,
    mana_value_max: float = 99,
    role: str = "",
    legal_only: bool = True,
    limit: int = 40,
) -> list[dict]:
    """Run one internal composition fragment without tool-level clamps.

    ``search_cards`` deliberately caps callers at 50 rows and ``@guarded`` then
    trims the response, so composing several fragments through the public tool
    ranked a size-biased sample. This path still uses the shared query builder
    but skips both caps; the outer find_* tool applies the response guard once.

    A comma in an oracle fragment is meaningful phrase text, but the shared
    builder splits oracle filters on commas. Restrict to rows that contain the
    whole phrase so fragmented matches cannot create false positives.
    """
    from mtg.card_query import build_search_query

    rule = str(color_identity_rule or "within").strip().lower()
    args = {
        "q": "",
        "oracle": fragment,
        "type_line": type_line,
        "ci": color_identity,
        "ci_rule": "at_most" if rule in ("within", "subset") else rule,
        "format": "commander" if legal_only else "",
        "sort": "edhrec",
        "role": role,
        "per_page": "50",
    }
    mv_low = _coerce_number(mana_value_min, 0.0)
    mv_high = _coerce_number(mana_value_max, 99.0)
    if mv_low and mv_high < 99:
        args["mv"] = f"{_fmt_mv(mv_low)}-{_fmt_mv(mv_high)}"
    elif mv_low:
        args["mv"] = _fmt_mv(mv_low)
        args["mv_op"] = ">="
    elif mv_high < 99:
        args["mv"] = _fmt_mv(mv_high)
        args["mv_op"] = "<="
    built = build_search_query(args)
    db = _get_db()
    try:
        has_comma = "," in fragment
        fetch_limit = max(limit * 4, 200) if has_comma else limit
        rows = _execute_search(db, built, role, limit=fetch_limit)
        if has_comma:
            phrase = fragment.lower()
            rows = [
                row for row in rows
                if phrase in str(row["text"] or "").lower()
            ][:limit]
        return [
            _compact_search_row({
                "name": row["name"],
                "manaValue": row["manaValue"],
                "type": row["type"] or "",
                "colorIdentity": row["colorIdentity"] or "",
                "text": row["text"] or "",
                "setCode": row["setCode"] or "",
                "setName": row["setName"] or "",
                "number": row["number"] or "",
            })
            for row in rows
        ]
    finally:
        db.close()


def _deck_entry(card: dict, meta: dict[str, dict]) -> dict:
    """Resolve a saved deck card's canonical metadata.

    Lookups prefer the scryfallId, then fall back to the card name. The name
    fallback is essential: the database is deduplicated to one printing per
    card, while a deck may reference any printing (including one the dedup
    dropped). Type identity is a property of the card, not the printing.
    """
    sid = str(card.get("scryfallId") or "")
    if sid:
        found = meta.get(sid)
        if found:
            return found
    name = str(card.get("name") or "").strip().lower()
    if name:
        found = meta.get(name)
        if found:
            return found
    return {}


def _deck_meta(db, cards) -> dict[str, dict]:
    """Batch lookup of canonical type/keywords/set name for saved deck cards.

    Saved decks store only card *types* (no subtypes) and no set name, so an
    Equipment filter or a useful type line needs the current DB row. Cards are
    resolved by scryfallId first and by name second, because deduplication keeps
    only one printing per card while a deck may reference another printing.
    Double-faced cards are resolved to their front face (``side='a'``).

    The returned mapping also carries ``set:<CODE>`` entries from the sets table
    so a stale printing still reports its own set name. Failures degrade to the
    saved fields instead of failing the tool.
    """
    meta: dict[str, dict] = {}
    ids = sorted({str(card.get("scryfallId") or "") for card in cards if card.get("scryfallId")})
    names = sorted({str(card.get("name") or "").strip().lower() for card in cards if card.get("name")})
    codes = sorted({str(card.get("setCode") or "").upper() for card in cards if card.get("setCode")})

    select = """
        SELECT c.name, c.type, c.types, c.subtypes, c.supertypes,
               c.keywords, s.name AS setName, ci.scryfallId
        FROM cards c
        JOIN cardIdentifiers ci ON c.uuid = ci.uuid
        LEFT JOIN sets s ON c.setCode = s.code
    """

    def remember(row) -> None:
        entry = {
            "name": row["name"] or "",
            "type": row["type"] or "",
            "types": row["types"] or "",
            "subtypes": row["subtypes"] or "",
            "supertypes": row["supertypes"] or "",
            "keywords": row["keywords"] or "",
            "setName": row["setName"] or "",
        }
        sid = row["scryfallId"] or ""
        if sid:
            meta[sid] = entry
        if entry["name"]:
            meta[entry["name"].lower()] = entry

    try:
        if codes:
            placeholders = ",".join("?" * len(codes))
            for row in db.execute(
                f"SELECT code, name FROM sets WHERE code IN ({placeholders})", codes
            ):
                meta[f"set:{row['code']}"] = {"setName": row["name"] or ""}

        if ids:
            placeholders = ",".join("?" * len(ids))
            rows = db.execute(
                select + f"""
                WHERE ci.scryfallId IN ({placeholders})
                  AND (c.side IS NULL OR c.side = 'a')
                """,
                ids,
            ).fetchall()
            for row in rows:
                remember(row)

        missing = [name for name in names if name not in meta]
        if missing:
            placeholders = ",".join("?" * len(missing))
            rows = db.execute(
                select + f"""
                WHERE LOWER(c.name) IN ({placeholders})
                  AND (c.side IS NULL OR c.side = 'a')
                """,
                missing,
            ).fetchall()
            for row in rows:
                remember(row)

        # Decks may store only the front-face name ("A") for a DFC whose DB
        # name is "A // B". Try a prefix match before giving up.
        for name in [name for name in names if name not in meta]:
            row = db.execute(
                select + """
                WHERE (LOWER(c.name) = ? OR LOWER(c.name) LIKE ? ESCAPE '\\')
                  AND c.language = 'English'
                  AND (c.side IS NULL OR c.side = 'a')
                ORDER BY c.name LIMIT 1
                """,
                (name, f"{_escape_like(name)} // %"),
            ).fetchone()
            if row:
                remember(row)

        # Last resort: an exact name on any face (a deck may store a back-face
        # card name).
        for name in [name for name in names if name not in meta]:
            row = db.execute(
                select + " WHERE LOWER(c.name) = ? ORDER BY c.side LIMIT 1",
                (name,),
            ).fetchone()
            if row:
                remember(row)
    except sqlite3.Error:
        return meta
    return meta


def _deck_card_type(card: dict, meta: dict[str, dict]) -> str:
    """Full canonical type line, else the saved type fields."""
    found = _deck_entry(card, meta)
    if found.get("type"):
        return found["type"]
    return " ".join(
        part for part in (card.get("supertypes") or "", card.get("types") or "") if part
    ).strip()


def _deck_card_set_name(card: dict, meta: dict[str, dict]) -> str:
    """Set name for the deck's chosen printing, not the retained printing."""
    code = str(card.get("setCode") or "").upper()
    if code:
        found = meta.get(f"set:{code}")
        if found and found.get("setName"):
            return found["setName"]
    return _deck_entry(card, meta).get("setName") or ""


def _deck_card_keywords(card: dict, meta: dict[str, dict]) -> str:
    return _deck_entry(card, meta).get("keywords") or ""


def _fmt_mv(value) -> str:
    """Render a mana value without a trailing ``.0``; empty when unknown."""
    if value is None or value == "":
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(number)) if number.is_integer() else f"{number:g}"


def _coerce_number(value, default=None):
    """Coerce numeric strings ("1", "3.0") to float; return ``default`` on junk."""
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clean_number(value):
    """Render a float as an int when integral, else round to 2 decimals."""
    if value is None:
        return None
    number = float(value)
    return int(number) if number.is_integer() else round(number, 2)


def _mv_range_error(low, high):
    """Return a tool error when a mana-value range is inverted (M-11)."""
    if low is not None and high is not None and float(low) > float(high):
        return {
            "error": (
                f"mana_value_min ({_clean_number(low)}) cannot exceed "
                f"mana_value_max ({_clean_number(high)})."
            )
        }
    return None


def _round_half_up(value) -> int:
    """Nearest whole number, halves rounded up (2.5 → 3)."""
    return int(math.floor(float(value) + 0.5))


def _row_quantity(row) -> int:
    """Card count for one deck row; basics carry quantity > 1."""
    try:
        return max(1, int(row.get("quantity") or 1))
    except (TypeError, ValueError):
        return 1


def _deck_stats(rows, scope) -> dict:
    """Deterministic arithmetic over the returned deck rows.

    Counts are cards, not rows: four Plains are four cards. ``rows`` keeps the
    distinct-row count. Mana values are weighted by quantity, so the average
    matches the audit's land count and the user's deck total.
    """
    quantities = [_row_quantity(row) for row in rows]
    count = sum(quantities)
    stats = {"scope": list(scope), "count": count, "rows": len(rows)}

    mana = [
        (value, quantity)
        for value, quantity in (
            (_coerce_number(row.get("manaValue")), _row_quantity(row))
            for row in rows
        )
        if value is not None
    ]
    if mana:
        mana_count = sum(quantity for _, quantity in mana)
        total = sum(value * quantity for value, quantity in mana)
        average = total / mana_count
        stats.update({
            "totalManaValue": _clean_number(total),
            "averageManaValue": round(average, 2),
            "roundedManaValue": _round_half_up(average),
        })

    equip = [
        (value, quantity)
        for value, quantity in (
            (_coerce_number(row.get("equip_cost_value")), _row_quantity(row))
            for row in rows
        )
        if value is not None
    ]
    if rows and len(equip) == len(rows):
        equip_count = sum(quantity for _, quantity in equip)
        average_equip = sum(value * quantity for value, quantity in equip) / equip_count
        stats.update({
            "averageEquipCost": round(average_equip, 2),
            "roundedEquipCost": _round_half_up(average_equip),
        })
    return stats


def _one_line(text: str) -> str:
    """Collapse oracle text to one table cell (newlines become `` / ``)."""
    return re.sub(r"\s*\n\s*", " / ", str(text or "")).strip() or "-"


_DECK_FIELD_ALIASES = {
    "qty": "qty",
    "quantity": "qty",
    "name": "name",
    "type": "type",
    "type_line": "type",
    "typeline": "type",
    "mv": "mv",
    "mana_value": "mv",
    "manavalue": "mv",
    "ci": "ci",
    "color_identity": "ci",
    "coloridentity": "ci",
    "set": "set",
    "set_code": "set",
    "setcode": "set",
    "set_name": "setName",
    "setname": "setName",
    "num": "num",
    "number": "num",
    "collector_number": "num",
    "text": "text",
    "oracle": "text",
    "oracle_text": "text",
    "manacost": "manaCost",
    "mana_cost": "manaCost",
    "colors": "colors",
    "supertypes": "supertypes",
}


def _resolve_deck_fields(fields, default) -> tuple[str, ...]:
    """Map get_deck ``fields`` aliases to the table's column names."""
    if not fields:
        return tuple(default)
    resolved: list[str] = []
    for raw in fields:
        key = _DECK_FIELD_ALIASES.get(str(raw).strip().lower())
        if key and key not in resolved:
            resolved.append(key)
    return tuple(resolved) if resolved else tuple(default)


def _strategy_patterns() -> dict:
    """Load the auditable strategy -> oracle-fragment map (cached)."""
    global _strategy_cache
    if _strategy_cache is None:
        try:
            with open(STRATEGY_FILE, encoding="utf-8") as handle:
                _strategy_cache = json.load(handle)
        except (OSError, ValueError):
            _strategy_cache = {}
    return _strategy_cache


def _effect_patterns() -> dict:
    """Load the auditable effect -> oracle-fragment map (cached)."""
    global _effect_cache
    if _effect_cache is None:
        try:
            with open(EFFECT_FILE, encoding="utf-8") as handle:
                _effect_cache = json.load(handle)
        except (OSError, ValueError):
            _effect_cache = {}
    return _effect_cache


def _token_variants(word: str) -> set[str]:
    """Small, conservative English inflection set for phrase matching."""
    variants = {word}
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        variants.add(word[:-1])
    if len(word) > 5 and word.endswith("ing"):
        stem = word[:-3]
        variants.add(stem)
        variants.add(stem + "e")
    if len(word) > 4 and word.endswith("ed"):
        stem = word[:-2]
        variants.add(stem)
        variants.add(stem + "e")
    if len(word) > 4 and word.endswith("er"):
        variants.add(word[:-2])
    return variants


def _term_matches(text: str, term: str) -> bool:
    """Whole-phrase match, tolerant of plural/verb inflections.

    Matching is token-by-token (order preserved) so "reduces" matches "reduce",
    "casting" matches "cast", and "artifacts" matches "artifact" without
    requiring every inflected synonym to be listed by hand.
    """
    term_tokens = _normalize_phrase(term).split()
    if not term_tokens:
        return False
    text_tokens = text.split()
    width = len(term_tokens)
    for start in range(len(text_tokens) - width + 1):
        if all(
            _token_variants(text_tokens[start + offset])
            & _token_variants(term_tokens[offset])
            for offset in range(width)
        ):
            return True
    return False


def _match_effect_families(effect: str) -> list[str]:
    """Return effect-family keys matched by the free-text effect."""
    from mtg.embed import expand_query

    patterns = _effect_patterns()

    def match_text(text: str) -> list[str]:
        found = []
        for key, data in patterns.items():
            terms = [key] + list(data.get("synonyms") or [])
            if any(_term_matches(text, term) for term in terms):
                found.append(key)
        return found

    original = _normalize_phrase(effect)
    matched = match_text(original)
    if matched:
        return matched
    return match_text(_normalize_phrase(expand_query(effect)))


_EFFECT_STOPWORDS = {
    "a", "an", "the", "that", "which", "with", "from", "for", "to", "in",
    "on", "of", "and", "or", "when", "whenever", "you", "your", "their",
    "it", "is", "are", "be", "any", "all", "target", "card", "cards",
    "creature", "creatures", "legendary", "white", "blue", "black", "red",
    "green", "colorless", "effect", "effects",
}


def _derive_effect_fragments(effect: str) -> list[str]:
    """Derive short content phrases from unusual effect wording."""
    words = [
        word for word in _normalize_phrase(effect).split()
        if word not in _EFFECT_STOPWORDS and len(word) > 2
    ]
    fragments = []
    for size in (2, 3):
        for index in range(len(words) - size + 1):
            phrase = " ".join(words[index:index + size])
            if phrase not in fragments:
                fragments.append(phrase)
    return fragments[:8]


def _normalize_phrase(text: str) -> str:
    text = str(text or "").lower()
    text = re.sub(r"[^a-z0-9+/]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _match_strategies(strategy: str) -> list[str]:
    """Return strategy keys/synonyms matched by ``strategy``.

    Match the original wording first. Jargon expansion is a fallback only:
    expanding "voltron" adds "+1/+1 counters", which would otherwise create a
    false match with the "counters" strategy.
    """
    from mtg.embed import expand_query

    patterns = _strategy_patterns()

    def match_text(text: str) -> list[str]:
        found = []
        for key, data in patterns.items():
            terms = [key] + list(data.get("synonyms") or [])
            for term in terms:
                term = _normalize_phrase(term)
                if term and re.search(
                    r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text
                ):
                    found.append(key)
                    break
        return found

    original = _normalize_phrase(strategy)
    matched = match_text(original)
    if matched:
        return matched
    return match_text(_normalize_phrase(expand_query(strategy)))


def _rows_from_payload(payload) -> list[dict]:
    """Normalize a search_cards/semantic_search return value to row dicts."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return []
    if isinstance(payload, dict):
        return list(payload.get("results") or [])
    return list(payload or [])


def _non_redundant_matches(matches: list[str]) -> int:
    """Count distinct fragments, ignoring a fragment subsumed by a longer one.

    "from your graveyard to the battlefield" is a substring of the more specific
    "return target creature card from your graveyard to the battlefield"; both
    matching should not rank a card twice as high as a card that only matches
    the broad phrase.
    """
    kept = []
    for fragment in matches:
        low = fragment.lower()
        if any(
            low != other.lower() and low in other.lower()
            for other in matches
        ):
            continue
        kept.append(fragment)
    return len(kept)


def _compact_commander_row(row: dict, matched_on: list[str],
                           edhrec_rank=None) -> dict:
    result = {
        "name": row.get("name", ""),
        "colorIdentity": row.get("colorIdentity", ""),
        "manaValue": row.get("manaValue"),
        "type": row.get("type", ""),
        "matchedOn": matched_on,
        "text": row.get("text", ""),
    }
    if edhrec_rank is not None:
        result["edhrecRank"] = edhrec_rank
    return result


def _edhrec_ranks(names: list[str]) -> dict[str, int | None]:
    """Look up EDHREC ranks for merged commander names (one query)."""
    if not names:
        return {}
    db = _get_db()
    try:
        clauses = []
        params = []
        for name in names:
            escaped = _escape_like(name)
            clauses.append(
                "(LOWER(c.name) = LOWER(?) OR "
                "LOWER(c.name) LIKE LOWER(?) ESCAPE '\\')"
            )
            params.extend([name, f"{escaped} // %"])
        rows = db.execute(
            "SELECT c.name, c.edhrecRank FROM cards c WHERE "
            "(c.language = 'English') AND (c.side IS NULL OR c.side = 'a') AND ("
            + " OR ".join(clauses) + ")",
            params,
        ).fetchall()
        return {
            str(row["name"]).split(" // ")[0]: row["edhrecRank"]
            for row in rows
        }
    finally:
        db.close()


# ── tools ────────────────────────────────────────────────────────────────


@mcp.tool()
@guarded(
    hint="Narrow with color_identity, card_type, mana_value_max or set_code; "
         "raise min_score or lower limit. Use search_cards for enumerable criteria."
)
@_db_error_guard
def semantic_search(
    query: str,
    color_identity: str = "",
    card_type: str = "",
    mana_value_max: float = 99,
    mana_value_min: float = 0,
    limit: int = 8,
    set_code: str = "",
    compact: bool = True,
    fields: list[str] | None = None,
    color_identity_rule: str = "within",
    legal_only: bool = True,
    format: str = "commander",
    min_score: float = 0.0,
    type_line: str = "",
) -> list[dict] | dict | str:
    """Find cards by mechanical description — nearest matches, not an exhaustive list.

    The embedding model maps your description into the same vector space as
    oracle text. Describe what the card DOES in literal terms, not community
    slang:

        ✓ "sacrifice a creature to drain opponents"    ✗ "Aristocrats"
        ✓ "equip and aura synergy, combat damage"      ✗ "Voltron"
        ✓ "whenever a land enters the battlefield"     ✗ "Landfall"
        ✓ "exile target creature, destroy target artifact"

    Results are the nearest matches to your description, NOT every card that
    matches. Do not use semantic_search to answer "how many", "list all", or
    any enumerable question. For type, mana value, color, set, or exact oracle
    text criteria use search_cards, which scans the whole database.

    For category words, set card_type too: mana rocks → card_type="Artifact";
    equipment → card_type="Equipment"; lands → card_type="Land". The embedding
    model does not infer card types from "rock" or "equipment package".

    color_identity: e.g. "GW", "Blue/Red", "UBR". Empty = any color.
    color_identity_rule: "within" (default) = the card's identity is a subset of
                    the requested colors; "at_least" = the card contains all
                    requested colors (search_cards' default); "exact" = the
                    identities are identical. "within" includes colorless cards
                    (legal in any deck); when they are returned, a note says so
                    and colored matches are ordered first. Use "at_least" to
                    require the requested colors.
    card_type: substring match against the type line, e.g.
               "Legendary Creature", "Instant", "Artifact". Empty = any type.
               ``type_line`` is accepted as an alias for card_type.
    mana_value_min/max: MV range filter (inclusive); numeric strings are
               accepted (e.g. "3").
    limit: max results (default 8).
    set_code: restrict to one set code, e.g. "FIC". Empty = any set.
    legal_only: default true excludes cards that are not legal in ``format``
                and not available on paper (Vanguard, Mystery Booster playtest,
                un-sets, Arena/MTGO-only). Set false to include them.
    format: format legality key used by legal_only, e.g. "commander",
            "modern". Default "commander".
    min_score: drop results with a similarity score below this value
               (default 0.0).
    compact: default true returns {"count", "results", "note"} rows with name,
             manaValue, type, colorIdentity, text, setCode, setName, number,
             score. compact=false returns the legacy list shape.
    fields: optional subset of compact columns to return, e.g.
            ["name","text","setName"].
    """
    from mtg.embed import find

    canonical_ci, ci_error = _normalize_ci(color_identity)
    if ci_error:
        return {"error": ci_error}
    color_identity = canonical_ci

    results = find(
        db_path(DATABASE), query, top_k=800, expand=True,
        color_identity=color_identity, card_type=(card_type or type_line).strip(),
    )
    if not results:
        return _empty_search_result(
            "No nearest matches. semantic_search is a nearest-match search, not "
            "exhaustive; rephrase the mechanic literally, use search_cards for "
            "enumerable criteria, or use search_cards(oracle=...) for exact text."
        )

    parsed_ci = _parse_ci(color_identity)
    allowed_ci = parsed_ci - {"C"}
    want_colorless = "C" in parsed_ci
    wanted_set = set_code.strip().lower()
    limit = max(1, int(_coerce_number(limit, 8)))
    min_score = _coerce_number(min_score, 0.0)
    mv_min = _coerce_number(mana_value_min, 0.0)
    mv_max = _coerce_number(mana_value_max, 99.0)
    range_error = _mv_range_error(mv_min, mv_max)
    if range_error:
        return range_error
    type_filter = (card_type or type_line).strip()
    fmt = (format or "commander").strip().lower()
    if fmt not in VALID_FORMATS:
        fmt = "commander"

    candidates = []
    for r in results:
        score = float(r.get("score") or 0)
        if score < min_score:
            continue
        mv = r.get("manaValue")
        if mv not in (None, ""):
            try:
                mv = float(mv)
            except (TypeError, ValueError):
                mv = None
        if mv is not None and (mv < mv_min or mv > mv_max):
            # Unknown mana values are not "0"; keep them in a nearest-match
            # search rather than silently dropping them from a min filter.
            continue
        if color_identity and not _color_identity_matches(
            r.get("colorIdentity", ""), allowed_ci, color_identity_rule,
            want_colorless,
        ):
            continue
        if type_filter and type_filter.lower() not in r.get("type", "").lower():
            continue
        if wanted_set and str(r.get("setCode") or "").lower() != wanted_set:
            continue
        candidates.append(r)

    if legal_only and candidates:
        db = _get_db()
        try:
            legality = _legality_index(
                db, [r.get("uuid") for r in candidates], fmt
            )
        finally:
            db.close()
        candidates = [
            r for r in candidates
            if legality.get(r.get("uuid"), {}).get("legal")
            and legality.get(r.get("uuid"), {}).get("paper")
            and legality.get(r.get("uuid"), {}).get("setCode") not in _NON_DECK_SET_CODES
        ]

    # For "within"/"at_most", order by identity overlap first so colored
    # matches surface before colorless ones (colorless is legal but can drown
    # out the requested colors). Within a tier, preserve relevance order.
    if color_identity and str(color_identity_rule).strip().lower() in (
        "within", "at_most", "subset",
    ):
        candidates.sort(key=lambda r: (
            -_ci_overlap(r.get("colorIdentity", ""), allowed_ci),
            -float(r.get("score") or 0),
        ))

    selected = candidates[:limit]
    if not selected:
        return _empty_search_result(
            "No nearest matches. semantic_search is a nearest-match search, not "
            "exhaustive: try search_cards for enumerable criteria (type, mana "
            "value, color, set, exact oracle text), broaden the description, "
            "or set legal_only=false."
        )

    if not compact:
        return [{
            "name": r["name"],
            "manaValue": r.get("manaValue"),
            "type": r.get("type", ""),
            "colorIdentity": r.get("colorIdentity", ""),
            "oracle_text": r.get("text", ""),
            "keywords": r.get("keywords", ""),
            "score": round(r.get("score", 0), 4),
        } for r in selected]

    rows = []
    for r in selected:
        row = {
            "name": r["name"],
            "manaValue": r.get("manaValue"),
            "type": r.get("type", ""),
            "colorIdentity": r.get("colorIdentity", ""),
            "text": r.get("text", ""),
            "setCode": r.get("setCode", ""),
            "setName": r.get("setName", ""),
            "number": r.get("number", ""),
            "score": round(r.get("score", 0), 4),
        }
        rows.append(_compact_search_row(row, fields, default=DEFAULT_SEARCH_FIELDS + ("score",)))
    note = "Nearest matches only, not exhaustive. Use search_cards for enumerable criteria."
    if color_identity and any(
        not str(row.get("colorIdentity") or "").strip() for row in selected
    ):
        note += (
            " Results include colorless cards, which are legal in any deck. "
            "Use color_identity_rule='at_least' to require the requested colors."
        )
    return dump_compact({"count": len(rows), "results": rows, "note": note})


def _search_facets(db, query):
    """Counts grouped by type, color identity, and mana value for one search."""
    where_clause = " AND ".join(query.where) if query.where else "1 = 1"
    base = (
        f"FROM cards c JOIN sets s ON c.setCode = s.code "
        f"{query.join_clause} WHERE {where_clause}"
    )

    def group(expression: str) -> list[dict]:
        rows = db.execute(
            f"SELECT {expression} AS value, "
            f"COUNT(DISTINCT {query.group_expr}) AS count "
            f"{base} GROUP BY value ORDER BY count DESC, value LIMIT 12",
            list(query.params),
        ).fetchall()
        return [
            {"value": row["value"] if row["value"] not in (None, "") else "unknown",
             "count": row["count"]}
            for row in rows
        ]

    return {
        "types": group("c.types"),
        "colors": group("COALESCE(NULLIF(c.colorIdentity, ''), 'colorless')"),
        "manaValues": group("CAST(c.manaValue AS INTEGER)"),
    }


@mcp.tool()
@guarded(
    hint="Narrow with type_line, color_identity, mana_value_min/max, rarity, "
         "format or set_code; lower limit or use fields=[...]."
)
@_db_error_guard
def search_cards(
    query: str = "",
    name: str = "",
    oracle: str = "",
    type_line: str = "",
    color_identity: str = "",
    color_identity_rule: str = "within",
    mana_value_min: float = 0,
    mana_value_max: float = 99,
    rarity: str = "",
    format: str = "",
    game_changer: bool = False,
    game_changer_category: str = "",
    edhrec_max: int = 0,
    salt_max: float = 0,
    sort: str = "edhrec",
    limit: int = 30,
    page: int = 1,
    per_page: int | None = None,
    mode: str = "rows",
    set_code: str = "",
    compact: bool = True,
    fields: list[str] | None = None,
    card_type: str = "",
    oracle_text: str = "",
    mv_min: float | None = None,
    mv_max: float | None = None,
    role: str = "",
) -> list[dict] | dict | str:
    """Structured card search across the full local card database.

    This is the exhaustive search tool: it scans the whole card database and
    exposes the same filters as the web search page — colors, mana value,
    rarity, format legality, Game Changer status, EDHREC rank, salt, set, and
    sorting. Use it for attribute queries ("cheap blue interaction",
    "commander-legal artifacts with MV <= 2") and for exact oracle-text
    matching via ``oracle`` ("whenever you draw a card").

    PRECEDENCE: explicit filters (type_line, mana value, color, set, role,
    rarity, format, name, oracle) are authoritative. ``query`` is a soft
    relevance hint: it can narrow results, but if it would reduce a non-empty
    structured result set to zero, the structured results are returned ranked
    by similarity to the query with ``queryIgnored=true``. ``oracle`` is the
    explicit exact-substring filter and is allowed to return zero.

    Parameters:
        query: soft relevance text; never zeroes out an otherwise valid
               structured result set.
        name: card-name substring.
        oracle: exact oracle-text substring (alias: oracle_text). This filter
                can return zero and is not softened.
        type_line: type-line substring (alias: card_type).
        color_identity: subset colors, e.g. "WU", "UBR".
        color_identity_rule: within (default; card identity is a subset of the
                             requested colors), at_least (card contains all
                             requested colors), or exact.
        mana_value_min / mana_value_max: inclusive range (aliases: mv_min /
                             mv_max). Numeric strings are accepted.
        role: role-classifier filter, e.g. "Ramp", "Card Draw", "Targeted
              Removal", "Board Wipe", "Tutor", "Protection", "Recursion",
              "Win Condition". Enables enumerable strategy queries; this scan
              is slower than the SQL-only filters.
        rarity: comma-separated rarities, e.g. "rare,mythic".
        format: format legality key, e.g. "commander", "modern".
        game_changer: restrict to Game Changer cards.
        game_changer_category: restrict to a WotC Game Changer category:
              Disruption, Tutors, Resource Advantage, Permanent Fast Mana,
              or Combo Pieces. Overlapping cards appear in both categories.
        edhrec_max: maximum EDHREC rank (lower is more popular).
        salt_max: maximum EDHREC salt score.
        sort: name / mv / edhrec / salt / newest / rarity.
        limit: max results per page (1-50; default 30).
        page: 1-based result page.
        per_page: optional page size; defaults to limit.
        mode: rows (default), count (return only the total), or facets
              (return counts by type/color/mana value).
        set_code: restrict to one set code, e.g. "FIC". Empty = any set.
        compact: default true returns {"count", "results"} rows with name,
                 manaValue, type, colorIdentity, text, setCode, setName,
                 number. compact=false returns the legacy list shape.
        fields: optional subset of compact columns to return.

    Compact rows include oracle text (``text``); legacy rows do not. Use
    ``get_card`` for rulings and legalities.
    """
    from mtg.card_query import build_search_query, card_row_to_dict

    canonical_ci, ci_error = _normalize_ci(color_identity)
    if ci_error:
        return {"error": ci_error}
    type_filter = (type_line or card_type).strip()
    oracle_filter = (oracle or oracle_text).strip()
    mv_low = _coerce_number(mana_value_min, 0.0)
    mv_high = _coerce_number(mana_value_max, 99.0)
    if mv_min not in (None, ""):
        alias_low = _coerce_number(mv_min)
        if alias_low is not None and mana_value_min in (None, "", 0, 0.0):
            mv_low = alias_low
    if mv_max not in (None, ""):
        alias_high = _coerce_number(mv_max)
        if alias_high is not None and mana_value_max in (None, "", 99, 99.0):
            mv_high = alias_high
    range_error = _mv_range_error(mv_low, mv_high)
    if range_error:
        return range_error

    args = {
        "q": query,
        "name": name,
        "oracle": oracle_filter,
        "type_line": type_filter,
        "ci": canonical_ci,
        "ci_rule": (
            "at_most" if str(color_identity_rule).strip().lower() in ("within", "subset")
            else color_identity_rule
        ),
        "rarity": [r.strip() for r in rarity.split(",") if r.strip()],
        "format": format,
        "sort": sort,
        "role": role.strip(),
        "per_page": "50",
    }
    if set_code:
        args["set"] = set_code.strip().upper()
    if mv_low and mv_high < 99:
        args["mv"] = f"{_fmt_mv(mv_low)}-{_fmt_mv(mv_high)}"
    elif mv_low:
        args["mv"] = _fmt_mv(mv_low)
        args["mv_op"] = ">="
    elif mv_high < 99:
        args["mv"] = _fmt_mv(mv_high)
        args["mv_op"] = "<="
    if game_changer:
        args["game_changer"] = "1"
    if game_changer_category:
        args["game_changer_category"] = game_changer_category.strip()
    if edhrec_max:
        args["edhrec_max"] = str(edhrec_max)
    if salt_max:
        args["salt_max"] = str(salt_max)

    limit = max(1, min(int(_coerce_number(limit, 30)), 50))
    page = max(1, int(_coerce_number(page, 1)))
    page_size = max(1, min(int(_coerce_number(per_page, limit)), 50))
    mode = str(mode or "rows").strip().lower()
    if mode not in {"rows", "count", "facets"}:
        return {"error": "mode must be rows, count, or facets."}
    offset = (page - 1) * page_size
    db = _get_db()
    try:
        # Exact-name precedence: a name lookup must not be silently swapped for
        # a similar card by the color filter. "Groundbreaker" filtered to UB
        # used to return "Mishra's Groundbreaker"; return the exact card with
        # an explicit outsideColorIdentity flag instead.
        exact_name = name.strip()
        if compact and exact_name and mode != "facets":
            exact_args = dict(args)
            exact_args["name"] = exact_name
            exact_args["name_exact"] = "1"
            exact_args["q"] = ""
            exact_args["ci"] = ""
            exact_built = build_search_query(exact_args)
            exact_rows = _execute_search(
                db, exact_built, role.strip(), limit=1
            )
            if exact_rows:
                if mode == "count":
                    return dump_compact({
                        "count": 1,
                        "mode": "count",
                        "page": page,
                        "per_page": page_size,
                        "queryIgnored": False,
                    })
                row = exact_rows[0]
                card_ci = str(row["colorIdentity"] or "")
                requested = _parse_ci(canonical_ci)
                ci_ok = (not requested) or _color_identity_matches(
                    card_ci,
                    requested - {"C"},
                    color_identity_rule,
                    "C" in requested,
                )
                compact_row = _compact_search_row({
                    "name": row["name"],
                    "manaValue": row["manaValue"],
                    "type": row["type"] or "",
                    "colorIdentity": card_ci,
                    "text": row["text"] or "",
                    "setCode": row["setCode"] or "",
                    "setName": row["setName"] or "",
                    "number": row["number"] or "",
                }, fields)
                payload = {
                    "count": 1,
                    "rows": 1,
                    "results": [compact_row],
                    "exactName": True,
                    "colorIdentityMatch": bool(ci_ok),
                }
                if not ci_ok:
                    payload["outsideColorIdentity"] = True
                    payload["note"] = (
                        f"Exact name match. Its color identity is "
                        f"{card_ci or 'colorless'}, outside the "
                        f"requested {canonical_ci}. Returned so the card can be "
                        "verified; do not treat it as legal in that deck."
                    )
                return dump_compact(payload)

        built = build_search_query(args)
        total = db.execute(built.count_sql, built.params).fetchone()[0]
        if mode == "count":
            if role.strip():
                total = len(_execute_search(db, built, role.strip()))
            return dump_compact({
                "count": total,
                "mode": "count",
                "page": page,
                "per_page": page_size,
                "queryIgnored": False,
            })
        if mode == "facets":
            if role.strip():
                return dump_compact({
                    "count": len(_execute_search(db, built, role.strip())),
                    "mode": "facets",
                    "facets": None,
                    "note": "Facets are not computed for role-filtered searches.",
                })
            return dump_compact({
                "count": total,
                "mode": "facets",
                "facets": _search_facets(db, built),
                "page": page,
                "per_page": page_size,
            })
        role_filter = role.strip()
        random_sort = str(sort).strip().lower() == "random"
        # A random sample has no stable page 2; always fetch one sample page.
        effective_offset = 0 if random_sort else offset
        if role_filter:
            # Role classification happens after SQL. Compute the filtered set
            # once so total/total_pages reflect it, instead of reporting the
            # unfiltered count and scanning the table twice.
            matched = _execute_search(db, built, role_filter)
            total = len(matched)
            rows = matched[effective_offset : effective_offset + page_size]
        else:
            rows = _execute_search(
                db, built, role_filter, limit=page_size,
                offset=effective_offset,
            )
        query_ignored = False
        query_hint = ""

        # `query` is a soft relevance hint. If it filters an otherwise valid
        # structured result set down to zero, retry without it and rank the
        # structured candidates by similarity to the query.
        if not rows and not total and query.strip() and _has_structured_filters(args):
            structured_args = dict(args)
            structured_args["q"] = ""
            structured = build_search_query(structured_args)
            if structured.has_filters:
                structured_total = db.execute(
                    structured.count_sql, structured.params
                ).fetchone()[0]
                if structured_total:
                    candidate_limit = (
                        None if role_filter
                        else min(max(page_size * 20, 200), structured_total)
                    )
                    candidates = _execute_search(
                        db, structured, role_filter, limit=candidate_limit
                    )
                    if candidates:
                        candidates = _rank_search_rows(
                            candidates, query, color_identity, type_filter
                        )
                        # Ranking does not discard candidates; report the
                        # bounded pool so deep pages are not advertised as if
                        # the whole structured result set were ranked.
                        total = len(candidates)
                        rows = candidates[offset : offset + page_size]
                        if rows:
                            query_ignored = True
                            query_hint = (
                                "query text was used for ranking only; explicit "
                                "structured filters were applied first. Use "
                                "oracle=... for an exact substring filter."
                            )
        if not rows:
            payload = _empty_search_result(
                "No cards matched these filters. query (when supplied) is a "
                "soft relevance hint only; oracle is the exact, "
                "case-insensitive substring filter and can return 0. "
                "Natural-language phrases such as 'token any time I draw a "
                "card' usually fail in oracle — try a short fragment "
                "('whenever you draw'), or use semantic_search for concepts. "
                "Check type_line/card_type, mana_value_min/max, "
                "color_identity (default within; use at_least to require all "
                "requested colors), rarity, set_code, role and format."
            )
            return dump_compact(payload) if compact else payload
        if not compact:
            if query_ignored:
                return {
                    "count": len(rows),
                    "results": [card_row_to_dict(row) for row in rows],
                    "queryIgnored": True,
                    "hint": query_hint,
                }
            return [card_row_to_dict(row) for row in rows]

        compact_rows = []
        for row in rows:
            compact_rows.append(_compact_search_row({
                "name": row["name"],
                "manaValue": row["manaValue"],
                "type": row["type"] or "",
                "colorIdentity": row["colorIdentity"] or "",
                "text": row["text"] or "",
                "setCode": row["setCode"] or "",
                "setName": row["setName"] or "",
                "number": row["number"] or "",
            }, fields))
        if random_sort:
            total_pages = 0 if total == 0 else 1
        else:
            total_pages = (
                max(1, (total + page_size - 1) // page_size) if total else 0
            )
        payload = {
            "count": len(compact_rows),
            "total": total,
            "page": page,
            "per_page": page_size,
            "total_pages": total_pages,
            "results": compact_rows,
        }
        if random_sort:
            payload["randomSample"] = True
        if query_ignored:
            payload["queryIgnored"] = True
            payload["hint"] = query_hint
        return dump_compact(payload)
    finally:
        db.close()


@mcp.tool()
@guarded(
    hint="Narrow color_identity, lower limit, or set compact=true. Try a known "
         "strategy such as voltron, aristocrats, spellslinger, tokens, counters, "
         "lands, lifegain or reanimator."
)
@_db_error_guard
def find_commanders(
    strategy: str | None = None,
    color_identity: str = "",
    color_identity_rule: str = "within",
    limit: int = 8,
    legal_only: bool = True,
    compact: bool = True,
) -> dict:
    """Find commanders whose text supports a named strategy.

    Composition rather than a single filter: the strategy is resolved through
    ``mtg/strategy_patterns.json`` (keys + synonyms) into oracle-text
    fragments, then each fragment is searched with ``search_cards`` restricted
    to Legendary Creatures and the requested color identity. Results are merged,
    deduplicated, and ranked by the number of distinct fragments matched, then
    EDHREC rank.

    This returns commanders whose oracle text references the strategy's
    mechanics — it is deterministic and explainable, not a curated tier list.
    If the strategy is unknown, it falls back to semantic_search restricted to
    Legendary Creatures and sets ``strategyUnmatched=true``.

    strategy: free text, e.g. "voltron", "aristocrats", "spell slinger".
    color_identity: e.g. "UBG"; default within (identity is a subset).
    color_identity_rule: within (default), at_least, or exact.
    limit: maximum commanders returned (default 8).
    legal_only: require Commander legality (default true).
    compact: default true; rows carry name, colorIdentity, manaValue, type,
             matchedOn and oracle text.
    """
    strategy = str(strategy or "").strip()
    if not strategy:
        return {
            "error": "strategy must not be empty.",
            "hint": (
                "For a color-only commander list, call search_cards("
                "type_line='Legendary Creature', color_identity='...', "
                "format='commander') instead."
            ),
        }
    canonical_ci, ci_error = _normalize_ci(color_identity)
    if ci_error:
        return {"error": ci_error}
    color_identity = canonical_ci
    limit = max(1, min(int(_coerce_number(limit, 8)), 30))
    patterns = _strategy_patterns()
    matched = _match_strategies(strategy)

    if not matched:
        semantic = semantic_search(
            strategy,
            color_identity=color_identity,
            color_identity_rule=color_identity_rule,
            card_type="Legendary Creature",
            limit=limit,
            legal_only=legal_only,
            compact=True,
        )
        rows = _rows_from_payload(semantic)
        results = [
            {
                "name": row.get("name", ""),
                "colorIdentity": row.get("colorIdentity", ""),
                "manaValue": row.get("manaValue"),
                "type": row.get("type", ""),
                "matchedOn": [],
                "text": row.get("text", ""),
            }
            for row in rows
        ]
        return {
            "strategy": strategy,
            "matchedStrategies": [],
            "matchedFragments": [],
            "strategyUnmatched": True,
            "count": len(results),
            "results": results,
            "note": (
                "Unknown strategy; fell back to nearest-match semantic_search "
                "restricted to Legendary Creatures. This is not exhaustive."
            ),
            "hint": "Known strategies: " + ", ".join(sorted(patterns)),
        }

    fragments: list[str] = []
    for key in matched:
        for fragment in patterns[key].get("fragments") or []:
            if fragment not in fragments:
                fragments.append(fragment)

    per_fragment = max(40, min(100, limit * 8))
    merged: dict[str, dict] = {}
    for fragment in fragments:
        rows = _compose_fragment_rows(
            fragment,
            type_line="Legendary Creature",
            color_identity=color_identity,
            color_identity_rule=color_identity_rule,
            legal_only=legal_only,
            limit=per_fragment,
        )
        for row in rows:
            name = str(row.get("name") or "")
            key = name.split(" // ")[0].lower()
            entry = merged.setdefault(key, {"row": row, "matched": []})
            if fragment not in entry["matched"]:
                entry["matched"].append(fragment)

    ranks = _edhrec_ranks([entry["row"].get("name", "") for entry in merged.values()])

    def rank_key(entry):
        row = entry["row"]
        front = str(row.get("name") or "").split(" // ")[0]
        rank = ranks.get(front)
        return (
            -_non_redundant_matches(entry["matched"]),
            rank if rank is not None else 10 ** 9,
            front.lower(),
        )

    ordered = sorted(merged.values(), key=rank_key)[:limit]
    results = []
    for entry in ordered:
        row = entry["row"]
        front = str(row.get("name") or "").split(" // ")[0]
        if compact:
            results.append(
                _compact_commander_row(row, entry["matched"], ranks.get(front))
            )
        else:
            item = dict(row)
            item["matchedOn"] = entry["matched"]
            item["edhrecRank"] = ranks.get(front)
            results.append(item)

    payload = {
        "strategy": strategy,
        "matchedStrategies": matched,
        "matchedFragments": fragments,
        "count": len(results),
        "results": results,
        "note": (
            "Commanders whose oracle text references the strategy's mechanics; "
            "deterministic fragment match, not a curated ranking."
        ),
    }
    if not results:
        payload["hint"] = (
            "No commanders matched these fragments in the requested colors. "
            "Broaden color_identity or set legal_only=false."
        )
    return payload


@mcp.tool()
@guarded(
    hint="Narrow effect/color_identity/type_line or lower limit; set "
         "compact=true. Try a known effect family such as artifact_cost, "
         "reanimate, haste, scry_trigger or asymmetric_wipe."
)
@_db_error_guard
def find_cards_by_effect(
    effect: str,
    color_identity: str = "",
    color_identity_rule: str = "within",
    type_line: str = "",
    mana_value_min: float = 0,
    mana_value_max: float = 99,
    role: str = "",
    limit: int = 8,
    legal_only: bool = True,
    compact: bool = True,
) -> dict:
    """Find cards whose text supports a named effect.

    Composition rather than one exact phrase: the effect is resolved through
    ``mtg/effect_patterns.json`` (keys + synonyms) into oracle fragments, plus
    short content phrases derived from the input wording. Each fragment is run
    through ``search_cards`` with the supplied filters. Results are merged,
    deduplicated, and ranked by the number of distinct fragments matched, then
    EDHREC rank.

    This avoids treating one failed substring search as "no such card exists".
    It returns cards whose oracle text references the effect's mechanics — a
    deterministic, explainable match, not a curated ranking. If no family or
    derived fragment is available, it falls back to semantic_search and sets
    ``effectUnmatched=true``.

    effect: free text, e.g. "reduces the cost of artifact spells".
    color_identity: e.g. "BW"; default within (identity is a subset).
    color_identity_rule: within (default), at_least, or exact.
    type_line: optional type-line substring, e.g. "Legendary Creature".
    mana_value_min: inclusive minimum mana value (default 0).
    mana_value_max: inclusive maximum mana value (default 99).
    role: optional role classifier filter, e.g. Ramp, Card Draw.
    limit: maximum cards returned (default 8).
    legal_only: require Commander legality (default true).
    compact: default true; rows carry name, colorIdentity, manaValue, type,
             matchedOn and oracle text.
    """
    effect = str(effect or "").strip()
    if not effect:
        return {"error": "effect must not be empty."}
    canonical_ci, ci_error = _normalize_ci(color_identity)
    if ci_error:
        return {"error": ci_error}
    color_identity = canonical_ci
    limit = max(1, min(int(_coerce_number(limit, 8)), 30))
    min_mv = _coerce_number(mana_value_min, 0.0)
    max_mv = _coerce_number(mana_value_max, 99.0)
    range_error = _mv_range_error(min_mv, max_mv)
    if range_error:
        return range_error
    families = _match_effect_families(effect)
    derived = _derive_effect_fragments(effect)

    fragments: list[str] = []
    family_fragments: list[str] = []
    fragment_family: dict[str, str] = {}
    patterns = _effect_patterns()
    for key in families:
        for fragment in patterns[key].get("fragments") or []:
            fragment_family.setdefault(fragment, key)
            if fragment not in fragments:
                fragments.append(fragment)
                family_fragments.append(fragment)
    for fragment in derived:
        if fragment not in fragments:
            fragments.append(fragment)
    family_set = set(family_fragments)

    if not fragments:
        semantic = semantic_search(
            effect,
            color_identity=color_identity,
            color_identity_rule=color_identity_rule,
            card_type=type_line,
            mana_value_max=max_mv,
            limit=limit,
            legal_only=legal_only,
            compact=True,
        )
        rows = _rows_from_payload(semantic)
        results = [
            {
                "name": row.get("name", ""),
                "colorIdentity": row.get("colorIdentity", ""),
                "manaValue": row.get("manaValue"),
                "type": row.get("type", ""),
                "matchedOn": [],
                "text": row.get("text", ""),
            }
            for row in rows
        ]
        return {
            "effect": effect,
            "matchedFamilies": [],
            "matchedFragments": [],
            "effectUnmatched": True,
            "count": len(results),
            "results": results,
            "note": (
                "No effect family or derived fragment matched; fell back to "
                "nearest-match semantic_search. This is not exhaustive."
            ),
            "hint": "Known effect families: " + ", ".join(sorted(patterns)),
        }

    per_fragment = max(40, min(100, limit * 8))
    merged: dict[str, dict] = {}
    for fragment in fragments:
        rows = _compose_fragment_rows(
            fragment,
            type_line=type_line,
            color_identity=color_identity,
            color_identity_rule=color_identity_rule,
            mana_value_min=min_mv,
            mana_value_max=max_mv,
            role=role,
            legal_only=legal_only,
            limit=per_fragment,
        )
        for row in rows:
            name = str(row.get("name") or "")
            key = name.split(" // ")[0].lower()
            entry = merged.setdefault(
                key, {
                    "row": row, "matched": [], "family": [], "derived": [],
                    "families": set(),
                }
            )
            if fragment not in entry["matched"]:
                entry["matched"].append(fragment)
                if fragment in family_set:
                    entry["family"].append(fragment)
                    entry["families"].add(fragment_family.get(fragment))
                else:
                    entry["derived"].append(fragment)

    # Optional pattern metadata: a family may define ``groups`` when a card
    # must match one fragment from every group. Current pattern files use
    # phrase-local fragments instead, so this is a no-op unless groups exist.
    for key, entry in list(merged.items()):
        for family in entry["families"]:
            groups = patterns.get(family, {}).get("groups")
            if not groups:
                continue
            if not all(
                any(fragment in entry["matched"] for fragment in group)
                for group in groups
            ):
                del merged[key]
                break

    if not merged and not families:
        semantic = semantic_search(
            effect,
            color_identity=color_identity,
            color_identity_rule=color_identity_rule,
            card_type=type_line,
            mana_value_max=max_mv,
            limit=limit,
            legal_only=legal_only,
            compact=True,
        )
        rows = _rows_from_payload(semantic)
        results = [
            {
                "name": row.get("name", ""),
                "colorIdentity": row.get("colorIdentity", ""),
                "manaValue": row.get("manaValue"),
                "type": row.get("type", ""),
                "matchedOn": [],
                "text": row.get("text", ""),
            }
            for row in rows
        ]
        return {
            "effect": effect,
            "matchedFamilies": [],
            "matchedFragments": [],
            "effectUnmatched": True,
            "count": len(results),
            "results": results,
            "note": (
                "No effect family or derived fragment matched; fell back to "
                "nearest-match semantic_search. This is not exhaustive."
            ),
            "hint": "Known effect families: " + ", ".join(sorted(patterns)),
        }

    ranks = _edhrec_ranks([entry["row"].get("name", "") for entry in merged.values()])

    def rank_key(entry):
        row = entry["row"]
        front = str(row.get("name") or "").split(" // ")[0]
        rank = ranks.get(front)
        return (
            -_non_redundant_matches(entry["family"]),
            -_non_redundant_matches(entry["derived"]),
            rank if rank is not None else 10 ** 9,
            front.lower(),
        )

    ordered = sorted(merged.values(), key=rank_key)[:limit]
    results = []
    for entry in ordered:
        row = entry["row"]
        front = str(row.get("name") or "").split(" // ")[0]
        if compact:
            results.append(
                _compact_commander_row(row, entry["matched"], ranks.get(front))
            )
        else:
            item = dict(row)
            item["matchedOn"] = entry["matched"]
            item["edhrecRank"] = ranks.get(front)
            results.append(item)

    payload = {
        "effect": effect,
        "matchedFamilies": families,
        "matchedFragments": fragments,
        "count": len(results),
        "results": results,
        "note": (
            "Cards whose oracle text references the effect's mechanics; "
            "deterministic fragment match, not a curated ranking."
        ),
    }
    if not results:
        payload["hint"] = (
            "No cards matched these fragments with the requested filters. "
            "Broaden color_identity/type_line, raise mana_value_max, or set "
            "legal_only=false."
        )
    return payload


@mcp.tool()
@guarded(hint="Use fewer terms or lower limit; try source='commander' or a rule number_prefix.")
def search_rules(
    query: str,
    limit: int = 8,
    source: str = "",
    number_prefix: str = "",
) -> dict:
    """Search the local Comprehensive Rules with FTS5/BM25.

    query: natural-language rules question or keywords.
    limit: max rules returned (1-20; default 8).
    source: "" (all), "cr" (general Comprehensive Rules), or "commander"
            (CR section 903 plus the Commander format/bracket material).
    number_prefix: optional rule number prefix, e.g. "509" or "903.5".

    Results are ranked by BM25 and include number, section, text, source,
    score. Rules text is local; it is not published by this tool.
    """
    return rules_store.search_rules(
        query, limit=limit, source=source, number_prefix=number_prefix
    )


@mcp.tool()
@guarded(hint="Use a rule number like 903.5a or 509.1; subrules are returned automatically.")
def get_rule(number: str) -> dict:
    """Fetch one exact rule and its direct subrules by number.

    number: exact rule number, e.g. "903.5a", "509.1", "704.5j". A leading
    "CR " or "Rule " prefix and a trailing period are accepted.
    """
    return rules_store.get_rule(number.strip())


@mcp.tool()
@guarded(hint="Run scripts/ingest_rules.py and scripts/ingest_glossary.py if counts are zero.")
def rules_version() -> dict:
    """Return the installed rules/glossary version and counts."""
    return rules_store.rules_version()


@mcp.tool()
@guarded(hint="Try a shorter term or lower limit; glossary entries use official terms.")
def search_glossary(query: str, limit: int = 8) -> dict:
    """Search the local official keyword glossary with FTS5/BM25.

    query: keyword or term, e.g. "deathtouch", "suspend", "legend rule".
    limit: max entries returned (1-20; default 8).
    """
    return rules_store.search_glossary(query, limit=limit)


@mcp.tool()
@guarded(hint="Use the exact glossary term, e.g. DEATHTOUCH or TRAMPLE.")
def get_term(term: str) -> dict:
    """Fetch one exact glossary entry by term."""
    return rules_store.get_term(term.strip())


@mcp.tool()
@guarded(
    hint="Card data exceeded the response cap. Use search_cards/get_card with "
         "a narrower name, or ask for specific fields."
)
@_db_error_guard
def get_card(name: str) -> dict:
    """Get full card details by exact English name.

    Returns name, manaCost, manaValue, type, oracle text (text field),
    colors, colorIdentity, power/toughness, loyalty, keywords, rarity,
    set info, scryfallId, and Oracle rulings.
    """
    db = _get_db()
    try:
        # Search rows expose the front face of a DFC ("A"), while the cards
        # table stores "A // B". Accept either spelling so the documented
        # search -> get_card workflow works for every double-faced card.
        card = db.execute(
            """SELECT c.*, ci.scryfallId, s.name as setName, s.releaseDate
               FROM cards c
               JOIN cardIdentifiers ci ON c.uuid = ci.uuid
               JOIN sets s ON c.setCode = s.code
               WHERE (c.name = ? OR c.name LIKE ? ESCAPE '\\')
                 AND c.language = 'English'
                 AND (c.side IS NULL OR c.side = 'a')
               ORDER BY CASE WHEN c.name = ? THEN 0 ELSE 1 END,
                        s.releaseDate DESC
               LIMIT 1""",
            [name, f"{_escape_like(name)} // %", name],
        ).fetchone()

        if not card:
            return {"error": f"Card '{name}' not found."}

        rulings = db.execute(
            "SELECT date, text FROM cardRulings WHERE uuid = ? ORDER BY date DESC",
            [card["uuid"]],
        ).fetchall()

        legalities = db.execute(
            "SELECT * FROM cardLegalities WHERE uuid = ?",
            [card["uuid"]],
        ).fetchone()

        card_dict = dict(card)
        # The DB keeps only the latest printing. MTGJSON's `printings` field is
        # a historical set-code list, not available printings; do not expose it
        # as if the app could serve those printings.
        card_dict.pop("printings", None)
        card_dict["isGameChanger"] = is_game_changer(card_dict)
        card_dict["gameChangerCategory"] = game_changer_category(card_dict)
        card_dict["gameChangerCategories"] = list(game_changer_categories(card_dict))
        card_dict["rulings"] = [dict(r) for r in rulings]
        card_dict["legalities"] = dict(legalities) if legalities else {}
        if card_dict["legalities"]:
            card_dict["legalities"]["commander"] = override_commander_legality(
                card_dict.get("name"), card_dict["legalities"].get("commander")
            )

        return card_dict
    finally:
        db.close()


@mcp.tool()
@guarded(
    hint="Request at most 20 names, set compact=true, or call get_card for "
         "one card at a time."
)
@_db_error_guard
def get_cards(names: list[str], compact: bool = True) -> dict:
    """Get several cards by exact English name in one call.

    Use this instead of repeated get_card calls when a question names a short
    list of cards (for example a proposed package or a deck's commanders).
    Missing names are returned separately rather than silently dropped.

    names: up to 20 exact English card names.
    compact: default true returns the fields needed for grounding; false
             returns the full get_card payload per match.
    """
    wanted = [str(name).strip() for name in (names or []) if str(name).strip()]
    if not wanted:
        return {"error": "names must contain at least one card name."}
    if len(wanted) > 20:
        return {"error": "names is limited to 20 cards per call."}
    cards = []
    missing = []
    fields = ("name", "manaCost", "manaValue", "type", "text", "colorIdentity",
              "keywords", "legalities")
    for name in wanted:
        card = get_card(name)
        if "error" in card:
            if card.get("detail"):
                # A database failure is not a missing card; surface it once.
                return card
            missing.append(name)
            continue
        cards.append(
            card if not compact
            else {key: card.get(key) for key in fields if key in card}
        )
    return {"count": len(cards), "cards": cards, "missing": missing}


# ── decks ────────────────────────────────────────────────────────────────


def _load_decks():
    """Return parsed deck objects from DECKS_DIR, skipping the tag catalog.

    Reuses shared._list_json_files so the MCP server and the Flask decks
    blueprint agree on what counts as a deck (every *.json except _tags.json).
    """
    return _list_json_files(DECKS_DIR, skip_names=("_tags.json",))


def _deck_names() -> list[str]:
    return sorted({
        str(deck.get("name") or "")
        for deck in _load_decks()
        if deck.get("name")
    })


def _deck_not_found(name: str, reason: str = "") -> dict:
    """Structured missing-deck response, distinct from an empty deck."""
    known = _deck_names()
    result = {
        "found": False,
        "requested": name,
        "hint": (
            "Known decks: " + ", ".join(known)
            if known else "No saved decks found."
        ),
        "suggestions": difflib.get_close_matches(name, known, n=3, cutoff=0.4),
    }
    if reason:
        result["reason"] = reason
    return result


def _card_list(value):
    """Return a list of card objects, tolerating older/empty section shapes."""
    if not isinstance(value, list):
        return []
    return [c for c in value if isinstance(c, dict)]


def _quantity(cards):
    """Sum quantities for a list of saved deck cards."""
    total = 0
    for card in _card_list(cards):
        try:
            qty = int(card.get("quantity") or 1)
        except (TypeError, ValueError):
            qty = 1
        total += max(qty, 1)
    return total


def _card_summary(card, meta=None):
    """Reduce a saved deck card to the fields an LLM needs.

    The saved card shape (15 fields, from deck-builder.js cardMapper) already
    carries the meaningful data; this just drops imageUrl and empty tags to
    keep responses compact. Never includes evalData.

    Type fields are resolved from the canonical card record when available, so
    a deck that references a printing dropped by deduplication still reports
    the card's real type/subtypes.
    """
    summary = {
        "name": card.get("name", ""),
        "quantity": card.get("quantity", 1),
        "manaCost": card.get("manaCost", ""),
        "manaValue": card.get("manaValue"),
        "types": card.get("types", ""),
        "supertypes": card.get("supertypes", ""),
        "colors": card.get("colors", ""),
        "colorIdentity": card.get("colorIdentity", ""),
        "text": card.get("text", ""),
        "setCode": card.get("setCode", ""),
        "number": card.get("number", ""),
    }
    found = _deck_entry(card, meta or {})
    if found:
        summary["type"] = found.get("type") or ""
        summary["types"] = found.get("types") or summary["types"]
        summary["supertypes"] = found.get("supertypes") or summary["supertypes"]
        summary["subtypes"] = found.get("subtypes") or ""
    return summary


@mcp.tool()
@guarded(
    hint="Filter with name=... to reduce the number of decks returned."
)
def list_decks(name: str = "") -> list[dict]:
    """List saved decks with a one-line summary each, optionally filtered.

    Returns the deck name, commander name, and card counts (main board + each
    named section). No card text. Use this to see what decks exist, then call
    get_deck(name) for a deck's full card list.

    name: optional case-insensitive substring to filter decks by. Empty
          (default) returns all decks.
    """
    decks = []
    for deck in _load_decks():
        deck_name = deck.get("name", "")
        if name and name.lower() not in deck_name.lower():
            continue
        commander = deck.get("commander")
        if not isinstance(commander, dict):
            commander = {}
        sections = deck.get("sections") or {}
        # ponytail: sections is a dict of name→cards, but older saves store []
        # when empty — treat either as "no sections".
        section_counts = (
            {
                sname: _quantity(cards)
                for sname, cards in sections.items()
                if isinstance(cards, list)
            }
            if isinstance(sections, dict)
            else {}
        )
        main_count = _quantity(deck.get("cards"))
        decks.append({
            "name": deck_name,
            "commander": commander.get("name", ""),
            "card_count": main_count,
            "total_count": main_count + (1 if commander.get("name") else 0),
            "sections": section_counts,
        })
    return decks


@mcp.tool()
@guarded(
    hint="Use compact=true, include_oracle=false, include_sections=false, "
         "fields=[...], or deck_cards(name, ...) for targeted card queries."
)
def get_deck(
    name: str,
    compact: bool = True,
    include_oracle: bool = False,
    fields: list[str] | None = None,
    include_sections: bool = False,
) -> dict | str:
    """Get a saved deck by exact deck name.

    Compact (default) returns a small text table: one line per main-deck card
    with quantity, name, type line, mana value, color identity and set code,
    plus a set-code → set-name legend. Type lines come from the canonical card
    record (deck files store card types only, not subtypes), so a stale
    per-deck printing cannot hide "Equipment" or another subtype. Collector
    number is available through ``fields``. Oracle text is omitted unless
    include_oracle=true; maybeboard/sideboard cards are omitted unless
    include_sections=true (their counts are always reported).

    Set compact=false for the legacy JSON shape (full card objects with text,
    setCode and number for the main board and every section).

    name: exact deck name as shown by list_decks (e.g. "Cloud, Ex-Soldier").
    compact: default true. false = legacy full JSON.
    include_oracle: append oracle text to compact lines (default false).
    fields: optional compact columns in order, e.g.
            ["name","quantity","manaValue","setCode","text"]. Accepted aliases:
            qty/quantity, type/type_line, mv/manaValue, ci/colorIdentity,
            set/setCode, set_name/setName, num/number, text/oracle.
    include_sections: list maybeboard/sideboard cards too (default false).
    """
    fname = sanitize_filename(name)
    fpath = os.path.join(DECKS_DIR, fname)
    try:
        with open(fpath, encoding="utf-8") as f:
            deck = json.load(f)
    except FileNotFoundError:
        return _deck_not_found(name)
    except (json.JSONDecodeError, OSError) as e:
        return {"error": str(e)}

    if not isinstance(deck, dict):
        return {"error": f"Deck '{name}' is not a valid deck object."}
    if deck.get("name") != name:
        return _deck_not_found(
            name,
            reason=(
                f"The file belongs to '{deck.get('name', '')}'. "
                "Use list_decks for exact names."
            ),
        )

    commander = deck.get("commander")
    if not isinstance(commander, dict):
        commander = {}
    sections = deck.get("sections") or {}
    main_cards = _card_list(deck.get("cards"))

    # Resolve canonical type data once; both the compact table and the legacy
    # JSON use it. Decks may reference printings that deduplication dropped, so
    # type must come from the card record, not the saved per-deck copy.
    all_cards = main_cards + ([commander] if commander else [])
    if isinstance(sections, dict):
        for cards in sections.values():
            all_cards.extend(_card_list(cards))
    db = None
    try:
        db = _get_db()
        meta = _deck_meta(db, all_cards)
    except sqlite3.Error:
        meta = {}
    finally:
        if db is not None:
            db.close()

    if not compact:
        result = {
            "name": deck.get("name", name),
            "commander": {
                "name": commander.get("name", ""),
                "colorIdentity": commander.get("colorIdentity", ""),
            },
            "cards": [_card_summary(c, meta) for c in main_cards],
        }
        if isinstance(sections, dict):
            result["sections"] = {
                sname: [_card_summary(c, meta) for c in _card_list(cards)]
                for sname, cards in sections.items()
            }
        return result

    # Compact: the meta lookup above supplies the full type line and set name.
    columns = _resolve_deck_fields(fields, ("qty", "name", "type", "mv", "ci", "set"))
    if include_oracle and "text" not in columns:
        columns = columns + ("text",)

    def line(card):
        values = {
            "qty": str(card.get("quantity", 1)),
            "name": card.get("name", ""),
            "type": _deck_card_type(card, meta) or "-",
            "mv": _fmt_mv(card.get("manaValue")),
            "ci": _format_ci(card.get("colorIdentity", "")),
            "set": card.get("setCode", "") or "-",
            "setName": _deck_card_set_name(card, meta) or "-",
            "num": str(card.get("number", "") or "-"),
            "text": _one_line(card.get("text", "")),
            "manaCost": card.get("manaCost", "") or "-",
            "colors": _format_ci(card.get("colors", "")),
            "supertypes": card.get("supertypes", "") or "-",
        }
        return "|".join(str(values.get(col, "")).replace("|", "/") for col in columns)

    set_names = {}
    for card in all_cards:
        code = card.get("setCode") or ""
        if code and code not in set_names:
            set_names[code] = _deck_card_set_name(card, meta)

    counts = {
        "main": _quantity(main_cards),
        "commander": 1 if commander else 0,
        "sections": {
            sname: _quantity(cards)
            for sname, cards in sections.items()
            if isinstance(cards, list)
        } if isinstance(sections, dict) else {},
    }

    parts = [
        f"Deck: {deck.get('name', name)}",
        f"Commander: {commander.get('name', '')} | {_format_ci(commander.get('colorIdentity', ''))}"
        f" | MV {_fmt_mv(commander.get('manaValue'))}"
        f" | {_deck_card_type(commander, meta) or '-'}"
        f" | {commander.get('setCode', '') or '-'} {commander.get('number', '') or ''}".rstrip(),
        "Counts: " + ", ".join(
            [f"main={counts['main']}", f"commander={counts['commander']}"]
            + [f"{sname}={qty}" for sname, qty in counts["sections"].items()]
        ),
        "Columns: " + "|".join(columns),
    ]
    parts.extend(line(card) for card in main_cards)

    if include_sections and isinstance(sections, dict):
        for sname, cards in sections.items():
            listed = _card_list(cards)
            if not listed:
                continue
            parts.append(f"[{sname}] {len(listed)} cards")
            parts.extend(line(card) for card in listed)

    legend = "; ".join(
        f"{code}={set_names[code]}" for code in sorted(set_names) if set_names[code]
    )
    if legend:
        parts.append("Sets: " + legend)
    return "\n".join(parts)


def _compact_bracket(bracket):
    """Keep bracket/salt signals, drop per-card signal name lists."""
    if not isinstance(bracket, dict):
        return bracket
    salt = bracket.get("salt") if isinstance(bracket.get("salt"), dict) else {}
    signals = bracket.get("signals") if isinstance(bracket.get("signals"), list) else []
    out = {
        "estimate": bracket.get("estimate"),
        "name": bracket.get("name") or bracket.get("bracket_name"),
        "range": bracket.get("range"),
        "confidence": bracket.get("confidence"),
        "gameChangerCategories": bracket.get("gameChangerCategories"),
        "extraTurnIntent": bracket.get("extraTurnIntent"),
        "salt": {"average": salt.get("average"), "score": salt.get("score")},
        "signals": {
            str(signal.get("key")): signal.get("count")
            for signal in signals if isinstance(signal, dict)
        },
        "interaction": bracket.get("interaction"),
        "notes": bracket.get("notes"),
    }
    if "target_fit" in bracket:
        out["targetFit"] = bracket["target_fit"]
    return out


def _compact_audit(audit):
    """Drop per-card detail from an audit; keep every summary section.

    ``guideline`` and ``primary`` are omitted because they duplicate the richer
    role counts. ``roleGaps`` is a compact role → "actual/target" map (deficit is
    target minus actual); the surplus side is a role → amount map.
    """
    roles = audit.get("roles") if isinstance(audit.get("roles"), dict) else {}
    gaps = {}
    surplus = {}
    for gap in audit.get("roleGaps") or []:
        if not isinstance(gap, dict):
            continue
        deficit = int(gap.get("deficit") or 0)
        extra = int(gap.get("surplus") or 0)
        role = str(gap.get("role"))
        if deficit:
            gaps[role] = f"{gap.get('actual')}/{gap.get('target')}"
        elif extra:
            surplus[role] = extra

    out = {
        "schemaVersion": audit.get("schemaVersion"),
        "rolesVersion": audit.get("rolesVersion"),
        "counts": audit.get("counts"),
        "legality": audit.get("legality"),
        "curve": audit.get("curve"),
        "roles": {
            role: (data or {}).get("count") if isinstance(data, dict) else data
            for role, data in roles.items()
        },
        "roleGaps": gaps,
        "surplus": surplus,
        "colorIdentity": audit.get("colorIdentity"),
        "bracket": _compact_bracket(audit.get("bracket")),
        "health": audit.get("health"),
        "warnings": audit.get("warnings"),
    }
    for key in ("briefConstraints", "winPlans", "suppressedRoles"):
        value = audit.get(key)
        if value:
            out[key] = value
    return out


@mcp.tool()
@guarded(
    hint="Keep compact=true, set include_candidates=false, or call deck_cards "
         "for specific cards."
)
def review_deck(
    name: str,
    include_candidates: bool = False,
    compact: bool = True,
) -> dict:
    """Run a deterministic Deck Doctor audit on a saved deck.

    Compact (default) returns the audit summary only: counts, legality, curve
    histogram, role counts, role gaps, bracket/salt, health and warnings.
    ``roleGaps`` maps role → "actual/target" (deficit = target - actual);
    ``surplus`` maps role → extra count. Per-card detail (``cardRoles`` and each
    role's card list) is omitted.

    With include_candidates=true, compact output adds candidate *names* grouped
    by role gap plus cut names. With compact=false the full legacy audit is
    returned, including cardRoles and full candidate objects.

    This tool never calls an LLM and never modifies the deck.

    name: exact saved deck name as shown by list_decks.
    include_candidates: include embedding-retrieved adds and cut candidates.
    compact: default true (summary only); false = legacy full audit.
    """
    from mtg.deck_brief import (
        brief_caps,
        brief_from_deck,
        brief_role_caps,
        merge_caps,
    )
    from mtg.deck_enrich import enrich_deck
    from mtg.deck_review import candidate_adds, cut_candidates, _guideline
    from mtg.deck_stats import analyze_deck

    fname = sanitize_filename(name)
    fpath = os.path.join(DECKS_DIR, fname)
    try:
        with open(fpath, encoding="utf-8") as f:
            deck = json.load(f)
    except FileNotFoundError:
        return _deck_not_found(name)
    except (json.JSONDecodeError, OSError) as exc:
        return {"error": str(exc)}
    if not isinstance(deck, dict):
        return {"error": f"Deck '{name}' is not a valid deck object."}
    if deck.get("name") != name:
        return _deck_not_found(
            name,
            reason=(
                f"The file belongs to '{deck.get('name', '')}'. "
                "Use list_decks for exact names."
            ),
        )

    db = _get_db()
    try:
        enriched = enrich_deck(db, deck)
        guideline = _guideline(str(deck.get("guideline") or ""))
        brief = brief_from_deck(deck)
        audit = analyze_deck(
            enriched,
            guideline=guideline,
            brief_caps=merge_caps(
                brief_role_caps(brief.get("notes")), brief_caps(brief)
            ),
            win_plans=brief.get("win_plans"),
        )
        result = {
            "name": deck.get("name", name),
            "audit": _compact_audit(audit) if compact else audit,
        }
        if include_candidates:
            options = {
                "brief": brief.get("notes") or "",
                "deckBrief": brief,
                "guideline": str(deck.get("guideline") or ""),
            }
            adds = candidate_adds(db, enriched, audit, options)
            cuts = cut_candidates(enriched, audit, must_keep=brief.get("must_keep"))
            if compact:
                result["candidates"] = {
                    "adds": {
                        role: [card.get("name", "") for card in bucket]
                        for role, bucket in adds.items()
                    },
                    "cuts": [card.get("name", "") for card in cuts],
                }
            else:
                result["candidates"] = {"adds": adds, "cuts": cuts}
        return result
    finally:
        db.close()


# ── deck card queries ────────────────────────────────────────────────────


_ROLE_ALIASES = {
    "draw": "Card Draw",
    "card advantage": "Card Draw",
    "removal": "Targeted Removal",
    "spot removal": "Targeted Removal",
    "wipe": "Board Wipe",
    "boardwipe": "Board Wipe",
    "wincon": "Win Condition",
    "win condition": "Win Condition",
    "reanimate": "Recursion",
    "mana ramp": "Ramp",
}


def _match_role(wanted: str, info: dict) -> bool:
    """Match a role filter against a card's roles or primary bucket."""
    target = _ROLE_ALIASES.get(wanted.strip().lower(), wanted.strip())
    lowered = target.lower()
    roles = [str(role).lower() for role in info.get("roles") or []]
    primary = str(info.get("primary") or "").lower()
    return lowered in roles or lowered == primary


def _is_equipment(card_type: str, text: str) -> bool:
    """True for Equipment, tolerating decks saved without subtypes."""
    if "equipment" in card_type.lower():
        return True
    return "artifact" in card_type.lower() and bool(
        re.search(r"\bequip", text or "", re.IGNORECASE)
    )


def _deck_card_row(card, card_type, role_info, meta, include_oracle: bool) -> dict:
    """Build one compact deck_cards row."""
    row = {
        "name": card.get("name", ""),
        "quantity": card.get("quantity", 1),
        "type": card_type,
        "manaValue": card.get("manaValue"),
        "colorIdentity": card.get("colorIdentity", ""),
        "setCode": card.get("setCode", ""),
        "setName": _deck_card_set_name(card, meta),
        "number": card.get("number", ""),
        "roles": role_info.get("roles") or [],
    }
    text = card.get("text", "") or ""
    if _is_equipment(card_type, text):
        raw = parse_equip_cost(text)
        row["equip_cost"] = raw
        row["equip_cost_value"] = equip_cost_value(raw)
    if include_oracle:
        row["text"] = text
    return row


def _matched_quantity(matched) -> int:
    """Total cards represented by filtered (card, type, roles) rows."""
    return sum(_row_quantity(card) for card, _, _ in matched)


def _filter_deck_cards(cards, meta, *, wanted_type, wanted_role, mv_min, mv_max):
    """Apply deck_cards filters to one card list; return (card, type, roles) rows."""
    from mtg.roles import classify_roles

    matched = []
    for card in cards:
        card_type = _deck_card_type(card, meta)
        if wanted_type and wanted_type not in card_type.lower():
            continue
        mv = card.get("manaValue")
        try:
            mv_value = float(mv) if mv not in (None, "") else 0.0
        except (TypeError, ValueError):
            mv_value = 0.0
        if mv_value < mv_min or mv_value > mv_max:
            continue
        role_info = classify_roles({
            "name": card.get("name", ""),
            "text": card.get("text", ""),
            "type": card_type,
            "types": card.get("types", ""),
            "keywords": _deck_card_keywords(card, meta),
        })
        if wanted_role and not _match_role(wanted_role, role_info):
            continue
        matched.append((card, card_type, role_info))
    matched.sort(key=lambda item: (str(item[0].get("name") or "").lower()))
    return matched


@mcp.tool()
@guarded(
    hint="Narrow with type_line, role, mana_value_min/max or lower limit; "
         "set include_oracle=false to drop oracle text."
)
def deck_cards(
    name: str,
    type_line: str = "",
    role: str = "",
    mana_value_min: float = 0,
    mana_value_max: float = 99,
    include_oracle: bool = True,
    limit: int = 60,
    include_sections: bool = False,
) -> dict | str:
    """Query one saved deck with compact rows, scoped to the main board by default.

    Use this instead of get_deck when the question is about a subset of the
    deck, e.g. "how many Equipment do I have?" or "which 2-drops are ramp?".
    Rows are compact: name, quantity, type, manaValue, colorIdentity, setCode,
    setName, number, roles, and (for Equipment) equip costs. Oracle text is
    included unless include_oracle=false.

    SCOPE: the response always includes ``scope`` (which boards were counted)
    and, when other boards have matches, a ``sections`` map of match counts.
    Default scope is the main board only; set include_sections=true to get a
    ``main`` object plus one ``sections`` object per board with matches, each
    with its own count and card rows. ``limit`` applies per board.

    EQUIP COSTS: Equipment rows carry ``equip_cost`` (raw parsed value: an
    integer, a symbol string such as "3W", or a non-mana clause) and
    ``equip_cost_value`` (normalized total mana value). Colored pips count 1
    each, so "3W" -> 4 and "{2}{U}{U}" -> 4; "0" -> 0; a dash, a non-mana cost
    or no equip line -> null. Use ``equip_cost_value`` for averages.

    STATS: every response includes a ``stats`` object computed over the rows
    returned, with the same scope: ``count`` (returned page), ``returnedCount``,
    ``rows``, ``totalManaValue``, ``averageManaValue`` and
    ``roundedManaValue`` (nearest whole, half up). ``count`` is cards (quantity
    summed) in the returned rows; ``rows`` is distinct rows. Mana values are
    weighted by quantity, so four Plains count as four lands. The top level
    ``count``/``totalMatched`` are the FULL matched quantity, while
    ``returnedCount`` is the quantity in the returned page; ``stats.totalCount``
    repeats the full match. When ``returnedCount < count``, narrow with
    type_line/role or raise ``limit`` before averaging.
    ``averageEquipCost``/``roundedEquipCost`` are included only when every row
    has a numeric ``equip_cost_value`` (i.e. an Equipment query with no missing
    costs). Report these numbers directly; do not re-sum the rows.

    name: exact saved deck name as shown by list_decks.
    type_line: case-insensitive substring of the full type line, e.g.
               "Equipment", "Creature", "Land". Type lines are resolved from
               the canonical card record, so a deck that references a printing
               dropped by deduplication still finds its subtypes. Empty = any.
    role: role filter, e.g. "Ramp", "Card Draw", "Targeted Removal", "Lands",
          "Win Condition". Common aliases (draw, removal, wipe) work too.
    mana_value_min / mana_value_max: inclusive mana value range.
    include_oracle: include oracle text in each row (default true).
    limit: maximum rows per board (default 60).
    include_sections: also return rows for maybeboard/sideboard boards
                      (default false; counts are always reported).
    """
    fname = sanitize_filename(name)
    fpath = os.path.join(DECKS_DIR, fname)
    try:
        with open(fpath, encoding="utf-8") as f:
            deck = json.load(f)
    except FileNotFoundError:
        return _deck_not_found(name)
    except (json.JSONDecodeError, OSError) as exc:
        return {"error": str(exc)}
    if not isinstance(deck, dict):
        return {"error": f"Deck '{name}' is not a valid deck object."}
    if deck.get("name") != name:
        return _deck_not_found(
            name,
            reason=(
                f"The file belongs to '{deck.get('name', '')}'. "
                "Use list_decks for exact names."
            ),
        )

    main_cards = _card_list(deck.get("cards"))
    sections = deck.get("sections") if isinstance(deck.get("sections"), dict) else {}
    section_cards = {
        sname: _card_list(cards) for sname, cards in sections.items()
    }

    db = None
    try:
        db = _get_db()
        meta = _deck_meta(db, main_cards + [c for cards in section_cards.values() for c in cards])
    except sqlite3.Error:
        meta = {}
    finally:
        if db is not None:
            db.close()

    mv_min = _coerce_number(mana_value_min, 0.0)
    mv_max = _coerce_number(mana_value_max, 99.0)
    range_error = _mv_range_error(mv_min, mv_max)
    if range_error:
        return range_error
    filters_kwargs = {
        "wanted_type": type_line.strip().lower(),
        "wanted_role": role.strip(),
        "mv_min": mv_min,
        "mv_max": mv_max,
    }
    limit = max(1, int(_coerce_number(limit, 60)))
    main_matched = _filter_deck_cards(main_cards, meta, **filters_kwargs)
    section_matched = {
        sname: _filter_deck_cards(cards, meta, **filters_kwargs)
        for sname, cards in section_cards.items()
    }
    section_counts = {
        sname: _matched_quantity(matched)
        for sname, matched in section_matched.items()
        if matched
    }

    filters = {
        key: value for key, value in {
            "type_line": type_line,
            "role": role,
            "mana_value_min": mv_min if mv_min > 0 else None,
            "mana_value_max": mv_max if mv_max < 99 else None,
        }.items() if value not in ("", None)
    }

    if not include_sections:
        visible = main_matched[:limit]
        rows = [
            _deck_card_row(card, card_type, role_info, meta, include_oracle)
            for card, card_type, role_info in visible
        ]
        total_count = _matched_quantity(main_matched)
        returned_count = sum(_row_quantity(card) for card, _, _ in visible)
        payload = {
            "deck": deck.get("name", name),
            "scope": ["main"],
            "count": total_count,
            "returnedCount": returned_count,
            "rows": len(rows),
            "totalMatched": total_count,
            "rowsMatched": len(main_matched),
        }
        if section_counts:
            payload["sections"] = section_counts
        if filters:
            payload["filters"] = filters
        stats = _deck_stats(rows, ["main"])
        stats["totalCount"] = total_count
        payload["stats"] = stats
        if not rows:
            payload["hint"] = (
                "No cards matched this deck query. Check type_line/role/"
                "mana_value_min/max and scope; section match counts are in "
                "'sections'. Use get_deck for the full list."
            )
        elif returned_count < total_count:
            payload["hint"] = (
                f"Only {returned_count} of {total_count} matching cards are "
                "shown. count/totalMatched are the full match; rows and stats "
                "describe the returned page. Narrow with type_line/role or "
                "raise limit before averaging."
            )
        payload["cards"] = rows
        return dump_compact(payload)

    main_visible = main_matched[:limit]
    main_rows = [
        _deck_card_row(card, card_type, role_info, meta, include_oracle)
        for card, card_type, role_info in main_visible
    ]
    section_payload = {}
    scope = ["main"]
    for sname, matched in section_matched.items():
        if not matched:
            continue
        scope.append(sname)
        visible = matched[:limit]
        section_payload[sname] = {
            "count": _matched_quantity(matched),
            "returnedCount": sum(_row_quantity(card) for card, _, _ in visible),
            "rows": len(visible),
            "totalMatched": _matched_quantity(matched),
            "rowsMatched": len(matched),
            "cards": [
                _deck_card_row(card, card_type, role_info, meta, include_oracle)
                for card, card_type, role_info in visible
            ],
        }

    total_count = _matched_quantity(main_matched) + sum(
        _matched_quantity(matched) for matched in section_matched.values()
    )
    returned_count = sum(
        _row_quantity(card) for card, _, _ in main_visible
    ) + sum(item["returnedCount"] for item in section_payload.values())
    payload = {
        "deck": deck.get("name", name),
        "scope": scope,
        "count": total_count,
        "returnedCount": returned_count,
        "rows": len(main_rows) + sum(item["rows"] for item in section_payload.values()),
        "totalMatched": total_count,
        "rowsMatched": len(main_matched)
        + sum(len(matched) for matched in section_matched.values()),
    }
    if filters:
        payload["filters"] = filters
    payload["main"] = {
        "count": _matched_quantity(main_matched),
        "returnedCount": sum(_row_quantity(card) for card, _, _ in main_visible),
        "rows": len(main_rows),
        "totalMatched": _matched_quantity(main_matched),
        "rowsMatched": len(main_matched),
        "cards": main_rows,
    }
    if section_payload:
        payload["sections"] = section_payload
    all_rows = main_rows + [
        row for section in section_payload.values() for row in section["cards"]
    ]
    stats = _deck_stats(all_rows, scope)
    stats["totalCount"] = total_count
    payload["stats"] = stats
    if not all_rows:
        payload["hint"] = (
            "No cards matched this deck query. Check type_line/role/"
            "mana_value_min/max and scope; section match counts are in "
            "'sections'. Use get_deck for the full list."
        )
    elif returned_count < total_count:
        payload["hint"] = (
            f"Only {returned_count} of {total_count} matching cards are shown. "
            "count/totalMatched are the full match; rows and stats describe the "
            "returned page. Narrow with type_line/role or raise limit before "
            "averaging."
        )
    return dump_compact(payload)


def _install_null_tolerance(server: FastMCP) -> None:
    """Drop explicit nulls for optional args before Pydantic validates them.

    Models sometimes serialize every optional parameter as ``null``. Those
    values should mean "use the default", which is what omitting the key does.
    Required fields keep nulls so validation still rejects an incomplete call,
    with a clearer message than the generated Pydantic one.

    This wraps ``ToolManager.call_tool`` once, so every registered tool and any
    future tool/parameter inherits the behaviour without per-field validators.
    """
    manager = server._tool_manager
    original = manager.call_tool

    async def call_tool(name, arguments, context=None, convert_result=False):
        tool = manager.get_tool(name)
        if tool is not None and isinstance(arguments, dict):
            fields = tool.fn_metadata.arg_model.model_fields
            required = {
                key for key, field in fields.items() if field.is_required()
            }
            null_required = [
                key for key in required
                if key in arguments and arguments[key] is None
            ]
            if null_required:
                raise ToolError(
                    f"{name}: required parameter(s) "
                    f"{', '.join(sorted(null_required))} cannot be null."
                )
            # Drop unsupported keys as well as null optionals. Models copy the
            # search_cards argument shape onto other tools (for example
            # ``fields`` onto find_commanders); Pydantic then rejects the whole
            # call even though the extra key is harmless.
            allowed = set(fields)
            arguments = {
                key: value for key, value in arguments.items()
                if key in allowed and not (value is None and key not in required)
            }
        return await original(
            name, arguments, context=context, convert_result=convert_result
        )

    manager.call_tool = call_tool


# ── entry ────────────────────────────────────────────────────────────────

_install_null_tolerance(mcp)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MTG Search MCP Server")
    parser.add_argument(
        "--transport", choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="Transport protocol (default: stdio)",
    )
    parser.add_argument(
        "--port", type=int, default=8765,
        help="Port for HTTP transports (default: 8765)",
    )
    parser.add_argument(
        "--host", default="127.0.0.1",
        help="Host to bind HTTP transports (default: 127.0.0.1)",
    )
    args = parser.parse_args()

    if args.transport in ("sse", "streamable-http"):
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        # Keep DNS-rebinding protection enabled and allow the documented
        # loopback/LAN hosts explicitly instead of disabling the check.
        mcp.settings.transport_security = _http_transport_security(args.host)

        import uvicorn
        from starlette.middleware.cors import CORSMiddleware

        # CORS — OpenWebUI browser clients need OPTIONS preflight. Default to
        # loopback origins instead of "*", otherwise any website can read deck
        # data from a locally-running MCP/MCPO port. Set MCP_CORS_ORIGINS to a
        # comma-separated list for a remote UI.
        app = (
            mcp.streamable_http_app()
            if args.transport == "streamable-http"
            else mcp.sse_app()
        )
        configured_origins = [
            o.strip() for o in os.environ.get("MCP_CORS_ORIGINS", "").split(",")
            if o.strip()
        ]
        cors_kwargs = {
            "allow_methods": ["*"],
            "allow_headers": ["*"],
        }
        if configured_origins:
            cors_kwargs["allow_origins"] = configured_origins
        else:
            cors_kwargs["allow_origins"] = []
            cors_kwargs["allow_origin_regex"] = (
                r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"
            )
        app = CORSMiddleware(app, **cors_kwargs)
        print(
            f"MCP server starting on http://{args.host}:{args.port} ({args.transport})",
            file=sys.stderr,
        )
        uvicorn.run(app, host=args.host, port=args.port)
    else:
        mcp.run(transport=args.transport)
