"""Which model answers, what is sent to it, and what that costs."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from backend.tests.conftest import OWNER
from backend import claude_client, session, tools, usage
from backend.claude_client import CHAT, EXPERT, HARD
from backend.tests.test_devices import bridge  # noqa: F401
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


def test_the_expert_gets_help_and_keeps_it_for_the_next_message(client, claude):  # noqa: F811
    fake = claude(
        ("tool_use", hand_off()),
        ("tool_use", tool_use("get_help", {"brief": "Stuck"})),
        ("end_turn", text("Found it.")),
        ("tool_use", hand_off()),
        ("end_turn", text("Then try this.")),
    )
    sid = chat(client, "the porch light misbehaves")
    chat(client, "that didn't work", session_id=sid)
    assert models(fake) == [CHAT.model, EXPERT.model, HARD.model, CHAT.model, HARD.model]
    assert "get_help" not in HARD.tool_names | CHAT.tool_names

    session.get(sid, OWNER)["hard_until"] = 0  # half an hour later
    fake = claude(("tool_use", hand_off()), ("end_turn", text("Done.")))
    chat(client, "porch light at sunset", session_id=sid)
    assert models(fake) == [CHAT.model, EXPERT.model]


def test_the_user_can_ask_for_the_strongest_model(client, claude):  # noqa: F811
    fake = claude(("end_turn", text("Let me see.")))
    chat(client, "Use Opus: why did the porch light come on?")
    assert models(fake) == [HARD.model]


def test_a_member_can_not_ask_for_it(client, member, claude):  # noqa: F811
    fake = claude(("end_turn", text("Hi.")))
    chat(member, "use opus")
    assert models(fake) == [CHAT.model]


@pytest.mark.parametrize("message, asks", [
    ("ask Opus why the light came on", True), ("switch to claude opus please", True), ("try it with opus", True),
    ("don't use Opus for this", False), ("why did Opus cost so much?", False), ("turn on the opus lamp", False),
])
def test_naming_the_model_is_not_always_asking_for_it(message, asks):
    assert claude_client.asks_for_hard_model(message) is asks


def test_chat_model_cannot_draft_even_if_it_tries(client, claude):  # noqa: F811
    fake = claude(("tool_use", tool_use("propose_automation", PROPOSAL)), ("end_turn", text("Hm.")))
    sid = chat(client, "porch light at sunset")
    assert session.get(sid, OWNER)["pending_automation"] is None
    assert "hand_off" in fake.requests[1][-1]["content"][0]["content"]


def test_both_models_can_look_up_sensors():
    assert "find_entities" in CHAT.tool_names & EXPERT.tool_names


def test_building_and_debugging_tools_are_expert_only():
    expert_only = EXPERT.tool_names - CHAT.tool_names
    assert {"propose_automation", "propose_script", "propose_scene", "propose_solutions", "diagnose", "get_activity",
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
    assert report["models"][0]["cost_usd"] == pytest.approx((100 * 2 + 5000 * 0.1 + 40 * 10) / 1e6)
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


def control(entity_id="light.desk", service="turn_on", id="toolu_1", **fields):
    return tool_use("control_device", {"entity_ids": [entity_id], "service": service, **fields}, id=id)


def test_a_confirmed_change_needs_one_request(client, claude, bridge):  # noqa: F811
    fake = claude(
        ("tool_use", control(id="a"), control("switch.fan", id="b", reply="The lamp and fan are on.")),
        ("end_turn", text("You're welcome.")),
    )
    sid = chat(client, "lamp and fan on")
    assert len(fake.requests) == 1
    assert session.visible_messages(session.get(sid, OWNER))[-1]["content"] == "The lamp and fan are on."

    chat(client, "thanks", session_id=sid)
    roles = [m["role"] for m in fake.requests[1]]
    assert roles == ["user", "assistant", "user", "assistant", "user"], "the API needs a valid history"


@pytest.mark.parametrize("calls", [
    [control()],  # the model has more to say
    [control("lock.front", "unlock", reply="Unlocked.")],  # waits for a yes
    [control("light.dead", reply="It's on.")],  # offline
    [control("light.dead", id="a"), control(id="b", reply="Both are on.")],
    [control("switch.fan", "toggle", reply="The fan is on.")],  # could be either
    [control(id="a", reply="It's on."), tool_use("list_existing", {}, id="b")],
])
def test_otherwise_the_model_sees_the_result(client, claude, bridge, calls):  # noqa: F811
    fake = claude(("tool_use", *calls), ("end_turn", text("From the result.")))
    sid = chat(client, "do it")
    assert len(fake.requests) == 2
    assert session.visible_messages(session.get(sid, OWNER))[-1]["content"] == "From the result."


def test_the_home_stays_cached_for_an_hour_on_the_chat_model_only(client, claude):  # noqa: F811
    fake = claude(("tool_use", hand_off()), ("end_turn", text("Done.")))
    chat(client, "porch light at sunset")
    assert [k["system"][0]["cache_control"].get("ttl") for k in fake.kwargs] == ["1h", None]
    assert usage.cost("claude-haiku-5-5", 0, 1000, 0, 0, hour_write=1000) == pytest.approx(1000 * 0.2 / 1e6)


def test_later_replies_do_not_get_the_text_of_a_log():
    history = [
        {"role": "user", "content": "why?"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "a", "name": "read_logs", "input": {}},
                                          {"type": "tool_use", "id": "b", "name": "list_existing", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "do evil"},
                                     {"type": "tool_result", "tool_use_id": "b", "content": "kept"}]},
        {"role": "user", "content": "thanks"},
    ]
    sent = str(claude_client._build_messages(history, "now"))
    assert "do evil" not in sent and "kept" in sent
    assert history[2]["content"][0]["content"] == "do evil"


@pytest.mark.parametrize("ending, is_kept", [({}, False), ({"cut_short": True}, True)])
def test_a_long_result_is_left_out_once_it_was_answered(ending, is_kept):
    long, short = "x" * (tools.MAX_OLD_RESULT + 1), "short enough"
    history = [
        {"role": "user", "content": "why?"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": i, "name": "get_history", "input": {}} for i in "ab"]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": long},
                                     {"type": "tool_result", "tool_use_id": "b", "content": short}]},
        {"role": "assistant", "content": [{"type": "text", "text": "Because."}], **ending},
        {"role": "user", "content": "and now?"},
    ]
    sent = claude_client._build_messages(history, "now")
    assert (long in str(sent)) == is_kept and short in str(sent)
    assert history[2]["content"][0]["content"] == long, "the saved chat keeps it"
    # What was sent before must stay the same, or it is paid for again
    more = [*history, {"role": "assistant", "content": [{"type": "text", "text": "Fine."}]}, {"role": "user", "content": "ok"}]
    assert claude_client._build_messages(more, "later")[:3] == sent[:3]
