"""Administrator-managed Commander card policy.

Stores the Commander banned list and the Game Changer list/categories in an
operator-editable JSON file (``config_data/card_policy.json``). The built-in
snapshot in :mod:`mtg.bracket_rules` is used until the file exists.

Once saved:
* Game Changer membership and category assignments are authoritative from the
  policy file, so the administrator can add/remove cards and add/remove/rename
  categories without a code change.
* The banned list overrides database Commander legality: names in the list are
  banned, while database bans removed from the list become legal. Cards marked
  "Not Legal" in the database (e.g. un-set/acorn cards) stay not legal.

The module is pure (no Flask). It is safe to call from deck analysis, search,
MCP, and the configuration blueprint.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from mtg.shared import PROJECT_ROOT, resolve_bind_path
from mtg.storage import write_json_atomic

POLICY_VERSION = 1
POLICY_DIR = os.path.join(PROJECT_ROOT, "config_data")
POLICY_FILE = os.path.join(POLICY_DIR, "card_policy.json")

# Cache keyed by resolved path + mtime/size. Saving or resetting clears it.
_cache: dict[str, Any] = {"key": None, "snapshot": None}


def _front_name(value: Any) -> str:
    return str(value or "").split(" // ", 1)[0].strip().lower()


def _policy_path() -> str:
    return resolve_bind_path(POLICY_FILE)


def _normalize_names(values: Any) -> list[str]:
    if isinstance(values, str):
        values = [part for part in values.replace(",", "\n").splitlines()]
    if values is None:
        return []
    if isinstance(values, Mapping) or not isinstance(values, Iterable):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in values:
        name = str(item or "").strip()
        if not name:
            continue
        key = _front_name(name)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(name[:120])
    return out


def default_game_changer_categories() -> dict[str, list[str]]:
    """Return the built-in December 2026 categories as editable lists."""
    from mtg.bracket_rules import (
        GAME_CHANGER_ADDITIONAL_CATEGORIES,
        GAME_CHANGER_CATEGORIES,
        GAME_CHANGER_CATEGORY_ORDER,
    )

    categories: dict[str, list[str]] = {}
    for category in GAME_CHANGER_CATEGORY_ORDER:
        categories[category] = sorted(GAME_CHANGER_CATEGORIES.get(category, ()))
    for card_name, categories_for_card in GAME_CHANGER_ADDITIONAL_CATEGORIES.items():
        for category in categories_for_card:
            if category not in categories:
                categories[category] = []
            key = _front_name(card_name)
            if not any(_front_name(existing) == key for existing in categories[category]):
                categories[category].append(card_name)
            categories[category].sort()
    return categories


def _normalize_categories(value: Any) -> dict[str, list[str]]:
    """Validate an editable category map while preserving category order."""
    if value is None:
        value = default_game_changer_categories()
    if not isinstance(value, Mapping):
        raise ValueError("gameChangerCategories must be an object mapping category -> card names.")
    categories: dict[str, list[str]] = {}
    seen_category_keys: dict[str, str] = {}
    for raw_category, raw_names in value.items():
        category = str(raw_category or "").strip()[:80]
        if not category:
            raise ValueError("Game Changer category names cannot be empty.")
        key = category.lower()
        if key in seen_category_keys:
            # Merge case-insensitive duplicate names rather than dropping cards.
            existing = seen_category_keys[key]
            merged = list(categories[existing]) + _normalize_names(raw_names)
            categories[existing] = _normalize_names(merged)
            continue
        seen_category_keys[key] = category
        categories[category] = _normalize_names(raw_names)
    return categories


def _normalize_policy(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    data = dict(raw or {})
    if "banned" in data:
        banned_raw = data.get("banned")
        banned = None if banned_raw is None else _normalize_names(banned_raw)
    else:
        banned = None
    categories_raw = data.get("gameChangerCategories", data.get("categories"))
    categories = _normalize_categories(categories_raw)
    return {
        "version": POLICY_VERSION,
        "updatedAt": data.get("updatedAt"),
        "banned": banned,
        "gameChangerCategories": categories,
    }


def _build_snapshot(policy: Mapping[str, Any], *, authoritative: bool,
                    error: str | None = None) -> dict[str, Any]:
    categories = {
        str(category): tuple(names)
        for category, names in policy.get("gameChangerCategories", {}).items()
    }
    order = tuple(categories.keys())
    names_by_key: dict[str, str] = {}
    categories_by_key: dict[str, list[str]] = {}
    for category in order:
        for name in categories[category]:
            key = _front_name(name)
            if not key:
                continue
            names_by_key.setdefault(key, name)
            cats = categories_by_key.setdefault(key, [])
            if category not in cats:
                cats.append(category)
    primary_by_key = {
        key: cats[0] for key, cats in categories_by_key.items() if cats
    }
    pfm_category = next(
        (category for category in order if category.lower() == "permanent fast mana"),
        None,
    )
    permanent_fast_mana = frozenset(
        categories.get(pfm_category, ()) if pfm_category else ()
    )
    banned_raw = policy.get("banned")
    banned = None if banned_raw is None else frozenset(banned_raw)
    banned_keys = (
        None if banned_raw is None
        else frozenset(_front_name(name) for name in banned_raw if _front_name(name))
    )
    fingerprint_payload = {
        "banned": sorted(banned) if banned is not None else None,
        "gameChangerCategories": {
            category: list(names) for category, names in categories.items()
        },
    }
    fingerprint = hashlib.sha256(
        json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        "policy": dict(policy),
        "authoritative": authoritative,
        "error": error,
        "categories": categories,
        "order": order,
        "names_by_key": names_by_key,
        "categories_by_key": {
            key: tuple(cats) for key, cats in categories_by_key.items()
        },
        "primary_by_key": primary_by_key,
        "permanent_fast_mana": permanent_fast_mana,
        "banned": banned,
        "banned_keys": banned_keys,
        "fingerprint": fingerprint,
        "path": _policy_path(),
    }


def _default_snapshot(error: str | None = None) -> dict[str, Any]:
    policy = _normalize_policy({
        "banned": None,
        "gameChangerCategories": default_game_changer_categories(),
    })
    return _build_snapshot(policy, authoritative=False, error=error)


def active_snapshot() -> dict[str, Any]:
    """Return the cached active policy snapshot (custom file or built-in)."""
    path = _policy_path()
    try:
        stat = os.stat(path)
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        stamp = None
    key = (path, stamp)
    if _cache.get("key") == key and _cache.get("snapshot") is not None:
        return _cache["snapshot"]

    if stamp is None:
        snapshot = _default_snapshot()
    else:
        error = None
        try:
            with open(path, encoding="utf-8") as handle:
                raw = json.load(handle)
            if not isinstance(raw, dict):
                raise ValueError("card policy file must contain a JSON object")
            policy = _normalize_policy(raw)
            snapshot = _build_snapshot(policy, authoritative=True)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            error = f"Could not read card policy file; using built-in defaults: {exc}"
            snapshot = _default_snapshot(error=error)
    _cache["key"] = key
    _cache["snapshot"] = snapshot
    return snapshot


def clear_cache() -> None:
    _cache["key"] = None
    _cache["snapshot"] = None


def policy_fingerprint() -> str:
    """Stable hash of the active policy for deck/review staleness checks."""
    return str(active_snapshot()["fingerprint"])


def policy_is_authoritative() -> bool:
    return bool(active_snapshot()["authoritative"])


def active_game_changer_state() -> dict[str, Any]:
    return active_snapshot()


def active_banned_names() -> frozenset[str] | None:
    """Return the custom banned-name set, or None when inheriting the DB list."""
    return active_snapshot()["banned"]


def effective_banned_list(db: Any = None) -> list[str]:
    """Return the effective banned list for display (custom or current DB)."""
    banned = active_banned_names()
    if banned is not None:
        return sorted(banned, key=str.lower)
    if db is None:
        return []
    return sorted(db_commander_banned_names(db), key=str.lower)


def db_commander_banned_names(db: Any) -> list[str]:
    """Read the current Commander banned list from the local card database."""
    if db is None:
        return []
    try:
        rows = db.execute("""
            SELECT DISTINCT CASE
                WHEN instr(c.name, ' // ') > 0
                THEN substr(c.name, 1, instr(c.name, ' // ') - 1)
                ELSE c.name END AS name
            FROM cards c
            JOIN cardLegalities cl ON c.uuid = cl.uuid
            WHERE c.language = 'English'
              AND (c.side IS NULL OR c.side = 'a')
              AND LOWER(COALESCE(cl.commander, '')) = 'banned'
            ORDER BY name COLLATE NOCASE
        """).fetchall()
    except Exception:
        return []
    return [str(row[0]) for row in rows if row and row[0]]


def override_commander_legality(name: Any, status: Any) -> str:
    """Apply the custom banned list over a database Commander legality value."""
    snap = active_snapshot()
    banned_keys = snap.get("banned_keys")
    if banned_keys is None:
        return str(status or "")
    key = _front_name(name)
    if key and key in banned_keys:
        return "Banned"
    current = str(status or "")
    if current.strip().lower() == "banned":
        return "Legal"
    return current


def is_banned_name(name: Any) -> bool:
    """True when the active custom banned list contains this card name."""
    banned_keys = active_snapshot().get("banned_keys")
    return bool(banned_keys and _front_name(name) in banned_keys)


def _read_stored_policy() -> dict[str, Any]:
    path = _policy_path()
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
        if isinstance(raw, dict):
            return _normalize_policy(raw)
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return _normalize_policy({
        "banned": None,
        "gameChangerCategories": default_game_changer_categories(),
    })


def save_policy(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Persist a custom card policy from a partial or complete mapping.

    Supported keys:
      * ``banned`` / ``banned_cards``: list of names, or ``None`` to inherit the
        database Commander bans again.
      * ``gameChangerCategories`` / ``categories``: mapping category -> names.
        Missing key preserves the current categories.
    """
    if not isinstance(payload, Mapping):
        raise ValueError("Policy payload must be a JSON object.")
    current = _read_stored_policy()
    merged: dict[str, Any] = {
        "banned": current.get("banned"),
        "gameChangerCategories": copy.deepcopy(current.get("gameChangerCategories")),
    }
    if "banned" in payload:
        value = payload.get("banned")
        merged["banned"] = None if value is None else _normalize_names(value)
    elif "banned_cards" in payload:
        value = payload.get("banned_cards")
        merged["banned"] = None if value is None else _normalize_names(value)
    if "gameChangerCategories" in payload:
        merged["gameChangerCategories"] = _normalize_categories(
            payload.get("gameChangerCategories")
        )
    elif "categories" in payload:
        merged["gameChangerCategories"] = _normalize_categories(payload.get("categories"))
    elif "gameChangers" in payload or "game_changers" in payload:
        flat_raw = payload.get("gameChangers")
        if flat_raw is None:
            flat_raw = payload.get("game_changers")
        desired = _normalize_names(flat_raw or [])
        desired_keys = {_front_name(name) for name in desired}
        categories = copy.deepcopy(merged.get("gameChangerCategories") or {})
        for category, cards in list(categories.items()):
            categories[category] = [
                card for card in cards if _front_name(card) in desired_keys
            ]
        present = {
            _front_name(card)
            for cards in categories.values()
            for card in cards
        }
        missing = [name for name in desired if _front_name(name) not in present]
        if missing:
            if categories:
                target = next(iter(categories))
            else:
                target = "Uncategorized"
                categories[target] = []
            categories[target] = _normalize_names(list(categories[target]) + missing)
        merged["gameChangerCategories"] = categories

    normalized = _normalize_policy(merged)
    normalized["updatedAt"] = datetime.now(timezone.utc).isoformat()
    path = _policy_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    write_json_atomic(path, normalized, mode=0o600)
    clear_cache()
    return normalized


