"""Interactive MTG chat harness backed by Unsloth Studio.

MTG Search owns the agent loop: it sends tool schemas to Studio, executes the
returned tool calls against the app's own card/deck/rules code, compacts the
results, and streams the final answer. Studio only performs inference.

Configure either:
  STUDIO_BASE_URL=http://192.168.50.246:8888/v1
  STUDIO_API_KEY=sk-unsloth-...
  STUDIO_MODEL=commander-tool-v5

or use the existing /config page (LLM Base URL / Model / API Key).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
import uuid
from typing import Any, Iterable
from urllib.parse import urlparse

import httpx
from flask import (
    Blueprint,
    Response,
    current_app,
    jsonify,
    render_template,
    request,
    session,
    stream_with_context,
)

from mtg import chat_store
from mtg.csrf import csrf_ok
from mtg.prompts import CHAT_SYSTEM_PROMPT
from mtg.shared import DECKS_DIR, _list_json_files

chat_bp = Blueprint("chat", __name__)

DEFAULT_SYSTEM = CHAT_SYSTEM_PROMPT

MAX_MESSAGES = 20
MAX_MESSAGE_CHARS = 8000
MAX_TOTAL_CHARS = 24000
MAX_SYSTEM_CHARS = 12000
DEFAULT_MAX_TOKENS = 700
MAX_TOOL_CALLS = 8
MAX_ROUNDS = 4
MAX_TOOL_RESULT_CHARS = 8000
MAX_TOTAL_TOOL_CHARS = 24000

_CARD_FIELDS = (
    "name",
    "manaCost",
    "manaValue",
    "type",
    "text",
    "colors",
    "colorIdentity",
    "power",
    "toughness",
    "loyalty",
    "keywords",
    "rarity",
    "setCode",
    "setName",
    "number",
    "edhrecRank",
    "isGameChanger",
)
_FORMAT_KEYS = (
    "standard",
    "pioneer",
    "modern",
    "legacy",
    "vintage",
    "commander",
    "pauper",
    "brawl",
    "oathbreaker",
    "duel",
)
_RULE_RE = re.compile(r"\b\d{3}\.\d+[a-z]?\b", re.IGNORECASE)
_LIST_INTENT_RE = re.compile(
    r"\b(list|enumerate|show|display|what are|which are)\b", re.IGNORECASE
)
_FOLLOWUP_RE = re.compile(r"\b(those|these|them|of those|of them)\b", re.IGNORECASE)
_RECURSION_RE = re.compile(r"\bgraveyard\b", re.IGNORECASE)
_ARTIFACT_RE = re.compile(r"\bartifact", re.IGNORECASE)
_RETURN_RE = re.compile(
    r"\b(pull|return|recur|reanimate|get|bring|move)\b", re.IGNORECASE
)
_DECK_RE = re.compile(r"\bdeck\b", re.IGNORECASE)
_CARD_LIST_TOOLS = {
    "deck_cards",
    "search_cards",
    "find_cards_by_effect",
    "semantic_search",
    "get_cards",
}

# Registry is built lazily so importing the web app does not load the embedding
# model or the MCP server's FastMCP stack.
_TOOLS_CACHE: list[dict[str, Any]] | None = None
_TOOL_FUNCS: dict[str, Any] = {}
_TOOL_PROPERTIES: dict[str, dict[str, Any]] = {}
_TOOLS_LOCK = threading.Lock()

_COMMANDER_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_COMMANDER_LOCK = threading.Lock()
_COMMANDER_CACHE_SECONDS = 2.0

# Serialize retry persistence per session so two tabs cannot delete/append over
# each other mid-stream.
_SESSION_LOCKS: dict[str, threading.Lock] = {}
_SESSION_LOCKS_GUARD = threading.Lock()


def _session_lock(session_id: str) -> threading.Lock:
    with _SESSION_LOCKS_GUARD:
        lock = _SESSION_LOCKS.get(session_id)
        if lock is None:
            lock = threading.Lock()
            _SESSION_LOCKS[session_id] = lock
        return lock


def _studio_config() -> dict[str, str]:
    """Resolve Studio settings from env first, then the existing LLM session."""
    base_url = (
        os.environ.get("STUDIO_BASE_URL")
        or session.get("studio_base_url")
        or session.get("llm_base_url")
        or os.environ.get("LLM_BASE_URL")
        or ""
    ).strip().rstrip("/")
    api_key = (
        os.environ.get("STUDIO_API_KEY")
        or session.get("studio_api_key")
        or session.get("llm_api_key")
        or os.environ.get("LLM_API_KEY")
        or ""
    ).strip()
    model = (
        os.environ.get("STUDIO_MODEL")
        or session.get("studio_model")
        or session.get("llm_model")
        or os.environ.get("LLM_MODEL")
        or ""
    ).strip()
    return {"base_url": base_url, "api_key": api_key, "model": model}


def _studio_root(base_url: str) -> str:
    """Return the Studio root, accepting either http://host:8888 or .../v1."""
    if base_url.endswith("/v1"):
        return base_url[:-3].rstrip("/")
    return base_url.rstrip("/")


def _chat_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        return base + "/chat/completions"
    return base + "/v1/chat/completions"


