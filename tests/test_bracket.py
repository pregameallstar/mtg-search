"""Bracket and salt estimator tests."""

from __future__ import annotations

from mtg.bracket import estimate_bracket


def card(name, text="", type_line="Artifact", types="Artifact", **over):
    base = {
        "name": name,
        "text": text,
        "type": type_line,
        "types": types,
        "manaValue": 2,
        "edhrecSaltiness": None,
        "isGameChanger": 0,
    }
    base.update(over)
    return base


def test_no_signals_is_low_bracket_with_medium_confidence():
    result = estimate_bracket([card("Plain Rock")])
    assert result["estimate"] <= 2
    assert result["confidence"] == "medium"
    assert any("Combo data unavailable" in note for note in result["notes"])


def test_game_changers_raise_bracket():
    cards = [card(f"GC {i}", isGameChanger=1) for i in range(4)]
    result = estimate_bracket(cards)
    assert result["estimate"] >= 4
    assert result["signals"][0]["count"] == 4


def test_mass_land_denial_raises_bracket():
    result = estimate_bracket([card("Armageddon", "Destroy all lands.", "Sorcery", "Sorcery")])
    assert result["estimate"] >= 4
    assert result["signals"][1]["count"] == 1


def test_extra_turns_and_tutors_raise_bracket():
    cards = [
        card("Time Warp", "Take an extra turn after this one.", "Sorcery", "Sorcery"),
        card("Time Stretch", "Take two extra turns after this one.", "Sorcery", "Sorcery"),
        card("Tutor 1", "Search your library for a card, put it into your hand.", "Sorcery", "Sorcery"),
        card("Tutor 2", "Search your library for a card, put it into your hand.", "Sorcery", "Sorcery"),
        card("Tutor 3", "Search your library for a card, put it into your hand.", "Sorcery", "Sorcery"),
        card("Tutor 4", "Search your library for a card, put it into your hand.", "Sorcery", "Sorcery"),
        card("Tutor 5", "Search your library for a card, put it into your hand.", "Sorcery", "Sorcery"),
    ]
    result = estimate_bracket(cards)
    assert result["estimate"] >= 4
    assert result["signals"][2]["count"] == 2
    assert result["signals"][3]["count"] == 5


def test_fast_mana_raises_bracket():
    cards = [card(name) for name in ("Sol Ring", "Mana Crypt", "Mana Vault", "Chrome Mox", "Mox Diamond", "Grim Monolith")]
    result = estimate_bracket(cards)
    assert result["estimate"] == 5
    assert result["signals"][4]["count"] == 6


def test_combo_count_raises_and_increases_confidence():
    result = estimate_bracket([card("Piece")], combo_count=3)
    assert result["estimate"] == 5
    assert result["confidence"] == "high"
    assert not any("Combo data unavailable" in note for note in result["notes"])


def test_salt_reported_without_forcing_bracket():
    result = estimate_bracket([
        card("Salty", edhrecSaltiness=2.7),
        card("Mild", edhrecSaltiness=0.2),
    ])
    assert result["salt"]["average"] == 1.45
    assert result["salt"]["score"] == 36
    assert result["signals"][-1]["top"][0]["name"] == "Salty"


def test_target_fit_over_and_within():
    over = estimate_bracket(
        [card("GC", isGameChanger=1)], target_bracket=2
    )["target_fit"]
    assert over["target"] == 2
    assert over["status"] == "over"

    within = estimate_bracket([card("Plain Rock")], target_bracket=2)["target_fit"]
    assert within["status"] in ("within", "below")


def test_empty_deck_is_safe():
    result = estimate_bracket([])
    assert result["estimate"] in range(1, 6)
    assert result["signals"][0]["count"] == 0


# --------------------------------------------------------------------------- #
# QA deep-dive regressions (R-3, R-13)
# --------------------------------------------------------------------------- #

def test_high_curve_does_not_override_combo_escalation():
    cards = [
        card(f"Expensive {i}", manaValue=6.11) for i in range(5)
    ]
    result = estimate_bracket(cards, combo_count=3)
    assert result["averageManaValue"] >= 4.0
    assert result["estimate"] == 5
    assert result["range"] == [4, 5]


def test_high_curve_does_not_override_extra_turn_and_tutor_escalation():
    cards = [
        card(f"Expensive {i}", manaValue=6.11) for i in range(5)
    ] + [
        card("Time Warp", "Take an extra turn after this one.", "Sorcery", "Sorcery"),
        card("Time Stretch", "Take two extra turns after this one.", "Sorcery", "Sorcery"),
        card("Time Spiral", "Take an extra turn after this one.", "Sorcery", "Sorcery"),
    ] + [
        card(f"Tutor {i}", "Search your library for a card, put it into your hand.",
             "Sorcery", "Sorcery")
        for i in range(5)
    ]
    result = estimate_bracket(cards)
    assert result["estimate"] >= 4


