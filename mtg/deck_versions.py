"""Deck version snapshots and deck-to-deck comparison.

Snapshots are plain JSON files under ``decks/_versions``. They are created
explicitly from the History tab, and the first save of a deck gets a baseline.
Content hashes prevent duplicate snapshots from rapid autosaves.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any, Mapping

from mtg.deck_brief import brief_caps, brief_from_deck, brief_role_caps, merge_caps
from mtg.deck_stats import analyze_deck
from mtg.shared import sanitize_filename
from mtg.storage import write_json_atomic

# Auto-snapshots run on every save; keep a bounded history per deck so months
# of autosaves do not turn listing into a full-directory JSON parse.
RETENTION_PER_DECK = 100

# Fields written outside the full-deck save (Deck Doctor brief, latest
# goldfish). They are preserved across builder saves and must not cause
# optimistic-concurrency conflicts with an open builder tab.
_SAVE_HASH_IGNORED = (
    "reviewNotes",
    "reviewNotesUpdatedAt",
    "deckBrief",
    "goldfish",
    "baseHash",
    "previousName",
    "_contentHash",
)


def deck_content_hash(deck: Mapping[str, Any]) -> str:
    """Stable hash of the saved deck content."""
    canonical = json.dumps(deck, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def deck_save_hash(deck: Mapping[str, Any]) -> str:
    """Hash of the builder-owned deck fields (optimistic-concurrency token)."""
    canonical = {
        key: value for key, value in deck.items() if key not in _SAVE_HASH_IGNORED
    }
    return deck_content_hash(canonical)


def snapshot_filename(deck_name: str, content_hash: str,
                      when: datetime | None = None) -> str:
    when = when or datetime.now(timezone.utc)
    base = sanitize_filename(deck_name or "deck").replace(".json", "")
    return f"{base}__{when.strftime('%Y%m%dT%H%M%SZ')}__{content_hash[:8]}.json"


def _deck_prefix(deck_name: str) -> str:
    return sanitize_filename(deck_name or "deck").replace(".json", "") + "__"


def _version_files(directory: str, deck_name: str = "") -> list[str]:
    if not os.path.isdir(directory):
        return []
    prefix = _deck_prefix(deck_name) if deck_name else ""
    out = []
    for filename in os.listdir(directory):
        if not filename.endswith(".json"):
            continue
        # Filter by the predictable per-deck prefix before opening/parsing so
        # one deck's autosave does not JSON-decode every other deck's history.
        if prefix and not filename.startswith(prefix):
            continue
        out.append(filename)
    out.sort(reverse=True)
    return out


def _read_version(directory: str, filename: str) -> dict | None:
    if filename != os.path.basename(filename) or ".." in filename:
        return None
    try:
        with open(os.path.join(directory, filename), encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _quantity(card: Mapping[str, Any]) -> int:
    """Tolerant quantity coercion; bad imports must not break History."""
    try:
        return max(1, int(card.get("quantity") or 1))
    except (TypeError, ValueError):
        return 1


def list_versions(directory: str, deck_name: str) -> list[dict[str, Any]]:
    versions = []
    for filename in _version_files(directory, deck_name):
        data = _read_version(directory, filename)
        if not isinstance(data, dict):
            continue
        if data.get("deck") != deck_name:
            continue
        snapshot = data.get("snapshot") if isinstance(data.get("snapshot"), dict) else {}
        cards = snapshot.get("cards") if isinstance(snapshot.get("cards"), list) else []
        total = sum(
            _quantity(card) for card in cards
            if isinstance(card, dict)
        )
        versions.append({
            "filename": filename,
            "deck": deck_name,
            "createdAt": data.get("createdAt", ""),
            "contentHash": data.get("contentHash", ""),
            "total": total + (1 if snapshot.get("commander") else 0),
            "main": total,
            "commander": (snapshot.get("commander") or {}).get("name", "")
            if isinstance(snapshot.get("commander"), dict) else "",
            "sections": len(snapshot.get("sections") or {})
            if isinstance(snapshot.get("sections"), dict) else 0,
        })
    return versions


def load_version(directory: str, filename: str,
                 deck_name: str | None = None) -> dict | None:
    """Read a snapshot. When ``deck_name`` is given, reject other decks' files."""
    data = _read_version(directory, filename)
    if not isinstance(data, dict):
        return None
    if deck_name is not None and data.get("deck") != deck_name:
        return None
    snapshot = data.get("snapshot")
    return snapshot if isinstance(snapshot, dict) else None


