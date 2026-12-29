"""Structured Deck Brief for Deck Doctor.

The brief is intentionally small and actionable. It captures user intent that
the deterministic audit cannot infer (archetype, win plan, hard limits, cards to
keep or avoid) while keeping a free-form notes field for nuance.

Storage shape (saved on the deck as ``deckBrief``)
--------------------------------------------------
{
  "version": 1,
  "archetype": "aristocrats",
  "themes": ["sacrifice", "squirrels"],
  "win_plans": ["drain", "combat"],
  "constraints": {"Counterspell": 2, "Board Wipe": 2, "Tutor": 0},
  "must_keep": ["Blood Artist"],
  "avoid": ["Armageddon"],
  "notes": "free-form additional context"
}

``reviewNotes`` remains the canonical free-form notes field for backward
compatibility; ``deckBrief.notes`` mirrors it. A deck with only ``reviewNotes``
is migrated to an otherwise-empty brief when read. When a hand-edited deck has
both values and they disagree, the structured ``deckBrief.notes`` wins because
it is the field the brief editor writes; ``reviewNotes`` is the legacy mirror.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

BRIEF_VERSION = 1
BRIEF_CONSTRAINTS_VERSION = 2

WIN_PLANS = {
    "combat": "Combat damage",
    "commander_damage": "Commander damage",
    "combo": "Combo",
    "drain": "Drain / life loss",
    "mill": "Mill",
    "alt_win": "Alternate win condition",
    "other": "Other",
}

# The one commander question the deterministic audit cannot answer: what job
# does the commander do? It changes how much losing the commander matters.
COMMANDER_ROLES = {
    "engine": "Engine / repeatable value",
    "enabler": "Enabler / synergy payoff",
    "combo": "Combo piece",
    "wincon": "Win condition",
    "support": "Support / utility",
    "none": "Not central to the plan",
}
_COMMANDER_ROLE_BY_LABEL = {
    label.lower(): slug for slug, label in COMMANDER_ROLES.items()
}
_COMMANDER_ROLE_ALIASES = {
    "value": "engine",
    "card advantage": "engine",
    "draw engine": "engine",
    "payoff": "wincon",
    "win condition": "wincon",
    "wincon": "wincon",
    "combo": "combo",
    "combo piece": "combo",
    "combo enabler": "combo",
    "enabler": "enabler",
    "synergy": "enabler",
    "synergy payoff": "enabler",
    "utility": "support",
    "support": "support",
    "not central": "none",
    "irrelevant": "none",
}

# Human intent the profile needs. ``required`` fields gate the intent-complete
# state; optional fields improve accuracy but never block a measured profile.
INTENT_FIELDS = (
    {
        "key": "win_plans",
        "label": "Win plan",
        "required": True,
        "prompt": "How does the deck intend to win? Pick at least one plan.",
        "why": "The speed axis needs to know what 'online' means for this deck.",
    },
    {
        "key": "commander_role",
        "label": "Commander role",
        "required": True,
        "prompt": "What job does your commander do?",
        "why": "Resilience cannot tell whether losing the commander is fatal without this.",
    },
    {
        "key": "archetype",
        "label": "Archetype",
        "required": True,
        "prompt": "What archetype is the deck (e.g. aristocrats, control, combo)?",
        "why": "Labels the deck for cohort comparison. Current axis references are provisional bracket anchors, not archetype measurements.",
    },
    {
        "key": "plan_cards",
        "label": "Key plan cards",
        "required": False,
        "prompt": "Which cards actually execute the win plan? (optional)",
        "why": "List the engine/payoff cards that make the plan work, not only the final finishers.",
    },
)

_CONSTRAINT_ROLE_ORDER = (
    "Lands",
    "Ramp",
    "Fast Mana",
    "Card Draw",
    "Card Selection",
    "Targeted Removal",
    "Board Wipe",
    "Counterspell",
    "Tutor",
    "Protection",
    "Recursion",
    "Win Condition",
    "Extra Turns",
    "Mass Land Denial",
)
CONSTRAINT_ROLES = tuple(_CONSTRAINT_ROLE_ORDER)
_ROLE_BY_LOWER = {role.lower(): role for role in CONSTRAINT_ROLES}
_WIN_PLAN_BY_LABEL = {
    label.lower(): slug for slug, label in WIN_PLANS.items()
}


# --------------------------------------------------------------------------- #
# Brief parsing (free-form notes -> caps)
# --------------------------------------------------------------------------- #

# Conservative mapping from words that appear in a Deck Brief to role names.
# Longer phrases are matched first so "card draw" wins over "draw".
_BRIEF_ROLE_WORDS = {
    "counterspell": "Counterspell",
    "counter": "Counterspell",
    "board wipe": "Board Wipe",
    "boardwipe": "Board Wipe",
    "wipe": "Board Wipe",
    "targeted removal": "Targeted Removal",
    "spot removal": "Targeted Removal",
    "removal": "Targeted Removal",
    "tutor": "Tutor",
    "permanent fast mana": "Fast Mana",
    "fast mana": "Fast Mana",
    "mana rock": "Ramp",
    "ramp": "Ramp",
    # Plural only: "no land denial" must not be read as "no lands".
    "lands": "Lands",
    "card draw": "Card Draw",
    "draw": "Card Draw",
    "protection": "Protection",
    "recursion": "Recursion",
    "win condition": "Win Condition",
    "wincon": "Win Condition",
    "extra turn": "Extra Turns",
    "mass land denial": "Mass Land Denial",
    "land denial": "Mass Land Denial",
}

_BRIEF_ROLE_RE = re.compile(
    r"\b(?:" + "|".join(
        re.escape(word) for word in sorted(_BRIEF_ROLE_WORDS, key=len, reverse=True)
    ) + r")s?\b",
    re.IGNORECASE,
)
# A bare "2 counterspells" is only treated as a cap inside a sentence that
# looks like a Rule 0 / playgroup constraint, to avoid reading description
# ("the deck has two counterspells") as a limit.
_BRIEF_CAP_CONTEXT_RE = re.compile(
    r"rule\s*0|constrain|constraint|restrict|limit|maximum|\bmax\b|"
    r"at most|no more than|only|cap(?:ped)?|playgroup|"
    r"at least|minimum|or more|no fewer|\bwant(?:ed)?\b|\bneed(?:ed)?\b|"
    r"\brequire[sd]?\b",
    re.IGNORECASE,
)

# Constraint direction. A minimum ("at least 10 ramp", "5 wipes minimum")
# asks for *more*, so it must never be stored as a maximum cap.
_MIN_CUE_RE = re.compile(
    r"at\s+least|minimum|\bmin\b|or\s+more|no\s+fewer(?:\s+than)?|"
    r"\bwant(?:ed)?\b|\bneed(?:ed)?\b|\brequire[sd]?\b",
    re.IGNORECASE,
)
_MAX_CUE_RE = re.compile(
    r"\bmax(?:imum)?\b|at\s+most|no\s+more\s+than|up\s+to|only|"
    r"\bcap(?:ped)?\b|\blimit(?:ed)?(?:\s+to)?\b|\bexactly\b",
    re.IGNORECASE,
)


def _brief_cap_direction(sentence: str, start: int, end: int) -> str | None:
    """Return ``"min"``/``"max"`` for the constraint a number belongs to.

    Directional words before the number win by proximity; a trailing word
    ("5 wipes minimum") is honoured only inside the same clause so a comma-
    separated "2 wipes, at least 10 ramp" does not flip the first constraint.
    """
    before = sentence[:start]
    cues: list[tuple[int, str]] = []
    for match in _MIN_CUE_RE.finditer(before):
        cues.append((match.start(), "min"))
    for match in _MAX_CUE_RE.finditer(before):
        cues.append((match.start(), "max"))
    if cues:
        return max(cues, key=lambda item: item[0])[1]
    suffix = re.split(r"[,;.!?]", sentence[end:], maxsplit=1)[0][:40]
    if _MIN_CUE_RE.search(suffix):
        return "min"
    if _MAX_CUE_RE.search(suffix):
        return "max"
    return None


def _brief_role(phrase: str) -> str | None:
    lowered = phrase.lower().strip()
    if lowered in _BRIEF_ROLE_WORDS:
        return _BRIEF_ROLE_WORDS[lowered]
    if lowered.endswith("s"):
        return _BRIEF_ROLE_WORDS.get(lowered[:-1])
    return None


def _brief_role_in(text: str) -> str | None:
    match = _BRIEF_ROLE_RE.search(text)
    return _brief_role(match.group(0)) if match else None


def brief_role_caps(brief: str | None) -> dict[str, int]:
    """Extract explicit maximum role counts from free-form notes.

    Returns ``{role: max_count}`` for sentences that look like constraints.
    This is intentionally conservative: it understands patterns such as
    "Rule 0: max 2 board wipes", "no more than 2 counterspells", "no tutors",
    and "2 boardwipes" inside a Rule 0 / playgroup clause. Minimums and desires
    ("at least 10 ramp", "I want 20 lands", "5 wipes minimum") are ignored:
    they ask for more cards, not fewer.
    """
    text = str(brief or "")
    if not text.strip():
        return {}
    caps: dict[str, int] = {}
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text):
        if not _BRIEF_CAP_CONTEXT_RE.search(sentence):
            continue
        for match in re.finditer(
            r"\bno\s+" + _BRIEF_ROLE_RE.pattern, sentence, re.IGNORECASE
        ):
            role = _brief_role_in(match.group(0))
            if role:
                caps[role] = 0
        for match in re.finditer(
            r"\b(\d{1,3})\b\s+" + _BRIEF_ROLE_RE.pattern, sentence, re.IGNORECASE
        ):
            role = _brief_role_in(match.group(0))
            if not role:
                continue
            if _brief_cap_direction(sentence, match.start(1), match.end(1)) == "min":
                continue
            # Clamp like normalize_constraints: a "max 100 lands" typo must not
            # be read as 0, and a cap is never meaningful above 99.
            count = max(0, min(int(match.group(1)), 99))
            caps[role] = min(caps.get(role, count), count)
    return caps


# --------------------------------------------------------------------------- #
# Normalisation and storage helpers
# --------------------------------------------------------------------------- #

def _dedupe_list(parts: Iterable[Any], *, max_items: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        text = str(part or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text[:120])
        if len(out) >= max_items:
            break
    return out


def _string_list(value: Any, *, max_items: int = 100) -> list[str]:
    if isinstance(value, str):
        parts: Iterable[Any] = re.split(r"[,;\n]+", value)
    elif isinstance(value, (list, tuple, set)):
        parts = value
    else:
        return []
    return _dedupe_list(parts, max_items=max_items)


def _card_list(value: Any, *, max_items: int = 100) -> list[str]:
    """Card names may contain commas; only split on semicolons or newlines."""
    if isinstance(value, str):
        parts: Iterable[Any] = re.split(r"[;\n]+", value)
    elif isinstance(value, (list, tuple, set)):
        parts = value
    else:
        return []
    return _dedupe_list(parts, max_items=max_items)


def normalize_win_plans(value: Any) -> list[str]:
    out: list[str] = []
    for item in _string_list(value, max_items=len(WIN_PLANS)):
        slug = re.sub(r"[\s-]+", "_", item.strip().lower())
        slug = _WIN_PLAN_BY_LABEL.get(item.strip().lower(), slug)
        if slug in WIN_PLANS and slug not in out:
            out.append(slug)
    return out


def normalize_commander_role(value: Any) -> str:
    """Return a known commander-role slug, or ``""`` when unanswered."""
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    slug = re.sub(r"[\s-]+", "_", raw)
    slug = _COMMANDER_ROLE_BY_LABEL.get(raw, _COMMANDER_ROLE_ALIASES.get(raw, slug))
    return slug if slug in COMMANDER_ROLES else ""


def _role_name(raw: Any) -> str | None:
    lowered = str(raw or "").strip().lower()
    role = _ROLE_BY_LOWER.get(lowered)
    if not role and lowered.endswith("s"):
        role = _ROLE_BY_LOWER.get(lowered[:-1])
    return role


def normalize_constraints(value: Any) -> dict[str, int]:
    if not isinstance(value, Mapping):
        return {}
    out: dict[str, int] = {}
    for raw_role, raw_count in value.items():
        role = _role_name(raw_role)
        if not role:
            continue
        if raw_count is None or raw_count == "":
            continue
        try:
            count = int(raw_count)
        except (TypeError, ValueError):
            continue
        out[role] = max(0, min(count, 99))
    return {role: out[role] for role in CONSTRAINT_ROLES if role in out}


def normalize_brief(value: Any, *, notes: str | None = None) -> dict[str, Any]:
    """Return a complete, validated v1 brief."""
    data = dict(value) if isinstance(value, Mapping) else {}
    if notes is None:
        notes = data.get("notes") or ""
    try:
        version = int(data.get("version") or BRIEF_VERSION)
    except (TypeError, ValueError):
        version = BRIEF_VERSION
    if version < 1:
        version = BRIEF_VERSION
    return {
        "version": version,
        "archetype": str(data.get("archetype") or "").strip()[:80],
        "themes": _string_list(data.get("themes"), max_items=12),
        "win_plans": normalize_win_plans(data.get("win_plans")),
        "commander_role": normalize_commander_role(data.get("commander_role")),
        "plan_cards": _card_list(data.get("plan_cards"), max_items=30),
        "constraints": normalize_constraints(data.get("constraints")),
        "must_keep": _card_list(data.get("must_keep"), max_items=100),
        "avoid": _card_list(data.get("avoid"), max_items=100),
        "notes": str(notes or "").strip()[:4000],
    }


def brief_from_deck(deck: Mapping[str, Any]) -> dict[str, Any]:
    """Load a deck's brief, migrating a legacy ``reviewNotes`` value."""
    raw = deck.get("deckBrief") if isinstance(deck, Mapping) else None
    review_notes = str(deck.get("reviewNotes") or "") if isinstance(deck, Mapping) else ""
    raw_notes = str(raw.get("notes") or "") if isinstance(raw, Mapping) else ""
    # The structured brief is the field the editor writes; reviewNotes is its
    # legacy mirror. Prefer the structured value when a hand-edited deck has
    # both but they disagree.
    notes = raw_notes or review_notes
    if isinstance(raw, Mapping):
        return normalize_brief(raw, notes=notes)
    return normalize_brief({}, notes=notes)


