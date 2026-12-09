"""Advisory Commander power profile.

This is deliberately a *profile*, not a score. A single number is easy to game:
raise one lever and the number moves. The profile makes the levers trade off and
records where each value came from:

* ``measured``  -- computed from the deck list (counts, curve, roles)
* ``simulated`` -- computed by the turn goldfish (mana, colors, timing)
* ``declared``  -- supplied by the human (win plan, commander role)
* ``needs_input`` / ``needs_sim`` -- the axis is intentionally blank

The module is pure: it never calls Flask, the database, or the LLM. The caller
passes an audit from :func:`mtg.deck_stats.analyze_deck` and, optionally, a
result from the Deck Builder's turn simulation.
"""

from __future__ import annotations

from typing import Any, Mapping

from mtg.deck_brief import (
    COMMANDER_ROLES,
    WIN_PLANS,
    brief_caps,
    intent_status,
    normalize_brief,
    normalize_commander_role,
)

PROFILE_VERSION = 1
BASELINE_SOURCE = "provisional_anchor_table"
BASELINE_NOTE = (
    "The dashed shape is a provisional bracket reference anchor, not a "
    "measured median from real decks."
)

AXIS_ORDER = (
    "speed",
    "consistency",
    "interaction",
    "engine",
    "resilience",
    "warp",
)

AXIS_DEFS = {
    "speed": {
        "label": "Speed",
        "description": "How quickly the deck can get its commander or declared plan onto the battlefield. Based on the goldfish; it ignores opponents, interaction, and other spending.",
        "feeds": "Goldfish commander castability and plan-online turn.",
        "kind": "quality",
        "inputs": ["win_plans", "commander_role", "plan_cards"],
    },
    "consistency": {
        "label": "Consistency",
        "description": "How reliably the mana works: land drops, keep rate, and whether the commander's colors are available. Based on deck counts and the goldfish.",
        "feeds": "Land count, ramp, curve, keep rate, and commander color screw.",
        "kind": "quality",
        "inputs": [],
    },
    "interaction": {
        "label": "Interaction",
        "description": "How much cheap, flexible answer density the deck runs: targeted removal, board wipes, and counterspells. This counts cards; it does not simulate when they are drawn.",
        "feeds": "Targeted removal, board wipes, and counterspells.",
        "kind": "quality",
        "inputs": [],
    },
    "engine": {
        "label": "Engine",
        "description": "How much repeatable card advantage and card selection the deck runs: draw engines and filtering, not one-shot draw.",
        "feeds": "Card draw and card selection.",
        "kind": "quality",
        "inputs": [],
    },
    "resilience": {
        "label": "Resilience",
        "description": "How well the deck functions if the commander is answered. Considers the declared commander role, alternate win conditions, protection, and recursion.",
        "feeds": "Commander role, alternate win conditions, protection, and recursion.",
        "kind": "quality",
        "inputs": ["commander_role"],
    },
    "warp": {
        "label": "Warp",
        "description": "How much the deck bends the table. Counts specific cards and effects: Game Changers, fast mana, stax, extra turns, mass land denial, and tutors. Higher means more warping; it is a caution, not a quality.",
        "feeds": "Game Changers, fast mana, stax, extra turns, mass land denial, and tutors.",
        "kind": "caution",
        "inputs": [],
    },
}

# Provisional bracket reference anchors. These are design targets, not
# empirical medians from a deck corpus. They keep the radar directional until a
# measured reference set exists.
BASELINES: dict[str, dict[int, float]] = {
    "speed": {1: 0.10, 2: 0.22, 3: 0.45, 4: 0.70, 5: 0.88},
    "consistency": {1: 0.42, 2: 0.55, 3: 0.66, 4: 0.78, 5: 0.88},
    "interaction": {1: 0.25, 2: 0.40, 3: 0.58, 4: 0.76, 5: 0.90},
    "engine": {1: 0.30, 2: 0.42, 3: 0.58, 4: 0.74, 5: 0.86},
    "resilience": {1: 0.38, 2: 0.48, 3: 0.58, 4: 0.70, 5: 0.80},
    "warp": {1: 0.05, 2: 0.12, 3: 0.30, 4: 0.60, 5: 0.85},
}


