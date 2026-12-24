"""Tells an admin when the app's spending on Claude passes another few dollars. Uses no model itself."""
from __future__ import annotations

import asyncio
import logging

import httpx

from . import bridge_client, usage

log = logging.getLogger(__name__)

_ID = "alfred_spending"  # in Home Assistant, a new alert replaces the one before
_RETRY_AFTER = (60, 600)  # seconds; Home Assistant may be restarting

_sending: set[asyncio.Task] = set()  # asyncio itself doesn't keep a running task alive


async def _phones() -> list[str]:
    """The phones with the Home Assistant app, by the name of their notify action."""
    services = await bridge_client.get_services()
    return sorted(s for s in services.get("notify", []) if s.startswith("mobile_app_"))


def _target(phones: list[str]) -> str:
    """The chosen phone, or the only one there is. Otherwise "", for Home Assistant's own notifications."""
    chosen = usage.get_alert_phone()
    if chosen == "" or chosen in phones:
        return chosen
    return phones[0] if len(phones) == 1 else ""


async def describe() -> dict:
    """The settings as the spending screen shows them. `phones` is None if Home Assistant doesn't answer."""
    try:
        phones = await _phones()
    except httpx.HTTPError:
        return {"every": usage.get_alert_every(), "phone": "", "phones": None}
    return {"every": usage.get_alert_every(), "phone": _target(phones), "phones": phones}


async def _notify(title: str, message: str) -> str:
    """Send it and return the phone it went to, or "" for Home Assistant's own notifications."""
    phone = _target(await _phones())
    if phone:
        try:
            await bridge_client.notify(phone, _ID, title, message)
            return phone
        except httpx.HTTPError:
            log.warning("spending alert: %s can't be reached, using Home Assistant's notifications", phone)
    await bridge_client.notify("", _ID, title, message)
    return ""


async def send_test() -> str:
    return await _notify("Alfred's spending alert", "This is a test. Real alerts will arrive here.")


def _text() -> str:
    cycle = usage.current_cycle()
    text = f"${cycle['cost_usd']:.2f} spent on the Claude API in this billing cycle."
    by_model: dict[str, float] = {}
    for row in cycle["models"]:
        by_model[row["model"]] = by_model.get(row["model"], 0) + row["cost_usd"]
    if by_model:
        most = max(by_model, key=by_model.get)
        text += f" The largest part: {most}, ${by_model[most]:.2f}."
    return text


async def _send(passed: int) -> None:
    for wait in (*_RETRY_AFTER, None):
        try:
            await _notify(f"Alfred has spent over ${passed}", _text())
            return
        except httpx.HTTPError as exc:
            log.warning("spending alert: could not send it: %s", exc)
        if wait is not None:
            await asyncio.sleep(wait)


def _finished(task: asyncio.Task) -> None:
    _sending.discard(task)
    if not task.cancelled() and task.exception():
        log.error("spending alert failed", exc_info=task.exception())


def send_soon(passed: int) -> None:
    """Send the alert in the background, so that the reply that caused it doesn't wait or fail."""
    task = asyncio.create_task(_send(passed))
    _sending.add(task)
    task.add_done_callback(_finished)


def stop() -> None:
    for task in _sending:
        task.cancel()
