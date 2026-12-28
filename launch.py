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

    One that ended for lack of memory, for example, doesn't take the others with it. When a service
    can't stay up, the app stops, so that the reason isn't buried under endless tries.

    env overrides this process's environment. dev adds the frontend's server with hot reload.
    """
    env = {**os.environ, **env}
    bridge_port = env.get("BRIDGE_PORT") or "8080"
    # It skips every confirm step, so nothing outside this computer or container may reach it
    env |= {"BRIDGE_HOST": "127.0.0.1", "BRIDGE_PORT": bridge_port, "BRIDGE_URL": f"http://127.0.0.1:{bridge_port}"}
    host, port = env.get("APP_HOST") or "127.0.0.1", env.get("APP_PORT") or "8000"
    backend = [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", host, "--port", port,
               "--timeout-graceful-shutdown", "3"]
    if env.get("TRUSTED_PEER"):
        backend.append("--no-proxy-headers")  # they would replace the address that TRUSTED_PEER is compared with
    services: dict[str, subprocess.Popen] = {}
    started: dict[str, float] = {}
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
                code = services[name].poll()
                if code is None:
                    continue
                reason = "it was killed, probably because memory ran out" if code == -signal.SIGKILL else f"exit code {code}"
                if time.monotonic() - started[name] < STAYS_UP:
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
