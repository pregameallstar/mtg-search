"""Power profile axes, provenance, and the intent guardrail."""

from __future__ import annotations

from mtg.deck_brief import (
    intent_status,
    normalize_brief,
    normalize_commander_role,
)
from mtg.power_profile import BASELINES, build_power_profile


def _audit(*, roles=None, bracket=3, signals=None, lands=37, ramp=10, avg_mv=3.2):
    roles = roles or {}
    return {
        "roles": {
            role: {"count": count, "cards": []}
            for role, count in roles.items()
        },
        "curve": {
            "landCount": lands,
            "rampCount": ramp,
            "averageMv": avg_mv,
        },
        "bracket": {
            "estimate": bracket,
            "signals": signals or [],
        },
    }


def _by_key(profile):
    return {axis["key"]: axis for axis in profile["axes"]}


def test_intent_guardrail_is_explicit_about_missing_fields():
    status = intent_status({})
    assert status["complete"] is False
    assert set(status["missing"]) == {"win_plans", "commander_role", "archetype"}
    labels = {field["key"]: field for field in status["fields"]}
    assert labels["win_plans"]["required"] is True
    assert labels["plan_cards"]["required"] is False
    assert labels["plan_cards"]["status"] == "optional"
    # Every required field explains why it is needed.
    assert all(field["why"] for field in status["fields"])


def test_commander_role_aliases_normalize():
    assert normalize_commander_role("value") == "engine"
    assert normalize_commander_role("Win Condition") == "wincon"
    assert normalize_commander_role("combo piece") == "combo"
    assert normalize_commander_role("Combo") == "combo"
    assert normalize_commander_role("synergy payoff") == "enabler"
    assert normalize_commander_role("") == ""
    assert normalize_commander_role("nonsense") == ""


def test_plan_cards_keep_commas_and_dedupe():
    brief = normalize_brief({
        "plan_cards": "Thassa's Oracle; Demonic Consultation; Thassa's Oracle",
    })
    assert brief["plan_cards"] == ["Thassa's Oracle", "Demonic Consultation"]


def test_missing_intent_blocks_speed_and_resilience_but_not_measured_axes():
    profile = build_power_profile(_audit())
    axes = _by_key(profile)
    assert axes["speed"]["status"] == "needs_input"
    assert axes["speed"]["value"] is None
    assert axes["resilience"]["status"] == "needs_input"
    # Measured axes still work without any human input.
    assert axes["consistency"]["status"] == "ok"
    assert axes["interaction"]["status"] == "ok"
    assert axes["engine"]["status"] == "ok"
    assert axes["warp"]["status"] == "ok"
    assert profile["readiness"]["complete"] is False
    assert set(profile["readiness"]["missing"]) == {
        "win_plans", "commander_role", "archetype",
    }
    assert profile["caveats"][0].startswith("Profile is partial")


def test_declared_intent_without_sim_marks_speed_needs_sim():
    brief = {
        "win_plans": ["combo"],
        "commander_role": "engine",
        "archetype": "combo",
    }
    profile = build_power_profile(_audit(roles={"Win Condition": 1}), brief)
    axes = _by_key(profile)
    assert axes["speed"]["status"] == "needs_sim"
    assert axes["speed"]["value"] is None
    assert axes["resilience"]["status"] == "ok"
    assert axes["resilience"]["source"] == "declared"
    assert profile["readiness"]["intentComplete"] is True
    assert profile["readiness"]["simulationRan"] is False


def test_simulated_speed_uses_plan_turn_and_scales_with_bracket():
    brief = {
        "win_plans": ["combo"],
        "commander_role": "wincon",
        "archetype": "combo",
        "plan_cards": ["Thassa's Oracle"],
    }
    sim = {
        "simulations": 2000,
        "plan": {"medianTurn": 6},
        "commander": {"medianTurn": 4},
        "metrics": {"keepRate": 0.9, "colorScrewRate": 0.02},
    }
    profile = build_power_profile(_audit(roles={"Win Condition": 1}), brief, sim=sim)
    axes = _by_key(profile)
    assert axes["speed"]["source"] == "simulated"
    assert axes["speed"]["value"] == round((12 - 6) / 9, 3)
    assert axes["speed"]["bracketReference"] == BASELINES["speed"][3]
    assert axes["consistency"]["source"] == "simulated"
    assert profile["sim"]["planMedianTurn"] == 6
    assert profile["sim"]["keepRate"] == 0.9
    assert profile["readiness"]["complete"] is True
    assert profile["baselineSource"] == "provisional_anchor_table"


def test_commander_resilience_rewards_alternate_wincons_and_protection():
    brief = {"win_plans": ["combat"], "commander_role": "wincon", "archetype": "voltron"}
    fragile = build_power_profile(
        _audit(roles={"Win Condition": 1, "Protection": 0, "Recursion": 0}), brief
    )
    sturdy = build_power_profile(
        _audit(roles={"Win Condition": 3, "Protection": 3, "Recursion": 1}), brief
    )
    assert _by_key(sturdy)["resilience"]["value"] > _by_key(fragile)["resilience"]["value"]


def test_non_central_commander_is_resilient_by_declaration():
    brief = {"win_plans": ["combat"], "commander_role": "none", "archetype": "goodstuff"}
    profile = build_power_profile(_audit(), brief)
    assert _by_key(profile)["resilience"]["value"] == 0.8
    assert _by_key(profile)["resilience"]["source"] == "declared"


