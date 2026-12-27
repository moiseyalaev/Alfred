"""Replies that run on their own, whether or not a page is showing them.

Home Assistant throws the page away whenever another part of it is opened. A reply goes on without
it, and the page picks it up again when it is back: everything so far, and then the rest.

Only the newest reply of a chat is kept, in memory, until a page says that it has shown all of it.
The history can't stand in for it, because it has only the text and not the cards.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Optional

from .stopping import Stop

log = logging.getLogger(__name__)

FAILED = "Something went wrong, so Alfred couldn't finish. Try again."

_newest: dict[str, Reply] = {}  # by session id


class Reply:
    """One reply: the SSE lines it has produced so far, and the task that produces them."""

    def __init__(self, lines: AsyncIterator[str], stop: Stop, request_id: Optional[str], asked: int):
        self.id = request_id or uuid.uuid4().hex
        self.asked = asked  # how much of the history came before this reply
        self.stop = stop  # stopping.py forgets it when nothing holds it any more
        self.is_finished = False
        self._lines: list[str] = []
        self._news = asyncio.Event()
        self.task = asyncio.create_task(self._run(lines))

    async def _run(self, lines: AsyncIterator[str]) -> None:
        try:
            async for line in lines:
                self._add(line)
        except Exception:
            log.exception("a reply failed")
            self._add(f"data: {json.dumps({'error': FAILED})}\n\n")
        self.is_finished = True
        self._add('data: {"done": true}\n\n')

    def _add(self, line: str) -> None:
        self._lines.append(line)
        self._news.set()
        self._news = asyncio.Event()

    @property
    def events(self) -> list[dict]:
        return [json.loads(line.removeprefix("data: ")) for line in self._lines]

    async def follow(self, after: int = 0) -> AsyncIterator[str]:
        """The lines after the first `after`, until the reply ends. Leaving doesn't end the reply."""
        while True:
            while after < len(self._lines):
                yield self._lines[after]
                after += 1
            if self.is_finished:
                return
            await self._news.wait()


def start(session_id: str, session: dict, lines: AsyncIterator[str], stop: Stop, request_id: Optional[str]) -> Reply:
    reply = _newest[session_id] = Reply(lines, stop, request_id, asked=len(session["history"]))
    return reply


def newest(session_id: str, reply_id: Optional[str] = None) -> Optional[Reply]:
    """The newest reply of this chat. With `reply_id`, only if it is that one."""
    reply = _newest.get(session_id)
    return reply if reply and reply_id in (None, reply.id) else None


def forget(session_id: str) -> Optional[Reply]:
    """Drop the newest reply of this chat, and stop it if it is still running."""
    reply = _newest.pop(session_id, None)
    if reply:
        reply.stop.press()
    return reply


async def make_way(session_id: str) -> None:
    """End the chat's running reply before the next begins: two would mix up its history."""
    reply = forget(session_id)
    if reply and not reply.is_finished:
        await asyncio.wait({reply.task})
