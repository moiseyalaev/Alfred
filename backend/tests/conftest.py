"""Shared pytest fixtures for backend tests."""
from __future__ import annotations

import os

# Ensure ANTHROPIC_API_KEY is set before backend modules import config.py.
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key-not-used")

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client():
    """FastAPI test client. Each test gets a fresh client with lifespan fired."""
    with TestClient(app, base_url="http://localhost:8000") as c:
        yield c


@pytest.fixture(autouse=True)
def reset_sessions(tmp_path, monkeypatch):
    """Give each test an empty session store and its own database file."""
    from backend import session
    monkeypatch.setattr(session.settings, "session_db_path", str(tmp_path / "db" / "sessions.db"))
    monkeypatch.setattr(session.settings, "version_db_path", str(tmp_path / "db" / "versions.db"))
    monkeypatch.setattr(session.settings, "version_sync_seconds", 0)
    session.sessions.clear()
    yield
    session.sessions.clear()
