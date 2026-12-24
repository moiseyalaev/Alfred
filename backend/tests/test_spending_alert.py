import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from backend import bridge_client, spending_alert, usage
from backend.session import open_db

SONNET = "claude-sonnet-5-6"


def spend(dollars: float, model: str = SONNET) -> int | None:
    """One request that cost this much; Sonnet's output is $10 per million tokens."""
    return usage.record("expert", model, SimpleNamespace(
        input_tokens=0, cache_creation_input_tokens=0, cache_read_input_tokens=0,
        output_tokens=round(dollars * 100_000)))


@pytest.fixture
def sent(monkeypatch):
    """Messages that reached Home Assistant, as (phone, title, message)."""
    messages = []

    async def notify(phone, notification_id, title, message):
        messages.append((phone, title, message))

    monkeypatch.setattr(bridge_client, "notify", notify)
    return messages


@pytest.fixture
def phones(monkeypatch):
    names = ["mobile_app_pixel"]
    monkeypatch.setattr(bridge_client, "get_services", AsyncMock(
        side_effect=lambda: {"notify": [*names, "notify", "smtp"]}))
    return names


def test_alerts_once_at_every_step():
    assert [spend(d) for d in (4.9, 0.2, 0.2, 4.6, 0.2)] == [None, 5, None, None, 10]


def test_a_jump_over_several_steps_is_one_alert():
    assert spend(16) == 15


def test_a_new_amount_counts_from_now_on():
    spend(4)
    usage.set_alert_every(2)
    assert [spend(1), spend(1)] == [None, 6]
    usage.set_alert_every(0)
    assert spend(100) is None


def test_the_last_billing_cycle_does_not_count():
    start, _ = usage.cycle(datetime.now(timezone.utc), usage.get_reset_day())
    spend(4.9)
    with open_db() as conn:
        conn.execute("UPDATE usage SET at = ?", (start.replace(year=start.year - 1).isoformat(),))
    assert spend(0.2) is None


def test_a_model_without_a_price_does_not_alert():
    assert spend(100, model="unknown") is None


async def _deliver(passed):
    spending_alert.send_soon(passed)
    await asyncio.gather(*spending_alert._sending)


def test_says_what_was_spent_and_by_which_model(sent, phones):
    spend(4)
    spend(2.5, "claude-opus-5-6")  # twice the price
    asyncio.run(_deliver(5))
    assert sent == [("mobile_app_pixel", "Alfred has spent over $5",
                     "$9.00 spent on the Claude API in this billing cycle. The largest part: claude-opus-5-6, $5.00.")]


def test_goes_to_home_assistant_when_the_phone_is_unclear_or_gone(sent, phones):
    phones.append("mobile_app_tablet")
    asyncio.run(spending_alert.send_test())
    usage.set_alert_phone("mobile_app_tablet")
    asyncio.run(spending_alert.send_test())
    phones[:] = ["mobile_app_a", "mobile_app_b"]
    asyncio.run(spending_alert.send_test())
    assert [phone for phone, *_ in sent] == ["", "mobile_app_tablet", ""]


def test_a_phone_that_fails_is_replaced_by_home_assistant(monkeypatch, phones):
    tried = []

    async def notify(phone, *_):
        tried.append(phone)
        if phone:
            raise httpx.ConnectError("no")

    monkeypatch.setattr(bridge_client, "notify", notify)
    assert asyncio.run(spending_alert.send_test()) == ""
    assert tried == ["mobile_app_pixel", ""]


def test_tries_again_while_home_assistant_restarts(monkeypatch, sent):
    monkeypatch.setattr(spending_alert, "_RETRY_AFTER", (0, 0))
    monkeypatch.setattr(bridge_client, "get_services", AsyncMock(
        side_effect=[httpx.ConnectError("no"), httpx.ConnectError("no"), {"notify": []}]))
    asyncio.run(_deliver(5))
    assert len(sent) == 1


def test_settings_on_the_spending_screen(client, member, phones):
    url = "/api/usage/alert"
    assert client.get(url).json() == {"every": 5, "phone": "mobile_app_pixel", "phones": ["mobile_app_pixel"]}
    assert client.put(url, json={"every": 10}).json()["phone"] == "mobile_app_pixel"
    assert client.put(url, json={"phone": ""}).json() == {"every": 10, "phone": "", "phones": ["mobile_app_pixel"]}
    for wrong in ({"every": -1}, {"phone": "smtp"}, {"phone": "mobile_app_x/../lock"}):
        assert client.put(url, json=wrong).status_code in (400, 422)
    assert member.get(url).status_code == member.post(f"{url}/test").status_code == 403


def test_settings_can_be_read_without_home_assistant(client):
    assert client.get("/api/usage/alert").json() == {"every": 5, "phone": "", "phones": None}
    assert client.post("/api/usage/alert/test").status_code == 502
