"""Claude's Messages API, as much of it as Alfred uses: one streamed request.

Not Anthropic's own library, because loading it takes about 50 MB, more than the rest of the backend
together, and several seconds of each start on a small device. This sends the same request.
https://platform.claude.com/docs/en/build-with-claude/streaming describes the events.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import httpx

log = logging.getLogger(__name__)

_VERSION = "2026-10-21"  # of the API; a newer one can remove fields
_LONGEST_WAIT = 60  # seconds before another try, whatever Claude asks for

# What ClaudeError.kind is when the connection failed, next to Claude's own kinds:
# https://platform.claude.com/docs/en/api/errors
NO_CONNECTION = "no_connection"
_KINDS = {401: "authentication_error", 429: "rate_limit_error", 529: "overloaded_error"}


class ClaudeError(Exception):
    """Claude couldn't be asked, or stopped in the middle of an answer. `kind` says why."""

    def __init__(self, kind: str, message: str):
        super().__init__(f"{kind}: {message}")
        self.kind = kind


def _error(text: str, status: int) -> ClaudeError:
    """The error in an answer, or in an event in the middle of one, which has no status of its own."""
    try:
        error = json.loads(text)["error"]
        return ClaudeError(error["type"], error.get("message", ""))
    except (ValueError, KeyError, TypeError):  # such as a page from a proxy
        return ClaudeError(_KINDS.get(status, "api_error" if status >= 500 else f"status {status}"), text[:500])


def _lost(exc: httpx.HTTPError) -> ClaudeError:
    return ClaudeError(NO_CONNECTION, type(exc).__name__)  # its text can quote a header, such as the key


def _wait(tries: int, response: httpx.Response | None) -> float:
    """Seconds before another try: what Claude asks for, else longer each time."""
    try:
        asked = float(response.headers["retry-after"])
    except (AttributeError, KeyError, ValueError):
        asked = 0
    return min(asked, _LONGEST_WAIT) if asked > 0 else min(0.5 * 2 ** tries, 8) * random.uniform(0.75, 1)


def _is_worth_another_try(response: httpx.Response) -> bool:
    if (says := response.headers.get("x-should-retry")) in ("true", "false"):
        return says == "true"
    return response.status_code in (408, 409, 429) or response.status_code >= 500


async def _lines(response: httpx.Response) -> AsyncIterator[bytes]:
    """The lines of an answer. httpx's own would also split at characters that a text can contain, such as U+2028."""
    rest = b""
    async for part in response.aiter_bytes():
        *lines, rest = (rest + part).split(b"\n")
        for line in lines:
            yield line


class Stream:
    """The events of one answer, and the message that they add up to.

    Only the events that Alfred uses, as objects with a `type`: message_start, content_block_start with the
    `content_block`, and each piece of `text` and `thinking`.
    """

    def __init__(self, response: httpx.Response):
        self._response = response
        self.message: SimpleNamespace | None = None  # as far as it has arrived

    async def __aiter__(self) -> AsyncIterator[SimpleNamespace]:
        is_complete = False  # it is read to its end even then, so that the next request can use the connection
        try:
            async for line in _lines(self._response):
                if not line.startswith(b"data:"):
                    continue
                event = json.loads(line.removeprefix(b"data:"))
                if event["type"] == "error":
                    raise _error(json.dumps(event), self._response.status_code)
                is_complete = is_complete or event["type"] == "message_stop"
                if (found := self._add(event)) is not None:
                    yield found
        except httpx.HTTPError as exc:
            if not is_complete:
                raise _lost(exc) from exc
        if not is_complete:
            raise ClaudeError(NO_CONNECTION, "the answer ended too early")

    def _add(self, event: dict) -> SimpleNamespace | None:
        """Add an event to the message, and return what to pass on."""
        kind = event["type"]
        if kind == "message_start":
            self.message = SimpleNamespace(
                type="message", content=[], stop_reason=None, usage=_usage(event["message"]["usage"]))
            return SimpleNamespace(type=kind)
        if kind == "message_delta":
            self.message.stop_reason = event["delta"].get("stop_reason")
            # Totals, so they replace what was there. What doesn't apply is left out or null
            self.message.usage.__dict__.update({
                name: n for name, n in event["usage"].items() if name in _COUNTS and n is not None})
            return None
        if kind == "content_block_start":
            block = SimpleNamespace(**event["content_block"])
            if block.type == "tool_use":
                block.input = ""  # it arrives as pieces of JSON
            self.message.content.append(block)
            return SimpleNamespace(type=kind, content_block=block)
        if kind == "content_block_delta":
            return self._add_piece(self.message.content[event["index"]], event["delta"])
        if kind == "content_block_stop":
            block = self.message.content[event["index"]]
            if block.type == "tool_use":
                block.input = _tool_input(block.input)
        return None

    @staticmethod
    def _add_piece(block: SimpleNamespace, delta: dict) -> SimpleNamespace | None:
        kind = delta["type"]
        if kind == "text_delta":
            block.text += delta["text"]
            return SimpleNamespace(type="text", text=delta["text"])
        if kind == "thinking_delta":
            block.thinking += delta["thinking"]
            return SimpleNamespace(type="thinking", thinking=delta["thinking"])
        if kind == "signature_delta":
            block.signature = delta["signature"]
        elif kind == "input_json_delta":
            block.input += delta["partial_json"]
        return None


_COUNTS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def _usage(counts: dict) -> SimpleNamespace:
    by_duration = counts.get("cache_creation")
    return SimpleNamespace(
        **{name: counts.get(name) for name in _COUNTS},
        cache_creation=SimpleNamespace(ephemeral_1h_input_tokens=by_duration.get("ephemeral_1h_input_tokens") or 0)
        if by_duration else None,
    )


def _tool_input(text: str) -> Any:
    try:
        return json.loads(text) if text else {}
    except ValueError:  # cut off at max_tokens, so it never runs
        return {}


class Client:
    """Asks Claude. While Claude answers, something arrives every few seconds, so a long silence is a lost connection."""

    def __init__(self, api_key: str, tries: int = 5):
        self._url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"
        self._headers = {"x-api-key": api_key.strip(), "anthropic-version": _VERSION, "content-type": "application/json"}
        self._tries = tries
        self._http: httpx.AsyncClient | None = None

    @asynccontextmanager
    async def stream(self, extra_headers: dict[str, str] | None = None, **request: Any) -> AsyncIterator[Stream]:
        """Send a request and yield its answer. Raises ClaudeError.

        One that is refused because Claude is busy, or doesn't arrive, is sent again after a growing wait.
        """
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=httpx.Timeout(120, connect=15))
        response = await self._send({**self._headers, **(extra_headers or {})}, json.dumps(request | {"stream": True}))
        try:
            yield Stream(response)
        finally:
            await response.aclose()

    async def _send(self, headers: dict[str, str], body: str) -> httpx.Response:
        for tries in range(self._tries):
            is_last = tries == self._tries - 1
            response = None
            try:
                response = await self._http.send(
                    self._http.build_request("POST", self._url, headers=headers, content=body), stream=True)
                if response.is_success:
                    return response
                await response.aread()
                problem = _error(response.text, response.status_code)
                if is_last or not _is_worth_another_try(response):
                    raise problem
            except httpx.HTTPError as exc:
                problem = _lost(exc)
                if is_last:
                    raise problem from exc
            finally:
                if response is not None and not response.is_success:
                    await response.aclose()
            log.info("asking Claude again: %s", problem)
            await asyncio.sleep(_wait(tries, response))
        raise AssertionError("unreachable")

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
