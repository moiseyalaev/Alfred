"""homeassistant-app/: what Home Assistant is told about the app, and how the app starts there."""
import importlib.util
import os
import sqlite3
from pathlib import Path

import pytest
import yaml

FOLDER = Path(__file__).resolve().parents[2] / "homeassistant-app"


@pytest.fixture
def start(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("start", FOLDER / "start.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("DATA", "INBOX"):
        monkeypatch.setattr(module, name, tmp_path / name)
        (tmp_path / name).mkdir()
    monkeypatch.setenv("APP_VERSION", "2.0.0")
    return module


def test_asks_for_nothing_that_would_open_a_way_in():
    """A new key here is a new permission or a new door, so it has to be added on purpose."""
    config = yaml.safe_load((FOLDER / "config.yaml").read_text())
    harmless = {"name", "version", "slug", "description", "url", "image", "arch", "panel_icon", "panel_title",
                "backup", "backup_exclude", "options", "schema"}
    assert {k: v for k, v in config.items() if k not in harmless} == {
        "ingress": True,
        "panel_admin": True,
        "homeassistant_api": True,
        "map": [{"type": "app_config", "read_only": False}],
    }
    assert config["schema"]["anthropic_api_key"] == "password"


def _database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE t (v)")
        db.execute("INSERT INTO t VALUES (?)", (value,))
    db.close()


def _value(path: Path) -> str:
    db = sqlite3.connect(path)
    try:
        return db.execute("SELECT v FROM t").fetchone()[0]
    finally:
        db.close()


def test_import_takes_over_a_database_and_keeps_the_old_one(start):
    _database(start.DATA / "versions.db", "old")
    _database(start.INBOX / "versions.db", "from the Mac")
    start.import_databases()
    assert _value(start.DATA / "versions.db") == "from the Mac"
    assert _value(start.DATA / "versions.db.before-import") == "old"
    assert not list(start.INBOX.iterdir())  # or the next start would import it again


def test_import_brings_in_spending_but_no_accounts_or_chats(start):
    with sqlite3.connect(start.INBOX / "sessions.db") as db:
        for table in ("users", "logins", "sessions", "usage"):
            db.execute(f"CREATE TABLE {table} (v)")
    db.close()
    start.import_databases()
    db = sqlite3.connect(start.DATA / "sessions.db")
    assert db.execute("SELECT name FROM sqlite_master").fetchall() == [("usage",)]
    db.close()


def test_import_leaves_a_damaged_copy_alone(start):
    _database(start.DATA / "sessions.db", "old")
    (start.INBOX / "sessions.db").write_bytes(b"not a database, not a database")
    start.import_databases()
    assert _value(start.DATA / "sessions.db") == "old"


def test_import_refuses_links(start):
    """Chats would end up in the linked file, in a folder that other apps can read."""
    _database(start.DATA / "sessions.db", "old")
    _database(start.INBOX / "live.db", "shared")
    (start.INBOX / "sessions.db").symlink_to(start.INBOX / "live.db")
    start.import_databases()
    assert not (start.DATA / "sessions.db").is_symlink()
    assert _value(start.DATA / "sessions.db") == "old"


@pytest.mark.skipif(os.geteuid() != 0, reason="only root can switch users")
def test_the_simulator_is_installed_by_a_user_that_cannot_read_the_token(start, monkeypatch):
    users = []
    monkeypatch.setattr(start.subprocess, "run", lambda *_, **options: users.append((options["user"], options["env"])))
    start.install_simulator(start.DATA / "simulator-2.0.0")
    assert [user for user, _ in users] == [65534, 65534]
    assert all("SUPERVISOR_TOKEN" not in env for _, env in users)


def test_simulators_of_other_versions_are_removed(start, monkeypatch):
    installed = []
    monkeypatch.setattr(start, "install_simulator", installed.append)
    old, current = start.DATA / "simulator-1.0.0", start.DATA / "simulator-2.0.0"
    old.mkdir()
    assert start.prepare_simulator(True) == current
    assert installed == [current] and not old.exists()

    current.mkdir()
    start.prepare_simulator(True)
    assert installed == [current]  # already there
    start.prepare_simulator(False)
    assert not current.exists()
