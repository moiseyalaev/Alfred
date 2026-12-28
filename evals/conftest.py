"""Fixtures for the evals: the virtual home, and a chat with the app running against it."""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager

import httpx
import pytest
import yaml

from evals.fake_claude import FakeClaude
from evals.live_claude import LiveClaude
from evals.sandbox import DEVICES, Sandbox, wait_until


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="use the real Claude model (needs ANTHROPIC_API_KEY)")
    parser.addoption("--model", help="with --live: send every request to this model instead of the app's own choice")


def pytest_configure(config):
    config.addinivalue_line("markers", "scripted(*turns): the model's replies when not run with --live")


def pytest_terminal_summary(terminalreporter, config):
    if live := getattr(config, "live_claude", None):
        terminalreporter.section("model usage")
        for line in live.summary():
            terminalreporter.line(line)


@pytest.fixture(scope="session")
def claude(request):
    """What the app talks to instead of the Claude API: scripted replies, or a pass-through with --live."""
    if not request.config.getoption("--live"):
        server = FakeClaude()
    elif os.environ.get("ANTHROPIC_API_KEY"):
        server = request.config.live_claude = LiveClaude(request.config.getoption("--model"))
    else:
        pytest.exit("--live needs ANTHROPIC_API_KEY", returncode=2)
    yield server
    server.close()


@pytest.fixture(scope="session")
def sandbox(claude):
    env = {"ANTHROPIC_BASE_URL": claude.url}
    if isinstance(claude, FakeClaude):
        env["ANTHROPIC_API_KEY"] = "fake"
    with Sandbox(backend_env=env) as running:
        yield running


class Home:
    """The virtual home as a test sees it: always read from Home Assistant, never from the app."""

    def __init__(self, sandbox: Sandbox):
        self._sandbox = sandbox
        self.state = sandbox.state
        self.set_sensor = sandbox.set_sensor
        self.call = sandbox.call
        self.automations = sandbox.automations
        self.scenes = sandbox.scenes
        self.connect_hub = sandbox.connect_hub
        self.break_hub = sandbox.break_hub
        self.hubs = sandbox.hubs
        self.organized = sandbox.organized
        self.notifications = sandbox.notifications
        self._automations_before = sandbox.automations()

    def add_automation(self, automation_id: str, config: dict) -> str:
        entity_id = self._sandbox.add_automation(automation_id, config)
        self._automations_before = self.automations()
        return entity_id

    @contextmanager
    def reloading(self, automation_id: str):
        """Wait until Home Assistant uses what is saved inside this. It answers before it has reloaded."""
        def loaded_at():
            return next((e["last_changed"] for e in self.all("automation")
                         if e["attributes"].get("id") == automation_id and e["state"] == "on"), None)

        before = loaded_at()
        yield
        wait_until(lambda: loaded_at() not in (None, before), 10, f"{automation_id} to load")

    def save_automation(self, automation_id: str, text: str) -> None:
        """Save it straight to Home Assistant, without the app."""
        with self.reloading(automation_id):
            self._sandbox.ha.post(
                f"/api/config/automation/config/{automation_id}", json=yaml.safe_load(text)).raise_for_status()

    def changed(self) -> dict[str, str]:
        """Devices that are no longer in the state every test starts from."""
        states = self._sandbox.states()
        return {e: states[e] for e, before in DEVICES.items() if states[e] != before}

    def all(self, domain: str) -> list[dict]:
        return [e for e in self._sandbox.ha.get("/api/states").json() if e["entity_id"].startswith(f"{domain}.")]

    def brightness(self, entity_id: str) -> int:
        return self.state(entity_id)["attributes"]["brightness"]

    def rewritten(self) -> dict[str, dict]:
        """Automations that were added or changed, by id."""
        return {i: c for i, c in self.automations().items() if self._automations_before.get(i) != c}

    def becomes(self, entity_id: str, value: str, timeout: float = 10) -> bool:
        try:
            return wait_until(lambda: self.state(entity_id)["state"] == value, timeout, entity_id)
        except TimeoutError:
            return False