def _auth_headers(api_key: str, *, stream: bool = False) -> dict[str, str]:
    headers = {"Accept": "text/event-stream" if stream else "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if stream:
        headers["Content-Type"] = "application/json"
    return headers


def _same_origin_request() -> bool:
    origin = request.headers.get("Origin") or request.headers.get("Referer")
    if not origin:
        return True
    parsed = urlparse(origin)
    return parsed.scheme in ("http", "https") and parsed.netloc == request.host


def _json_payload() -> dict[str, Any] | None:
    """Return a JSON object body, or None when the body is not an object."""
    payload = request.get_json(silent=True)
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        return None
    return payload


def _csrf_ok_for_json() -> bool:
    token = request.headers.get("X-CSRF-Token")
    if not token:
        payload = request.get_json(silent=True)
        token = payload.get("csrf_token") if isinstance(payload, dict) else None
    return csrf_ok(token)


def _valid_session_id(value: Any) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{32}", str(value or "")))


def _commander_index() -> list[dict[str, Any]]:
    """Return saved commanders with their saved deck names, cached briefly."""
    global _COMMANDER_CACHE
    now = time.monotonic()
    with _COMMANDER_LOCK:
        if (
            _COMMANDER_CACHE is not None
            and now - _COMMANDER_CACHE[0] < _COMMANDER_CACHE_SECONDS
        ):
            return _COMMANDER_CACHE[1]

    decks = _list_json_files(DECKS_DIR, skip_names=("_tags.json",))
    by_commander: dict[str, dict[str, Any]] = {}
    for deck in decks:
        commander = deck.get("commander") or {}
        if not isinstance(commander, dict):
            continue
        name = str(commander.get("name") or "").strip()
        if not name:
            continue
        key = name.lower()
        entry = by_commander.setdefault(
            key,
            {
                "name": name,
                "colors": str(
                    commander.get("colorIdentity") or commander.get("colors") or ""
                ).strip(),
                "decks": [],
            },
        )
        deck_name = str(deck.get("name") or "").strip()
        if deck_name and deck_name not in entry["decks"]:
            entry["decks"].append(deck_name)

    data = sorted(by_commander.values(), key=lambda item: item["name"].lower())
    with _COMMANDER_LOCK:
        _COMMANDER_CACHE = (now, data)
    return data


def _resolve_commander(name: Any) -> dict[str, Any] | None:
    target = str(name or "").strip().lower()
    if not target:
        return None
    for entry in _commander_index():
        if entry["name"].lower() == target:
            return entry
    return None


def _all_saved_deck_names() -> list[str]:
    names: list[str] = []
    for entry in _commander_index():
        for deck in entry.get("decks") or []:
            if deck and deck not in names:
                names.append(deck)
    return names


def _enrich_session(meta: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(meta, dict):
        return meta
    name = meta.get("commander_name")
    if name:
        entry = _resolve_commander(name)
        if entry is not None:
            return {**meta, "commander_colors": entry["colors"]}
    return meta


def _previous_deck_filters(messages: list[dict[str, Any]]) -> dict[str, Any]:
    for message in reversed(messages):
        if message.get("role") != "assistant":
            continue
        for event in reversed(message.get("tool_events") or []):
            if event.get("tool") != "deck_cards":
                continue
            args = event.get("arguments") or {}
            filters = {}
            for key in ("type_line", "role", "mana_value_min", "mana_value_max"):
                value = args.get(key)
                if value in (None, "", 0, 99):
                    continue
                filters[key] = value
            return filters
    return {}


def _commander_hint(entry: dict[str, Any]) -> str:
    deck_names = "', '".join(entry.get("decks") or [])
    return (
        f"REFERENCED COMMANDER: {entry['name']}. Saved deck(s): '{deck_names}'. "
        "When the question needs deck facts, call get_deck, deck_cards, or "
        "review_deck with the exact saved deck name. Do not assume deck "
        "contents or card counts."
    )


def _mention_entries(payload: dict[str, Any], message: str | None) -> list[dict[str, Any]]:
    raw = payload.get("mentions")
    names: list[str] = []
    if isinstance(raw, str):
        names = [raw]
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                if item.get("type") not in (None, "commander"):
                    raise ValueError("Only commander mentions are supported.")
                value = item.get("name")
            else:
                value = item
            if value:
                names.append(str(value).strip())
    if not names and payload.get("commander"):
        names = [str(payload.get("commander")).strip()]

    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name in names:
        entry = _resolve_commander(name)
        if entry is None:
            raise ValueError(f"Unknown commander mention: {name}")
        key = entry["name"].lower()
        if key not in seen:
            seen.add(key)
            entries.append(entry)

    if not entries and message:
        for entry in _commander_index():
            if re.search(r"@\s*" + re.escape(entry["name"]), message, re.IGNORECASE):
                key = entry["name"].lower()
                if key not in seen:
                    seen.add(key)
                    entries.append(entry)

    if len(entries) > 1:
        raise ValueError("Reference one commander at a time.")
    return entries


def _trim_messages(raw: Any) -> list[dict[str, str]]:
    """Keep the newest messages within budget, never dropping the newest user turn."""
    if not isinstance(raw, list):
        return []
    cleaned_rev: list[dict[str, str]] = []
    total = 0
    newest_user: dict[str, str] | None = None
    for message in reversed(raw[-MAX_MESSAGES:]):
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "").strip()
        content = message.get("content")
        if role not in ("user", "assistant", "system") or not isinstance(content, str):
            continue
        content = content.strip()[:MAX_MESSAGE_CHARS]
        if not content:
            continue
        if role == "user" and newest_user is None:
            newest_user = {"role": role, "content": content}
        # Always allow the newest valid message; then stop at the budget.
        if cleaned_rev and total + len(content) > MAX_TOTAL_CHARS:
            break
        total += len(content)
        cleaned_rev.append({"role": role, "content": content})
    cleaned = list(reversed(cleaned_rev))
    # The newest user message must survive even if a trailing assistant message
    # consumed the last of the budget.
    if newest_user is not None and not any(
        item["role"] == "user" and item["content"] == newest_user["content"]
        for item in cleaned
    ):
        cleaned.insert(0, newest_user)
    return cleaned


def _system_prompt(payload: dict[str, Any]) -> str:
    value = payload.get("system")
    if isinstance(value, str) and value.strip():
        return value.strip()[:MAX_SYSTEM_CHARS]
    try:
        configured = chat_store.get_setting("chat_prompt", "").strip()
    except Exception:  # noqa: BLE001 - a missing settings store falls back to default
        configured = ""
    return (configured or DEFAULT_SYSTEM)[:MAX_SYSTEM_CHARS]


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _bool_arg(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default


def _int_arg(args: dict[str, Any], key: str, default: int, maximum: int) -> int:
    return _clamp_int(args.get(key), default, 1, maximum)


def _tool_registry() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build OpenAI tool schemas and callables from the app's MCP registry."""
    global _TOOLS_CACHE, _TOOL_FUNCS, _TOOL_PROPERTIES
    if _TOOLS_CACHE is not None:
        return _TOOLS_CACHE, _TOOL_FUNCS
    with _TOOLS_LOCK:
        if _TOOLS_CACHE is not None:
            return _TOOLS_CACHE, _TOOL_FUNCS
        from mtg import mcp_server

        async def _list_tools():
            return await mcp_server.mcp.list_tools()

        listed = asyncio.run(_list_tools())
        tools: list[dict[str, Any]] = []
        funcs: dict[str, Any] = {}
        properties: dict[str, dict[str, Any]] = {}
        for tool in listed:
            name = getattr(tool, "name", None)
            if not name:
                continue
            schema = getattr(tool, "inputSchema", None) or {
                "type": "object",
                "properties": {},
            }
            func = getattr(mcp_server, name, None)
            if not callable(func):
                continue
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": getattr(tool, "description", "") or "",
                        "parameters": schema,
                    },
                }
            )
            funcs[name] = func
            properties[name] = schema.get("properties") or {}
        _TOOLS_CACHE = tools
        _TOOL_FUNCS = funcs
        _TOOL_PROPERTIES = properties
    return _TOOLS_CACHE, _TOOL_FUNCS


def _tool_label(name: Any) -> str:
    raw = str(name or "")
    # Studio prefixes MCP tools as mcp__<server_id>__<tool>; app-side tools are
    # plain names, but keep the label helper tolerant of both.
    if raw.startswith("mcp__") and raw.count("__") >= 2:
        return raw.split("__", 2)[2]
    return raw


def _normalize_rule(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"^(cr|rule)\s*", "", text)
    return text.rstrip(".")


def _rule_numbers_in_text(text: str) -> set[str]:
    return {match.group(0).lower().rstrip(".") for match in _RULE_RE.finditer(text or "")}


def _rule_in_question(normalized: str, question: str) -> bool:
    if not normalized:
        return False
    lowered = str(question or "").lower()
    if normalized in lowered:
        return True
    base = re.sub(r"[a-z]$", "", normalized)
    return bool(base) and base in lowered


