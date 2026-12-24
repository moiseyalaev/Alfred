"""The spending alert, from a paid reply to the phone. Claude has no part in it, so only with scripted replies."""
import sqlite3
from datetime import datetime, timezone

import pytest

from evals.fake_claude import FakeClaude


@pytest.fixture(autouse=True)
def fake(claude):
    if not isinstance(claude, FakeClaude):
        pytest.skip("doesn't depend on what Claude says")


@pytest.fixture
def almost_five_dollars(sandbox):
    """Spending that the next request, however small, takes past $5."""
    sandbox.app.get("/api/usage").raise_for_status()  # creates the table if nothing was spent yet
    with sqlite3.connect(sandbox.dir / "sessions.db") as db:
        [spent] = db.execute("SELECT COALESCE(SUM(cost), 0) FROM usage").fetchone()
        now = datetime.now(timezone.utc).isoformat()
        db.execute("INSERT INTO usage VALUES (?, 'hard', 'claude-opus-5-6', 0, 0, 0, 0, ?)", (now, 4.99999999 - spent))
    yield
    with sqlite3.connect(sandbox.dir / "sessions.db") as db:
        db.execute("DELETE FROM usage WHERE role = 'hard'")


@pytest.mark.scripted(["Hello."])
def test_the_phone_hears_when_spending_passes_five_dollars(sandbox, home, chat, almost_five_dollars):
    home.call("notify.mobile_app_new_phone", message="nothing yet")
    assert chat.say("hello there") == "Hello."
    assert home.becomes(
        "virtual_hub.new_phone",
        "$5.00 spent on the Claude API in this billing cycle. The largest part: claude-opus-5-6, $5.00.")


def test_home_assistant_accepts_both_ways_to_send(sandbox, home):
    alert = "/api/usage/alert"
    assert sandbox.app.get(alert).json()["phones"] == ["mobile_app_new_phone"]
    assert sandbox.app.post(f"{alert}/test").json() == {"phone": "mobile_app_new_phone"}
    try:
        sandbox.app.put(alert, json={"phone": ""}).raise_for_status()
        assert sandbox.app.post(f"{alert}/test", timeout=30).json() == {"phone": ""}
    finally:
        sandbox.app.put(alert, json={"phone": "mobile_app_new_phone"})
