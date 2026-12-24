"""The running copies of Alfred, and the questions they still have to answer."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import uuid

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import callback

from .const import DOMAIN

ANSWER_SECONDS = 60  # Alfred himself gives up a little earlier, and then says what he did


class NotRunning(Exception):
    """No Alfred is connected, or he disconnected before he answered."""


@dataclass(eq=False)
class Listener:
    connection: websocket_api.ActiveConnection
    message_id: int
    on_home_assistant: bool
    waiting: dict[str, asyncio.Future] = field(default_factory=dict)


class Listeners:
    def __init__(self) -> None:
        self._listeners: list[Listener] = []

    @callback
    def add(self, listener: Listener):
        """Start sending questions to a copy of Alfred. Returns what ends that."""
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            self._listeners.remove(listener)
            for answer in listener.waiting.values():
                if not answer.done():
                    answer.set_exception(NotRunning())

        return remove

    async def ask(self, question: dict) -> dict:
        """Send a question to one Alfred and return the answer. Raises NotRunning or TimeoutError.

        Only one, or a lamp would be toggled twice. The copy that runs on Home Assistant comes
        first, as its sidebar is where people confirm things; otherwise the one that came last.
        """
        if not self._listeners:
            raise NotRunning
        listener = max(reversed(self._listeners), key=lambda item: item.on_home_assistant)
        question_id = uuid.uuid4().hex
        answer = listener.waiting[question_id] = asyncio.get_running_loop().create_future()
        try:
            listener.connection.send_event(listener.message_id, {**question, "id": question_id})
            async with asyncio.timeout(ANSWER_SECONDS):
                return await answer
        finally:
            del listener.waiting[question_id]

    @callback
    def answer(self, question_id: str, answer: dict) -> bool:
        """Pass an answer on. False if nobody waits for it any more."""
        for listener in self._listeners:
            waiting = listener.waiting.get(question_id)
            if waiting and not waiting.done():
                waiting.set_result(answer)
                return True
        return False


@callback
def async_register_commands(hass) -> None:
    websocket_api.async_register_command(hass, _listen)
    websocket_api.async_register_command(hass, _answer)


# Only for administrators: whoever listens hears what people say to Assist, and speaks for Alfred


@websocket_api.websocket_command({
    vol.Required("type"): "alfred/listen",
    vol.Optional("on_home_assistant", default=False): bool,
})
@websocket_api.require_admin
@callback
def _listen(hass, connection, msg) -> None:
    listener = Listener(connection, msg["id"], msg["on_home_assistant"])
    connection.subscriptions[msg["id"]] = hass.data[DOMAIN].add(listener)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({
    vol.Required("type"): "alfred/answer",
    vol.Required("question_id"): str,
    vol.Required("text"): str,
    vol.Optional("expects_reply", default=False): bool,
})
@websocket_api.require_admin
@callback
def _answer(hass, connection, msg) -> None:
    answer = {"text": msg["text"], "expects_reply": msg["expects_reply"]}
    if hass.data[DOMAIN].answer(msg["question_id"], answer):
        connection.send_result(msg["id"])
    else:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Nobody waits for this answer")