def _compact_card(card: dict[str, Any]) -> dict[str, Any]:
    """Project a full Scryfall card onto the fields the model needs."""
    result: dict[str, Any] = {}
    for key in _CARD_FIELDS:
        value = card.get(key)
        if value not in (None, "", [], {}):
            result[key] = value

    legalities = card.get("legalities")
    if isinstance(legalities, dict):
        compact_legalities = {
            key: legalities[key] for key in _FORMAT_KEYS if legalities.get(key)
        }
        if compact_legalities:
            result["legalities"] = compact_legalities

    rulings = card.get("rulings")
    if isinstance(rulings, list) and rulings:
        compact_rulings = []
        for item in rulings[:5]:
            if isinstance(item, dict):
                compact_rulings.append(
                    {
                        "date": item.get("date"),
                        "text": str(item.get("text") or "")[:300],
                    }
                )
            elif isinstance(item, str):
                compact_rulings.append(item[:300])
        if compact_rulings:
            result["rulings"] = compact_rulings
    return result


def _compact_tool_result(name: str, result: Any) -> Any:
    if (
        name == "get_card"
        and isinstance(result, dict)
        and result.get("name")
        and not result.get("error")
    ):
        return _compact_card(result)
    return result


def _main_deck_only_result(name: str, result: Any) -> Any:
    """Hide Maybeboard/sideboard data from deck tool results."""
    if name == "list_decks" and isinstance(result, list):
        return [
            (
                {key: value for key, value in item.items() if key != "sections"}
                if isinstance(item, dict)
                else item
            )
            for item in result
        ]
    if name == "review_deck" and isinstance(result, dict):
        result.pop("sections", None)
        audit = result.get("audit")
        if isinstance(audit, dict):
            counts = audit.get("counts")
            if isinstance(counts, dict):
                counts.pop("sections", None)
        return result
    if name not in ("deck_cards", "get_deck"):
        return result
    if isinstance(result, dict):
        return {key: value for key, value in result.items() if key != "sections"}
    if isinstance(result, str):
        try:
            data = json.loads(result)
        except (TypeError, ValueError):
            data = None
        if isinstance(data, dict):
            data.pop("sections", None)
            return json.dumps(data, ensure_ascii=False)
        counts = re.compile(r"^Counts:\s*(.*)$", re.MULTILINE)

        def replace_counts(match: re.Match[str]) -> str:
            parts = [part.strip() for part in match.group(1).split(",")]
            keep = [
                part
                for part in parts
                if part.startswith("main=") or part.startswith("commander=")
            ]
            return "Counts: " + ", ".join(keep) if keep else "Counts:"

        return counts.sub(replace_counts, result)
    return result


def _cards_from_result(result: Any) -> list[dict[str, Any]]:
    data = result
    if isinstance(result, str):
        try:
            data = json.loads(result)
        except (TypeError, ValueError):
            return []
    if isinstance(data, dict):
        for key in ("cards", "results"):
            value = data.get(key)
            if isinstance(value, list):
                return [
                    item
                    for item in value
                    if isinstance(item, dict) and item.get("name")
                ]
        # deck_cards(include_sections=True) nests main-board rows under "main".
        main = data.get("main")
        if isinstance(main, dict):
            value = main.get("cards")
            if isinstance(value, list):
                return [
                    item
                    for item in value
                    if isinstance(item, dict) and item.get("name")
                ]
        return []
    if isinstance(data, list):
        return [
            item for item in data if isinstance(item, dict) and item.get("name")
        ]
    return []


def _render_card_list(groups: list[tuple[str, list[dict[str, Any]]]]) -> str:
    parts: list[str] = []
    for label, cards in groups:
        count = len(cards)
        parts.append(f"{label} ({count} {'card' if count == 1 else 'cards'}):")
        for card in cards:
            name = str(card.get("name") or "").strip()
            if not name:
                continue
            line = f"- {name}"
            type_line = card.get("type") or card.get("type_line")
            mana_value = card.get("manaValue")
            if mana_value is None:
                mana_value = card.get("mana_value")
            color_identity = card.get("colorIdentity") or card.get("colors")
            set_code = card.get("setCode")
            roles = card.get("roles")
            if type_line:
                line += f" — {type_line}"
            if mana_value is not None:
                line += f" — MV {mana_value}"
            if color_identity:
                line += f" — {color_identity}"
            if set_code:
                line += f" — {set_code}"
            if isinstance(roles, list) and roles:
                line += " — " + ", ".join(str(role) for role in roles)
            parts.append(line)
            text = card.get("text") or card.get("oracle_text")
            if text:
                parts.append("  " + str(text).replace("\n", " "))
        parts.append("")
    return "\n".join(parts).strip()


def _text_chunks(text: str, size: int = 240):
    for start in range(0, len(text), size):
        yield text[start : start + size]


def _recursion_answer(
    deck_name: str, state: dict[str, Any]
) -> tuple[str | None, Any]:
    func = _TOOL_FUNCS.get("deck_cards")
    if not callable(func):
        return None, None
    prepared = _prepare_arguments(
        "deck_cards",
        {
            "name": deck_name,
            "role": "Recursion",
            "include_oracle": True,
            "limit": 60,
        },
    )
    if "__error__" in prepared:
        return None, None
    try:
        result = func(**prepared)
    except Exception:  # noqa: BLE001 - fall back to the normal tool loop
        return None, None
    result = _compact_tool_result("deck_cards", result)
    if state.get("main_deck_only"):
        result = _main_deck_only_result("deck_cards", result)
    cards = _cards_from_result(result)
    if not cards:
        return None, result
    matching = []
    for card in cards:
        text = str(card.get("text") or card.get("oracle_text") or "").lower()
        if "graveyard" not in text:
            continue
        # Include return/put/bring/exchange wording (Goblin Welder-style) and
        # artifact-first phrasing ("artifact card in your graveyard").
        if re.search(
            r"(?:return|put|bring|exchange|move|pull|recur|reanimate|get)"
            r"\b[^.]{0,140}\bartifact",
            text,
        ) or re.search(
            r"\bartifact card\b[^.]{0,100}\b(?:from|in) your graveyard", text
        ):
            matching.append(card)
    if not matching:
        # Do not assert a negative from this narrow Recursion-role slice: cards
        # such as Goblin Welder can recur artifacts without carrying that role.
        # Fall through to the model, which can query the whole deck.
        return None, result

    def _quantity(card: dict[str, Any]) -> int:
        try:
            return max(1, int(card.get("quantity") or 1))
        except (TypeError, ValueError):
            return 1

    total = sum(_quantity(card) for card in matching)
    lines = [
        f"Based on {deck_name}'s Recursion-role cards, {total} "
        f"{'card' if total == 1 else 'cards'} can return an artifact card "
        "from your graveyard:"
    ]
    for card in matching:
        name = card.get("name") or "Unknown card"
        text = str(card.get("text") or card.get("oracle_text") or "").replace(
            "\n", " "
        )
        lines.append(f"- {name} — {text}")
    return "\n".join(lines), result


def _collect_rule_numbers(name: str, result: Any, allowed: set[str]) -> None:
    if not isinstance(result, dict):
        return
    if name == "search_rules":
        for item in result.get("results") or []:
            if isinstance(item, dict) and item.get("number"):
                allowed.add(_normalize_rule(item["number"]))
    if name == "get_rule":
        if result.get("number"):
            allowed.add(_normalize_rule(result["number"]))
        for sub in result.get("subrules") or []:
            if isinstance(sub, dict) and sub.get("number"):
                allowed.add(_normalize_rule(sub["number"]))


