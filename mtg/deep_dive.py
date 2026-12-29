"""Comprehensive deck deep dive: manifest, storage, and report generation.

The deep dive is deliberately a *composition* of existing tools rather than a
new analysis engine: the deterministic audit, the Power Profile, the saved
goldfish, Deck Doctor candidates, and optional saved commander evaluation are
assembled into one manifest. ``mtg.deep_dive_html`` renders that manifest to a
single self-contained HTML document.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable, Mapping
from urllib.parse import quote

from mtg.card_policy import policy_fingerprint
from mtg.deck_brief import (
    brief_caps,
    brief_fingerprint,
    brief_from_deck,
    brief_role_caps,
    intent_status,
    merge_caps,
)
from mtg.deck_enrich import enrich_deck
from mtg.deck_review import (
    _run_llm,
    _verify_llm,
    candidate_adds,
    cut_candidates,
    validate_analysis,
)
from mtg.deck_stats import analyze_deck
from mtg.deck_versions import deck_save_hash
from mtg.power_profile import build_power_profile
from mtg.shared import (
    DATABASE,
    DECKS_DIR,
    IMAGE_DIR,
    TEMPLATES_DIR,
    _list_json_files,
    db_path,
)
from mtg.storage import (
    StorageError,
    clean_name,
    read_named_json,
    resolve_json_path,
    sanitize_filename,
    write_json_atomic,
)

DEEP_DIVE_VERSION = 1
DEEP_DIVE_DIR = "deck_deep_dives"

Progress = Callable[[int, str], None]


def _guideline(name: str) -> dict | None:
    if not name:
        return None
    for template in _list_json_files(TEMPLATES_DIR):
        if template.get("type", "cards") == "guideline" and template.get("name") == name:
            return template
    return None


def _number(value: Any, default: float | None = None) -> float | None:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _summarize_eval(eval_data: Any) -> dict[str, Any] | None:
    if not isinstance(eval_data, Mapping):
        return None

    def strings(value: Any) -> list[str]:
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        return []

    summary = {
        "verdict": str(eval_data.get("verdict") or "").strip(),
        "summary": str(eval_data.get("summary") or "").strip(),
        "strengths": strings(eval_data.get("strengths"))[:6],
        "weaknesses": strings(eval_data.get("weaknesses"))[:6],
        "bracket": eval_data.get("bracket"),
        "killOnSight": eval_data.get("kill_on_sight") or eval_data.get("killOnSight"),
    }
    if not any(summary.values()):
        return None
    return summary


def _cached_image_data_uri(scryfall_id: Any, size: str = "small") -> str:
    """Return a data URI for a cached image, or ``""`` when it is not cached."""
    import base64

    value = str(scryfall_id or "")
    if len(value) < 2:
        return ""
    path = os.path.join(
        IMAGE_DIR, size, "front", value[0], value[1], f"{value}.jpg"
    )
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "rb") as handle:
            encoded = base64.b64encode(handle.read()).decode("ascii")
        return "data:image/jpeg;base64," + encoded
    except OSError:
        return ""


def _find_card(deck: Mapping[str, Any], name: str) -> Mapping[str, Any] | None:
    target = str(name or "").strip().lower()
    if not target:
        return None
    for card in deck.get("cards") or []:
        if isinstance(card, Mapping) and str(card.get("name") or "").strip().lower() == target:
            return card
    return None


def _collect_images(
    deck: Mapping[str, Any],
    brief: Mapping[str, Any],
    analysis: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Embed only the commander and a small set of key cards."""
    images: dict[str, Any] = {"commander": "", "keyCards": []}
    commander = deck.get("commander") if isinstance(deck.get("commander"), Mapping) else {}
    if commander:
        images["commander"] = _cached_image_data_uri(
            commander.get("scryfallId"), "normal"
        )

    names: list[str] = []
    for name in brief.get("plan_cards") or []:
        if name not in names:
            names.append(str(name))
    if isinstance(analysis, Mapping):
        for item in analysis.get("adds") or []:
            if isinstance(item, Mapping) and item.get("name") not in names:
                names.append(str(item.get("name") or ""))
        for item in analysis.get("cuts") or []:
            if isinstance(item, Mapping) and item.get("name") not in names:
                names.append(str(item.get("name") or ""))
    for name in names[:8]:
        card = _find_card(deck, name)
        if not card:
            continue
        uri = _cached_image_data_uri(card.get("scryfallId"), "small")
        if not uri:
            uri = _cached_image_data_uri(card.get("scryfallId"), "normal")
        images["keyCards"].append({"name": str(card.get("name")), "image": uri})
    return images


