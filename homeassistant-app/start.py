"""Runs the app inside Home Assistant: turns its settings into ours, then starts the app like everywhere else.

Home Assistant passes the settings in /data/options.json and a token in SUPERVISOR_TOKEN.
/data is kept across updates and included in backups. /config is the app's folder under
app_configs, which the user can reach with a file editor.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import extras  # noqa: E402
import launch  # noqa: E402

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

# Runs the optional parts, which are hundreds of packages from the internet. Processes of the same
# user can read each other's environment, so they get a user (nobody) that can't see the tokens.
HELPER_UID = 65534

# The option that turns each optional part on
EXTRAS = {"simulator": "simulated_tests", "speech": "local_speech"}


def extra_folder(name: str) -> Path:
    return DATA / "extras" / name


def speech_model() -> Path:
    return DATA / "extras/speech-model/model"


def environment(options: dict, token: str) -> dict[str, str]:
    """What the bridge and the backend read; see "Configuration" in README.md."""
    return {
        "ANTHROPIC_API_KEY": options["anthropic_api_key"],
        "EXPERT_MODEL": options["expert_model"],
        "HA_URL": f"{SUPERVISOR_URL}/core",
        "HA_TOKEN": token,
        "SUPERVISOR_URL": SUPERVISOR_URL,  # the bridge reads logs there, with the same token
        "TRUSTED_PEER": SUPERVISOR,
        "APP_HOST": "0.0.0.0",
        "APP_PORT": PORT,
        "SESSION_DB_PATH": str(DATA / "sessions.db"),
        "VERSION_DB_PATH": str(DATA / "versions.db"),
        "SIMULATOR_PYTHON": str(extra_folder("simulator") / "bin/python"),
        "SPEECH_PYTHON": str(extra_folder("speech") / "bin/python"),
        "SPEECH_MODEL": str(speech_model()),
        "HELPER_UID": str(HELPER_UID),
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


def install_extras(names: list[str]) -> None:
    """Install or update optional parts. The app works meanwhile."""
    for name in names:
        print(f"Installing: {name}. This takes a few minutes; the app already works.", flush=True)
        try:
            extras.install(name, extra_folder(name), speech_model(), HELPER_UID)
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"Could not install {name}, so an older one is used, or none: {exc}", flush=True)
            print("If this device is short of memory, turn it off on the Configuration tab.", flush=True)
        else:
            print(f"Ready: {name}", flush=True)


def prepare_extras(options: dict) -> None:
    """Remove the optional parts that are turned off, and install or update the others."""
    for old in DATA.glob("simulator-*"):  # where 1.2.0 and older kept it
        shutil.rmtree(old, ignore_errors=True)
    wanted = [name for name, option in EXTRAS.items() if options.get(option)]
    for name in EXTRAS.keys() - set(wanted):
        extras.remove(extra_folder(name))
    models = speech_model().parent
    if "speech" in wanted:
        models.mkdir(parents=True, exist_ok=True)
        os.chown(models, HELPER_UID, HELPER_UID)
    else:
        shutil.rmtree(models, ignore_errors=True)
    if missing := [name for name in wanted if not extras.is_current(name, extra_folder(name))]:
        (DATA / "extras").mkdir(exist_ok=True)
        threading.Thread(target=install_extras, args=(missing,), daemon=True).start()


def main() -> int:
    launch.stop_cleanly()
    DATA.chmod(0o711)  # the helpers' user may pass through to its own folders, not look around
    (DATA / "options.json").chmod(0o600)
    options = json.loads((DATA / "options.json").read_text())
    if not options["anthropic_api_key"]:
        print("No Anthropic API key yet. Enter it on the Configuration tab and restart the app.")
    import_databases()
    prepare_extras(options)
    return launch.run(environment(options, os.environ["SUPERVISOR_TOKEN"]))


if __name__ == "__main__":
    sys.exit(main())