def _prepare_arguments(name: str, args: Any) -> dict[str, Any]:
    """Filter to schema keys, drop nulls, and force compact/safe defaults."""
    if not isinstance(args, dict):
        args = {}
    properties = _TOOL_PROPERTIES.get(name) or {}
    if properties:
        prepared = {
            key: value
            for key, value in args.items()
            if key in properties and value is not None
        }
    else:
        prepared = {key: value for key, value in args.items() if value is not None}

    if name == "get_card":
        value = str(prepared.get("name") or "").strip()
        if not value:
            return {"__error__": "get_card requires a card name."}
        return {"name": value}
    if name == "get_rule":
        value = str(prepared.get("number") or "").strip()
        if not value:
            return {"__error__": "get_rule requires a rule number."}
        return {"number": value}
    if name == "get_cards":
        names = prepared.get("names")
        if not isinstance(names, list) or not names:
            return {"__error__": "get_cards requires a non-empty names list."}
        cleaned = [
            item.strip()
            for item in names
            if isinstance(item, str) and item.strip()
        ][:20]
        if not cleaned:
            return {"__error__": "get_cards requires at least one card name."}
        return {"names": cleaned, "compact": True}
    if name == "deck_cards":
        value = str(prepared.get("name") or "").strip()
        if not value:
            return {"__error__": "deck_cards requires a deck name."}
        prepared["name"] = value
        prepared.setdefault("include_oracle", False)
        prepared["limit"] = _int_arg(prepared, "limit", 60, 100)
        return prepared
    if name == "get_deck":
        value = str(prepared.get("name") or "").strip()
        if not value:
            return {"__error__": "get_deck requires a deck name."}
        prepared["name"] = value
        prepared.setdefault("include_oracle", False)
        prepared["compact"] = True
        return prepared
    if name == "review_deck":
        value = str(prepared.get("name") or "").strip()
        if not value:
            return {"__error__": "review_deck requires a deck name."}
        prepared["name"] = value
        prepared["compact"] = True
        prepared["include_candidates"] = _bool_arg(
            prepared.get("include_candidates"), False
        )
        return prepared
    if name == "search_rules":
        value = str(prepared.get("query") or "").strip()
        if not value:
            return {"__error__": "search_rules requires a query."}
        prepared["limit"] = _int_arg(prepared, "limit", 8, 8)
        return prepared
    if name == "search_glossary":
        value = str(prepared.get("query") or "").strip()
        if not value:
            return {"__error__": "search_glossary requires a query."}
        prepared["limit"] = _int_arg(prepared, "limit", 8, 8)
        return prepared
    if name == "semantic_search":
        value = str(prepared.get("query") or "").strip()
        if not value:
            return {"__error__": "semantic_search requires a query."}
        prepared["limit"] = _int_arg(prepared, "limit", 8, 12)
        return prepared
    if name == "find_cards_by_effect":
        value = str(prepared.get("effect") or "").strip()
        if not value:
            return {"__error__": "find_cards_by_effect requires an effect."}
        prepared["limit"] = _int_arg(prepared, "limit", 8, 12)
        return prepared
    if name == "find_commanders":
        prepared["limit"] = _int_arg(prepared, "limit", 8, 12)
        return prepared
    if name == "search_cards":
        prepared["limit"] = _int_arg(prepared, "limit", 20, 20)
        return prepared
    if name == "get_term":
        value = str(prepared.get("term") or "").strip()
        if not value:
            return {"__error__": "get_term requires a term."}
        return {"term": value}
    return prepared


def _combine_deck_filters(previous: dict[str, Any], args: Any) -> dict[str, Any]:
    scoped = dict(args) if isinstance(args, dict) else {}
    prev_type = str(previous.get("type_line") or "").strip()
    new_type = str(scoped.get("type_line") or "").strip()
    if prev_type:
        if not new_type:
            scoped["type_line"] = prev_type
        elif new_type.lower() in prev_type.lower():
            scoped["type_line"] = prev_type
        elif prev_type.lower() in new_type.lower():
            scoped["type_line"] = new_type
        else:
            scoped["type_line"] = f"{prev_type} {new_type}"
    prev_role = str(previous.get("role") or "").strip()
    if prev_role and not str(scoped.get("role") or "").strip():
        scoped["role"] = prev_role
    for key in ("mana_value_min", "mana_value_max"):
        if key in previous and scoped.get(key) in (None, 0, 99):
            scoped[key] = previous[key]
    return scoped


def _effective_tool_args(
    name: str, args: Any, state: dict[str, Any]
) -> dict[str, Any]:
    scoped = dict(args) if isinstance(args, dict) else {}
    if (
        name == "deck_cards"
        and state.get("follow_up")
        and state.get("previous_deck_filters")
    ):
        scoped = _combine_deck_filters(state["previous_deck_filters"], scoped)
    if name in ("deck_cards", "get_deck", "review_deck"):
        referenced = state.get("commander_decks") or []
        all_decks = _all_saved_deck_names()
        requested = str(scoped.get("name") or "").strip()
        if requested and all_decks:
            match = next(
                (deck for deck in all_decks if deck.lower() == requested.lower()), None
            )
            if match is None:
                return {
                    "__error__": (
                        f"Unknown saved deck '{requested}'. Use one of: "
                        f"{', '.join(all_decks[:12])}"
                    )
                }
            scoped["name"] = match
        elif referenced:
            if len(referenced) == 1:
                scoped["name"] = referenced[0]
            else:
                return {
                    "__error__": (
                        f"Choose a saved deck for {state.get('commander_name')}: "
                        f"{', '.join(referenced)}"
                    )
                }
    return scoped


def _execute_tool(name: str, args: Any, state: dict[str, Any]) -> Any:
    func = _TOOL_FUNCS.get(name)
    if not callable(func):
        return {"error": f"Unknown tool: {name}"}

    scoped = _effective_tool_args(name, args, state)
    if "__error__" in scoped:
        return {"error": scoped["__error__"]}
    if state.get("main_deck_only") and name in ("deck_cards", "get_deck"):
        # Force the tool itself to stay main-board-only; stripping sections
        # afterwards leaves inflated counts/stats and passes section rows in
        # compact text output.
        scoped["include_sections"] = False
    prepared = _prepare_arguments(name, scoped)
    if "__error__" in prepared:
        return {"error": prepared["__error__"]}

    if name == "get_rule":
        number = str(prepared.get("number") or "")
        normalized = _normalize_rule(number)
        if (
            normalized not in state["allowed_rules"]
            and not _rule_in_question(normalized, state["question"])
        ):
            return {
                "error": (
                    f"Rule {number} was not returned by search_rules and is not "
                    "in the user's question. Call search_rules first, then use a "
                    "rule number from its results."
                )
            }

    call_key = (name, json.dumps(prepared, sort_keys=True, separators=(",", ":")))
    if call_key in state["seen"]:
        return {
            "error": (
                "Duplicate tool call suppressed. Reuse the previous result "
                "instead of calling it again."
            )
        }
    state["seen"].add(call_key)

    try:
        result = func(**prepared)
    except TypeError as exc:
        return {"error": f"Invalid arguments for {name}: {exc}"}
    except Exception as exc:  # noqa: BLE001 - tool errors go back to the model
        return {"error": f"{name} failed: {type(exc).__name__}: {exc}"}

    result = _compact_tool_result(name, result)
    if state.get("main_deck_only"):
        result = _main_deck_only_result(name, result)
    _collect_rule_numbers(name, result, state["allowed_rules"])
    return result


