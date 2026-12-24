"""What someone pressed on the home screen, or asked for aloud, and still has to confirm, such as unlocking a door.

The calls wait here, not in the browser, so Confirm can only ever do what was asked about, once,
and within the same two minutes as in the chat. A restart forgets it, which is the safe side.
"""
from __future__ import annotations

import time
import uuid
from typing import Optional

from .devices import PENDING_TTL_SECONDS

_waiting: dict[str, dict] = {}  # by user id: a newer question replaces the older one


def ask(user_id: str, *calls: dict, show_on_home: bool = False) -> dict:
    """Keep calls, and return what the page needs to ask about them.

    With `show_on_home`, nothing on a page asked for them, so the home screen has to find out by itself.
    """
    question = {"id": uuid.uuid4().hex, "asked_at": time.monotonic(), "calls": calls, "show_on_home": show_on_home}
    _waiting[user_id] = question
    return {"confirm": _for_page(question)}


def _for_page(question: dict) -> dict:
    return {"id": question["id"], "text": "; ".join(c["text"] for c in question["calls"])}


def _is_open(question: dict) -> bool:
    return time.monotonic() - question["asked_at"] <= PENDING_TTL_SECONDS


def for_home(user_id: str) -> Optional[dict]:
    """The question that the home screen should show this person, if any."""
    question = _waiting.get(user_id)
    return _for_page(question) if question and question["show_on_home"] and _is_open(question) else None


def settled(user_id: str, question_id: str) -> Optional[tuple[dict, ...]]:
    """Take the calls that this person was asked about, or None if they aren't waiting any more."""
    question = _waiting.get(user_id)
    if not question or question["id"] != question_id:
        return None
    del _waiting[user_id]
    return question["calls"] if _is_open(question) else None
