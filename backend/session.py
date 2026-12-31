"""Session store: live dicts in memory, written through to SQLite.

Callers mutate the session dict in place, so they must call save() after each
change. Only the history and the pending draft are stored. Confirmation belongs
to a single request and is never saved, so a restored draft still needs it.

A session belongs to one person. Someone else's id is treated like one that doesn't exist.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional, Tuple

from .config import settings

log = logging.getLogger(__name__)

CUT_OFF = "I was interrupted before the end of this reply. Check whether anything changed, then ask me to go on."

sessions: dict[str, dict[str, Any]] = {}


@contextmanager
def open_db() -> Iterator[sqlite3.Connection]:
    path = Path(settings.session_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        with conn:  # commit on success, roll back on error
            conn.execute(
                "CREATE TABLE IF NOT EXISTS sessions ("
                "id TEXT PRIMARY KEY, history TEXT NOT NULL, pending_automation TEXT NOT NULL, user_id TEXT)"
            )
            yield conn
    finally:
        conn.close()


def init() -> None:
    """Create the database, so a bad path fails at startup rather than mid-chat."""
    with open_db() as conn:
        if "user_id" not in {column[1] for column in conn.execute("PRAGMA table_info(sessions)")}:
            conn.execute("ALTER TABLE sessions ADD COLUMN user_id TEXT")  # made before there were accounts
    Path(settings.session_db_path).chmod(0o600)  # chats say who is home and when


def _end_cut_off_reply(history: list[dict]) -> None:
    """A reply that was running when the backend ended never comes back, so say so to the person and to Claude."""
    if history and history[-1]["role"] == "user":
        history.append({"role": "assistant", "content": [{"type": "text", "text": CUT_OFF}], "cut_short": True})


def get(session_id: str, user_id: str) -> Optional[dict]:
    """Return this person's session from memory or, after a restart, from the database."""
    if session_id not in sessions:
        with open_db() as conn:
            row = conn.execute(
                "SELECT history, pending_automation, user_id FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        if row is None:
            return None
        history = json.loads(row[0])
        _end_cut_off_reply(history)
        sessions[session_id] = {
            "history": history,
            "pending_automation": json.loads(row[1]),
            "user_id": row[2],
        }
    session = sessions[session_id]
    return session if session["user_id"] == user_id else None


def get_or_create(session_id: Optional[str], user_id: str) -> Tuple[str, dict]:
    session = get(session_id, user_id) if session_id else None
    if session is None:
        session_id = str(uuid.uuid4())
        session = sessions[session_id] = {"history": [], "pending_automation": None, "user_id": user_id}
    return session_id, session


def save(session_id: str) -> None:
    """Write a session to the database.

    Does nothing for a cleared session, so a reply that is still streaming can't
    bring it back.
    """
    session = sessions.get(session_id)
    if session is None:
        return
    try:
        with open_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sessions (id, history, pending_automation, user_id) VALUES (?, ?, ?, ?)",
                (session_id, json.dumps(session["history"]), json.dumps(session["pending_automation"]), session["user_id"]),
            )
    except (sqlite3.Error, OSError):
        # The live session still works; losing the chat over a full disk would be worse.
        log.exception("could not save session %s", session_id)


def clear(session_id: str, user_id: str) -> None:
    if get(session_id, user_id) is None:
        return
    sessions.pop(session_id, None)
    with open_db() as conn:
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def clear_all_of(conn: sqlite3.Connection, user_id: str) -> None:
    for session_id in [i for i, s in sessions.items() if s["user_id"] == user_id]:
        del sessions[session_id]
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def give_unowned_to(conn: sqlite3.Connection, user_id: str) -> None:
    """Chats from before there were accounts belong to whoever creates the first one."""
    conn.execute("UPDATE sessions SET user_id = ? WHERE user_id IS NULL", (user_id,))


def visible_messages(session: dict) -> list[dict]:
    """Rebuild the chat bubbles the browser showed: no tool traffic or hidden messages.

    Text from every step of one agent turn goes in a single bubble, as when streaming.
    """
    messages: list[dict] = []
    new_turn = True
    for msg in session["history"]:
        content = msg["content"]
        if msg["role"] == "user":
            if isinstance(content, str):  # a list holds tool results, mid-turn
                new_turn = True
                if not msg.get("hidden"):
                    messages.append({"role": "user", "content": content})
            continue
        text = "\n\n".join(b["text"] for b in content if b["type"] == "text")
        if not text:
            continue
        if new_turn:
            messages.append({"role": "assistant", "content": text})
            new_turn = False
        else:
            messages[-1]["content"] += "\n\n" + text
    return messages