def reset_policy() -> None:
    """Remove the custom policy file and fall back to built-in defaults."""
    path = _policy_path()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    clear_cache()


def add_category(category: str, cards: Iterable[Any] | None = None) -> dict[str, Any]:
    current = _read_stored_policy()
    categories = copy.deepcopy(current["gameChangerCategories"])
    name = str(category or "").strip()
    if not name:
        raise ValueError("Category name is required.")
    existing = next((key for key in categories if key.lower() == name.lower()), None)
    if existing is None:
        categories[name] = _normalize_names(cards or [])
    elif cards is not None:
        categories[existing] = _normalize_names(list(categories[existing]) + list(cards))
    return save_policy({
        "banned": current.get("banned"),
        "gameChangerCategories": categories,
    })


def remove_category(category: str) -> dict[str, Any]:
    current = _read_stored_policy()
    categories = copy.deepcopy(current["gameChangerCategories"])
    target = str(category or "").strip().lower()
    if not target:
        raise ValueError("Category name is required.")
    categories = {name: cards for name, cards in categories.items()
                  if name.lower() != target}
    return save_policy({
        "banned": current.get("banned"),
        "gameChangerCategories": categories,
    })


def add_game_changer(name: str, category: str | None = None) -> dict[str, Any]:
    card_name = str(name or "").strip()
    if not card_name:
        raise ValueError("Card name is required.")
    current = _read_stored_policy()
    categories = copy.deepcopy(current["gameChangerCategories"])
    category_name = str(category or "").strip()
    if category_name:
        existing = next(
            (key for key in categories if key.lower() == category_name.lower()), None
        )
        if existing is None:
            categories[category_name] = []
            existing = category_name
        if not any(_front_name(card) == _front_name(card_name)
                   for card in categories[existing]):
            categories[existing].append(card_name)
    else:
        # Add to the first existing category when no category was supplied.
        if not categories:
            categories["Uncategorized"] = []
        first = next(iter(categories))
        if not any(_front_name(card) == _front_name(card_name)
                   for card in categories[first]):
            categories[first].append(card_name)
    return save_policy({
        "banned": current.get("banned"),
        "gameChangerCategories": categories,
    })


