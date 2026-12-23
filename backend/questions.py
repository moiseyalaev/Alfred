"""What someone pressed on the home screen and still has to confirm, such as unlocking a door.

The call waits here, not in the browser, so Confirm can only ever do what was asked about, once,
and within the same two minutes as in the chat. A restart forgets it, which is the safe side.
"""
from __future__ import annotations

import time
import uuid
from typing import Optional

from .devices import PENDING_TTL_SECONDS

_waiting: dict[str, dict] = {}  # by user id: a newer question replaces the older one


def ask(user_id: str, call: dict) -> dict:
    """Keep a call, and return what the page needs to ask about it."""
    question = {"id": uuid.uuid4().hex, "asked_at": time.monotonic(), "call": call}
    _waiting[user_id] = question
    return {"confirm": {"id": question["id"], "text": call["text"]}}


def confirmed(user_id: str, question_id: str) -> Optional[dict]:
    """The call that this person was asked about, or None if it isn't waiting any more."""
    question = _waiting.get(user_id)
    if not question or question["id"] != question_id:
        return None
    del _waiting[user_id]
    return question["call"] if time.monotonic() - question["asked_at"] <= PENDING_TTL_SECONDS else None
