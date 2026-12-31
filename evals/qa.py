"""The virtual home for QA: stays up while an agent uses the app in a browser, and can be steered from outside.

`python -m evals.qa` starts it. `.claude/skills/qa/scripts/alfred.mjs` is the other half, and
`.claude/skills/qa/SKILL.md` says how to use both. Everything goes through one address on this computer:

    POST /  {"do": "set_sensor", "with": ["sensor.desk_illuminance", "300"]}

`do` is a method of `Controls`. Claude's replies are scripted (free), unless started with --live.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from evals.fake_claude import KEEPS_GOING, FakeClaude, note
from evals.live_claude import LiveClaude
from evals.sandbox import PASSWORD, USERNAME, Sandbox
from launch import STAYS_UP

# Of the sandbox, what a QA script may call
HOME = {
    "state", "states", "call", "set_sensor", "rename", "notifications", "share_with_assist", "automations", "scenes",
    "add_automation", "connect_hub", "hubs", "break_hub", "organized", "wait_for_bridge",
}
# Lines worth a look, without what the virtual home always says
TROUBLE = re.compile(r"\b(ERROR|CRITICAL|WARNING)\b|\" 5\d\d|Alfred's \w+ stopped|panic:|(?i:\b(failed|error|lost)\b)")
ALWAYS = re.compile(r"We found a custom integration|Failed to load services.yaml for integration: virtual_hub|a registry changed")


def _worth_a_look(text: str, everything: bool) -> list[str]:
    lines, in_traceback = [], False
    for line in text.splitlines():
        if line.startswith("Traceback"):
            in_traceback = True
        ends_traceback = in_traceback and line and not line.startswith((" ", "Traceback"))
        in_traceback = in_traceback and not ends_traceback
        # Of a traceback, only the error at its end. The file has the rest
        if everything or ends_traceback or (TROUBLE.search(line) and not in_traceback and not ALWAYS.search(line)):
            lines.append(line)
    return lines


def _draft_id(request: dict) -> str:
    """The draft's id: in the tool result right after proposing or picking it, later in the live context."""
    newest = request["messages"][-1]["content"]
    text = newest if isinstance(newest, str) else "\n".join(str(b.get("text") or b.get("content")) for b in newest)
    found = re.search(r"\(id=(\w+)\)", text) or re.search(r"^ID: (.+)$", text, re.M)
    if not found:
        raise ValueError("$DRAFT is used, but there is no draft")
    return found[1]


def _turn(blocks: list, told: list[str]):
    """A turn of Claude, from JSON: a text, {"note": …}, {"tool": …, "input": …} or "KEEPS_GOING".

    What the app's tools answered before it is added to `told`.
    """
    def play(request: dict) -> list:
        newest = request["messages"][-1]["content"]
        told.extend(str(b["content"])[:500] for b in newest if isinstance(b, dict) and b["type"] == "tool_result")
        turn = []
        for block in blocks:
            if isinstance(block, str):
                turn.append(KEEPS_GOING if block == "KEEPS_GOING" else block)
            elif "note" in block:
                turn.append(note(block["note"]))
            else:
                text = json.dumps(block.get("input", {}))
                turn.append((block["tool"], json.loads(text.replace("$DRAFT", _draft_id(request)) if "$DRAFT" in text else text)))
        return turn
    return play


