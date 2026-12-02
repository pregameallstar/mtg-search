"""SQLite storage for MTG Chat sessions and messages."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from typing import Any

from mtg.shared import PROJECT_ROOT

DB_PATH = os.environ.get("CHAT_DB") or os.path.join(
    PROJECT_ROOT, "chat_data", "chat_sessions.sqlite"
)

_initialized_path: str | None = None


def _connect() -> sqlite3.Connection:
    directory = os.path.dirname(DB_PATH)
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    conn = _connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                commander_name TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                tool_events TEXT,
                mentions TEXT,
                created_at REAL NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_messages_session
                ON messages(session_id, id);
            CREATE INDEX IF NOT EXISTS idx_sessions_updated
                ON sessions(updated_at);
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        session_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(sessions)")
        }
        if "commander_name" not in session_columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN commander_name TEXT")
        message_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(messages)")
        }
        if "mentions" not in message_columns:
            conn.execute("ALTER TABLE messages ADD COLUMN mentions TEXT")
        conn.commit()
    finally:
        conn.close()


def _ensure_db() -> None:
    global _initialized_path
    if _initialized_path == DB_PATH:
        return
    init_db()
    _initialized_path = DB_PATH


def get_setting(key: str, default: str = "") -> str:
    _ensure_db()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def set_setting(key: str, value: str) -> None:
    _ensure_db()
    clean = str(value or "").strip()
    conn = _connect()
    try:
        if clean:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (key, clean),
            )
        else:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        conn.commit()
    finally:
        conn.close()


def derive_title(text: str, limit: int = 64) -> str:
    title = " ".join(str(text or "").split())
    title = re.sub(r"\s+([?.!,;:])", r"\1", title)
    if len(title) > limit:
        title = title[: limit - 1].rstrip() + "…"
    return title or "New chat"


def _message_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    for key in ("tool_events", "mentions"):
        raw = item.pop(key, None)
        if raw:
            try:
                item[key] = json.loads(raw)
            except (TypeError, ValueError):
                item[key] = []
        else:
            item[key] = []
    return item


def list_sessions(limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
    _ensure_db()
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT s.id, s.title, s.commander_name, s.created_at, s.updated_at,
                   (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id)
                       AS message_count
            FROM sessions s
            ORDER BY s.updated_at DESC
            LIMIT ? OFFSET ?
            """,
            (
                max(1, min(int(limit), 500)),
                max(0, int(offset)),
            ),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def count_sessions() -> int:
    _ensure_db()
    conn = _connect()
    try:
        row = conn.execute("SELECT COUNT(*) AS c FROM sessions").fetchone()
        return int(row["c"] if row else 0)
    finally:
        conn.close()


def get_session_meta(session_id: str) -> dict[str, Any] | None:
    _ensure_db()
    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT s.id, s.title, s.commander_name, s.created_at, s.updated_at,
                   (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id)
                       AS message_count
            FROM sessions s WHERE s.id = ?
            """,
            (session_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_session(session_id: str) -> dict[str, Any] | None:
    meta = get_session_meta(session_id)
    if meta is None:
        return None
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT id, role, content, tool_events, mentions, created_at
            FROM messages WHERE session_id = ? ORDER BY id
            """,
            (session_id,),
        ).fetchall()
        meta["messages"] = [_message_row(row) for row in rows]
        return meta
    finally:
        conn.close()


def create_session(
    title: str = "New chat", commander_name: str | None = None
) -> dict[str, Any]:
    _ensure_db()
    session_id = uuid.uuid4().hex
    now = time.time()
    clean_title = derive_title(title)
    clean_commander = str(commander_name or "").strip() or None
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO sessions
                (id, title, commander_name, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, clean_title, clean_commander, now, now),
        )
        conn.commit()
        return {
            "id": session_id,
            "title": clean_title,
            "commander_name": clean_commander,
            "created_at": now,
            "updated_at": now,
            "message_count": 0,
        }
    finally:
        conn.close()