def _num(value: Any, default: float | None = None) -> float | None:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _role_count(audit: Mapping[str, Any], role: str) -> int:
    roles = audit.get("roles") if isinstance(audit, Mapping) else None
    entry = roles.get(role) if isinstance(roles, Mapping) else None
    count = _num(entry.get("count")) if isinstance(entry, Mapping) else None
    return int(count or 0)


def _signal_count(audit: Mapping[str, Any], key: str) -> int:
    bracket = audit.get("bracket") if isinstance(audit, Mapping) else None
    signals = bracket.get("signals") if isinstance(bracket, Mapping) else None
    if not isinstance(signals, list):
        return 0
    for signal in signals:
        if isinstance(signal, Mapping) and signal.get("key") == key:
            return int(_num(signal.get("count"), 0) or 0)
    return 0


def _dig(source: Any, path: str, default: Any = None) -> Any:
    current = source
    for part in path.split("."):
        if not isinstance(current, Mapping):
            return default
        current = current.get(part)
    return current if current is not None else default


def _axis(
    key: str,
    *,
    value: float | None,
    source: str,
    bracket: int | None,
    confidence: str = "medium",
    note: str = "",
) -> dict[str, Any]:
    definition = AXIS_DEFS[key]
    median = None
    if bracket in (1, 2, 3, 4, 5):
        median = BASELINES.get(key, {}).get(bracket)
    delta = None
    if value is not None and median is not None:
        delta = round(value - median, 3)
    if value is None:
        status = "needs_input" if source == "needs_input" else "needs_sim"
    else:
        status = "ok"
    return {
        "key": key,
        "label": definition["label"],
        "description": definition["description"],
        "feeds": definition.get("feeds", ""),
        "kind": definition["kind"],
        "value": round(value, 3) if value is not None else None,
        "source": source,
        "status": status,
        "confidence": confidence if value is not None else "none",
        "bracketReference": median,
        "bracketMedian": median,  # deprecated alias for older clients/reports
        "delta": delta,
        "requiredInputs": list(definition["inputs"]),
        "note": note,
    }


def _sim_ran(sim: Mapping[str, Any] | None) -> bool:
    if not isinstance(sim, Mapping):
        return False
    return bool(sim.get("simulations")) and not sim.get("error")