def _prune_versions(directory: str, deck_name: str,
                    keep: int | None = None) -> None:
    """Drop the oldest snapshots for one deck, leaving ``keep`` newest."""
    if keep is None:
        keep = RETENTION_PER_DECK
    if keep <= 0:
        return
    files = _version_files(directory, deck_name)
    for filename in files[keep:]:
        try:
            os.unlink(os.path.join(directory, filename))
        except OSError:
            pass


def write_version(
    directory: str,
    deck: Mapping[str, Any],
    *,
    force: bool = False,
    min_interval: int = 0,
) -> tuple[str | None, str]:
    """Write a snapshot unless the latest one is identical or too recent.

    Returns ``(filename or None, reason)``. ``force=True`` ignores the interval
    but still skips an exact duplicate content hash.
    """
    name = str(deck.get("name") or "")
    if not name:
        return None, "missing_name"
    os.makedirs(directory, exist_ok=True)
    # The goldfish is derived, replaceable data with no history. Keeping it out
    # of snapshots also stops a new run from creating a new deck version.
    snapshot = {key: value for key, value in deck.items() if key != "goldfish"}
    content_hash = deck_content_hash(snapshot)
    latest = list_versions(directory, name)
    if latest and latest[0]["contentHash"] == content_hash:
        return None, "unchanged"
    if latest and not force and min_interval > 0:
        try:
            created = datetime.fromisoformat(
                str(latest[0]["createdAt"]).replace("Z", "+00:00")
            )
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - created).total_seconds()
            if age < min_interval:
                return None, "throttled"
        except (TypeError, ValueError):
            pass
    now = datetime.now(timezone.utc)
    filename = snapshot_filename(name, content_hash, now)
    path = os.path.join(directory, filename)
    payload = {
        "schemaVersion": 1,
        "deck": name,
        "createdAt": now.isoformat(),
        "contentHash": content_hash,
        "snapshot": snapshot,
    }
    write_json_atomic(path, payload)
    _prune_versions(directory, name)
    return filename, "created"


def _card_key(card: Mapping[str, Any]) -> str:
    uuid = str(card.get("uuid") or "").strip()
    if uuid:
        return uuid
    name = str(card.get("name") or "").split(" // ", 1)[0].strip().lower()
    return name or str(card.get("name") or "")


def _front_name(value: Any) -> str:
    return str(value or "").split(" // ", 1)[0].strip().lower()


def _card_tags(card: Mapping[str, Any]) -> list[str]:
    raw = card.get("tags")
    if not isinstance(raw, (list, tuple, set)):
        return []
    return sorted({str(tag).strip().lower() for tag in raw if str(tag).strip()})


def _iter_deck_cards(deck: Mapping[str, Any]):
    for card in deck.get("cards") or []:
        if isinstance(card, Mapping):
            yield card, "main"
    sections = deck.get("sections")
    if isinstance(sections, Mapping):
        for section_name, rows in sections.items():
            if not isinstance(rows, list):
                continue
            for card in rows:
                if isinstance(card, Mapping):
                    yield card, str(section_name)