def collect_context(
    db: sqlite3.Connection,
    deck: Mapping[str, Any],
    options: Mapping[str, Any] | None = None,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Run the deterministic/embedding stages once for a deep dive."""
    options = options or {}
    if progress:
        progress(1, "Loading and enriching deck…")
    enriched = enrich_deck(db, deck)
    brief = brief_from_deck(enriched)
    guideline = _guideline(str(options.get("guideline") or deck.get("guideline") or ""))
    caps = merge_caps(brief_role_caps(brief.get("notes")), brief_caps(brief))

    if progress:
        progress(2, "Auditing deck structure…")
    audit = analyze_deck(
        enriched,
        guideline=guideline,
        target_bracket=options.get("target_bracket"),
        combo_count=options.get("combo_count"),
        brief_caps=caps,
        win_plans=brief.get("win_plans"),
    )

    if progress:
        progress(3, "Retrieving candidate upgrades…")
    candidates = candidate_adds(db, enriched, audit, dict(options))
    cuts = cut_candidates(
        enriched, audit, must_keep=brief.get("must_keep")
    )
    return {
        "deck": enriched,
        "brief": brief,
        "audit": audit,
        "candidates": candidates,
        "cuts": cuts,
        "guideline": guideline,
    }


def build_manifest(
    deck: Mapping[str, Any],
    context: Mapping[str, Any],
    *,
    analysis: Mapping[str, Any] | None = None,
    validation: Mapping[str, Any] | None = None,
    verification: Mapping[str, Any] | None = None,
    llm_error: str | None = None,
    options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the report manifest from one context and optional LLM output."""
    options = options or {}
    enriched = context["deck"]
    brief = context["brief"]
    audit = context["audit"]
    target_bracket = options.get("target_bracket")
    goldfish = deck.get("goldfish") if isinstance(deck.get("goldfish"), Mapping) else {}
    sim = goldfish.get("result") if isinstance(goldfish.get("result"), Mapping) else None
    current_hash = deck_save_hash(deck)
    goldfish_hash = str(goldfish.get("deckHash") or "")
    goldfish_stale = bool(goldfish_hash and goldfish_hash != current_hash)
    if goldfish_stale:
        sim = None
    profile = build_power_profile(
        audit,
        brief,
        sim=sim,
        bracket=target_bracket,
    )
    commander = enriched.get("commander") if isinstance(enriched.get("commander"), Mapping) else {}

    manifest = {
        "version": DEEP_DIVE_VERSION,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "deck": {
            "name": str(enriched.get("name") or deck.get("name") or ""),
            "commander": {
                "name": str(commander.get("name") or ""),
                "manaCost": str(commander.get("manaCost") or ""),
                "manaValue": _number(commander.get("manaValue")),
                "type": str(commander.get("type") or ""),
                "colorIdentity": str(commander.get("colorIdentity") or ""),
                "text": str(commander.get("text") or ""),
            },
        },
        "brief": brief,
        "audit": audit,
        "profile": profile,
        "review": {
            "usedLlm": bool(options.get("use_llm") and analysis),
            "analysis": analysis,
            "candidates": context.get("candidates") or {},
            "cuts": context.get("cuts") or [],
            "validation": validation,
            "verification": verification,
            "llmError": llm_error,
        },
        "commanderEval": _summarize_eval(deck.get("evalData")),
        "images": _collect_images(enriched, brief, analysis),
        "provenance": {
            "deckHash": current_hash,
            "briefHash": brief_fingerprint(brief),
            "goldfishSignature": str(goldfish.get("signature") or ""),
            "goldfishDeckHash": goldfish_hash,
            "goldfishStale": goldfish_stale,
            "goldfishUpdatedAt": str(goldfish.get("updatedAt") or ""),
            "simSeed": sim.get("seed") if sim else None,
            "simulations": sim.get("simulations") if sim else None,
            "rolesVersion": audit.get("rolesVersion"),
            "policyHash": policy_fingerprint(),
            "profileVersion": profile.get("version"),
            "llmUsed": bool(options.get("use_llm") and analysis),
            "llmModel": str(options.get("llmModel") or ""),
        },
    }
    return manifest


def _llm_options(options: Mapping[str, Any]) -> Mapping[str, Any]:
    llm = options.get("llm")
    return llm if isinstance(llm, Mapping) else {}


def generate_report(
    deck_name: str,
    *,
    options: Mapping[str, Any] | None = None,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Generate, save, and return a deep-dive metadata summary."""
    options = dict(options or {})
    name = clean_name(deck_name)
    if not name:
        raise ValueError("Deck name is required.")
    path = resolve_json_path(DECKS_DIR, name)
    deck = read_named_json(path, name)
    if not isinstance(deck, dict):
        raise FileNotFoundError("Deck not found.")

    db = sqlite3.connect(db_path(DATABASE))
    db.row_factory = sqlite3.Row
    try:
        context = collect_context(db, deck, options, progress=progress)

        analysis = None
        validation = None
        verification = None
        llm_error = None
        if options.get("use_llm"):
            if progress:
                progress(4, "Writing the AI review…")
            analysis, llm_error = _run_llm(
                context["deck"],
                context["audit"],
                context["candidates"],
                context["cuts"],
                options,
            )
            if progress:
                progress(5, "Validating recommendations…")
            analysis, validation = validate_analysis(
                analysis,
                context["deck"],
                context["candidates"],
                max_adds=int(options.get("max_adds") or 10),
                max_cuts=int(options.get("max_cuts") or 10),
                must_keep=context["brief"].get("must_keep"),
                avoid=context["brief"].get("avoid"),
            )
            if options.get("verify_llm") and analysis:
                if progress:
                    progress(5, "Second-pass LLM verification…")
                verification, verify_error = _verify_llm(
                    context["deck"],
                    analysis,
                    context["candidates"],
                    options,
                    audit=context["audit"],
                )
                if verify_error and not llm_error:
                    llm_error = verify_error
        elif progress:
            progress(4, "Skipping AI review…")

        options["llmModel"] = str(_llm_options(options).get("model") or "")
        manifest = build_manifest(
            deck,
            context,
            analysis=analysis,
            validation=validation,
            verification=verification,
            llm_error=llm_error,
            options=options,
        )
        if progress:
            progress(6, "Rendering the report…")
        from mtg.deep_dive_html import render_html

        html = render_html(manifest)
        save_report(name, manifest, html)
        return report_summary(name, manifest)
    finally:
        db.close()


def report_paths(deck_name: str) -> tuple[str, str]:
    safe = sanitize_filename(clean_name(deck_name) or "deck").replace(".json", "")
    os.makedirs(DEEP_DIVE_DIR, exist_ok=True)
    return (
        os.path.join(DEEP_DIVE_DIR, safe + ".json"),
        os.path.join(DEEP_DIVE_DIR, safe + ".html"),
    )


def save_report(deck_name: str, manifest: Mapping[str, Any], html: str) -> dict[str, Any]:
    json_path, html_path = report_paths(deck_name)
    write_json_atomic(json_path, dict(manifest))
    tmp_path = html_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        handle.write(html)
    os.replace(tmp_path, html_path)
    return {"json": json_path, "html": html_path}


def load_report(deck_name: str) -> dict[str, Any] | None:
    json_path, _ = report_paths(deck_name)
    try:
        with open(json_path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def report_is_stale(report: Mapping[str, Any], deck: Mapping[str, Any]) -> tuple[bool, str]:
    provenance = report.get("provenance") if isinstance(report.get("provenance"), Mapping) else {}
    if provenance.get("deckHash") != deck_save_hash(deck):
        return True, "The deck list changed since this report was generated."
    brief = brief_from_deck(deck)
    if provenance.get("briefHash") != brief_fingerprint(brief):
        return True, "The deck brief changed since this report was generated."
    expected_policy = provenance.get("policyHash")
    if expected_policy and expected_policy != policy_fingerprint():
        return True, "The Commander card policy changed since this report was generated."
    goldfish = deck.get("goldfish") if isinstance(deck.get("goldfish"), Mapping) else {}
    if str(provenance.get("goldfishSignature") or "") != str(goldfish.get("signature") or ""):
        return True, "The saved goldfish changed since this report was generated."
    return False, ""


def report_summary(deck_name: str, manifest: Mapping[str, Any]) -> dict[str, Any]:
    json_path, html_path = report_paths(deck_name)
    profile = manifest.get("profile") if isinstance(manifest.get("profile"), Mapping) else {}
    review = manifest.get("review") if isinstance(manifest.get("review"), Mapping) else {}
    encoded = quote(clean_name(deck_name), safe="")
    return {
        "deck": str(manifest.get("deck", {}).get("name") or deck_name),
        "generatedAt": str(manifest.get("generatedAt") or ""),
        "version": manifest.get("version"),
        "bracket": profile.get("bracket"),
        "usedLlm": bool(review.get("usedLlm")),
        "llmError": review.get("llmError"),
        "htmlUrl": "/api/deck/deep-dive/export?deck=" + encoded + "&format=html",
        "jsonUrl": "/api/deck/deep-dive/export?deck=" + encoded + "&format=json",
        "htmlPath": html_path,
        "jsonPath": json_path,
    }


def saved_report_summary(deck_name: str, deck: Mapping[str, Any] | None = None) -> dict[str, Any]:
    report = load_report(deck_name)
    if report is None:
        return {"available": False}
    stale, reason = report_is_stale(report, deck) if isinstance(deck, Mapping) else (False, "")
    summary = report_summary(deck_name, report)
    summary.update({"available": True, "stale": stale, "staleReason": reason})
    return summary


def deep_dive_readiness(
    deck: Mapping[str, Any],
    *,
    llm_available: bool = False,
) -> dict[str, Any]:
    """Return the visible pre-flight checklist for a deep dive.

    Required analysis runs automatically; this report tells the user which
    *recommended* inputs are already present and which need a manual pass.
    """
    brief = brief_from_deck(deck)
    intent = intent_status(brief)
    missing = [
        field["label"]
        for field in intent["fields"]
        if field["required"] and not field["answered"]
    ]
    goldfish = deck.get("goldfish") if isinstance(deck.get("goldfish"), Mapping) else {}
    current_hash = deck_save_hash(deck)
    goldfish_hash = str(goldfish.get("deckHash") or "")
    if not isinstance(goldfish.get("result"), Mapping):
        goldfish_status = "recommended"
        goldfish_detail = "Run the goldfish in the deck builder's Power tab."
    elif not goldfish_hash:
        goldfish_status = "recommended"
        goldfish_detail = (
            "This goldfish predates deck-hash tracking. Run it once more to "
            "confirm it matches the current deck list."
        )
    elif goldfish_hash != current_hash:
        goldfish_status = "stale"
        goldfish_detail = (
            "The saved goldfish was run against a different deck list. "
            "Run it again in the Power tab."
        )
    else:
        goldfish_status = "done"
        goldfish_detail = "A saved goldfish is available."

    items = [
        {
            "key": "deck",
            "label": "Saved deck",
            "status": "done",
            "detail": "The deck is available for analysis.",
        },
        {
            "key": "brief",
            "label": "Deck Brief intent",
            "status": "done" if intent["complete"] else "recommended",
            "detail": (
                "All required intent fields are answered."
                if intent["complete"]
                else "Missing: " + ", ".join(missing) +
                     ". The report still runs, but dependent profile axes stay blank."
            ),
        },
        {
            "key": "goldfish",
            "label": "Saved goldfish",
            "status": goldfish_status,
            "detail": goldfish_detail,
        },
        {
            "key": "deck_doctor",
            "label": "Deck Doctor audit and candidates",
            "status": "auto",
            "detail": "Runs automatically during report generation.",
        },
        {
            "key": "commander_eval",
            "label": "Commander Eval",
            "status": "done" if isinstance(deck.get("evalData"), Mapping) else "optional",
            "detail": (
                "Saved commander evaluation found."
                if isinstance(deck.get("evalData"), Mapping)
                else "Optional: run Commander Eval from the commander's card page."
            ),
        },
        {
            "key": "ai",
            "label": "AI commentary",
            "status": "ready" if llm_available else "optional",
            "detail": (
                "Runs automatically when you choose the AI deep dive."
                if llm_available
                else "Optional: configure an LLM on the Configuration page."
            ),
        },
    ]
    recommended = [
        item["label"] for item in items if item["status"] in ("recommended", "needed", "stale")
    ]
    return {
        "items": items,
        "complete": intent["complete"] and goldfish_status == "done",
        "recommended": recommended,
        "llmAvailable": bool(llm_available),
    }