def _commentary(
    audit: Mapping[str, Any],
    brief: Mapping[str, Any],
    sim: Mapping[str, Any] | None,
    axes: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Plain-language reasons behind the goldfish-driven scores.

    This is deterministic, not an LLM: every sentence is derived from the sim
    result and the audit so the panel can explain *why* a number came out the
    way it did.
    """
    if not _sim_ran(sim):
        return [{
            "key": "no-sim",
            "label": "No goldfish run",
            "text": (
                "Run the goldfish to measure commander timing, color reliability, "
                "and the plan-online turn. Speed and the simulated part of "
                "Consistency stay blank until then."
            ),
        }]

    sim = sim or {}
    metrics = sim.get("metrics") if isinstance(sim.get("metrics"), Mapping) else {}
    commander = sim.get("commander") if isinstance(sim.get("commander"), Mapping) else {}
    plan = sim.get("plan") if isinstance(sim.get("plan"), Mapping) else {}
    curve = audit.get("curve") if isinstance(audit.get("curve"), Mapping) else {}
    items: list[dict[str, str]] = []

    # ── Commander timing ─────────────────────────────────────────────────── #
    commander_median = _num(commander.get("medianTurn"))
    if commander_median is not None:
        commander_mv = _num(commander.get("mv"))
        text = "Commander"
        if commander_mv is not None:
            text += f" (MV {commander_mv:g})"
        text += f" reached castable mana at median turn {commander_median:g}"
        by4 = _num(commander.get("pCastableBy4"))
        if by4 is not None:
            text += f"; it was castable by turn 4 in {by4:.0%} of games"
        text += "."
        screw = _num(commander.get("colorScrewRate"))
        if screw is not None:
            if screw >= 0.15:
                text += (
                    f" Color was a real constraint: {screw:.0%} of games were "
                    "blocked by the wrong colors before it became castable."
                )
            elif screw >= 0.05:
                text += f" Color occasionally blocked it ({screw:.0%})."
            else:
                text += f" Color was rarely the blocker ({screw:.0%})."
        items.append({"key": "commander", "label": "Commander timing", "text": text})

    # ── Mana development ─────────────────────────────────────────────────── #
    mana = sim.get("mana")
    if isinstance(mana, list) and mana:
        drops = []
        averages = []
        for row in mana[:4]:
            if not isinstance(row, Mapping):
                continue
            turn = _num(row.get("turn"))
            drop = _num(row.get("pLandDrop"))
            average = _num(row.get("avgMana"))
            if turn is not None and drop is not None:
                drops.append(f"T{turn:g} {drop:.0%}")
            if turn is not None and average is not None:
                averages.append(f"T{turn:g} {average:.1f}")
        text = (
            f"With {curve.get('landCount', '?')} lands and "
            f"{curve.get('rampCount', '?')} ramp pieces"
        )
        if drops:
            text += "; land drops held at " + ", ".join(drops)
        if averages:
            text += "; average available mana was " + ", ".join(averages)
        text += "."
        items.append({"key": "mana", "label": "Mana development", "text": text})

    # ── Keep rate ────────────────────────────────────────────────────────── #
    keep = _num(metrics.get("keepRate"))
    if keep is not None:
        mulligan = _num(metrics.get("mulliganRate"))
        if mulligan is None:
            mulligan = 1.0 - keep
        text = (
            f"The two-land mulligan rule kept {keep:.0%} of hands "
            f"({mulligan:.0%} mulliganed)."
        )
        if keep >= 0.85:
            text += " That is a stable mana base for this land count."
        elif keep >= 0.78:
            text += " That is in the normal range for this land count."
        else:
            text += " That is on the low side; check the land count and curve."
        items.append({"key": "keep", "label": "Keep rate", "text": text})

    # ── Plan timing ──────────────────────────────────────────────────────── #
    plan_by6 = _num(plan.get("pOnlineBy6"))
    if plan_by6 is not None:
        named = plan.get("cards") if isinstance(plan.get("cards"), list) else []
        text = (
            f"The declared plan ({len(named)} named card(s)) was online by turn 6 "
            f"in {plan_by6:.0%} of games"
        )
        plan_median = _num(plan.get("medianTurn"))
        if plan_median is not None:
            text += f" (median turn {plan_median:g})"
        text += "."
        if len(named) <= 2:
            text += (
                " With only two named cards, most of that rate is draw probability "
                "— roughly 23% to draw one by turn 6 — not a mana failure. Add the "
                "deck's engine/payoff cards to measure the plan more fairly."
            )
        items.append({"key": "plan", "label": "Plan timing", "text": text})

    # ── Broad vs commander color tension ─────────────────────────────────── #
    broad = _num(metrics.get("colorScrewRate"))
    commander_screw = _num(metrics.get("commanderColorScrewRate"))
    if (
        broad is not None and commander_screw is not None
        and broad - commander_screw >= 0.15
    ):
        items.append({
            "key": "color-tension",
            "label": "Color tension",
            "text": (
                f"The broad color-tension rate is {broad:.0%}, but the "
                f"commander-specific rate is {commander_screw:.0%}. The broad "
                "metric flags any off-color card in hand, so Consistency uses "
                "the commander rate."
            ),
        })

    # ── Which scores the goldfish actually drives ────────────────────────── #
    speed = next((axis for axis in axes if axis.get("key") == "speed"), None)
    consistency = next(
        (axis for axis in axes if axis.get("key") == "consistency"), None
    )
    if speed and speed.get("value") is not None:
        text = f"Speed uses the {speed.get('milestone')} milestone"
        if speed.get("milestone") == "commander" and commander_median is not None:
            text += f" (T{commander_median:g})"
        elif _num(plan.get("medianTurn")) is not None:
            text += f" (T{_num(plan.get('medianTurn')):g})"
        text += "."
        if consistency and consistency.get("value") is not None:
            text += (
                f" Consistency is {consistency['value']:.2f}, built from the keep "
                "rate and commander color screw."
            )
        text += (
            " Interaction, Engine, and Warp come from deck-list counts, not the "
            "goldfish."
        )
        items.append({"key": "axes", "label": "What drives the scores", "text": text})

    return items


def build_power_profile(
    audit: Mapping[str, Any],
    brief: Mapping[str, Any] | None = None,
    *,
    sim: Mapping[str, Any] | None = None,
    bracket: int | None = None,
) -> dict[str, Any]:
    """Build the six-axis profile plus the intent guardrail report."""
    audit = audit if isinstance(audit, Mapping) else {}
    data = normalize_brief(brief)
    intent = intent_status(data)
    has_sim = _sim_ran(sim)

    if bracket is None:
        bracket = int(_num(_dig(audit, "bracket.estimate"), 0) or 0) or None
    if bracket is not None and bracket not in (1, 2, 3, 4, 5):
        bracket = None

    curve = audit.get("curve") if isinstance(audit.get("curve"), Mapping) else {}
    land_count = int(_num(curve.get("landCount"), 0) or 0)
    ramp_count = int(_num(curve.get("rampCount"), 0) or 0)
    average_mv = _num(curve.get("averageMv"))

    # ── Consistency ──────────────────────────────────────────────────────── #
    land_score = _clamp(land_count / 37.0)
    ramp_score = _clamp(ramp_count / 10.0)
    curve_score = _clamp(1.0 - abs((average_mv if average_mv is not None else 3.2) - 3.2) / 2.0)
    consistency = 0.5 * land_score + 0.3 * ramp_score + 0.2 * curve_score
    consistency_source = "measured"
    consistency_note = "Deck-count estimate. Run the hand simulation for keep rate and color screw."
    consistency_conf = "medium"
    if has_sim:
        keep = _num(_dig(sim, "metrics.keepRate"))
        screw = _num(_dig(sim, "metrics.commanderColorScrewRate"))
        if screw is None:
            screw = _num(_dig(sim, "metrics.colorScrewRate"))
        parts = [consistency]
        weights = [0.6]
        if keep is not None:
            parts.append(keep)
            weights.append(0.25)
        if screw is not None:
            parts.append(1.0 - screw)
            weights.append(0.15)
        total = sum(weights)
        consistency = sum(p * w for p, w in zip(parts, weights)) / total
        consistency_source = "simulated"
        consistency_conf = "high"
        consistency_note = (
            "Blends deck counts with the goldfish keep rate and commander "
            "color-screw rate."
        )

    # ── Interaction ──────────────────────────────────────────────────────── #
    removal = _role_count(audit, "Targeted Removal")
    wipes = _role_count(audit, "Board Wipe")
    counters = _role_count(audit, "Counterspell")
    interaction = _clamp(0.6 * removal / 10.0 + 0.25 * wipes / 2.0 + 0.15 * counters / 3.0)
    interaction_note = (
        f"{removal} targeted removal, {wipes} board wipe(s), {counters} counterspell(s). "
        "Timing is not modelled unless the turn simulation is run."
    )

    # ── Engine ───────────────────────────────────────────────────────────── #
    draw = _role_count(audit, "Card Draw")
    selection = _role_count(audit, "Card Selection")
    engine = _clamp(0.75 * draw / 10.0 + 0.25 * selection / 4.0)
    engine_note = f"{draw} card-draw and {selection} card-selection piece(s)."

    # ── Warp ─────────────────────────────────────────────────────────────── #
    game_changers = _signal_count(audit, "game_changers")
    fast_mana = _signal_count(audit, "fast_mana")
    mld = _signal_count(audit, "mass_land_denial")
    extra_turns = _signal_count(audit, "extra_turns")
    tutors = _signal_count(audit, "tutors")
    warp = _clamp(
        0.30 * _clamp(game_changers / 3.0)
        + 0.25 * _clamp(fast_mana / 3.0)
        + 0.20 * _clamp(mld / 1.0)
        + 0.15 * _clamp(extra_turns / 2.0)
        + 0.10 * _clamp(tutors / 5.0)
    )
    warp_note = (
        f"{game_changers} Game Changer(s), {fast_mana} fast-mana piece(s), "
        f"{mld} land-denial, {extra_turns} extra-turn, {tutors} tutor(s). "
        "Higher means more table-warping; this is a caution axis."
    )

    # ── Speed (needs intent + simulation) ────────────────────────────────── #
    role = normalize_commander_role(data.get("commander_role"))
    plan_median = _num(_dig(sim, "plan.medianTurn")) if has_sim else None
    commander_median = _num(_dig(sim, "commander.medianTurn")) if has_sim else None
    speed_source = "needs_input"
    speed_value = None
    speed_note = "Pick a win plan so the tool knows what 'online' means."
    speed_conf = "none"
    speed_milestone = None
    if data["win_plans"]:
        if has_sim and (plan_median is not None or commander_median is not None):
            combo_plan = "combo" in data["win_plans"]
            commander_central = role in ("engine", "enabler", "wincon", "combo")
            use_plan = (combo_plan or not commander_central) and plan_median is not None
            if use_plan:
                used = "plan"
                turn = plan_median
            elif commander_median is not None:
                used = "commander"
                turn = commander_median
            else:
                used = "plan"
                turn = plan_median
            speed_milestone = used
            speed_value = _clamp((12.0 - turn) / 9.0)
            speed_source = "simulated"
            speed_conf = "medium"
            milestones = []
            if commander_median is not None:
                milestones.append(f"commander ~T{commander_median:g}")
            if plan_median is not None:
                milestones.append(f"declared plan ~T{plan_median:g}")
            speed_note = (
                "Goldfish milestones: " + ", ".join(milestones) +
                f". Axis uses the {used} milestone. Optimistic bound: it ignores "
                "interaction and other spends."
            )
            commander_screw = _num(_dig(sim, "commander.colorScrewRate"))
            if commander_screw is not None:
                speed_note += (
                    f" The commander was color-blocked in {commander_screw:.0%} of games "
                    "before it became castable."
                )
        else:
            speed_source = "needs_sim"
            speed_note = "Win plan recorded. Run the turn simulation to measure the clock."

    # ── Resilience (needs commander role) ────────────────────────────────── #
    if not role:
        resilience_value = None
        resilience_source = "needs_input"
        resilience_conf = "none"
        resilience_note = "Answer what the commander does; losing it means different things per role."
    elif role == "none":
        resilience_value = 0.8
        resilience_source = "declared"
        resilience_conf = "medium"
        resilience_note = "Commander is declared not central, so removal is not a structural crisis."
    else:
        plans = data["win_plans"]
        non_commander_route = any(
            plan in ("combat", "drain", "mill", "alt_win", "other")
            for plan in plans
        )
        commander_dependent = (
            role in ("wincon", "combo") and not non_commander_route
        )
        if role == "wincon" and plans == ["commander_damage"]:
            commander_dependent = True
        explicit_alt = max(
            0,
            _role_count(audit, "Win Condition") - (1 if role == "wincon" else 0),
        )
        if explicit_alt >= 2:
            uniqueness = 1.0
        elif explicit_alt == 1:
            uniqueness = 0.66
        elif non_commander_route and not commander_dependent:
            uniqueness = 0.66
        else:
            uniqueness = 0.33
        protection = _role_count(audit, "Protection") + _role_count(audit, "Recursion")
        cover = _clamp(protection / 4.0)
        role_weight = {
            "engine": 1.0,
            "wincon": 1.0,
            "combo": 1.0,
            "enabler": 0.8,
            "support": 0.5,
        }.get(role, 0.6)
        resilience_value = 0.45 * uniqueness + 0.35 * cover + 0.20 * (1.0 - role_weight)
        resilience_source = "declared"
        resilience_conf = "medium"
        route_text = ", ".join(WIN_PLANS.get(plan, plan) for plan in plans) or "no declared plan"
        resilience_note = (
            f"Commander is the {COMMANDER_ROLES[role].lower()}. "
            f"Declared plan: {route_text}. "
            f"{explicit_alt} explicit alternate win-condition card(s); "
            f"{protection} protection/recursion piece(s)."
        )
        delta = _num(_dig(sim, "metrics.commanderIndependenceDelta")) if has_sim else None
        if delta is not None:
            resilience_value = 0.6 * resilience_value + 0.4 * (1.0 - _clamp(delta))
            resilience_source = "simulated"
            resilience_conf = "high"
            resilience_note += " Blended with the simulated commander-independence delta."

    speed_axis = _axis(
        "speed", value=speed_value, source=speed_source, bracket=bracket,
        confidence=speed_conf, note=speed_note,
    )
    speed_axis["milestone"] = speed_milestone
    axes = [
        speed_axis,
        _axis("consistency", value=consistency, source=consistency_source, bracket=bracket,
              confidence=consistency_conf, note=consistency_note),
        _axis("interaction", value=interaction, source="measured", bracket=bracket,
              confidence="medium", note=interaction_note),
        _axis("engine", value=engine, source="measured", bracket=bracket,
              confidence="medium", note=engine_note),
        _axis("resilience", value=resilience_value, source=resilience_source, bracket=bracket,
              confidence=resilience_conf, note=resilience_note),
        _axis("warp", value=warp, source="measured", bracket=bracket,
              confidence="medium", note=warp_note),
    ]

    caveats = [
        "Metrics measure potential and consistency, not power under interaction.",
        "Axis references are provisional bracket-level anchors, not measured medians; archetype and color cohorts are not yet measured.",
    ]
    if not intent["complete"]:
        caveats.insert(0, (
            f"Profile is partial: {len(intent['missing'])} required intent field(s) "
            "are missing."
        ))
    if not has_sim:
        caveats.append(
            "Turn simulation not run: speed is unmeasured and consistency uses deck counts only."
        )
    if role in ("wincon", "combo"):
        caveats.append(
            "The commander is the win route: losing it is a single point of failure."
        )
    elif role in ("engine", "enabler"):
        caveats.append(
            "Commander-centric value engine: removal slows the deck; protection "
            "and recursion matter."
        )

    readiness = {
        "complete": intent["complete"] and has_sim,
        "intentComplete": intent["complete"],
        "simulationRan": has_sim,
        "missing": intent["missing"],
        "blockedAxes": [axis["key"] for axis in axes if axis["status"] != "ok"],
    }

    sim_summary = None
    if has_sim:
        sim_summary = {
            "keepRate": _num(_dig(sim, "metrics.keepRate")),
            "mulliganRate": _num(_dig(sim, "mulligan.rate")),
            "colorScrewRate": _num(_dig(sim, "metrics.colorScrewRate")),
            "commanderMedianTurn": commander_median,
            "commanderColorScrewRate": _num(_dig(sim, "commander.colorScrewRate")),
            "commanderCastableBy4": _num(_dig(sim, "commander.pCastableBy4")),
            "planMedianTurn": plan_median,
            "planOnlineBy6": _num(_dig(sim, "plan.pOnlineBy6")),
            "mana": sim.get("mana") if isinstance(sim.get("mana"), list) else None,
        }

    return {
        "version": PROFILE_VERSION,
        "bracket": bracket,
        "axes": axes,
        "order": list(AXIS_ORDER),
        "intent": intent,
        "readiness": readiness,
        "sim": sim_summary,
        "commentary": _commentary(audit, data, sim, axes),
        "baselineSource": BASELINE_SOURCE,
        "baselineNote": BASELINE_NOTE,
        "caveats": caveats,
        "caps": brief_caps(data),
    }