def _parse_tool_arguments(raw: Any) -> tuple[dict[str, Any], str | None]:
    if not raw or not str(raw).strip():
        return {}, None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        try:
            from mtg.llm import _parse_json

            data = _parse_json(str(raw))
        except Exception:
            return {}, str(exc)
    if not isinstance(data, dict):
        return {}, "tool arguments must be a JSON object"
    return data, None


def _compact_arguments(args: Any) -> Any:
    if isinstance(args, dict):
        return {
            key: value
            for key, value in args.items()
            if value not in (None, "", [], {})
        }
    return args


def _tool_content(result: Any) -> str:
    if isinstance(result, str):
        text = result
    else:
        try:
            text = json.dumps(result, ensure_ascii=False)
        except (TypeError, ValueError):
            text = json.dumps({"error": str(result)})
    if len(text) > MAX_TOOL_RESULT_CHARS:
        text = text[:MAX_TOOL_RESULT_CHARS] + "\n[truncated]"
    return text


def _summarize_result(result: Any) -> str:
    """Return a short, human-readable summary of a tool result."""
    if result is None:
        return ""
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    data: Any = result
    if isinstance(result, str):
        try:
            data = json.loads(result)
        except (TypeError, ValueError):
            return text[:320]
    if not isinstance(data, dict):
        return text[:320]

    error = data.get("error")
    if error:
        return f"error={error}"[:320]

    parts: list[str] = []
    if (
        data.get("deck")
        or data.get("audit")
        or data.get("candidates")
        or (data.get("name") and isinstance(data.get("cards"), list))
    ):
        parts.append(f"deck={data.get('deck') or data.get('name')}")
        for key in ("count", "returnedCount", "totalMatched"):
            value = data.get(key)
            if value not in (None, "", [], {}):
                parts.append(f"{key}={value}")
    elif data.get("name"):
        parts.append(f"card={data['name']}")
        for key in ("manaCost", "mana_value", "manaValue", "type", "type_line"):
            value = data.get(key)
            if value not in (None, "", [], {}):
                parts.append(f"{key}={value}")
    elif data.get("number") and ("section" in data or "parent" in data):
        parts.append(f"rule={data['number']}")
        if data.get("section"):
            parts.append(f"section={data['section']}")
    else:
        for key in ("count", "found", "total", "hint"):
            value = data.get(key)
            if value not in (None, "", [], {}):
                parts.append(f"{key}={value}")

    for key in ("results", "cards", "rows"):
        value = data.get(key)
        if isinstance(value, list):
            parts.append(f"{key}={len(value)}")
    if parts:
        return ", ".join(parts)[:320]
    return text[:320]


def _friendly_error(status_code: int, detail: str) -> str:
    detail = (detail or "").strip()[:800]
    if status_code == 401:
        return (
            "Studio rejected the API key. Set STUDIO_API_KEY or the API key in "
            "Configuration."
        )
    if status_code == 403:
        return "Studio refused the request. Check the API key and access settings."
    if status_code == 404:
        return (
            "Studio's inference endpoint was not found. Set the base URL to "
            "http://<studio-host>:8888/v1."
        )
    if status_code == 400:
        return f"Studio rejected the request: {detail or 'bad request'}"
    return f"Studio error {status_code}: {detail or 'request failed'}"


def _json_line(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False) + "\n"


def _studio_turn(
    cfg: dict[str, str],
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    max_tokens: int,
    use_tools: bool,
) -> Iterable[dict[str, Any]]:
    """Run one Studio completion turn, yielding deltas and a final turn_end."""
    body: dict[str, Any] = {
        "model": cfg["model"] or "default",
        "messages": messages,
        "stream": True,
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "enable_thinking": False,
    }
    if use_tools and tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    endpoint = _chat_endpoint(cfg["base_url"])
    headers = _auth_headers(cfg["api_key"], stream=True)
    text_parts: list[str] = []
    tool_calls: dict[int, dict[str, Any]] = {}
    finish_reason = None
    usage = None

    try:
        with httpx.stream(
            "POST",
            endpoint,
            headers=headers,
            json=body,
            timeout=httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0),
        ) as response:
            if response.status_code != 200:
                detail = response.read().decode("utf-8", "replace")
                yield {
                    "type": "error",
                    "error": _friendly_error(response.status_code, detail),
                }
                yield {
                    "type": "turn_end",
                    "text": "",
                    "tool_calls": [],
                    "usage": None,
                    "finish_reason": "error",
                }
                return

            for raw in response.iter_lines():
                line = raw.strip()
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data:
                    continue
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except (TypeError, ValueError):
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("usage"):
                    usage = event["usage"]
                for choice in event.get("choices") or []:
                    delta = choice.get("delta") or {}
                    content = delta.get("content")
                    if content:
                        text_parts.append(content)
                        yield {"type": "delta", "text": content}
                    for call in delta.get("tool_calls") or []:
                        raw_index = call.get("index", len(tool_calls))
                        try:
                            index = int(raw_index)
                        except (TypeError, ValueError):
                            # Misbehaving upstream sent a non-numeric index.
                            # Keep the call but give it a stable slot so the
                            # final sorted() cannot raise outside the guard.
                            index = len(tool_calls)
                        slot = tool_calls.setdefault(
                            index, {"id": None, "name": "", "arguments": ""}
                        )
                        if call.get("id"):
                            slot["id"] = call["id"]
                        function = call.get("function") or {}
                        if function.get("name"):
                            slot["name"] = function["name"]
                        if function.get("arguments"):
                            slot["arguments"] += function["arguments"]
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
    except httpx.TimeoutException:
        yield {
            "type": "error",
            "error": "Studio timed out while generating the answer.",
        }
        yield {
            "type": "turn_end",
            "text": "",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "error",
        }
        return
    except Exception as exc:  # noqa: BLE001 - stream an error, never a traceback
        current_app.logger.exception("Studio chat turn failed")
        yield {
            "type": "error",
            "error": f"Chat failed: {str(exc)[:500]}",
        }
        yield {
            "type": "turn_end",
            "text": "",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "error",
        }
        return

    ordered_calls = []
    for index in sorted(tool_calls):
        slot = tool_calls[index]
        if not slot["name"]:
            continue
        ordered_calls.append(
            {
                "id": slot["id"] or f"call_{uuid.uuid4().hex[:12]}_{index}",
                "name": slot["name"],
                "arguments": slot["arguments"],
            }
        )

    yield {
        "type": "turn_end",
        "text": "".join(text_parts),
        "tool_calls": ordered_calls,
        "usage": usage,
        "finish_reason": finish_reason,
    }


@chat_bp.get("/chat")
def chat_page():
    return render_template("chat.html")


@chat_bp.get("/api/chat/mentions")
def chat_mentions():
    query = str(request.args.get("q") or "").strip().lower()
    entries = _commander_index()
    if query:
        entries = [entry for entry in entries if query in entry["name"].lower()]
        entries.sort(
            key=lambda entry: (
                not entry["name"].lower().startswith(query),
                entry["name"].lower(),
            )
        )
    return jsonify({"commanders": entries[:10]})