def remove_game_changer(name: str) -> dict[str, Any]:
    key = _front_name(name)
    if not key:
        raise ValueError("Card name is required.")
    current = _read_stored_policy()
    categories = {
        category: [
            card for card in cards if _front_name(card) != key
        ]
        for category, cards in current["gameChangerCategories"].items()
    }
    return save_policy({
        "banned": current.get("banned"),
        "gameChangerCategories": categories,
    })


def policy_for_display(db: Any = None) -> dict[str, Any]:
    """Return the policy in the shape used by the config page/API."""
    snap = active_snapshot()
    banned = snap.get("banned")
    if banned is None:
        banned_list = db_commander_banned_names(db) if db is not None else []
        banned_source = "database"
    else:
        banned_list = sorted(banned, key=str.lower)
        banned_source = "custom"
    return {
        "version": POLICY_VERSION,
        "source": "custom" if snap.get("authoritative") else "builtin",
        "updatedAt": (snap.get("policy") or {}).get("updatedAt"),
        "error": snap.get("error"),
        "fingerprint": snap.get("fingerprint"),
        "banned": banned_list,
        "bannedExplicit": banned is not None,
        "bannedSource": banned_source,
        "gameChangerCategories": {
            category: list(names)
            for category, names in (snap.get("categories") or {}).items()
        },
        "gameChangers": sorted(
            (snap.get("names_by_key") or {}).values(), key=str.lower
        ),
        "categoryOrder": list(snap.get("order") or ()),
    }
