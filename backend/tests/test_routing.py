"""Which model answers, what is sent to it, and what that costs."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from backend.tests.conftest import OWNER
from backend import session, tools, usage
from backend.claude_client import CHAT, EXPERT
from backend.tests.test_session import PROPOSAL, chat, claude, text, tool_use  # noqa: F401


def thinking(signature):
    return SimpleNamespace(type="thinking", thinking="", signature=signature)


def hand_off(brief="Porch light at sunset"):
    return tool_use("hand_off", {"brief": brief}, id="toolu_0")


def models(fake):
    return [k["model"] for k in fake.kwargs]


def test_everyday_messages_never_reach_the_expert(client, claude):  # noqa: F811
    fake = claude(("end_turn", text("Which lamp do you mean?")))
    chat(client, "turn off the lamp")
    assert models(fake) == [CHAT.model]


def test_expert_finishes_the_reply_and_the_next_message_starts_cheap(client, claude):  # noqa: F811
    fake = claude(
        ("tool_use", text("Let me look."), hand_off()),
        ("tool_use", tool_use("propose_automation", PROPOSAL)),
        ("end_turn", text("Confirm if it looks right.")),
        ("end_turn", text("You're welcome.")),
    )
    sid = chat(client, "porch light at sunset")
    chat(client, "thanks", session_id=sid)
    assert models(fake) == [CHAT.model, EXPERT.model, EXPERT.model, CHAT.model]
    assert "specialist" in fake.requests[1][-1]["content"][0]["content"]


def test_chat_model_cannot_draft_even_if_it_tries(client, claude):  # noqa: F811
    fake = claude(("tool_use", tool_use("propose_automation", PROPOSAL)), ("end_turn", text("Hm.")))
    sid = chat(client, "porch light at sunset")
    assert session.get(sid, OWNER)["pending_automation"] is None
    assert "hand_off" in fake.requests[1][-1]["content"][0]["content"]


def test_both_models_can_look_up_sensors():
    assert "find_entities" in CHAT.tool_names & EXPERT.tool_names


def test_building_and_debugging_tools_are_expert_only():
    expert_only = EXPERT.tool_names - CHAT.tool_names
    assert {"propose_automation", "propose_script", "propose_solutions", "diagnose", "get_activity",
            "test_automation"} <= expert_only
    assert tools._CHAT_TOOL_NAMES <= EXPERT.tool_names, "a listed tool no longer exists"


def test_thinking_is_replayed_to_the_same_model_only_and_never_saved(client, claude):  # noqa: F811
    fake = claude(
        ("tool_use", thinking("chat"), hand_off()),
        ("tool_use", thinking("expert"), tool_use("list_versions", {"kind": "automation", "id": "a"})),
        ("end_turn", thinking("last"), text("Done.")),
    )
    sid = chat(client, "porch light at sunset")

    def signatures(messages):
        return [b["signature"] for m in messages if m["role"] == "assistant"
                for b in m["content"] if b["type"] == "thinking"]

    assert signatures(fake.requests[1]) == [], "the expert must not get the chat model's thinking"
    assert signatures(fake.requests[2]) == ["expert"]
    assert signatures(session.get(sid, OWNER)["history"]) == []


def test_live_context_is_sent_once_and_not_saved(client, claude):  # noqa: F811
    fake = claude(("end_turn", text("Hi.")), ("end_turn", text("Hi again.")))
    sid = chat(client, "hello")
    chat(client, "hello again", session_id=sid)
    assert str(fake.requests[1]).count("<current_state>") == 1
    assert "<current_state>" in fake.requests[1][-1]["content"][0]["text"]
    assert "current_state" not in str(session.get(sid, OWNER)["history"])
    assert fake.kwargs[0]["system"] == fake.kwargs[1]["system"], "a changed prompt would miss the cache"


def test_refusal_is_not_an_empty_reply(client, claude):  # noqa: F811
    claude(("refusal",))
    sid = chat(client, "something odd")
    assert "can't help" in session.visible_messages(session.get(sid, OWNER))[-1]["content"]


def test_usage_is_reported_per_model(client, claude):  # noqa: F811
    claude(("tool_use", hand_off()), ("end_turn", text("Done.")))
    chat(client, "porch light at sunset")
    report = client.get("/api/usage").json()
    assert [m["role"] for m in report["models"]] == ["expert", "chat"]  # most expensive first
    # 100 fresh, 5,000 cached and 40 output tokens at each model's price
    assert report["models"][0]["cost_usd"] == pytest.approx((100 * 4 + 5000 * 0.2 + 40 * 20) / 1e6)
    assert report["models"][1]["cost_usd"] == pytest.approx((100 * 0.1 + 5000 * 0.01 + 40 * 0.5) / 1e6)


def test_long_haiku_prompts_cost_more_and_unknown_models_have_no_price():
    assert usage.cost("claude-haiku-5-5", 0, 0, 100_001, 0) == pytest.approx(100_001 * 0.05 / 1e6)
    assert usage.cost("some-new-model", 1, 1, 1, 1) is None


@pytest.mark.parametrize("now, day, start, end", [
    ("2026-12-22", 1, "2026-12-01", "2027-01-01"),
    ("2026-12-22", 28, "2026-11-28", "2026-12-28"),
    ("2027-01-05", 10, "2026-12-10", "2027-01-10"),
    ("2027-02-28", 31, "2027-02-28", "2027-03-31"),
    ("2027-02-27", 31, "2027-01-31", "2027-02-28"),
])
def test_billing_cycle(now, day, start, end):
    def utc(date):
        return datetime.fromisoformat(date).replace(tzinfo=timezone.utc)

    assert usage.cycle(utc(now), day) == (utc(start), utc(end))


def test_only_this_cycle_is_counted_and_the_chosen_day_is_remembered(client, claude):  # noqa: F811
    claude(("end_turn", text("Hi.")))
    sid = chat(client, "hello")
    with session.open_db() as conn:
        conn.execute("INSERT INTO usage VALUES ('2020-01-01T00:00:00+00:00', 'expert', 'm', 1, 0, 0, 1, 99.0)")
    client.delete(f"/api/session/{sid}")

    report = client.get("/api/usage").json()
    assert report["reset_day"] == 1
    assert 0 < report["cost_usd"] < 1, "clearing a chat must not clear what it cost"
    assert report["counting_since"].startswith("2020")

    assert client.put("/api/usage/reset-day", json={"day": 17}).json()["reset_day"] == 17
    assert client.get("/api/usage").json()["resets_at"][8:10] == "17"
    assert client.put("/api/usage/reset-day", json={"day": 32}).status_code == 422