def _session_guard():
    if not _same_origin_request():
        return jsonify({"error": "Cross-origin request refused."}), 403
    if not _csrf_ok_for_json():
        return jsonify({"error": "Invalid CSRF token. Reload the chat page."}), 403
    return None


@chat_bp.get("/api/chat/sessions")
def chat_sessions():
    limit = _clamp_int(request.args.get("limit"), 100, 1, 500)
    offset = _clamp_int(request.args.get("offset"), 0, 0, 1_000_000)
    sessions = [
        _enrich_session(item)
        for item in chat_store.list_sessions(limit=limit, offset=offset)
    ]
    total = chat_store.count_sessions()
    return jsonify(
        {
            "sessions": sessions,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(sessions) < total,
        }
    )


@chat_bp.post("/api/chat/sessions")
def chat_session_create():
    blocked = _session_guard()
    if blocked:
        return blocked
    payload = _json_payload()
    if payload is None:
        return jsonify({"error": "JSON body must be an object."}), 400
    title = str(payload.get("title") or "New chat")
    commander_name = None
    if payload.get("commander_name"):
        entry = _resolve_commander(payload.get("commander_name"))
        if entry is None:
            return jsonify({"error": "Unknown commander."}), 400
        commander_name = entry["name"]
    session = chat_store.create_session(title, commander_name=commander_name)
    return jsonify({"session": _enrich_session(session)}), 201


@chat_bp.get("/api/chat/sessions/<session_id>")
def chat_session_get(session_id: str):
    if not _valid_session_id(session_id):
        return jsonify({"error": "Unknown session."}), 404
    data = chat_store.get_session(session_id)
    if data is None:
        return jsonify({"error": "Unknown session."}), 404
    return jsonify(_enrich_session(data))


@chat_bp.patch("/api/chat/sessions/<session_id>")
def chat_session_update(session_id: str):
    blocked = _session_guard()
    if blocked:
        return blocked
    if not _valid_session_id(session_id):
        return jsonify({"error": "Unknown session."}), 404
    payload = _json_payload()
    if payload is None:
        return jsonify({"error": "JSON body must be an object."}), 400
    title = payload.get("title")
    commander_provided = "commander_name" in payload
    if title is None and not commander_provided:
        return jsonify({"error": "A title or commander_name is required."}), 400

    # Validate every requested change before writing anything, so a bad
    # commander_name cannot leave a title rename half-applied.
    clean_title: str | None = None
    if title is not None:
        clean_title = str(title).strip()
        if not clean_title:
            return jsonify({"error": "A session title is required."}), 400
    commander_name: str | None = None
    if commander_provided:
        raw_commander = payload.get("commander_name")
        if raw_commander:
            entry = _resolve_commander(raw_commander)
            if entry is None:
                return jsonify({"error": "Unknown commander."}), 400
            commander_name = entry["name"]
    if chat_store.get_session_meta(session_id) is None:
        return jsonify({"error": "Unknown session."}), 404

    if clean_title is not None:
        if not chat_store.rename_session(session_id, clean_title):
            return jsonify({"error": "Unknown session."}), 404
    if commander_provided:
        if not chat_store.set_commander(session_id, commander_name):
            return jsonify({"error": "Unknown session."}), 404
    return jsonify({"session": _enrich_session(chat_store.get_session_meta(session_id))})


@chat_bp.delete("/api/chat/sessions/<session_id>")
def chat_session_delete(session_id: str):
    blocked = _session_guard()
    if blocked:
        return blocked
    if not _valid_session_id(session_id):
        return jsonify({"error": "Unknown session."}), 404
    if not chat_store.delete_session(session_id):
        return jsonify({"error": "Unknown session."}), 404
    return jsonify({"deleted": True})


@chat_bp.get("/api/chat/status")
def chat_status():
    cfg = _studio_config()
    if not cfg["base_url"]:
        return jsonify(
            {
                "configured": False,
                "error": (
                    "No Studio URL configured. Set STUDIO_BASE_URL, or set the "
                    "LLM Base URL on the Configuration page."
                ),
            }
        )

    root = _studio_root(cfg["base_url"])
    try:
        response = httpx.get(
            f"{root}/api/inference/loaded-models",
            headers=_auth_headers(cfg["api_key"]),
            timeout=6.0,
        )
    except Exception as exc:  # noqa: BLE001 - surfaced to the page
        return jsonify(
            {
                "configured": True,
                "reachable": False,
                "authenticated": False,
                "base_url": cfg["base_url"],
                "model": cfg["model"],
                "error": f"Cannot reach Studio: {exc}",
            }
        )

    if response.status_code == 401:
        return jsonify(
            {
                "configured": True,
                "reachable": True,
                "authenticated": False,
                "base_url": cfg["base_url"],
                "model": cfg["model"],
                "error": "Studio rejected the API key.",
            }
        )
    if response.status_code >= 400:
        return jsonify(
            {
                "configured": True,
                "reachable": True,
                "authenticated": False,
                "base_url": cfg["base_url"],
                "model": cfg["model"],
                "error": f"Studio returned HTTP {response.status_code}.",
            }
        )

    try:
        data = response.json()
    except ValueError:
        return jsonify(
            {
                "configured": True,
                "reachable": True,
                "authenticated": True,
                "base_url": cfg["base_url"],
                "model": cfg["model"],
                "error": "Studio returned an unreadable model list.",
            }
        )

    loaded = []
    for model in data.get("data") or []:
        if not isinstance(model, dict):
            continue
        loaded.append(
            {
                "id": model.get("id"),
                "context_length": model.get("context_length"),
                "loaded": model.get("loaded", True),
            }
        )

    warning = None
    if not loaded:
        warning = "No model is loaded in Studio."
    else:
        context = loaded[0].get("context_length")
        if isinstance(context, int) and context < 16384:
            warning = (
                f"The loaded model has {context:,} tokens of context. Use at "
                "least 16,384 for full card tool results, or the model may "
                "repeat calls and return an empty answer."
            )

    return jsonify(
        {
            "configured": True,
            "reachable": True,
            "authenticated": True,
            "base_url": cfg["base_url"],
            "model": cfg["model"],
            "loaded": loaded,
            "warning": warning,
        }
    )