def test_warp_rises_with_game_changers_and_fast_mana():
    calm = build_power_profile(_audit(signals=[{"key": "game_changers", "count": 0}]))
    warped = build_power_profile(_audit(
        bracket=4,
        signals=[
            {"key": "game_changers", "count": 5},
            {"key": "fast_mana", "count": 4},
            {"key": "mass_land_denial", "count": 1},
            {"key": "extra_turns", "count": 3},
            {"key": "tutors", "count": 6},
        ],
    ))
    assert _by_key(warped)["warp"]["value"] > _by_key(calm)["warp"]["value"]
    assert _by_key(warped)["warp"]["kind"] == "caution"


def test_profile_has_all_six_axes_in_a_stable_order():
    profile = build_power_profile(_audit())
    assert [axis["key"] for axis in profile["axes"]] == list(profile["order"])
    assert len(profile["axes"]) == 6
    assert {axis["kind"] for axis in profile["axes"]} == {"quality", "caution"}


def test_speed_uses_commander_milestone_for_an_enabler():
    brief = {
        "win_plans": ["combat", "commander_damage"],
        "commander_role": "enabler",
        "archetype": "midrange",
    }
    sim = {
        "simulations": 2000,
        "plan": {"medianTurn": 6},
        "commander": {"medianTurn": 3, "colorScrewRate": 0.1},
        "metrics": {"keepRate": 0.8, "commanderColorScrewRate": 0.1},
    }
    profile = build_power_profile(_audit(), brief, sim=sim)
    speed = _by_key(profile)["speed"]
    assert speed["milestone"] == "commander"
    assert speed["value"] == round((12 - 3) / 9, 3)
    assert "commander ~T3" in speed["note"]
    assert "declared plan ~T6" in speed["note"]


def test_speed_uses_plan_milestone_for_a_combo_plan():
    brief = {
        "win_plans": ["combo"],
        "commander_role": "enabler",
        "archetype": "combo",
    }
    sim = {
        "simulations": 2000,
        "plan": {"medianTurn": 6},
        "commander": {"medianTurn": 3},
        "metrics": {"keepRate": 0.8},
    }
    profile = build_power_profile(_audit(), brief, sim=sim)
    speed = _by_key(profile)["speed"]
    assert speed["milestone"] == "plan"
    assert speed["value"] == round((12 - 6) / 9, 3)


def test_consistency_uses_commander_color_screw_not_the_broad_rate():
    brief = {
        "win_plans": ["combat"],
        "commander_role": "enabler",
        "archetype": "midrange",
    }
    sim = {
        "simulations": 2000,
        "metrics": {
            "keepRate": 0.9,
            "colorScrewRate": 0.9,
            "commanderColorScrewRate": 0.1,
        },
    }
    profile = build_power_profile(_audit(), brief, sim=sim)
    consistency = _by_key(profile)["consistency"]
    assert "commander color-screw" in consistency["note"]
    # The broad 90% rate would have crushed the axis.
    assert consistency["value"] > 0.6


def test_declared_noncommander_plan_satisfies_the_resilience_proxy():
    brief = {
        "win_plans": ["combat", "commander_damage"],
        "commander_role": "enabler",
        "archetype": "midrange",
    }
    profile = build_power_profile(
        _audit(roles={"Protection": 3, "Recursion": 1}), brief
    )
    resilience = _by_key(profile)["resilience"]
    assert resilience["value"] > 0.6
    assert "Declared plan: Combat damage, Commander damage" in resilience["note"]
    assert "0 explicit alternate win-condition card(s)" in resilience["note"]


def _commentary_text(profile):
    return " ".join(item["text"] for item in profile["commentary"])


def test_profile_commentary_without_sim_says_what_is_missing():
    profile = build_power_profile(_audit())
    assert profile["commentary"][0]["key"] == "no-sim"
    assert "Run the goldfish" in profile["commentary"][0]["text"]


def test_profile_commentary_explains_goldfish_and_axis_scores():
    brief = {
        "win_plans": ["combat", "commander_damage"],
        "commander_role": "engine",
        "archetype": "midrange",
        "plan_cards": ["A", "B"],
    }
    sim = {
        "simulations": 2000,
        "commander": {
            "mv": 3, "medianTurn": 3, "pCastableBy4": 0.86,
            "colorScrewRate": 0.1,
        },
        "plan": {"medianTurn": 5, "pOnlineBy6": 0.17, "cards": ["A", "B"]},
        "mana": [
            {"turn": 1, "pLandDrop": 0.99, "avgMana": 1.0},
            {"turn": 2, "pLandDrop": 0.98, "avgMana": 1.9},
            {"turn": 3, "pLandDrop": 0.88, "avgMana": 2.7},
            {"turn": 4, "pLandDrop": 0.74, "avgMana": 3.4},
        ],
        "metrics": {
            "keepRate": 0.83,
            "colorScrewRate": 0.44,
            "commanderColorScrewRate": 0.1,
        },
        "mulligan": {"rate": 0.17},
    }
    profile = build_power_profile(_audit(), brief, sim=sim)
    text = _commentary_text(profile)
    assert "Commander (MV 3)" in text
    assert "castable by turn 4 in 86%" in text
    assert "Color occasionally blocked it (10%)" in text
    assert "land drops held at T1 99%" in text
    assert "kept 83% of hands (17% mulliganed)" in text
    assert "two named cards" in text
    assert "roughly 23%" in text
    assert "broad color-tension rate" in text
    assert "Speed uses the commander milestone" in text
    assert "Interaction, Engine, and Warp come from deck-list counts" in text
    assert all(item["label"] and item["text"] for item in profile["commentary"])
