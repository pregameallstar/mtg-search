"""Deck Deep Dive page and report endpoints."""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone

from flask import Blueprint, jsonify, make_response, render_template, request, session

import mtg.review_cache as review_cache
from mtg.deep_dive import (
    DEEP_DIVE_DIR,
    deep_dive_readiness,
    generate_report,
    report_paths,
    saved_report_summary,
)
from mtg.shared import DECKS_DIR, _list_json_files
from mtg.storage import (
    StorageError,
    clean_name,
    read_named_json,
    resolve_json_path,
    sanitize_filename,
)

deep_dive_bp = Blueprint("deep_dive", __name__)


def _llm_options() -> dict:
    return {
        "backend": session.get("llm_backend") or os.environ.get("LLM_BACKEND", "openai"),
        "base_url": session.get("llm_base_url") or os.environ.get("LLM_BASE_URL", ""),
        "model": session.get("llm_model") or os.environ.get("LLM_MODEL", ""),
        "api_key": session.get("llm_api_key") or os.environ.get("LLM_API_KEY", ""),
        "timeout": os.environ.get("LLM_TIMEOUT_SECONDS", ""),
    }


def _load_deck(name: str) -> dict | None:
    try:
        path = resolve_json_path(DECKS_DIR, name)
        deck = read_named_json(path, name)
    except (StorageError, OSError):
        return None
    return deck if isinstance(deck, dict) else None


def _deck_quantity(card) -> int:
    try:
        return max(1, int(card.get("quantity") or 1))
    except (TypeError, ValueError):
        return 1


def _decks_for_page() -> list[dict]:
    decks = []
    for deck in _list_json_files(DECKS_DIR, skip_names=("_tags.json",)):
        if not isinstance(deck, dict) or not deck.get("name"):
            continue
        commander = deck.get("commander") if isinstance(deck.get("commander"), dict) else {}
        decks.append({
            "name": deck.get("name", ""),
            "commander": commander.get("name", ""),
            "count": sum(_deck_quantity(card) for card in (deck.get("cards") or [])
                         if isinstance(card, dict)) + (1 if commander else 0),
        })
    decks.sort(key=lambda item: item["name"].lower())
    return decks


@deep_dive_bp.route("/deck-deep-dive")
def deep_dive_page():
    deck_name = clean_name(request.args.get("deck", ""))
    return render_template(
        "deep_dive.html",
        deck_name=deck_name,
        decks=_decks_for_page(),
    )


def _run_job(job_id: str, name: str, options: dict) -> None:
    def progress(step: int, label: str) -> None:
        review_cache.update(
            job_id, status="running", step=step, label=label
        )

    try:
        review_cache.update(job_id, status="running", step=1, label="Starting…")
        summary = generate_report(name, options=options, progress=progress)
        review_cache.update(
            job_id,
            status="done",
            step=6,
            label="Report ready.",
            result={"report": summary},
        )
    except Exception as exc:  # noqa: BLE001 - surfaced to the page
        review_cache.update(
            job_id,
            status="error",
            step=6,
            label="Report failed.",
            error=str(exc),
        )


@deep_dive_bp.route("/api/deck/deep-dive/generate", methods=["POST"])
def api_generate():
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400
    name = clean_name(body.get("name", ""))
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    if _load_deck(name) is None:
        return jsonify({"error": "Deck not found."}), 404

    use_llm = bool(body.get("use_llm"))
    options = {
        "use_llm": use_llm,
        "verify_llm": bool(body.get("verify_llm")),
        "target_bracket": body.get("target_bracket"),
        "max_adds": body.get("max_adds") or 10,
        "max_cuts": body.get("max_cuts") or 10,
        "llm": _llm_options(),
    }

    if use_llm:
        job_id = review_cache.create_job(total=6)
        thread = threading.Thread(
            target=_run_job, args=(job_id, name, options), daemon=True
        )
        thread.start()
        return jsonify({"success": True, "jobId": job_id}), 202

    try:
        summary = generate_report(name, options=options)
    except (StorageError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    except FileNotFoundError:
        return jsonify({"error": "Deck not found."}), 404
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 500
    return jsonify({"success": True, "report": summary})


@deep_dive_bp.route("/api/deck/deep-dive/progress")
def api_progress():
    job_id = str(request.args.get("jobId", "")).strip()
    data = review_cache.progress(job_id) if job_id else None
    if data is None:
        return jsonify({"error": "Job not found."}), 404
    return jsonify(data)


@deep_dive_bp.route("/api/deck/deep-dive/result")
def api_result():
    job_id = str(request.args.get("jobId", "")).strip()
    job = review_cache.get(job_id) if job_id else None
    if job is None:
        return jsonify({"error": "Job not found."}), 404
    if job.get("status") not in ("done", "error"):
        return jsonify({"error": "Job is not finished."}), 409
    return jsonify({
        "jobId": job_id,
        "status": job.get("status"),
        "error": job.get("error"),
        "report": (job.get("result") or {}).get("report"),
    })


@deep_dive_bp.route("/api/deck/deep-dive/status")
def api_status():
    name = clean_name(request.args.get("deck", ""))
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    deck = _load_deck(name)
    if deck is None:
        return jsonify({"error": "Deck not found."}), 404
    return jsonify({
        **saved_report_summary(name, deck),
        "readiness": deep_dive_readiness(
            deck, llm_available=bool(_llm_options().get("api_key"))
        ),
    })


@deep_dive_bp.route("/api/deck/deep-dive/export")
def api_export():
    name = clean_name(request.args.get("deck", ""))
    if not name:
        return jsonify({"error": "Deck name is required."}), 400
    fmt = str(request.args.get("format", "html")).lower()
    if fmt not in ("html", "json"):
        return jsonify({"error": "format must be html or json."}), 400
    json_path, html_path = report_paths(name)
    path = html_path if fmt == "html" else json_path
    if not os.path.isfile(path):
        return jsonify({"error": "Deep dive report not found."}), 404
    with open(path, "rb") as handle:
        content = handle.read()
    response = make_response(content)
    response.headers["Content-Type"] = (
        "text/html; charset=utf-8" if fmt == "html" else "application/json; charset=utf-8"
    )
    disposition = "inline" if request.args.get("inline") == "1" else "attachment"
    safe = sanitize_filename(name).replace(".json", "")
    response.headers["Content-Disposition"] = (
        f'{disposition}; filename="{safe}-deep-dive.{fmt}"'
    )
    return response