def test_salt_score_is_clamped_to_100():
    result = estimate_bracket([card("Very Salty", edhrecSaltiness=4.5)])
    assert result["salt"]["score"] == 100


# --------------------------------------------------------------------------- #
# December 14, 2026 bracket update
# --------------------------------------------------------------------------- #

def test_bracket_names_match_december_2026_update():
    from mtg.bracket_rules import BRACKET_NAMES

    assert BRACKET_NAMES == {
        1: "Exhibition",
        2: "Battlecruiser",
        3: "Clash",
        4: "High-Power",
        5: "Unlimited",
    }
    assert estimate_bracket([card("Plain Rock")])["name"] in (
        "Exhibition", "Battlecruiser", "Clash",
    )


def test_game_changer_categories_and_curated_overrides():
    from mtg.bracket_rules import (
        GAME_CHANGER_CATEGORIES,
        GAME_CHANGER_NAMES,
        PERMANENT_FAST_MANA_GAME_CHANGERS,
        game_changer_categories,
        game_changer_category,
        game_changer_category_names,
        is_game_changer,
    )

    assert len(GAME_CHANGER_NAMES) == 59
    assert "Gemstone Caverns" in PERMANENT_FAST_MANA_GAME_CHANGERS
    assert "Mox Opal" in PERMANENT_FAST_MANA_GAME_CHANGERS
    assert "Sol Ring" not in GAME_CHANGER_NAMES
    assert "Entomb" in GAME_CHANGER_NAMES
    assert "Griselbrand" in GAME_CHANGER_NAMES
    assert "Sylvan Primordial" in GAME_CHANGER_NAMES
    assert "Demonic Consultation" in GAME_CHANGER_NAMES
    assert "Tainted Pact" in GAME_CHANGER_NAMES
    assert "Displacer Kitten" in GAME_CHANGER_NAMES
    assert "Mana Drain" in GAME_CHANGER_NAMES
    assert "Mox Amber" in GAME_CHANGER_NAMES
    # Removed cards stay off even if a stale DB row still flags them.
    for removed in ("Biorhythm", "Coalition Victory", "Consecrated Sphinx", "Panoptic Mirror"):
        assert removed not in GAME_CHANGER_NAMES
        assert not is_game_changer({"name": removed, "isGameChanger": 1})
    # New additions count even if the local DB flag is stale.
    assert is_game_changer({"name": "Entomb", "isGameChanger": 0})
    assert game_changer_category("Entomb") == "Tutors"
    assert game_changer_categories("Tainted Pact") == ("Tutors", "Combo Pieces")
    assert game_changer_category("Tergrid, God of Fright // Tergrid's Lantern") == "Disruption"
    assert game_changer_category({"name": "Ancient Tomb"}) == "Permanent Fast Mana"
    assert set(GAME_CHANGER_CATEGORIES) == {
        "Disruption", "Tutors", "Resource Advantage",
        "Permanent Fast Mana", "Combo Pieces",
    }

    # Category lookup helpers include overlaps and accept case variants.
    assert "Tainted Pact" in game_changer_category_names("Tutors")
    assert "Tainted Pact" in game_changer_category_names("combo pieces")
    assert "Ancient Tomb" in game_changer_category_names("permanent fast mana")
    assert set(game_changer_category_names("Combo Pieces")) == {
        "Ad Nauseam", "Displacer Kitten", "Thassa's Oracle",
        "Underworld Breach", "Tainted Pact",
    }


def test_tainted_pact_appears_in_both_categories():
    result = estimate_bracket([card("Tainted Pact")])
    assert result["estimate"] == 3
    assert result["gameChangerCategories"]["Tutors"] == ["Tainted Pact"]
    assert result["gameChangerCategories"]["Combo Pieces"] == ["Tainted Pact"]


def test_permanent_fast_mana_restrictions_and_sol_ring_exemption():
    # Sol Ring is fast mana but explicitly not Permanent Fast Mana.
    sol = estimate_bracket([card("Sol Ring")], target_bracket=3)
    pfm = next(s for s in sol["signals"] if s["key"] == "permanent_fast_mana")
    assert sol["estimate"] <= 3
    assert pfm["count"] == 0
    assert sol["target_fit"]["status"] != "over"

    # Ancient Tomb is a Permanent Fast Mana Game Changer -> Bracket 4+.
    tomb = estimate_bracket([card("Ancient Tomb")], target_bracket=3)
    assert tomb["estimate"] >= 4
    pfm = next(s for s in tomb["signals"] if s["key"] == "permanent_fast_mana")
    assert pfm["count"] == 1
    assert any(item["key"] == "permanent_fast_mana" for item in tomb["target_fit"]["over"])