def brief_to_deck(deck: dict, value: Any) -> dict[str, Any]:
    """Write a normalised brief onto a deck, keeping ``reviewNotes`` in sync."""
    brief = normalize_brief(value)
    deck["deckBrief"] = brief
    notes = brief.get("notes") or ""
    if notes:
        deck["reviewNotes"] = notes
    else:
        deck.pop("reviewNotes", None)
    return brief


def brief_is_empty(brief: Mapping[str, Any] | None) -> bool:
    if not isinstance(brief, Mapping):
        return True
    return not any(
        brief.get(key)
        for key in (
            "archetype", "themes", "win_plans", "commander_role",
            "plan_cards", "constraints", "must_keep", "avoid", "notes",
        )
    )


def brief_fingerprint(value: Any) -> dict[str, Any]:
    """Canonical brief shape for deck fingerprints."""
    brief = normalize_brief(value)
    return {
        "version": brief["version"],
        "archetype": brief["archetype"],
        "themes": sorted(tag.lower() for tag in brief["themes"]),
        "win_plans": sorted(brief["win_plans"]),
        "commander_role": brief["commander_role"],
        "plan_cards": sorted(name.lower() for name in brief["plan_cards"]),
        "constraints": dict(brief["constraints"]),
        "must_keep": sorted(name.lower() for name in brief["must_keep"]),
        "avoid": sorted(name.lower() for name in brief["avoid"]),
        "notes": brief["notes"],
    }