class Chat:
    """Talks to the app the way the browser does."""

    def __init__(self, sandbox: Sandbox, app: httpx.Client | None = None):
        self._sandbox = sandbox
        self._app = app or sandbox.app  # signed in as an admin, unless given someone else
        self.session_id: str | None = None
        self.draft: dict | None = None
        self.solutions: dict | None = None
        self.setup: dict | None = None  # the card with a form
        self.waiting_for: list[str] | None = None  # actions held until the user says yes
        self.steps: list[str] = []  # of the last reply: "says" for text, else the tool or "thinking"

    def say(self, message: str, confirmed: bool = False, stop_at: str | None = None,
            leave_at: str | None = None) -> str:
        """Send a message and return the reply. Drafts and cards land on this object.

        `stop_at` is the kind of event, such as "text", at which to press Stop. At `leave_at` the
        page is closed, as Home Assistant does when another part of it is opened.
        """
        self._sandbox.wait_for_bridge()
        self.waiting_for, self.steps = None, []
        reply, finished = "", False
        body = {"message": message, "session_id": self.session_id, "confirmed": confirmed, "request_id": uuid.uuid4().hex}
        with self._app.stream("POST", "/api/chat", json=body, timeout=180) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line.removeprefix("data: "))
                assert "error" not in event, event["error"]
                self.session_id = event.get("session_id", self.session_id)
                reply += event.get("text", "")
                step = event.get("working") or ("says" if event.get("text", "").strip() else None)
                if step and step != (self.steps or [None])[-1]:
                    self.steps.append(step)
                self.draft = event.get("automation", self.draft)
                self.solutions = event.get("solutions", self.solutions)
                self.setup = event.get("setup", self.setup)
                if "pending_action" in event:
                    self.waiting_for = event["pending_action"]["actions"]
                finished = finished or event.get("done", False)
                if leave_at in event:
                    return reply
                if stop_at in event:
                    stop_at = None
                    r = self._app.post("/api/chat/stop", json={"request_id": body["request_id"]})
                    assert r.json() == {"stopped": True}
        assert finished, "the app stopped before the end of its reply"
        return reply

    def come_back(self) -> tuple[list[dict], dict | None]:
        """What a new page gets: the messages, and the reply that no page has shown to its end."""
        data = self._app.get(f"/api/session/{self.session_id}").raise_for_status().json()
        return data["messages"], data["reply"]

    def rest_of(self, reply: dict) -> list[dict]:
        """The events of a reply after those it came back with, once it has ended."""
        r = self._app.get(f"/api/session/{self.session_id}/reply/{reply['id']}",
                          params={"after": len(reply["events"])}, timeout=60).raise_for_status()
        return [json.loads(line.removeprefix("data: ")) for line in r.text.splitlines() if line]

    def workshop(self) -> list[dict]:
        """The automations in the workshop, with what is wrong with each."""
        return self._app.get("/api/workshop", timeout=30).raise_for_status().json()["automations"]

    def validate(self, config: dict, kind: str = "automation") -> dict:
        """What the YAML panel shows for this config."""
        r = self._app.post("/api/validate", json={"yaml": json.dumps(config), "kind": kind}, timeout=30)
        return r.json()

    def confirm(self) -> str:
        """Press Confirm on the draft."""
        assert self.draft, "there is no draft to confirm"
        return self.say("", confirmed=True)

    def history(self, kind: str, entry_id: str) -> list[dict]:
        """The saved versions the History screen shows, newest first."""
        return self._app.get(f"/api/history/{kind}/{entry_id}", timeout=30).json()["versions"]

    def restore(self, version_id: int) -> None:
        """Press Restore on the History screen."""
        r = self._app.post("/api/version/restore", json={"version_id": version_id}, timeout=30)
        assert r.status_code == 200, r.text

    def pick_solution(self, number: int) -> None:
        """Press the button on a solution card, which opens it as a draft."""
        r = self._app.post("/api/solutions/choose", timeout=30, json={
            "session_id": self.session_id, "solutions_id": self.solutions["id"], "number": number,
        })
        assert r.status_code == 200, r.text
        self.draft = r.json()["automation"]

    def start_setup(self) -> dict:
        """Press Start on the card with a form, and return its first step."""
        assert self.setup, "there is no form"
        card = {k: self.setup[k] for k in ("kind", "integration", "id")}
        return self._app.post("/api/setup", json=card, timeout=60).json()

    def fill_in(self, step: dict, **values) -> dict:
        return self._app.post(f"/api/setup/{step['flow']}/{step['flow_id']}", timeout=60,
                              json={"integration": self.setup["integration"], "values": values}).json()

    def cancel_setup(self, step: dict) -> None:
        self._app.delete(f"/api/setup/{step['flow']}/{step['flow_id']}").raise_for_status()

    def leaves_traces_of(self, text: str) -> list[str]:
        """The app's databases and logs that hold this text."""
        files = [*self._sandbox.dir.glob("*.db*"), self._sandbox.dir / "app.log"]
        return [f.name for f in files if text.encode() in f.read_bytes()]

    def _history(self) -> list[dict]:
        if not self.session_id:
            return []
        with sqlite3.connect(self._sandbox.dir / "sessions.db") as db:
            row = db.execute("SELECT history FROM sessions WHERE id = ?", (self.session_id,)).fetchone()
        return json.loads(row[0]) if row else []

    def tool_calls(self) -> list[str]:
        return [b["name"] for m in self._history() if m["role"] == "assistant"
                for b in m["content"] if b["type"] == "tool_use"]

    def tool_results(self) -> str:
        """Everything the tools told the model."""
        return "\n".join(b["content"] for m in self._history() if m["role"] == "user" and isinstance(m["content"], list)
                         for b in m["content"] if b["type"] == "tool_result")

    def model_turns(self) -> int:
        """Requests made to Claude so far. The one reply the app adds itself follows a tool result
        that already had it as `reply`."""
        replies = [m for m in self._history() if m["role"] == "assistant"]
        ready = [b["input"].get("reply") for m in replies for b in m["content"] if b["type"] == "tool_use"]
        return sum(not (len(m["content"]) == 1 and m["content"][0].get("text") in ready) for m in replies)

    def print_transcript(self) -> None:
        """Print every message and tool call; pytest shows it when the test fails."""
        for message in self._history():
            content = message["content"]
            for block in [{"type": "text", "text": content}] if isinstance(content, str) else content:
                if block["type"] == "text":
                    print(f"{message['role']}: {block['text']}")
                elif block["type"] == "tool_use":
                    print(f"  -> {block['name']} {json.dumps(block['input'])}")
                elif block["type"] == "tool_result":
                    print(f"  <- {block['content'][:1500]}")


@pytest.fixture
def home(sandbox) -> Home:
    sandbox.reset()
    return Home(sandbox)


@pytest.fixture
def chat(request, sandbox, home, claude) -> Chat:
    scripted = isinstance(claude, FakeClaude)
    marker = request.node.get_closest_marker("scripted")
    if scripted:
        claude.script = list(marker.args) if marker else []
        claude.errors = []
    talk = Chat(sandbox)
    yield talk
    talk.print_transcript()
    if scripted:
        assert not claude.errors
        assert not claude.script, f"the app never asked for {len(claude.script)} of the scripted replies"