def _card_map(deck: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for card, section in _iter_deck_cards(deck):
        key = _card_key(card)
        if not key:
            continue
        qty = _quantity(card)
        tags = _card_tags(card)
        marked = bool(card.get("markedForRemoval"))
        note = str(card.get("note") or "")
        existing = out.get(key)
        if existing:
            existing["quantity"] += qty
            existing["sections"][section] = existing["sections"].get(section, 0) + qty
            existing["tags"] = sorted(set(existing["tags"]) | set(tags))
            existing["markedForRemoval"] = existing["markedForRemoval"] or marked
            if not existing["note"] and note:
                existing["note"] = note
            continue
        out[key] = {
            "name": card.get("name") or "",
            "setCode": card.get("setCode") or "",
            "number": card.get("number") or "",
            "quantity": qty,
            "section": section,
            "sections": {section: qty},
            "tags": tags,
            "note": note,
            "markedForRemoval": marked,
        }
    for entry in out.values():
        entry["sectionNames"] = sorted(entry["sections"])
        entry["section"] = ", ".join(entry["sectionNames"])
    return out


def compare_decks(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    """Compare two deck objects by card identity, counts, and analysis.

    Besides quantity changes, the result tracks section moves, removal marks,
    tag edits, note edits, and same-name printing swaps so the History diff
    reflects the removal/replacement workflow rather than showing "no changes".
    """
    map_a = _card_map(a)
    map_b = _card_map(b)

    added_raw = [
        {**map_b[key], "key": key}
        for key in sorted(map_b)
        if key not in map_a
    ]
    removed_raw = [
        {**map_a[key], "key": key}
        for key in sorted(map_a)
        if key not in map_b
    ]

    # A same-name/different-UUID change is a printing swap, not an add+remove.
    added_by_name: dict[str, list[dict[str, Any]]] = {}
    for item in added_raw:
        name = _front_name(item.get("name"))
        if name:
            added_by_name.setdefault(name, []).append(item)
    consumed: set[str] = set()
    printing = []
    removed = []
    for item in removed_raw:
        bucket = added_by_name.get(_front_name(item.get("name"))) or []
        match = next((candidate for candidate in bucket if candidate["key"] not in consumed), None)
        if match is None:
            removed.append(item)
            continue
        consumed.add(match["key"])
        printing.append({
            "key": item["key"],
            "name": match["name"] or item["name"],
            "from": {
                "uuid": item["key"],
                "setCode": item.get("setCode", ""),
                "number": item.get("number", ""),
            },
            "to": {
                "uuid": match["key"],
                "setCode": match.get("setCode", ""),
                "number": match.get("number", ""),
            },
        })
    added = [item for item in added_raw if item["key"] not in consumed]

    changed = []
    moves = []
    marked = []
    retagged = []
    noted = []
    for key in sorted(set(map_a) & set(map_b)):
        before = map_a[key]
        after = map_b[key]
        if before["quantity"] != after["quantity"]:
            changed.append({
                "key": key,
                "name": after["name"],
                "from": before["quantity"],
                "to": after["quantity"],
            })
        if before["sectionNames"] != after["sectionNames"]:
            moves.append({
                "key": key,
                "name": after["name"],
                "from": before["section"],
                "to": after["section"],
            })
        if before["markedForRemoval"] != after["markedForRemoval"]:
            marked.append({
                "key": key,
                "name": after["name"],
                "from": before["markedForRemoval"],
                "to": after["markedForRemoval"],
            })
        if before["tags"] != after["tags"]:
            retagged.append({
                "key": key,
                "name": after["name"],
                "from": before["tags"],
                "to": after["tags"],
            })
        if before["note"] != after["note"]:
            noted.append({
                "key": key,
                "name": after["name"],
                "from": before["note"],
                "to": after["note"],
            })

    def audit(deck):
        brief = brief_from_deck(deck)
        return analyze_deck(
            deck,
            brief_caps=merge_caps(
                brief_role_caps(brief.get("notes")), brief_caps(brief)
            ),
            win_plans=brief.get("win_plans"),
        )

    audit_a = audit(a)
    audit_b = audit(b)
    role_names = set(audit_a.get("roles") or {}) | set(audit_b.get("roles") or {})
    role_delta = {
        role: {
            "a": (audit_a.get("roles", {}).get(role) or {}).get("count", 0),
            "b": (audit_b.get("roles", {}).get(role) or {}).get("count", 0),
        }
        for role in sorted(role_names)
    }

    def commander(deck):
        value = deck.get("commander")
        return value.get("name", "") if isinstance(value, Mapping) else ""

    return {
        "a": {
            "name": a.get("name", ""),
            "commander": commander(a),
            "total": audit_a["counts"]["total"],
            "health": audit_a["health"]["score"],
            "bracket": audit_a["bracket"]["estimate"],
            "averageMv": audit_a["curve"]["averageMv"],
        },
        "b": {
            "name": b.get("name", ""),
            "commander": commander(b),
            "total": audit_b["counts"]["total"],
            "health": audit_b["health"]["score"],
            "bracket": audit_b["bracket"]["estimate"],
            "averageMv": audit_b["curve"]["averageMv"],
        },
        "added": added,
        "removed": removed,
        "changed": changed,
        "moves": moves,
        "marked": marked,
        "retagged": retagged,
        "notes": noted,
        "printing": printing,
        "roles": role_delta,
        "summary": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "moved": len(moves),
            "marked": len(marked),
            "retagged": len(retagged),
            "notes": len(noted),
            "printing": len(printing),
        },
    }