def merge_caps(*sources: Mapping[str, int] | None) -> dict[str, int]:
    """Merge cap maps, taking the tightest explicit maximum for each role."""
    out: dict[str, int] = {}
    for source in sources:
        if not isinstance(source, Mapping):
            continue
        for raw_role, raw_count in source.items():
            role = _role_name(raw_role)
            if not role:
                continue
            try:
                count = max(0, int(raw_count))
            except (TypeError, ValueError):
                continue
            out[role] = min(out.get(role, count), count)
    return {role: out[role] for role in CONSTRAINT_ROLES if role in out}


def brief_caps(brief: Mapping[str, Any] | None) -> dict[str, int]:
    if not isinstance(brief, Mapping):
        return {}
    return normalize_constraints(brief.get("constraints"))


def declared_win_plan_credit(brief: Mapping[str, Any] | None) -> bool:
    """True when the user named a plan the heuristic cannot verify directly."""
    if not isinstance(brief, Mapping):
        return False
    plans = normalize_win_plans(brief.get("win_plans"))
    return bool(plans) and "alt_win" not in plans


def suppressed_roles(brief: Mapping[str, Any] | None) -> set[str]:
    return {"Win Condition"} if declared_win_plan_credit(brief) else set()


def brief_retrieval_text(brief: Mapping[str, Any] | None) -> str:
    """Compact intent text for embedding queries."""
    if not isinstance(brief, Mapping):
        return ""
    parts: list[str] = []
    if brief.get("archetype"):
        parts.append(str(brief["archetype"]))
    if brief.get("themes"):
        parts.append("themes: " + ", ".join(str(tag) for tag in brief["themes"]))
    plans = normalize_win_plans(brief.get("win_plans"))
    if plans:
        parts.append("win plan: " + ", ".join(WIN_PLANS[slug] for slug in plans))
    role = normalize_commander_role(brief.get("commander_role"))
    if role:
        parts.append("commander role: " + COMMANDER_ROLES[role])
    plan_cards = brief.get("plan_cards") or []
    if plan_cards:
        parts.append("key plan cards: " + ", ".join(str(name) for name in plan_cards))
    for role, count in brief_caps(brief).items():
        parts.append(f"max {role} {count}")
    return " ".join(parts)


