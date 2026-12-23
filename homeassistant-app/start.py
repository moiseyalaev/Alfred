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
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

APP = Path(__file__).resolve().parent
BRIDGE = APP / "ha-bridge"
DATA = Path("/data")
INBOX = Path("/config")

# What an import brings in: each column's SQL, as in backend/usage.py and backend/versions.py, and the
# types it may hold. Other apps can write to the inbox, so accounts, profiles and chats stay out:
# Home Assistant alone decides who gets in here, and what is in a profile goes to Claude.
_TEXT, _COUNT = ("TEXT NOT NULL", (str,)), ("INTEGER NOT NULL", (int,))
IMPORTED = {
    "sessions.db": {
        "usage": {
            "at": _TEXT, "role": _TEXT, "model": _TEXT, "input": _COUNT, "cache_write": _COUNT,
            "cache_read": _COUNT, "output": _COUNT, "cost": ("REAL", (float, int, type(None))),
        },
        "usage_settings": {"name": ("TEXT PRIMARY KEY", (str,)), "value": _COUNT},
    },
    "versions.db": {
        "versions": {
            "id": ("INTEGER PRIMARY KEY AUTOINCREMENT", (int,)), "kind": _TEXT, "entry_id": _TEXT,
            "name": _TEXT, "config": _TEXT, "source": _TEXT, "created_at": _TEXT,
        },
    },
}

SUPERVISOR_URL = "http://supervisor"
SUPERVISOR = "172.30.32.2"  # the same in every installation; all ingress requests come from it
PORT = "8099"  # where ingress expects the app
BRIDGE_PORT = "8080"

# Runs the simulator, which is hundreds of packages from the internet. Processes of the same
# user can read each other's environment, so it gets a user (nobody) that can't see the tokens.
SIMULATOR_UID = 65534


def environment(options: dict, token: str, simulator: Path) -> dict[str, str]:
    """What the bridge and the backend read; see "Configuration" in README.md."""
    return {
        "ANTHROPIC_API_KEY": options["anthropic_api_key"],
        "EXPERT_MODEL": options["expert_model"],
        "HA_URL": f"{SUPERVISOR_URL}/core",
        "HA_TOKEN": token,
        "SUPERVISOR_URL": SUPERVISOR_URL,  # the bridge reads logs there, with the same token
        "TRUSTED_PEER": SUPERVISOR,
        "BRIDGE_HOST": "127.0.0.1",  # it skips every confirm step, so nothing outside may reach it
        "BRIDGE_PORT": BRIDGE_PORT,
        "BRIDGE_URL": f"http://127.0.0.1:{BRIDGE_PORT}",
        "SESSION_DB_PATH": str(DATA / "sessions.db"),
        "VERSION_DB_PATH": str(DATA / "versions.db"),
        "SIMULATOR_PYTHON": str(simulator / "bin/python"),
        "SIMULATOR_UID": str(SIMULATOR_UID),
    }


def copy_in(source: Path, target: Path) -> None:
    """Copy a file that other apps can write to. A link could lead to any file, so it is refused."""
    descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with open(descriptor, "rb") as incoming:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError(f"{source} is not a regular file")
        with open(target, "wb") as copy:
            target.chmod(0o600)
            shutil.copyfileobj(incoming, copy)


def copy_rows(source: Path, target: Path, tables: dict[str, dict[str, tuple]]) -> None:
    """Make a new database with only the rows of these tables, or raise ValueError or sqlite3.Error.

    The source can hold more than rows: a trigger in it would run as the app later writes.
    """
    target.unlink(missing_ok=True)
    old = sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)
    new = sqlite3.connect(target)
    try:
        target.chmod(0o600)
        old.execute("PRAGMA trusted_schema = OFF")
        if old.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ValueError("damaged")
        present = {name for (name,) in old.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not present & tables.keys():
            raise ValueError("not one of this app's databases")
        for table, columns in tables.items():
            definition = ", ".join(f"{name} {sql}" for name, (sql, _) in columns.items())
            new.execute(f"CREATE TABLE {table} ({definition})")
            if table not in present:
                continue
            for row in old.execute(f"SELECT {', '.join(columns)} FROM {table}"):
                if not all(type(value) in types for value, (_, types) in zip(row, columns.values(), strict=True)):
                    raise ValueError(f"unexpected value in {table}")
                new.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(row))})", row)
        new.commit()
    finally:
        old.close()
        new.close()


def import_databases() -> None:
    """Take over data the user copied from another computer, keeping the databases it replaces."""
    for name, tables in IMPORTED.items():
        source, target = INBOX / name, DATA / name
        copy, clean = DATA / f"{name}.importing", DATA / f"{name}.clean"
        if not os.path.lexists(source):
            continue
        try:
            copy_in(source, copy)
            copy_rows(copy, clean, tables)
        except (OSError, ValueError, sqlite3.Error) as exc:
            clean.unlink(missing_ok=True)
            print(f"Did not import {name} ({exc}). Copy it again and restart the app.")
            continue
        finally:
            copy.unlink(missing_ok=True)
        if target.exists():
            target.replace(target.with_suffix(".db.before-import"))
        clean.replace(target)
        source.unlink()
        print(f"Imported {name}")


def install_simulator(target: Path) -> None:
    """Install Home Assistant's engine for simulated test runs. The app works meanwhile."""
    print("Installing the simulator. This takes a few minutes; the app already works.")
    partial = target.with_name(target.name + ".partial")
    as_nobody = {
        "env": {"PATH": os.environ["PATH"], "HOME": "/tmp"},
        "user": SIMULATOR_UID, "group": SIMULATOR_UID, "extra_groups": [], "cwd": "/",
    }
    try:
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir()
        os.chown(partial, SIMULATOR_UID, SIMULATOR_UID)
        subprocess.run([sys.executable, "-m", "venv", partial], check=True, **as_nobody)
        subprocess.run([
            partial / "bin/python", "-m", "pip", "install", "--quiet", "--no-cache-dir",
            "-r", APP / "simulator/requirements.txt",
        ], check=True, **as_nobody)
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
    DATA.chmod(0o711)  # the simulator's user may pass through to its own folder, not look around
    (DATA / "options.json").chmod(0o600)
    options = json.loads((DATA / "options.json").read_text())
    if not options["anthropic_api_key"]:
        print("No Anthropic API key yet. Enter it on the Configuration tab and restart the app.")
    import_databases()
    simulator = prepare_simulator(options["simulated_tests"])
    return run(environment(options, os.environ["SUPERVISOR_TOKEN"], simulator))


if __name__ == "__main__":
    sys.exit(main())