@chat_bp.post("/api/chat/stream")
def chat_stream():
    if not _same_origin_request():
        return jsonify({"error": "Cross-origin request refused."}), 403
    if not _csrf_ok_for_json():
        return jsonify({"error": "Invalid CSRF token. Reload the chat page."}), 403

    payload = _json_payload()
    if payload is None:
        return jsonify({"error": "JSON body must be an object."}), 400

    cfg = _studio_config()
    if not cfg["base_url"]:
        return (
            jsonify(
                {
                    "error": (
                        "Studio is not configured. Set STUDIO_BASE_URL or the "
                        "LLM Base URL on the Configuration page."
                    )
                }
            ),
            400,
        )
    if not cfg["api_key"]:
        return (
            jsonify(
                {
                    "error": (
                        "No Studio API key configured. Set STUDIO_API_KEY or the "
                        "API key on the Configuration page."
                    )
                }
            ),
            400,
        )

    session_id = str(payload.get("session_id") or "").strip()
    message = payload.get("message")
    retry = bool(payload.get("retry"))
    session_title: str | None = None
    session_commander: dict[str, Any] | None = None
    previous_deck_filters: dict[str, Any] = {}
    retry_after_id: int | None = None
    retry_max_id: int | None = None
    if session_id and not _valid_session_id(session_id):
        return jsonify({"error": "Unknown session."}), 404

    if retry:
        if not session_id:
            return jsonify({"error": "A session_id is required for retry."}), 400
        data = chat_store.get_session(session_id)
        if data is None:
            return jsonify({"error": "Unknown session."}), 404
        last_user = None
        for item in data["messages"]:
            if item["role"] == "user":
                last_user = item
        if last_user is None:
            return jsonify({"error": "There is no user message to retry."}), 400
        retry_after_id = last_user["id"]
        retry_max_id = max(
            (item["id"] for item in data["messages"]), default=retry_after_id
        )
        previous_deck_filters = _previous_deck_filters(
            [item for item in data["messages"] if item["id"] < retry_after_id]
        )
        prior = [
            {"role": item["role"], "content": item["content"]}
            for item in data["messages"]
            if item["id"] <= retry_after_id
            and item["role"] in ("user", "assistant")
            and item.get("content")
        ]
        session_title = data["title"]
        session_commander = _resolve_commander(data.get("commander_name"))
        messages = _trim_messages(prior)
        mention = None
    else:
        if session_id and message is None:
            return jsonify({"error": "A message is required for a session."}), 400
        try:
            mention_entries = _mention_entries(
                payload, message if isinstance(message, str) else None
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        mention = mention_entries[0] if mention_entries else None

        if message is not None:
            if not isinstance(message, str) or not message.strip():
                return jsonify({"error": "A non-empty message is required."}), 400
            user_text = message.strip()[:MAX_MESSAGE_CHARS]
            if session_id:
                data = chat_store.get_session(session_id)
                if data is None:
                    return jsonify({"error": "Unknown session."}), 404
                previous_deck_filters = _previous_deck_filters(data["messages"])
                prior = [
                    {"role": item["role"], "content": item["content"]}
                    for item in data["messages"]
                    if item["role"] in ("user", "assistant") and item.get("content")
                ]
                session_title = data["title"]
                session_commander = _resolve_commander(data.get("commander_name"))
            else:
                prior = []
                created = chat_store.create_session(
                    "New chat",
                    commander_name=mention["name"] if mention else None,
                )
                session_id = created["id"]
                session_title = created["title"]
                session_commander = mention

            if mention is not None:
                if (
                    session_commander is None
                    or session_commander["name"] != mention["name"]
                ):
                    chat_store.set_commander(session_id, mention["name"])
                session_commander = mention

            user_mentions = (
                [
                    {
                        "type": "commander",
                        "name": mention["name"],
                        "colors": mention.get("colors", ""),
                    }
                ]
                if mention
                else []
            )
            title_text = user_text
            if mention:
                title_text = re.sub(
                    r"@\s*" + re.escape(mention["name"]),
                    "",
                    title_text,
                    flags=re.IGNORECASE,
                ).strip()
                title_text = title_text or f"Chat with {mention['name']}"
            appended = chat_store.append_message(
                session_id,
                "user",
                user_text,
                mentions=user_mentions,
                title_if_empty=title_text,
            )
            if appended is None:
                return jsonify({"error": "Unknown session."}), 404
            session_title = appended.get("title") or session_title
            prior.append({"role": "user", "content": user_text})
            messages = _trim_messages(prior)
        else:
            messages = _trim_messages(payload.get("messages"))
            session_commander = mention

    if not messages or messages[-1].get("role") != "user":
        return jsonify({"error": "The last message must be from the user."}), 400

    use_tools = _bool_arg(
        payload.get("use_tools", payload.get("use_mcp", True)), True
    )
    tools: list[dict[str, Any]] = []
    if use_tools:
        try:
            tools, _ = _tool_registry()
        except Exception as exc:  # noqa: BLE001 - surface a usable message
            current_app.logger.exception("Could not load MTG tool registry")
            return jsonify({"error": f"Could not load MTG tools: {exc}"}), 500

    system = _system_prompt(payload)
    hint = _commander_hint(session_commander) if session_commander else ""
    if messages and messages[0].get("role") == "system":
        if hint:
            messages[0]["content"] = f"{messages[0]['content']}\n\n{hint}"
    else:
        if hint:
            system = f"{system}\n\n{hint}"
        messages = [{"role": "system", "content": system}, *messages]

    raw_max_tokens = payload.get("max_tokens")
    if raw_max_tokens in (None, ""):
        max_tokens = DEFAULT_MAX_TOKENS
    else:
        try:
            parsed_max_tokens = int(raw_max_tokens)
        except (TypeError, ValueError):
            parsed_max_tokens = DEFAULT_MAX_TOKENS
        max_tokens = (
            DEFAULT_MAX_TOKENS
            if parsed_max_tokens <= 0
            else max(64, min(2048, parsed_max_tokens))
        )
    list_intent = bool(
        _LIST_INTENT_RE.search(messages[-1].get("content") or "")
    )
    follow_up = bool(
        _FOLLOWUP_RE.search(messages[-1].get("content") or "")
    )
    conversation_text = " ".join(
        message.get("content") or ""
        for message in messages
        if isinstance(message.get("content"), str)
    )
    state: dict[str, Any] = {
        "allowed_rules": _rule_numbers_in_text(conversation_text),
        "question": messages[-1].get("content") or "",
        "seen": set(),
        "tool_chars": 0,
        "commander_name": session_commander["name"] if session_commander else None,
        "commander_decks": (
            list(session_commander.get("decks") or []) if session_commander else []
        ),
        "main_deck_only": bool(payload.get("main_deck_only", False)),
        "follow_up": follow_up,
        "previous_deck_filters": previous_deck_filters,
    }

    user_question = messages[-1].get("content") or ""
    recursion_answer = None
    recursion_result = None
    recursion_args = None
    if (
        use_tools
        and session_commander
        and len(session_commander.get("decks") or []) == 1
        and _RECURSION_RE.search(user_question)
        and _ARTIFACT_RE.search(user_question)
        and _DECK_RE.search(user_question)
        and _RETURN_RE.search(user_question)
    ):
        recursion_args = {
            "name": session_commander["decks"][0],
            "role": "Recursion",
            "include_oracle": True,
            "limit": 60,
        }
        recursion_answer, recursion_result = _recursion_answer(
            session_commander["decks"][0], state
        )

    def generate() -> Iterable[str]:
        started = time.time()
        if session_id:
            yield _json_line(
                {
                    "type": "session",
                    "id": session_id,
                    "title": session_title or "New chat",
                    "commander_name": (
                        session_commander["name"] if session_commander else None
                    ),
                    "commander_colors": (
                        session_commander.get("colors", "") if session_commander else ""
                    ),
                }
            )
        yield _json_line(
            {
                "type": "start",
                "model": cfg["model"] or "default",
                "tools": use_tools,
            }
        )
        total_calls = 0
        final_text = ""
        streamed_text = ""
        tool_events: list[dict[str, Any]] = []
        list_groups: list[tuple[str, list[dict[str, Any]]]] = []
        persisted = False
        fallback_used = False
        failed = False

        def persist_assistant() -> None:
            nonlocal persisted
            if failed or persisted or not session_id:
                return
            # Persist exactly what the user saw live (all deltas), not just the
            # last model turn, so commentary before a tool call survives reload.
            content = streamed_text or final_text
            if not content and not tool_events:
                return
            try:
                if retry_after_id is not None:
                    with _session_lock(session_id):
                        chat_store.replace_messages_after(
                            session_id,
                            retry_after_id,
                            "assistant",
                            content,
                            tool_events=tool_events,
                            max_id=retry_max_id,
                        )
                else:
                    chat_store.append_message(
                        session_id,
                        "assistant",
                        content,
                        tool_events=tool_events,
                    )
                persisted = True
            except Exception:  # noqa: BLE001 - storage must not eat the answer
                current_app.logger.exception(
                    "Could not persist the chat assistant message"
                )

        if recursion_answer:
            evidence_args = _compact_arguments(recursion_args or {})
            evidence_summary = _summarize_result(recursion_result)
            tool_events.append(
                {
                    "id": "evidence_recursion",
                    "tool": "deck_cards",
                    "arguments": evidence_args,
                    "summary": evidence_summary,
                }
            )
            yield _json_line(
                {
                    "type": "tool_start",
                    "id": "evidence_recursion",
                    "tool": "deck_cards",
                    "arguments": evidence_args,
                }
            )
            yield _json_line(
                {
                    "type": "tool_end",
                    "id": "evidence_recursion",
                    "tool": "deck_cards",
                    "summary": evidence_summary,
                }
            )
            for chunk in _text_chunks(recursion_answer):
                streamed_text += chunk
                yield _json_line({"type": "delta", "text": chunk})
            final_text = recursion_answer
            persist_assistant()
            yield _json_line(
                {"type": "done", "elapsed_ms": int((time.time() - started) * 1000)}
            )
            return

        try:
            for _round in range(MAX_ROUNDS):
                turn = None
                for event in _studio_turn(
                    cfg,
                    messages,
                    tools if use_tools else [],
                    max_tokens,
                    use_tools,
                ):
                    if event.get("type") == "turn_end":
                        turn = event
                        continue
                    if event.get("type") == "delta":
                        streamed_text += event.get("text") or ""
                    if event.get("type") == "error":
                        failed = True
                    yield _json_line(event)
                if turn is None:
                    failed = True
                    yield _json_line(
                        {"type": "error", "error": "Studio returned no response."}
                    )
                    break
                if turn.get("finish_reason") == "error":
                    failed = True
                    break

                text = turn.get("text") or ""
                tool_calls = turn.get("tool_calls") or []
                if not use_tools:
                    tool_calls = []
                if not tool_calls:
                    if text.strip():
                        final_text = text
                        break
                    if not fallback_used and any(
                        message.get("role") == "tool" for message in messages
                    ):
                        fallback_used = True
                        messages.append(
                            {
                                "role": "system",
                                "content": (
                                    "Answer the user's question now using the "
                                    "tool results already provided. Do not call "
                                    "more tools."
                                ),
                            }
                        )
                        fallback_turn = None
                        for event in _studio_turn(
                            cfg, messages, [], max_tokens, False
                        ):
                            if event.get("type") == "turn_end":
                                fallback_turn = event
                            else:
                                if event.get("type") == "delta":
                                    streamed_text += event.get("text") or ""
                                yield _json_line(event)
                        if fallback_turn and (
                            fallback_turn.get("text") or ""
                        ).strip():
                            final_text = fallback_turn["text"]
                            break
                    failed = True
                    yield _json_line(
                        {
                            "type": "error",
                            "error": "The model returned no answer text.",
                        }
                    )
                    break

                messages.append(
                    {
                        "role": "assistant",
                        "content": text or None,
                        "tool_calls": [
                            {
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }
                            for call in tool_calls
                        ],
                    }
                )

                for call in tool_calls:
                    if total_calls >= MAX_TOOL_CALLS:
                        failed = True
                        yield _json_line(
                            {
                                "type": "error",
                                "error": f"Stopped after {MAX_TOOL_CALLS} tool calls.",
                            }
                        )
                        break
                    total_calls += 1
                    name = call["name"]
                    raw_arguments = call["arguments"]
                    args, parse_error = _parse_tool_arguments(raw_arguments)
                    tool_label = _tool_label(name)
                    effective = (
                        _effective_tool_args(name, args, state)
                        if not parse_error
                        else args
                    )
                    display_args = (
                        args if "__error__" in effective else effective
                    )
                    tool_args = _compact_arguments(display_args)
                    tool_events.append(
                        {
                            "id": call["id"],
                            "tool": tool_label,
                            "arguments": tool_args,
                            "summary": "",
                        }
                    )
                    yield _json_line(
                        {
                            "type": "tool_start",
                            "id": call["id"],
                            "tool": tool_label,
                            "arguments": tool_args,
                        }
                    )
                    if parse_error:
                        result = {"error": f"Invalid JSON arguments: {parse_error}"}
                    else:
                        result = _execute_tool(name, args, state)
                    content = _tool_content(result)
                    remaining = MAX_TOTAL_TOOL_CHARS - state["tool_chars"]
                    if remaining <= 0:
                        content = (
                            '{"error":"Tool result budget exhausted. Answer from '
                            'the results already provided."}'
                        )
                    elif len(content) > remaining:
                        content = content[:remaining] + "\n[truncated: result budget]"
                    state["tool_chars"] += len(content)
                    summary = _summarize_result(result)
                    for item in reversed(tool_events):
                        if item.get("id") == call["id"]:
                            item["summary"] = summary
                            break
                    else:
                        for item in reversed(tool_events):
                            if item.get("tool") == tool_label and not item.get("summary"):
                                item["summary"] = summary
                                break
                    if list_intent and name in _CARD_LIST_TOOLS:
                        cards = _cards_from_result(result)
                        if cards:
                            if name == "deck_cards":
                                label_parts = [
                                    str(args.get("role") or "").strip(),
                                    str(args.get("type_line") or "").strip(),
                                ]
                                label = (
                                    " / ".join(part for part in label_parts if part)
                                    or "Cards"
                                )
                            elif name == "find_cards_by_effect":
                                label = "Cards by effect"
                            elif name == "semantic_search":
                                label = "Semantic matches"
                            elif name == "search_cards":
                                label = "Search results"
                            else:
                                label = "Cards"
                            list_groups.append((label, cards))
                    yield _json_line(
                        {
                            "type": "tool_end",
                            "id": call["id"],
                            "tool": tool_label,
                            "summary": summary,
                        }
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": content,
                        }
                    )
                if list_intent and list_groups:
                    list_text = _render_card_list(list_groups)
                    for chunk in _text_chunks(list_text):
                        streamed_text += chunk
                        yield _json_line({"type": "delta", "text": chunk})
                    final_text = list_text
                    break
                if total_calls >= MAX_TOOL_CALLS:
                    break
            else:
                failed = True
                yield _json_line(
                    {
                        "type": "error",
                        "error": f"Stopped after {MAX_ROUNDS} tool rounds.",
                    }
                )

            persist_assistant()
            yield _json_line(
                {"type": "done", "elapsed_ms": int((time.time() - started) * 1000)}
            )
        finally:
            persist_assistant()

    return Response(
        stream_with_context(generate()),
        mimetype="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
