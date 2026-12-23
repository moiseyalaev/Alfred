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
    """Run the app until one of its services stops, then stop the others.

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
    services: list[subprocess.Popen] = []

    def start(command: list, folder: Path = APP) -> subprocess.Popen:
        services.append(subprocess.Popen(command, cwd=folder, env=env))
        return services[-1]

    try:
        _wait_for_bridge(start([BRIDGE]), bridge_port)
        start(backend)
        if dev:
            start(["npm", "run", "dev"], APP / "frontend")
        while all(service.poll() is None for service in services):
            time.sleep(0.5)
        return 1
    finally:
        for service in services:
            service.terminate()
        for service in services:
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
