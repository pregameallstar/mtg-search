"""In-memory job cache for Deck Doctor reviews.

Review runs happen on a daemon thread; the browser polls progress and then fetches
the result. Jobs are capped so abandoned reviews cannot grow memory without bound.

This store is process-local. It matches the current single-process deployment
(``python app.py`` inside the container); running the app under multiple workers
would require a shared job store so polling lands on the worker that ran the job.
"""

from __future__ import annotations

import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Mapping

_CAP = 25
# Completed jobs are kept briefly so the UI can fetch a result after polling
# finishes; expired terminal jobs are evicted before anything still running.
_TERMINAL_TTL_SECONDS = 3600
_lock = threading.Lock()
_jobs: "OrderedDict[str, dict[str, Any]]" = OrderedDict()

_TERMINAL_STATUSES = ("done", "error")


def _age_seconds(job: Mapping[str, Any], now: datetime) -> float:
    try:
        created = datetime.fromisoformat(str(job.get("createdAt") or "").replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return (now - created).total_seconds()
    except (TypeError, ValueError):
        return 0.0


def _evict_one(now: datetime) -> bool:
    """Evict one job: expired terminal, then oldest terminal, then running."""
    for job_id, job in list(_jobs.items()):
        if job.get("status") in _TERMINAL_STATUSES and _age_seconds(job, now) >= _TERMINAL_TTL_SECONDS:
            del _jobs[job_id]
            return True
    for job_id, job in list(_jobs.items()):
        if job.get("status") in _TERMINAL_STATUSES:
            del _jobs[job_id]
            return True
    # A running/queued job is only dropped when there is nothing terminal left;
    # callers should size the cap above realistic concurrent use.
    if _jobs:
        _jobs.popitem(last=False)
        return True
    return False


def create_job(*, total: int = 5) -> str:
    job_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc).isoformat()
    with _lock:
        # Expire stale terminal jobs even when the cap has not been reached.
        current = datetime.now(timezone.utc)
        for stale_id, stale in list(_jobs.items()):
            if (stale.get("status") in _TERMINAL_STATUSES
                    and _age_seconds(stale, current) >= _TERMINAL_TTL_SECONDS):
                del _jobs[stale_id]
        _jobs[job_id] = {
            "jobId": job_id,
            "status": "queued",
            "step": 0,
            "total": total,
            "label": "Queued…",
            "error": None,
            "result": None,
            "createdAt": now,
        }
        while len(_jobs) > _CAP:
            if not _evict_one(current):
                break
    return job_id


def update(job_id: str, **fields: Any) -> None:
    with _lock:
        job = _jobs.get(job_id)
        if job is not None:
            job.update(fields)


def get(job_id: str) -> dict[str, Any] | None:
    with _lock:
        job = _jobs.get(job_id)
        return dict(job) if job is not None else None


def remove(job_id: str) -> None:
    with _lock:
        _jobs.pop(job_id, None)


def progress(job_id: str) -> dict[str, Any] | None:
    job = get(job_id)
    if job is None:
        return None
    return {
        "jobId": job_id,
        "status": job["status"],
        "step": job["step"],
        "total": job["total"],
        "label": job["label"],
        "error": job.get("error"),
    }
