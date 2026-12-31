"""Starts Alfred: the bridge, then the backend. Every way to run the app goes through here.

`just run`, `just dev`, the Docker image, the Home Assistant app (homeassistant-app/start.py) and
the evals differ only in the environment variables they set; see "Configuration" in README.md.
Uses only the standard library, so that any Python can run it.
"""
from __future__ import annotations

import argparse
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parent
BRIDGE = APP / "ha-bridge/bin/ha-bridge"
STAYS_UP = 60  # seconds; a service that ends sooner would only end again
WAIT_FOR_MEMORY = (5, 15, 30, 60)  # seconds before each try, while a service is killed again and again
# So that what is freed goes back to the system at once, instead of being kept for the next time.
# The bridge (Go) tidies up at 1.5 instead of 2 times what it needs.
USE_LITTLE_MEMORY = {
    "MALLOC_ARENA_MAX": "1", "MALLOC_TRIM_THRESHOLD_": "65536", "MALLOC_MMAP_THRESHOLD_": "65536", "GOGC": "50",
}


def _wait_for_bridge(bridge: subprocess.Popen, port: str) -> None:
    """The backend asks the bridge for Home Assistant's version once, when it starts."""
    for _ in range(50):
        if bridge.poll() is not None:
            return
        try:
            socket.create_connection(("127.0.0.1", int(port)), timeout=1).close()
            return
        except OSError:
            time.sleep(0.1)


def run(env: dict[str, str], dev: bool = False) -> int:
    """Run the app until it is stopped, and start a service again when it ends by itself.

    One that ended for lack of memory, for example, doesn't take the others with it, and is tried for as
    long as it takes, because memory comes back. When a service can't stay up for another reason, the app
    stops, so that the reason isn't buried under endless tries.

    env overrides this process's environment. dev adds the frontend's server with hot reload.
    """
    env = {**USE_LITTLE_MEMORY, **os.environ, **env}
    bridge_port = env.get("BRIDGE_PORT") or "8080"
    # It skips every confirm step, so nothing outside this computer or container may reach it
    env |= {"BRIDGE_HOST": "127.0.0.1", "BRIDGE_PORT": bridge_port, "BRIDGE_URL": f"http://127.0.0.1:{bridge_port}"}
    host, port = env.get("APP_HOST") or "127.0.0.1", env.get("APP_PORT") or "8000"
    backend = [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", host, "--port", port,
               "--timeout-graceful-shutdown", "3", "--ws", "none"]
    if env.get("TRUSTED_PEER"):
        backend.append("--no-proxy-headers")  # they would replace the address that TRUSTED_PEER is compared with
    services: dict[str, subprocess.Popen] = {}
    started: dict[str, float] = {}
    killed: dict[str, int] = {}  # how often in a row, soon after a start
    due: dict[str, float] = {}  # when to start those that wait for memory
    commands = {"bridge": ([BRIDGE], APP), "backend": (backend, APP)}
    if dev:
        commands["frontend"] = (["npm", "run", "dev"], APP / "frontend")

    def start(name: str) -> None:
        command, folder = commands[name]
        services[name], started[name] = subprocess.Popen(command, cwd=folder, env=env), time.monotonic()
        if name == "bridge":
            _wait_for_bridge(services[name], bridge_port)

    try:
        for name in commands:
            start(name)
        while True:
            for name in commands:
                if name in due:
                    if time.monotonic() >= due[name]:
                        del due[name]
                        start(name)
                    continue
                code = services[name].poll()
                if code is None:
                    continue
                was_killed = code == -signal.SIGKILL
                reason = "it was killed, probably because memory ran out" if was_killed else f"exit code {code}"
                ended_soon = time.monotonic() - started[name] < STAYS_UP
                killed[name] = killed.get(name, 0) + 1 if ended_soon else 0
                if ended_soon and was_killed:
                    wait = WAIT_FOR_MEMORY[min(killed[name], len(WAIT_FOR_MEMORY)) - 1]
                    print(f"Alfred's {name} stopped ({reason}). Trying again in {wait} seconds.", flush=True)
                    due[name] = time.monotonic() + wait
                    continue
                if ended_soon:
                    print(f"Alfred's {name} stopped soon after its start ({reason}), so Alfred stops.", flush=True)
                    return 1
                print(f"Alfred's {name} stopped ({reason}). Starting it again.", flush=True)
                start(name)
            time.sleep(0.5)
    finally:
        for service in services.values():
            service.terminate()
        for service in services.values():
            try:
                service.wait(timeout=6)
            except subprocess.TimeoutExpired:
                service.kill()


def stop_cleanly() -> None:
    """Let Docker, Home Assistant and `kill` stop the services too, not only this process."""
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Alfred")
    parser.add_argument("--host", help="address to listen on, instead of APP_HOST")
    parser.add_argument("--dev", action="store_true", help="also serve the frontend with hot reload on :5173")
    args = parser.parse_args()
    stop_cleanly()
    try:
        return run({"APP_HOST": args.host} if args.host else {}, args.dev)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