def test_bracket_4_game_changer_and_fast_mana_caps():
    three_pfm = [card(n) for n in ("Ancient Tomb", "Chrome Mox", "Mox Opal")]
    plus_three = three_pfm + [
        card("Rhystic Study"), card("Cyclonic Rift"), card("Smothering Tithe"),
    ]
    at_b4 = estimate_bracket(plus_three, target_bracket=4)
    assert at_b4["estimate"] == 4
    assert at_b4["target_fit"]["status"] == "within"

    four_pfm = three_pfm + [card("Mox Diamond")]
    over_pfm = estimate_bracket(four_pfm, target_bracket=4)
    assert over_pfm["estimate"] == 5
    assert any(item["key"] == "permanent_fast_mana" for item in over_pfm["target_fit"]["over"])

    seven_gc = plus_three + [card("The One Ring")]
    over_gc = estimate_bracket(seven_gc, target_bracket=4)
    assert over_gc["estimate"] == 5
    assert any(item["key"] == "game_changers" for item in over_gc["target_fit"]["over"])


def test_mass_land_denial_is_unlimited_only():
    result = estimate_bracket(
        [card("Armageddon", "Destroy all lands.", "Sorcery", "Sorcery")],
        target_bracket=4,
    )
    assert result["estimate"] == 5
    assert any(item["key"] == "mass_land_denial" for item in result["target_fit"]["over"])


def test_extra_turn_intent_heuristic():
    from mtg.bracket_rules import extra_turns_from_card

    warp = card("Time Warp", "Take an extra turn after this one.", "Sorcery", "Sorcery")
    stretch = card("Time Stretch", "Take two extra turns after this one.", "Sorcery", "Sorcery")
    assert extra_turns_from_card(warp) == 1
    assert extra_turns_from_card(stretch) == 2

    single = estimate_bracket([warp], target_bracket=3)
    assert single["estimate"] <= 3
    assert single["extraTurnIntent"] is False
    assert single["target_fit"]["status"] != "over"

    multiple_cards = estimate_bracket(
        [warp, card("Time Spiral", "Take an extra turn after this one.", "Sorcery", "Sorcery")],
        target_bracket=3,
    )
    assert multiple_cards["estimate"] >= 4
    assert multiple_cards["extraTurnIntent"] is True
    assert any(item["key"] == "extra_turns" for item in multiple_cards["target_fit"]["over"])

    single_stretch = estimate_bracket([stretch], target_bracket=3)
    assert single_stretch["estimate"] >= 4
    assert single_stretch["extraTurnIntent"] is True
    assert any(item["key"] == "extra_turns" for item in single_stretch["target_fit"]["over"])


def test_two_card_combos_allowed_in_bracket_4_not_bracket_3():
    b3 = estimate_bracket([card("Piece")], combo_count=1, target_bracket=3)
    assert b3["estimate"] == 4
    assert any(item["key"] == "two_card_combos" for item in b3["target_fit"]["over"])

    b4 = estimate_bracket([card("Piece")], combo_count=1, target_bracket=4)
    assert b4["estimate"] == 4
    assert b4["target_fit"]["status"] == "within"


def test_bracket_target_fit_uses_current_limits():
    from mtg.bracket_rules import BRACKET_RULES

    assert BRACKET_RULES[1]["max_game_changers"] == 0
    assert BRACKET_RULES[2]["name"] == "Battlecruiser"
    assert BRACKET_RULES[3]["max_game_changers"] == 3
    assert BRACKET_RULES[3]["max_permanent_fast_mana"] == 0
    assert BRACKET_RULES[3]["max_extra_turns"] == 1
    assert BRACKET_RULES[3]["max_two_card_combos"] == 0
    assert BRACKET_RULES[4]["max_game_changers"] == 6
    assert BRACKET_RULES[4]["max_permanent_fast_mana"] == 3
    assert BRACKET_RULES[4]["max_mass_land_denial"] == 0
    assert BRACKET_RULES[5]["max_game_changers"] == 99
    assert BRACKET_RULES[5]["max_mass_land_denial"] == 99


def test_deck_review_candidate_target_filter_blocks_pfm_in_bracket_3():
    from mtg.deck_review import _candidate_violates_target

    audit = {"bracket": {"signals": [
        {"key": "game_changers", "count": 1},
        {"key": "permanent_fast_mana", "count": 0},
        {"key": "mass_land_denial", "count": 0},
        {"key": "extra_turns", "count": 0},
    ]}}
    tomb = {"name": "Ancient Tomb", "type": "Land", "types": "Land"}
    sol = {"name": "Sol Ring", "type": "Artifact", "types": "Artifact"}
    rhystic = {"name": "Rhystic Study"}
    assert _candidate_violates_target(tomb, {"Lands", "Fast Mana"}, 3, audit)
    assert not _candidate_violates_target(sol, {"Ramp", "Fast Mana"}, 3, audit)
    # A non-fast Game Changer is still allowed when bracket 3 has one slot free.
    assert not _candidate_violates_target(rhystic, {"Card Draw"}, 3, audit)
    # Ancient Tomb fits Bracket 4's Permanent Fast Mana allowance.
    assert not _candidate_violates_target(tomb, {"Lands", "Fast Mana"}, 4, audit)