def rename_session(session_id: str, title: str) -> bool:
    _ensure_db()
    clean_title = derive_title(title)
    conn = _connect()
    try:
        cursor = conn.execute(
            "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
            (clean_title, time.time(), session_id),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def set_commander(session_id: str, commander_name: str | None) -> bool:
    _ensure_db()
    clean = str(commander_name or "").strip() or None
    conn = _connect()
    try:
        cursor = conn.execute(
            "UPDATE sessions SET commander_name = ?, updated_at = ? WHERE id = ?",
            (clean, time.time(), session_id),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def delete_session(session_id: str) -> bool:
    _ensure_db()
    conn = _connect()
    try:
        cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def delete_messages_after(session_id: str, message_id: int) -> int:
    _ensure_db()
    conn = _connect()
    try:
        cursor = conn.execute(
            "DELETE FROM messages WHERE session_id = ? AND id > ?",
            (session_id, message_id),
        )
        conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE id = ?",
            (time.time(), session_id),
        )
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def replace_messages_after(
    session_id: str,
    message_id: int,
    role: str,
    content: str,
    *,
    tool_events: list[dict[str, Any]] | None = None,
    max_id: int | None = None,
) -> dict[str, Any] | None:
    """Atomically delete messages after ``message_id`` and append a replacement.

    ``max_id`` is the newest message id observed when the request started. If
    another tab has appended since then, this does nothing and returns None, so
    a slow retry cannot delete or duplicate newer messages.
    """
    _ensure_db()
    now = time.time()
    payload = json.dumps(tool_events, ensure_ascii=False) if tool_events else None
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT MAX(id) AS max_id FROM messages WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        current_max = int(row["max_id"] or 0) if row else 0
        if max_id is not None and current_max > int(max_id):
            conn.rollback()
            return None
        cursor = conn.execute(
            "DELETE FROM messages WHERE session_id = ? AND id > ?",
            (session_id, message_id),
        )
        deleted = cursor.rowcount
        inserted = conn.execute(
            """
            INSERT INTO messages
                (session_id, role, content, tool_events, mentions, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (session_id, role, content or "", payload, None, now),
        )
        conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE id = ?",
            (now, session_id),
        )
        conn.commit()
        return {
            "id": inserted.lastrowid,
            "session_id": session_id,
            "role": role,
            "content": content or "",
            "tool_events": tool_events or [],
            "mentions": [],
            "created_at": now,
            "deleted": deleted,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def append_message(
    session_id: str,
    role: str,
    content: str,
    *,
    tool_events: list[dict[str, Any]] | None = None,
    mentions: list[dict[str, Any]] | None = None,
    title_if_empty: str | None = None,
) -> dict[str, Any] | None:
    _ensure_db()
    now = time.time()
    payload = json.dumps(tool_events, ensure_ascii=False) if tool_events else None
    mentions_payload = json.dumps(mentions, ensure_ascii=False) if mentions else None
    conn = _connect()
    try:
        session = conn.execute(
            "SELECT id, title FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if session is None:
            return None
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM messages WHERE session_id = ?", (session_id,)
        ).fetchone()["c"]
        cursor = conn.execute(
            """
            INSERT INTO messages
                (session_id, role, content, tool_events, mentions, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (session_id, role, content or "", payload, mentions_payload, now),
        )
        new_title = session["title"]
        if (
            role == "user"
            and count == 0
            and title_if_empty
            and session["title"] in ("New chat", "Untitled")
        ):
            new_title = derive_title(title_if_empty)
            conn.execute(
                "UPDATE sessions SET title = ? WHERE id = ?", (new_title, session_id)
            )
        conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id)
        )
        conn.commit()
        return {
            "id": cursor.lastrowid,
            "session_id": session_id,
            "role": role,
            "content": content or "",
            "tool_events": tool_events or [],
            "mentions": mentions or [],
            "created_at": now,
            "title": new_title,
        }
    finally:
        conn.close()
