"""Runs the app inside Home Assistant: turns its settings into ours, then keeps both services up.

Home Assistant passes the settings in /data/options.json and a token in SUPERVISOR_TOKEN.
/data is kept across updates and included in backups. /config is the app's folder under
app_configs, which the user can reach with a file editor.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

APP = Path(__file__).resolve().parent
BRIDGE = APP / "ha-bridge"
DATA = Path("/data")
INBOX = Path("/config")
DATABASES = ("sessions.db", "versions.db")

SUPERVISOR_URL = "http://supervisor"
SUPERVISOR = "172.30.32.2"  # the same in every installation; all ingress requests come from it
PORT = "8099"  # where ingress expects the app
BRIDGE_PORT = "8080"


def environment(options: dict, token: str, simulator: Path) -> dict[str, str]:
    """What the bridge and the backend read; see "Configuration" in README.md."""
    return {
        "ANTHROPIC_API_KEY": options["anthropic_api_key"],
        "EXPERT_MODEL": options["expert_model"],
        "HA_URL": f"{SUPERVISOR_URL}/core",
        "HA_TOKEN": token,
        "TRUSTED_PEER": SUPERVISOR,
        "BRIDGE_HOST": "127.0.0.1",  # it skips every confirm step, so nothing outside may reach it
        "BRIDGE_PORT": BRIDGE_PORT,
        "BRIDGE_URL": f"http://127.0.0.1:{BRIDGE_PORT}",
        "SESSION_DB_PATH": str(DATA / "sessions.db"),
        "VERSION_DB_PATH": str(DATA / "versions.db"),
        "SIMULATOR_PYTHON": str(simulator / "bin/python"),
    }


def import_databases() -> None:
    """Take over databases the user copied from another computer, keeping the ones they replace."""
    for name in DATABASES:
        source, target = INBOX / name, DATA / name
        if not source.is_file():
            continue
        try:
            db = sqlite3.connect(source)
            try:
                healthy = db.execute("PRAGMA quick_check").fetchone() == ("ok",)
            finally:
                db.close()
        except sqlite3.DatabaseError:
            healthy = False
        if not healthy:
            print(f"Did not import {name}: the copy is damaged or incomplete. Copy it again and restart the app.")
            continue
        if target.exists():
            target.replace(target.with_suffix(".db.before-import"))
        shutil.move(source, target)
        print(f"Imported {name}")


def install_simulator(target: Path) -> None:
    """Install Home Assistant's engine for simulated test runs. The app works meanwhile."""
    print("Installing the simulator. This takes a few minutes; the app already works.")
    partial = target.with_name(target.name + ".partial")
    env = {"PATH": os.environ["PATH"], "HOME": "/tmp"}  # packages from the internet don't get to see the token
    try:
        subprocess.run([sys.executable, "-m", "venv", "--clear", partial], env=env, check=True)
        subprocess.run([
            partial / "bin/python", "-m", "pip", "install", "--quiet", "--no-cache-dir",
            "-r", APP / "simulator/requirements.txt",
        ], env=env, check=True)
        partial.rename(target)
    except (OSError, subprocess.CalledProcessError) as exc:
        shutil.rmtree(partial, ignore_errors=True)
        print(f"The simulator could not be installed, so simulated test runs are off: {exc}")
    else:
        print("The simulator is ready")


def prepare_simulator(wanted: bool) -> Path:
    """Remove simulators of other app versions, and install this version's if it is wanted."""
    target = DATA / f"simulator-{os.environ['APP_VERSION']}"
    for old in DATA.glob("simulator-*"):
        if not wanted or old != target:
            shutil.rmtree(old, ignore_errors=True)
    if wanted and not target.exists():
        threading.Thread(target=install_simulator, args=(target,), daemon=True).start()
    return target


def wait_for_bridge() -> None:
    """The backend asks the bridge for Home Assistant's version once, when it starts."""
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", int(BRIDGE_PORT)), timeout=1).close()
            return
        except OSError:
            time.sleep(0.1)


def run(env: dict[str, str]) -> int:
    """Run the bridge and the backend until one stops. Home Assistant decides about a restart."""
    services = []

    def start(*command: str | Path) -> None:
        services.append(subprocess.Popen(command, cwd=APP, env={**os.environ, **env}))

    try:
        start(BRIDGE)
        wait_for_bridge()
        # Proxy headers would replace the address that TRUSTED_PEER is compared with
        start(sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", PORT,
              "--no-proxy-headers", "--timeout-graceful-shutdown", "3")
        while all(service.poll() is None for service in services):
            time.sleep(1)
        return 1
    finally:
        for service in services:
            service.terminate()
        for service in services:
            try:
                service.wait(timeout=6)
            except subprocess.TimeoutExpired:
                service.kill()


def main() -> int:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    options = json.loads((DATA / "options.json").read_text())
    import_databases()
    simulator = prepare_simulator(options["simulated_tests"])
    return run(environment(options, os.environ["SUPERVISOR_TOKEN"], simulator))


if __name__ == "__main__":
    sys.exit(main())
