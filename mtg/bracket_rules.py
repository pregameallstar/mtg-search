"""Commander bracket rules, Game Changer categories, and curated card lists.

Snapshot of the official Commander Format Panel update published December 14,
2026:
https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026

Keep the thresholds, bracket names, and curated lists here so the estimator
and the rest of the application can be updated without touching the analysis
pipeline. Output is advisory, never an official ruling.

Game Changer status is authoritative from the curated list below. The local
MTGJSON database can lag behind a Wizards announcement, so a known card in the
current list counts even when its DB flag is stale, and a card removed from the
list does not count even while the DB still flags it. Unknown cards fall back
to the DB flag so future additions are not silently lost between snapshots.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

BRACKET_UPDATE = "2026-12-14"
BRACKET_SOURCE_URL = (
    "https://magic.wizards.com/en/news/announcements/"
    "commander-brackets-beta-update-december-14-2026"
)

BRACKET_NAMES = {
    1: "Exhibition",
    2: "Battlecruiser",
    3: "Clash",
    4: "High-Power",
    5: "Unlimited",
}

BRACKET_DESCRIPTIONS = {
    1: "Theme-first, flexible rules, around nine turns of setup before losing.",
    2: "Traditional Battlecruiser Commander with a focused plan and around eight turns of setup.",
    3: "Tuned Clash decks with more disruption and consistency and around seven turns of setup.",
    4: "Explosive, well-tuned High-Power decks with around five turns of setup.",
    5: "Unlimited: the strongest decks, including cEDH but not limited to it. No restrictions.",
}

# Game Changers are sorted into five categories. Each card appears in one
# primary category, matching the official December 14, 2026 breakdown.
GAME_CHANGER_CATEGORY_ORDER = (
    "Disruption",
    "Tutors",
    "Resource Advantage",
    "Permanent Fast Mana",
    "Combo Pieces",
)

GAME_CHANGER_CATEGORIES: dict[str, frozenset[str]] = {
    "Disruption": frozenset({
        "Aura Shards",
        "Braids, Cabal Minion",
        "Cyclonic Rift",
        "Drannith Magistrate",
        "Farewell",
        "Fierce Guardianship",
        "Force of Will",
        "Glacial Chasm",
        "Grand Arbiter Augustin IV",
        "Humility",
        "Narset, Parter of Veils",
        "Notion Thief",
        "Opposition Agent",
        "Orcish Bowmasters",
        "Teferi's Protection",
        "Tergrid, God of Fright",
        "The Tabernacle at Pendrell Vale",
    }),
    "Tutors": frozenset({
        "Crop Rotation",
        "Demonic Consultation",
        "Demonic Tutor",
        "Enlightened Tutor",
        "Entomb",
        "Gamble",
        "Gifts Ungiven",
        "Imperial Seal",
        "Intuition",
        "Mystical Tutor",
        "Natural Order",
        "Survival of the Fittest",
        "Tainted Pact",
        "Vampiric Tutor",
        "Worldly Tutor",
    }),
    "Resource Advantage": frozenset({
        "Bolas's Citadel",
        "Field of the Dead",
        "Griselbrand",
        "Jeska's Will",
        "Mana Drain",
        "Necropotence",
        "Rhystic Study",
        "Seedborn Muse",
        "Smothering Tithe",
        "Sylvan Primordial",
        "The One Ring",
    }),
    "Permanent Fast Mana": frozenset({
        "Ancient Tomb",
        "Chrome Mox",
        "Gaea's Cradle",
        "Gemstone Caverns",
        "Grim Monolith",
        "Lion's Eye Diamond",
        "Mana Vault",
        "Mishra's Workshop",
        "Mox Amber",
        "Mox Diamond",
        "Mox Opal",
        "Serra's Sanctum",
    }),
    "Combo Pieces": frozenset({
        "Ad Nauseam",
        "Displacer Kitten",
        "Thassa's Oracle",
        "Underworld Breach",
    }),
}

# A few cards fit more than one category. The official breakdown lists each
# card under its primary category but calls out these overlaps; Tainted Pact is
# both a tutor and a combo piece.
GAME_CHANGER_ADDITIONAL_CATEGORIES: dict[str, tuple[str, ...]] = {
    "Tainted Pact": ("Combo Pieces",),
}

GAME_CHANGER_NAMES = frozenset().union(*GAME_CHANGER_CATEGORIES.values())
PERMANENT_FAST_MANA_GAME_CHANGERS = GAME_CHANGER_CATEGORIES["Permanent Fast Mana"]
# Descriptive alias used by callers that talk about the category.
PERMANENT_FAST_MANA_NAMES = PERMANENT_FAST_MANA_GAME_CHANGERS

# Cards removed from the Game Changers list in the December 14, 2026 update.
# Explicitly excluding them keeps a stale DB flag from over-counting.
REMOVED_GAME_CHANGERS = frozenset({
    "Biorhythm",
    "Coalition Victory",
    "Consecrated Sphinx",
    "Panoptic Mirror",
})

# Cards conventionally treated as fast mana for role classification. This is
# broader than the official Permanent Fast Mana *Game Changer* category:
# Sol Ring is fast mana but is explicitly not a Game Changer and is not capped
# by the brackets. Extend deliberately rather than parsing "net mana".
FAST_MANA_NAMES = frozenset({
    "Ancient Tomb",
    "Chrome Mox",
    "Gemstone Caverns",
    "Grim Monolith",
    "Gaea's Cradle",
    "Jeweled Lotus",
    "Lion's Eye Diamond",
    "Mana Crypt",
    "Mana Vault",
    "Mishra's Workshop",
    "Mox Amber",
    "Mox Diamond",
    "Mox Emerald",
    "Mox Jet",
    "Mox Opal",
    "Mox Pearl",
    "Mox Ruby",
    "Mox Sapphire",
    "Serra's Sanctum",
    "Sol Ring",
})

# Official bracket barometers. ``max_extra_turns`` is the practical rule-of-
# thumb cap on extra-turn cards (more than one is intent to take multiple
# extra turns). ``max_fast_mana`` is kept as a backwards-compatible alias for
# the Permanent Fast Mana Game Changer cap.
BRACKET_RULES = {
    1: {
        "name": "Exhibition",
        "max_game_changers": 0,
        "max_permanent_fast_mana": 0,
        "max_mass_land_denial": 0,
        "max_extra_turns": 1,
        "max_two_card_combos": 0,
        "max_tutors": 0,
        "max_fast_mana": 0,
    },
    2: {
        "name": "Battlecruiser",
        "max_game_changers": 0,
        "max_permanent_fast_mana": 0,
        "max_mass_land_denial": 0,
        "max_extra_turns": 1,
        "max_two_card_combos": 0,
        "max_tutors": 3,
        "max_fast_mana": 0,
    },
    3: {
        "name": "Clash",
        "max_game_changers": 3,
        "max_permanent_fast_mana": 0,
        "max_mass_land_denial": 0,
        "max_extra_turns": 1,
        "max_two_card_combos": 0,
        "max_tutors": 5,
        "max_fast_mana": 0,
    },
    4: {
        "name": "High-Power",
        "max_game_changers": 6,
        "max_permanent_fast_mana": 3,
        "max_mass_land_denial": 0,
        "max_extra_turns": 99,
        "max_two_card_combos": 99,
        "max_tutors": 99,
        "max_fast_mana": 3,
    },
    5: {
        "name": "Unlimited",
        "max_game_changers": 99,
        "max_permanent_fast_mana": 99,
        "max_mass_land_denial": 99,
        "max_extra_turns": 99,
        "max_two_card_combos": 99,
        "max_tutors": 99,
        "max_fast_mana": 99,
    },
}


def _front_name(value: Any) -> str:
    return str(value or "").split(" // ", 1)[0].strip().lower()


_GAME_CHANGER_BY_KEY: dict[str, str] = {
    _front_name(name): name for name in GAME_CHANGER_NAMES
}
_CATEGORY_BY_KEY: dict[str, str] = {
    _front_name(name): category
    for category, names in GAME_CHANGER_CATEGORIES.items()
    for name in names
}
_REMOVED_BY_KEY: dict[str, str] = {
    _front_name(name): name for name in REMOVED_GAME_CHANGERS
}


def _card_name(card_or_name: Any) -> str:
    if isinstance(card_or_name, Mapping):
        return str(
            card_or_name.get("name") or card_or_name.get("fullName") or ""
        )
    return str(card_or_name or "")


def _db_flag(card_or_name: Any) -> bool:
    if not isinstance(card_or_name, Mapping):
        return False
    raw = card_or_name.get("isGameChanger")
    if isinstance(raw, str):
        return raw.strip().lower() in ("1", "true", "yes")
    return bool(raw)


def _policy_snapshot() -> dict[str, Any]:
    # Imported lazily so bracket_rules can be imported first without a cycle.
    from mtg.card_policy import active_snapshot
    return active_snapshot()


def is_game_changer(card_or_name: Any) -> bool:
    """Return current Game Changer status for a card mapping or card name."""
    key = _front_name(_card_name(card_or_name))
    if not key:
        return False
    snapshot = _policy_snapshot()
    if key in snapshot["names_by_key"]:
        return True
    if snapshot["authoritative"]:
        # A saved administrator policy is authoritative: a card not in the
        # current list is not a Game Changer even if its DB flag is stale.
        return False
    if key in _REMOVED_BY_KEY:
        return False
    # Unknown card: fall back to the database flag for forward compatibility.
    return _db_flag(card_or_name)


def game_changer_category(card_or_name: Any) -> str | None:
    """Return the primary Game Changer category, or None for non-Game Changers."""
    key = _front_name(_card_name(card_or_name))
    if not key:
        return None
    snapshot = _policy_snapshot()
    if key in snapshot["primary_by_key"]:
        return snapshot["primary_by_key"][key]
    return None


def game_changer_categories(card_or_name: Any) -> tuple[str, ...]:
    """Return every Game Changer category a card belongs to, primary first."""
    key = _front_name(_card_name(card_or_name))
    if not key:
        return ()
    snapshot = _policy_snapshot()
    return tuple(snapshot["categories_by_key"].get(key, ()))


def game_changer_category_names(category: str) -> tuple[str, ...]:
    """Return the current Game Changer names in a category, including overlaps."""
    wanted = str(category or "").strip().lower()
    if not wanted:
        return ()
    snapshot = _policy_snapshot()
    for name, names in snapshot["categories"].items():
        if name.lower() == wanted:
            return tuple(sorted(names))
    return ()


def game_changer_category_order() -> tuple[str, ...]:
    """Return the active category order (includes administrator additions)."""
    return tuple(_policy_snapshot()["order"])


def active_game_changer_names() -> frozenset[str]:
    """Return the active Game Changer card names."""
    snapshot = _policy_snapshot()
    return frozenset(snapshot["names_by_key"].values())


def game_changer_policy_authoritative() -> bool:
    """True when a saved administrator policy overrides the built-in list."""
    return bool(_policy_snapshot()["authoritative"])


def permanent_fast_mana_names() -> frozenset[str]:
    """Return the active Permanent Fast Mana Game Changers."""
    return frozenset(_policy_snapshot()["permanent_fast_mana"])


def bracket_name(value: Any) -> str:
    """Return the official name for a bracket number (or itself if unknown)."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return ""
    return BRACKET_NAMES.get(number, "")


def extra_turns_from_card(card: Mapping[str, Any]) -> int:
    """Best-effort count of additional turns a card can grant.

    Used for the "do you intend to take more than one additional turn?"
    heuristic. A card like Time Stretch says "take two extra turns", so it
    counts as more than one even though it is a single card.
    """
    if not isinstance(card, Mapping):
        return 0
    text = str(card.get("text") or card.get("oracle_text") or "").lower()
    if not text:
        return 0
    words = {
        "one": 1, "a": 1, "an": 1,
        "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
        "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    }
    match = re.search(
        r"take\s+(a|an|one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+"
        r"(?:extra|additional)\s+turns?",
        text,
    )
    if match:
        token = match.group(1)
        return words.get(token, int(token) if token.isdigit() else 1)
    if re.search(r"(?:extra|additional)\s+turn", text):
        return 1
    return 0
