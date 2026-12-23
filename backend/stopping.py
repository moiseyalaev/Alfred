"""The Stop button: ends a reply that is still running, together with the paid request behind it.

The browser names each request, because a new chat has no session id until its reply starts.
Closing the connection would not do as a Stop: it could cut a write to Home Assistant in half,
and the chat would not know what had already happened.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Coroutine
from contextlib import aclosing
from typing import Any, Optional, TypeVar
from weakref import WeakValueDictionary

T = TypeVar("T")


class Stopped(Exception):
    """The person pressed Stop before this was finished."""


class Stop:
    """Whether the person has pressed Stop during one reply."""

    def __init__(self):
        self._event = asyncio.Event()

    @property
    def pressed(self) -> bool:
        return self._event.is_set()

    def press(self) -> None:
        self._event.set()

    async def until(self, work: Coroutine[Any, Any, T]) -> T:
        """The result of `work`. Stop cancels it and raises Stopped."""
        task = asyncio.create_task(work)
        pressed = asyncio.create_task(self._event.wait())
        try:
            await asyncio.wait({task, pressed}, return_when=asyncio.FIRST_COMPLETED)
            if not task.done():
                raise Stopped
            return task.result()
        finally:
            pressed.cancel()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)  # let it clean up

    async def each(self, items: AsyncIterator[T]) -> AsyncIterator[T]:
        """Pass items on. Stop ends whatever produces them and raises Stopped."""
        end = object()

        async def following():
            return await anext(items, end)

        async with aclosing(items):
            while True:
                if self.pressed:
                    raise Stopped
                item = await self.until(following())
                if item is end:
                    return
                yield item


# Each entry disappears together with the reply that holds it
_running: WeakValueDictionary[tuple[str, str], Stop] = WeakValueDictionary()


def start(user_id: str, request_id: Optional[str]) -> Stop:
    stop = Stop()
    if request_id:
        _running[user_id, request_id] = stop
    return stop


def press(user_id: str, request_id: str) -> bool:
    """Stop this person's request. False if it isn't running."""
    stop = _running.get((user_id, request_id))
    if stop is None:
        return False
    stop.press()
    return True
