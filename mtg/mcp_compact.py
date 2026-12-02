"""Compact, size-bounded responses for the MCP server.

The MCP consumer is a small local model with a limited context window. Raw
Scryfall rows and full deck JSON are far too large for that budget, so the tools
expose compact modes and every response passes through :func:`fit_response`,
which enforces a hard character cap and marks truncation explicitly.

This module has no Flask dependency. It contains pure helpers plus the JSON size
estimate used by the guardrail.
"""

from __future__ import annotations

import copy
import json
import os
import re
from typing import Any, Iterable, Mapping

DEFAULT_MAX_RESPONSE_CHARS = 12_000

# Reserved headroom so adding the truncation marker cannot push a response back
# over the cap after the payload has been trimmed.
_MARKER_RESERVE = 400


def max_response_chars() -> int:
    """Return the configured hard cap (``MCP_MAX_RESPONSE_CHARS``)."""
    raw = os.environ.get("MCP_MAX_RESPONSE_CHARS", "")
    try:
        value = int(raw) if raw else DEFAULT_MAX_RESPONSE_CHARS
    except (TypeError, ValueError):
        value = DEFAULT_MAX_RESPONSE_CHARS
    return max(1_000, value)


def serialized_len(obj: Any) -> int:
    """Length of the text FastMCP will send for ``obj``.

    FastMCP serializes non-string results with ``indent=2`` and sends strings
    verbatim, so mirror that here rather than using a compact ``json.dumps``.
    """
    if isinstance(obj, str):
        return len(obj)
    return len(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def dump_compact(obj: Any) -> str:
    """Serialize to minified JSON.

    Compact modes return this string directly. FastMCP would otherwise indent
    every object, which costs ~20% of the context budget for no benefit to a
    model that only reads the values.
    """
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def _compact_len(obj: Any) -> int:
    """Minified JSON length, used for responses already sent as strings."""
    return len(dump_compact(obj))


def fit_response(obj: Any, *, hint: str = "", limit: int | None = None) -> Any:
    """Return ``obj`` unchanged when it fits, else a trimmed copy with a marker.

    Lists become an envelope ``{"truncated": true, "results": [...]}`` because a
    bare list has nowhere to carry the marker. Dicts keep their shape and gain
    ``truncated``/``originalChars``/``hint``. JSON strings are trimmed
    structurally and re-serialized minified; other text is cut on a line
    boundary and gets a trailing ``[truncated: true]`` line.
    """
    cap = limit or max_response_chars()
    size = serialized_len(obj)
    if size <= cap:
        return obj

    if isinstance(obj, str):
        if obj[:1] in ("{", "["):
            try:
                parsed = json.loads(obj)
            except ValueError:
                parsed = None
            if parsed is not None:
                if _compact_len(parsed) <= cap:
                    # The caller sent an indented string that fits once
                    # minified; return the minified form rather than the
                    # original over-cap text.
                    return dump_compact(parsed)
                return dump_compact(
                    _fit_obj(parsed, hint, cap, _compact_len, _compact_len(parsed))
                )
        return _fit_text(obj, hint, cap)

    return _fit_obj(obj, hint, cap, serialized_len, size)


def _fit_obj(obj: Any, hint: str, cap: int, measure, original: int) -> Any:
    if isinstance(obj, list):
        return _fit_list(obj, hint, cap, original, measure)
    if isinstance(obj, dict):
        return _fit_dict(obj, hint, cap, original, measure)
    return _fit_text(str(obj), hint, cap)


def _fit_text(text: str, hint: str, cap: int) -> str:
    marker = "\n[truncated: true] " + (hint or "Response exceeded the size limit.")
    budget = max(0, cap - len(marker))
    cut = text[:budget]
    newline = cut.rfind("\n")
    if newline > 0:
        cut = cut[:newline]
    return cut + marker


def _fit_list(items: list[Any], hint: str, cap: int, original: int, measure) -> dict[str, Any]:
    def envelope(kept: list[Any]) -> dict[str, Any]:
        return {
            "truncated": True,
            "totalResults": len(items),
            "returned": len(kept),
            "hint": hint or "Narrow the query or lower limit.",
            "results": kept,
        }

    kept = list(items)
    while kept and measure(envelope(kept)) > cap:
        kept.pop()
    result = envelope(kept)
    if measure(result) > cap:  # pathological hint / single huge row
        return {
            "truncated": True,
            "originalChars": original,
            "hint": hint or "Response exceeded the size limit.",
        }
    return result


def _largest_list(node: Any, measure):
    """Return ``(parent, key, value)`` for the largest list anywhere in ``node``."""
    best = None

    def walk(current: Any) -> None:
        nonlocal best
        if isinstance(current, dict):
            for key, value in current.items():
                if isinstance(value, list) and value:
                    size = measure(value)
                    if best is None or size > best[0]:
                        best = (size, current, key)
                elif isinstance(value, dict):
                    walk(value)
        elif isinstance(current, list):
            for item in current:
                if isinstance(item, dict):
                    walk(item)

    walk(node)
    return best


def _fit_dict(obj: Mapping[str, Any], hint: str, cap: int, original: int, measure) -> dict[str, Any]:
    # Deep-copy so popping rows from nested lists does not shorten the
    # caller's own objects (the guard used to mutate tool results in place).
    out: dict[str, Any] = copy.deepcopy(dict(obj))
    budget = max(0, cap - _MARKER_RESERVE)
    dropped: list[str] = []

    # Drop the largest list items one at a time (top-level cards, audit.cardRoles,
    # a role's card list, ...) until the payload fits. Popping one item at a time
    # keeps as many rows as possible; the loop bound is a safety net.
    for _ in range(4096):
        if measure(out) <= budget:
            break
        found = _largest_list(out, measure)
        if found:
            _, parent, key = found
            parent[key].pop()
            if not parent[key]:
                dropped.append(str(key))
            continue
        strings = [
            (key, value) for key, value in out.items()
            if isinstance(value, str) and len(value) > 400
        ]
        if strings:
            key, _ = max(strings, key=lambda item: len(item[1]))
            out[key] = out[key][:400] + "…"
            continue
        break

    out["truncated"] = True
    out["originalChars"] = original
    if isinstance(out.get("results"), list):
        out["returned"] = len(out["results"])
    if hint:
        out.setdefault("hint", hint)
    if dropped:
        out["truncatedFields"] = sorted(set(dropped))
    if measure(out) > cap:
        return {
            "truncated": True,
            "originalChars": original,
            "hint": hint or "Response exceeded the size limit.",
        }
    return out


# ── equip cost ───────────────────────────────────────────────────────────

_EQUIP_PLAIN = re.compile(r"\bequip\s+((?:\{[^}]+\})+)", re.IGNORECASE)
_EQUIP_ANY = re.compile(r"\bequip(?:—|–|-)?\s*([^.\n]+)", re.IGNORECASE)
_MANA_SYMBOL = re.compile(r"\{([^}]+)\}")


def _is_mana_symbol(symbol: str) -> bool:
    """True for generic/colored/hybrid/phyrexian/snow mana symbols.

    Non-mana symbols (``{T}``, ``{E}``, ``{PW}``) can appear in an equip clause
    alongside a real cost; they must not be valued as one mana pip.
    """
    value = str(symbol or "").strip().upper()
    if not value:
        return False
    if value.isdigit():
        return True
    if value in {"X", "Y", "Z", "C", "S", "W", "U", "B", "R", "G", "HW"}:
        return True
    parts = value.split("/")
    return len(parts) == 2 and all(
        part.isdigit() or part in {"W", "U", "B", "R", "G", "P", "C", "S"}
        for part in parts
    )


def _mana_cost_value(cost: str) -> int | str | None:
    symbols = _MANA_SYMBOL.findall(cost)
    if not symbols or not all(_is_mana_symbol(symbol) for symbol in symbols):
        return None
    if len(symbols) == 1:
        return int(symbols[0]) if symbols[0].isdigit() else symbols[0]
    # Keep the braced form: stripping braces turns "{B/P}{B/P}" into
    # "B/PB/P", which the bare-token fallback would count as four pips.
    return "".join(f"{{{symbol}}}" for symbol in symbols)


def parse_equip_cost(text: str | None) -> int | str | None:
    """Extract the equip cost from oracle text.

    ``Equip {3}`` → ``3``. A multi-symbol cost keeps its braced form
    (``"{1}{W}"``) so hybrid/phyrexian symbols are not split into pips.
    Non-mana costs (``Equip—Pay 2 life`` or ``Equip—{T}, Pay 2 life``) are
    returned as prose or ``None``. ``None`` when the card has no equip line.
    """
    if not text:
        return None
    plain = _EQUIP_PLAIN.findall(text)
    if plain:
        # Prefer the unconditional "Equip {N}" line. Conditional lines such as
        # "Equip legendary creature {3}" contain words before the cost and are
        # only used as a fallback.
        return _mana_cost_value(plain[0])
    match = _EQUIP_ANY.search(text)
    if not match:
        return None
    clause = match.group(1).strip().split("(")[0].strip()
    inner = _MANA_SYMBOL.search(clause)
    if inner:
        return _mana_cost_value(clause[inner.start():])
    if clause.lower().startswith("pay "):
        return clause
    return None


# A bare token path remains for legacy cached values ("3W"). Slash-joined
# groups such as "B/P" are one symbol, not two pips.
_MANA_TOKEN = re.compile(
    r"\d+(?:/[A-Za-z])?|[A-Za-z](?:/[A-Za-z0-9]+)?"
)
_BARE_MANA = re.compile(r"^[0-9A-Za-z/]+$")


def _symbol_value(symbol: str) -> int:
    """Total mana value of one mana symbol.

    Generic symbols (``{2}``) count their number. A generic/colour hybrid
    (``{2/W}``) counts its generic half (2); colour/colour and phyrexian
    hybrids count one pip. ``{X}`` counts 0.
    """
    symbol = symbol.strip()
    if symbol.isdigit():
        return int(symbol)
    if symbol.upper() == "X":
        return 0
    parts = symbol.split("/")
    if len(parts) == 2:
        if parts[0].isdigit():
            return int(parts[0])
        if parts[1].isdigit():
            return int(parts[1])
    return 1


def equip_cost_value(raw: int | str | None) -> int | None:
    """Normalize a parsed equip cost to total mana value.

    Colored pips count 1 each, so ``"3W"`` → 4, ``"{2}{U}{U}"`` → 4 and
    ``"0"`` → 0. Non-mana costs (``"Pay 2 life"``), a dash, or no equip line
    return ``None``.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None

    symbols = _MANA_SYMBOL.findall(text)
    if symbols:
        if not all(_is_mana_symbol(symbol) for symbol in symbols):
            return None
        return sum(_symbol_value(symbol) for symbol in symbols)

    # Bare concatenated symbols produced by ``_mana_cost_value`` (e.g. "3W",
    # "2UU", "0"). Reject prose such as "Pay 2 life".
    if not _BARE_MANA.fullmatch(text):
        return None
    tokens = _MANA_TOKEN.findall(text)
    if not tokens:
        return None
    return sum(int(token) if token.isdigit() else _symbol_value(token) for token in tokens)



# ── compact row projection ───────────────────────────────────────────────

# Aliases accepted by the ``fields`` argument. Keeping the output keys stable
# (camelCase, matching the rest of the server) is more useful to the model than
# echoing whatever spelling the caller used.
SEARCH_FIELD_ALIASES = {
    "name": "name",
    "mv": "manaValue",
    "mana_value": "manaValue",
    "manavalue": "manaValue",
    "type": "type",
    "type_line": "type",
    "typeline": "type",
    "ci": "colorIdentity",
    "color_identity": "colorIdentity",
    "coloridentity": "colorIdentity",
    "text": "text",
    "oracle": "text",
    "oracle_text": "text",
    "set": "setCode",
    "set_code": "setCode",
    "setcode": "setCode",
    "set_name": "setName",
    "setname": "setName",
    "number": "number",
    "collector_number": "number",
    "score": "score",
}

DEFAULT_SEARCH_FIELDS = (
    "name",
    "manaValue",
    "type",
    "colorIdentity",
    "text",
    "setCode",
    "setName",
    "number",
)


def resolve_fields(fields: Iterable[str] | None, default: Iterable[str]) -> tuple[str, ...]:
    """Map caller field aliases to canonical keys, preserving request order."""
    if not fields:
        return tuple(default)
    resolved: list[str] = []
    for raw in fields:
        key = SEARCH_FIELD_ALIASES.get(str(raw).strip().lower())
        if key and key not in resolved:
            resolved.append(key)
    return tuple(resolved) if resolved else tuple(default)


def project_row(row: Mapping[str, Any], fields: Iterable[str]) -> dict[str, Any]:
    """Return only the requested canonical keys that exist in ``row``."""
    return {key: row.get(key) for key in fields if key in row}
