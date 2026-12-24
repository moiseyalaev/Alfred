"""Alfred inside Home Assistant's own voice assistant, Assist, such as behind a phone's power button.

The integration in custom_components/alfred passes on what someone said, and the bridge keeps the
connection to it, so nothing new can reach this app. It goes the way of a chat message, with these
differences:

- Home Assistant says who is speaking. Without a signed-in person there is no answer.
- Assist also opens on a locked phone, so a spoken "yes" confirms nothing. What needs a yes waits
  on that person's home screen, like after a press there.
- For the same reason an admin gets a member's tools and sees what a member may see. Whatever a
  member may not do waits for Confirm too.
- The reply is read aloud, so it is short, and nothing is handed off to the slow, expensive models.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable

import httpx

from . import auth, questions
from . import bridge_client as bridge
from .stopping import Stop

log = logging.getLogger(__name__)

# Answers a message: (session, message, user, stop) -> reply
Reply = Callable[[dict, str, dict, Stop], Awaitable[str]]

MAX_LENGTH = 2000
ANSWER_SECONDS = 50  # the integration waits 60
FORGET_SECONDS = 5 * 60  # Home Assistant starts a new conversation after this too
_RETRY_SECONDS = (1, 60)

FAILED = "Something went wrong in Alfred. His log says what."

_conversations: dict[tuple[str, str], tuple[float, dict]] = {}  # by user and conversation: when last used, session


async def listen_forever(reply: Reply) -> None:
    """Answer questions from Assist, and connect again whenever the bridge or Home Assistant hangs up."""
    running: set[asyncio.Task] = set()
    wait = _RETRY_SECONDS[0]
    try:
        while True:
            connected_at = time.monotonic()
            try:
                async for question in bridge.assist_questions():
                    task = asyncio.create_task(_handle(question, reply))
                    running.add(task)
                    task.add_done_callback(running.discard)
            except (httpx.HTTPError, ValueError) as exc:
                log.debug("assist: %s", exc)
            if time.monotonic() - connected_at > _RETRY_SECONDS[1]:
                wait = _RETRY_SECONDS[0]
            await asyncio.sleep(wait)
            wait = min(wait * 2, _RETRY_SECONDS[1])
    finally:
        for task in running:
            task.cancel()


async def _handle(question: dict, reply: Reply) -> None:
    try:
        text = await answer(question, reply)
    except auth.Refused as exc:
        text = exc.message
    except Exception:
        log.exception("assist: could not answer")
        text = FAILED
    try:
        await bridge.answer_assist(question["id"], text, expects_reply=text.endswith("?"))
    except httpx.HTTPError as exc:
        log.warning("assist: the answer did not reach Home Assistant: %s", exc)


async def answer(question: dict, reply: Reply) -> str:
    """What to say to one question from the integration: {id, text, conversation_id, user_id}."""
    user = await auth.speaking(question.get("user_id"))
    session = _conversation(user["id"], question["conversation_id"])
    stop = Stop()
    timer = asyncio.get_running_loop().call_later(ANSWER_SECONDS, stop.press)
    try:
        text = await reply(session, question["text"][:MAX_LENGTH], user, stop)
    finally:
        timer.cancel()
        # Never left in the session, where a later "yes" would run it
        held = session.pop("pending_action", None)
    if held:
        questions.ask(user["id"], *held["calls"], by_voice=True)
    return _speakable(text) or FAILED


def _conversation(user_id: str, conversation_id: str) -> dict:
    """This person's session for a conversation. It is only kept in memory, and not for long."""
    now = time.monotonic()
    for key in [k for k, (used, _) in _conversations.items() if now - used > FORGET_SECONDS]:
        del _conversations[key]
    key = (user_id, conversation_id)
    _, session = _conversations.get(key) or (
        0, {"history": [], "pending_automation": None, "user_id": user_id, "spoken": True})
    _conversations[key] = (now, session)
    return session


def _speakable(text: str) -> str:
    """Without the Markdown that would be read out."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s*[-*#]+\s+", "", text, flags=re.MULTILINE)
    return re.sub(r"\*\*|`", "", text).strip()