class Controls:
    def __init__(self, sandbox: Sandbox, claude: FakeClaude | LiveClaude):
        self._sandbox, self._claude = sandbox, claude
        self._told: list[str] = []
        self._started = dict.fromkeys(("bridge", "backend"), time.monotonic())

    def info(self) -> dict:
        """Where everything is."""
        return {"app": self._sandbox.app_url, "username": USERNAME, "password": PASSWORD,
                "logs": str(self._sandbox.dir), "live": isinstance(self._claude, LiveClaude)}

    def reset(self) -> None:
        """Put the home back to how it started, and forget the script. Chats and accounts stay."""
        if isinstance(self._claude, FakeClaude):
            self.script()
        self._sandbox.reset()
        self._sandbox.wait_for_bridge()

    def script(self, *turns: list) -> None:
        """What Claude answers next, instead of whatever was left. With --live the real one answers."""
        if isinstance(self._claude, FakeClaude):
            self._told.clear()
            self._claude.script[:] = [_turn(t, self._told) for t in turns]
            self._claude.errors.clear()

    def script_left(self) -> dict:
        """What the app never asked for, what it asked for without a scripted reply, and what its tools answered."""
        if isinstance(self._claude, LiveClaude):
            return {"unused": 0, "errors": [], "told": []}
        return {"unused": len(self._claude.script), "errors": list(self._claude.errors), "told": self._told}

    def cost(self) -> list[str]:
        return self._claude.summary() if isinstance(self._claude, LiveClaude) else ["Scripted replies: $0"]

    def add_member(self, username: str = "mia", password: str = "mias-long-password") -> dict:
        """An account that isn't an admin. The same one again if it is there already."""
        app = self._sandbox.app
        if username not in {u["username"] for u in app.get("/api/users").raise_for_status().json()["users"]}:
            app.post("/api/users", json={
                "username": username, "name": username.title(), "password": password, "role": "member"}).raise_for_status()
        return {"username": username, "password": password}

    def app(self, method: str, path: str, body: dict | None = None) -> dict:
        """What the app's API says to a signed-in admin, to compare with the screen."""
        r = self._sandbox.app.request(method, path, json=body)
        return {"status": r.status_code, "body": r.json() if r.content else None}

    def log_mark(self) -> dict[str, int]:
        """Where the logs end now, for `log`."""
        return {p.name: p.stat().st_size for p in Path(self._sandbox.dir).glob("*.log")}

    def log(self, since: dict[str, int] | None = None, everything: bool = False) -> list[str]:
        """The lines worth a look since `log_mark`, or all of them."""
        lines = []
        for path in sorted(Path(self._sandbox.dir).glob("*.log")):
            with path.open("rb") as file:
                file.seek((since or {}).get(path.name, 0))
                text = file.read().decode(errors="replace")
            lines += [f"{path.stem}: {line}" for line in _worth_a_look(text, everything)]
        return lines

    def _services(self) -> dict[str, int]:
        """The process ids of the bridge and the backend."""
        rows = [r.split(None, 2) for r in subprocess.check_output(["ps", "-axo", "pid=,ppid=,command="], text=True).splitlines()]
        launcher = str(self._sandbox._processes[-1].pid)
        return {"bridge" if "ha-bridge" in command else "backend": int(pid) for pid, parent, command in rows if parent == launcher}

    def memory(self) -> dict[str, int]:
        """Resident memory of Alfred's processes, in MB."""
        return {name: int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)], text=True)) // 1024
                for name, pid in self._services().items()}

    def kill(self, name: str) -> None:
        """End the `bridge` or `backend` the way Linux does when memory runs out.

        Waits until it has been up for a minute, because launch.py starts it again only then.
        """
        time.sleep(max(0, self._started[name] + STAYS_UP + 2 - time.monotonic()))
        os.kill(self._services()[name], signal.SIGKILL)
        self._started[name] = time.monotonic()


def _serve(controls: Controls, port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            try:
                asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                name, args = asked["do"], asked.get("with", [])
                if name in HOME:
                    method = getattr(controls._sandbox, name)
                elif not name.startswith("_") and name in vars(Controls):
                    method = getattr(controls, name)
                else:
                    raise ValueError(f"there is no {name}")
                # The last argument may be an object with the data of an action
                more = args.pop() if name == "call" and args and isinstance(args[-1], dict) else {}
                status, answer = 200, {"result": method(*args, **more)}
            except Exception as exc:
                status, answer = 400, {"error": f"{type(exc).__name__}: {exc}"}
            body = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8765, help="port to steer it with (default 8765)")
    parser.add_argument("--app-port", type=int, help="port for the app (default: a free one)")
    parser.add_argument("--live", action="store_true", help="use the real Claude model. Costs money")
    args = parser.parse_args()
    if args.live and not os.environ.get("ANTHROPIC_API_KEY"):
        parser.error("--live needs ANTHROPIC_API_KEY")
    claude = LiveClaude() if args.live else FakeClaude()
    env = {"ANTHROPIC_BASE_URL": claude.url, **({} if args.live else {"ANTHROPIC_API_KEY": "fake"})}
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    started = time.monotonic()
    with Sandbox(app_port=args.app_port, backend_env=env) as sandbox:
        controls = Controls(sandbox, claude)
        print(f"Ready after {time.monotonic() - started:.0f}s: {sandbox.app_url}, steer it at http://127.0.0.1:{args.port}\n"
              f"Logs: {sandbox.dir}", flush=True)
        try:
            _serve(controls, args.port)
        except KeyboardInterrupt:
            print("\n".join(controls.cost()), flush=True)
    claude.close()


if __name__ == "__main__":
    main()
