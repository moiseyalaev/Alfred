"""Shared pytest fixtures for backend tests."""
from __future__ import annotations

import asyncio
import os

# Must come before the backend imports, which read these. They win over .env, so that the tests
# can't reach a real home or a paid API on a computer where Alfred is set up or running.
os.environ["ANTHROPIC_API_KEY"] = "test-key-not-used"
os.environ["HA_TOKEN"] = "test-token-not-used"
os.environ["BRIDGE_URL"] = "http://127.0.0.1:1"  # nothing listens here, so it fails at once

import pytest
from fastapi.testclient import TestClient

from backend import auth, users
from backend.main import app


OWNER = "owner-id"
PASSWORD = "correct horse battery"


@pytest.fixture
def anonymous():
    """FastAPI test client that nobody has signed in on, with lifespan fired."""
    with TestClient(app, base_url="http://localhost:8000") as c:
        yield c


@pytest.fixture
def client(anonymous):
    """The same, signed in as the first admin, whose id is OWNER."""
    users.create("owner", "Olivia", users.ADMIN, users.hash_password(PASSWORD))
    with users._open_db() as conn:
        conn.execute("UPDATE users SET id = ?", (OWNER,))
    anonymous.cookies.set(auth.COOKIE, users.sign_in(OWNER))
    return anonymous


@pytest.fixture
def member(client):
    """A second device, signed in as someone who isn't an admin."""
    user = users.create("mia", "Mia", users.MEMBER, users.hash_password(PASSWORD))
    device = TestClient(app, base_url="http://localhost:8000")
    device.cookies.set(auth.COOKIE, users.sign_in(user["id"]))
    device.user_id = user["id"]
    return device


@pytest.fixture(autouse=True)
def reset_sessions(tmp_path, monkeypatch):
    """Give each test an empty session store and its own database file."""
    from backend import activity, changes, ideas, replies, session, versions
    monkeypatch.setattr(session.settings, "session_db_path", str(tmp_path / "db" / "sessions.db"))
    monkeypatch.setattr(session.settings, "version_db_path", str(tmp_path / "db" / "versions.db"))
    monkeypatch.setattr(session.settings, "version_sync_seconds", 0)
    monkeypatch.setitem(users._SCRYPT, "n", 2)  # or every test that signs in would take a while
    monkeypatch.setattr(activity, "_known", activity._Known())
    monkeypatch.setattr(ideas, "_running", None)
    monkeypatch.setattr(ideas, "_look_lock", asyncio.Lock())  # each test has its own event loop
    monkeypatch.setattr(changes, "_lock", asyncio.Lock())
    monkeypatch.setattr(versions, "_read", {})
    monkeypatch.setattr(versions, "_synced", {})
    monkeypatch.setattr(auth, "_failures", {})
    monkeypatch.setattr(auth, "_setup_code", ("", 0))
    monkeypatch.setattr(auth, "_ha_users", (0, {}))
    session.sessions.clear()
    replies._newest.clear()
    yield
    session.sessions.clear()