def brief_prompt_payload(
    brief: Mapping[str, Any] | None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Structured brief for the LLM/verifier payloads."""
    data = normalize_brief(brief, notes=notes)
    return {
        "archetype": data["archetype"],
        "themes": data["themes"],
        "win_plans": [
            {"id": slug, "label": WIN_PLANS[slug]}
            for slug in data["win_plans"]
        ],
        "commander_role": (
            {"id": data["commander_role"], "label": COMMANDER_ROLES[data["commander_role"]]}
            if data["commander_role"] else None
        ),
        "plan_cards": data["plan_cards"],
        "constraints": data["constraints"],
        "must_keep": data["must_keep"],
        "avoid": data["avoid"],
        "notes": data["notes"],
    }


def intent_status(brief: Mapping[str, Any] | None) -> dict[str, Any]:
    """Guardrail report: which human intent fields are present or missing.

    The profile never invents intent. This report is the explicit contract the
    UI shows: ``required`` fields block a complete profile, ``optional`` fields
    only improve accuracy.
    """
    data = normalize_brief(brief)
    fields = []
    missing: list[str] = []
    for definition in INTENT_FIELDS:
        key = definition["key"]
        value = data.get(key)
        answered = bool(value)
        status = "ok" if answered else (
            "missing" if definition["required"] else "optional"
        )
        if definition["required"] and not answered:
            missing.append(key)
        fields.append({
            "key": key,
            "label": definition["label"],
            "prompt": definition["prompt"],
            "why": definition["why"],
            "required": definition["required"],
            "answered": answered,
            "status": status,
        })
    required_total = sum(1 for item in fields if item["required"])
    required_answered = sum(
        1 for item in fields if item["required"] and item["answered"]
    )
    return {
        "fields": fields,
        "missing": missing,
        "complete": not missing,
        "requiredTotal": required_total,
        "requiredAnswered": required_answered,
        "optionalAnswered": sum(
            1 for item in fields if not item["required"] and item["answered"]
        ),
    }
