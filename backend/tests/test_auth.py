"""Signing in, what each person may do, and whose chats are whose."""
import re
import sqlite3
from unittest.mock import AsyncMock

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from backend import auth, bridge_client, main, session, tools, users
from backend.config import settings
from backend.main import app
from backend.tests.conftest import OWNER, PASSWORD
from backend.tests.test_session import PROPOSAL, chat, claude, propose, restart, text, tool_use  # noqa: F401

ANN = {"id": "ann-id", "name": "Ann", "username": "ann", "is_active": True, "is_admin": True}
MIA = {"id": "mia-id", "name": "Mia Smith", "username": "mia", "is_active": True, "is_admin": False}


@pytest.fixture
def ha_users(monkeypatch):
    mock = AsyncMock(return_value=[ANN, MIA])
    monkeypatch.setattr(bridge_client, "get_ha_users", mock)
    return mock


def api_routes():
    def walk(routes):
        for route in routes:
            if isinstance(route, APIRoute):
                yield from ((method, route.path) for method in route.methods)
            elif nested := getattr(route, "original_router", None):
                yield from walk(nested.routes)
    return sorted((m, p) for m, p in set(walk(app.routes)) if p.startswith("/api"))


def call(client, method, path):
    return client.request(method, re.sub(r"\{.*?\}", "1", path))


def sign_in(client, username="owner", password=PASSWORD):
    return client.post("/api/auth/login", json={"username": username, "password": password})


# Every route


def test_nothing_answers_without_a_login(anonymous):
    routes = api_routes()
    assert ("POST", "/api/chat") in routes and ("POST", "/api/users") in routes
    is_open = {(m, p) for m, p in routes if call(anonymous, m, p).status_code != 401}
    assert is_open == {("GET", "/api/auth/status"), ("POST", "/api/auth/login"), ("POST", "/api/auth/setup")}


def test_what_members_can_reach(member):
    routes = sorted(api_routes(), key=lambda route: route[1].endswith("logout"))  # last
    allowed = {(m, p) for m, p in routes if call(member, m, p).status_code != 403}
    assert allowed == {
        ("GET", "/api/auth/status"), ("POST", "/api/auth/login"), ("POST", "/api/auth/setup"),
        ("POST", "/api/auth/logout"), ("POST", "/api/auth/password"), ("PUT", "/api/auth/profile"),
        ("POST", "/api/chat"), ("POST", "/api/chat/stop"), ("GET", "/api/session/{session_id}"), ("DELETE", "/api/session/{session_id}"),
        ("GET", "/api/session/{session_id}/reply/{reply_id}"), ("DELETE", "/api/session/{session_id}/reply/{reply_id}"),
        ("GET", "/api/status"), ("GET", "/api/speech"), ("POST", "/api/speech"),
        ("GET", "/api/home"), ("POST", "/api/devices"),
    }


# The first account


def setup_code(client, capsys):
    assert client.get("/api/auth/status").json() == {
        "user": None, "needs_setup": True, "home_assistant_login": False}
    return re.search(r"in the app: (\w{8})", capsys.readouterr().out)[1]


def test_first_account_needs_the_code_and_takes_over_older_chats(anonymous, capsys):
    sid, _ = session.get_or_create(None, None)
    session.save(sid)
    restart()
    code = setup_code(anonymous, capsys)
    body = {"username": "Olivia", "name": "Olivia", "password": PASSWORD}
    assert anonymous.post("/api/auth/setup", json={**body, "code": "WRONG"}).status_code == 400
    assert not users.exist()

    created = anonymous.post("/api/auth/setup", json={**body, "code": code.lower()})
    assert created.json()["user"]["role"] == "admin"
    assert anonymous.get(f"/api/session/{sid}").status_code == 200
    assert anonymous.post("/api/auth/setup", json={**body, "username": "eve", "code": code}).status_code == 409
    assert len(users.list_all()) == 1


def test_setup_code_expires_and_cannot_be_guessed(anonymous, capsys, monkeypatch):
    code = setup_code(anonymous, capsys)
    body = {"username": "eve", "name": "Eve", "password": PASSWORD}
    for _ in range(5):
        assert anonymous.post("/api/auth/setup", json={**body, "code": "WRONG"}).status_code == 400
    assert anonymous.post("/api/auth/setup", json={**body, "code": code}).status_code == 429

    auth._failures.clear()
    monkeypatch.setattr(auth, "_setup_code", (code, 0))
    assert "expired" in anonymous.post("/api/auth/setup", json={**body, "code": code}).json()["error"]


def test_a_database_from_before_accounts_is_upgraded():
    path = settings.session_db_path
    session.init()
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE sessions")
        db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, history TEXT NOT NULL, pending_automation TEXT NOT NULL)")
        db.execute("INSERT INTO sessions VALUES ('old', '[]', 'null')")
    db.close()
    session.init()
    owner = users.create("owner", "Olivia", users.ADMIN, "x$y")
    assert session.get("old", owner["id"])["history"] == []


# Signing in and out


def test_sign_in_and_out(client):
    client.cookies.clear()
    assert sign_in(client, password="wrong").status_code == 401
    response = sign_in(client, username=" Owner ")
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Secure" not in cookie
    assert client.get("/api/usage").status_code == 200

    token = client.cookies[auth.COOKIE]
    assert token.encode() not in open(settings.session_db_path, "rb").read()
    client.post("/api/auth/logout")
    client.cookies.set(auth.COOKIE, token)
    assert client.get("/api/usage").status_code == 401


def test_refused_input_is_not_repeated(client):
    for password in (r"\ud800", "secret" * 200):  # half a character, and too long
        response = client.post("/api/auth/login", content=f'{{"username": "owner", "password": "{password}"}}',
                               headers={"Content-Type": "application/json"})
        assert response.status_code == 422
        assert "password" in response.json()["error"] and "secret" not in response.text


def test_cookie_is_secure_over_https(client):
    response = client.post("/api/auth/login", json={"username": "owner", "password": PASSWORD},
                           headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in response.headers["set-cookie"]


def test_unknown_name_and_wrong_password_look_the_same(client, monkeypatch):
    hashed = []
    real = users.hashlib.scrypt
    monkeypatch.setattr(users.hashlib, "scrypt", lambda *a, **k: hashed.append(1) or real(*a, **k))
    for _ in range(7):
        known, unknown = sign_in(client, password="wrong"), sign_in(client, username="nobody")
        assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert known.status_code == 429 and len(hashed) == 10


def test_guessing_is_slowed_down_for_that_name_only(client, member, monkeypatch):
    for _ in range(5):
        assert sign_in(client, password="wrong").status_code == 401
    assert sign_in(client).status_code == 429
    assert sign_in(client, username="mia").status_code == 200
    count, _ = auth._failures["owner"]
    monkeypatch.setitem(auth._failures, "owner", (count, 0))
    assert sign_in(client).status_code == 200


def test_login_lasts_while_used_and_then_ends(client, monkeypatch):
    now = users.time.time()
    monkeypatch.setattr(users.time, "time", lambda: now + 80 * 24 * 3600)
    assert "Max-Age=7776000" in client.get("/api/usage").headers["set-cookie"]
    assert "set-cookie" not in client.get("/api/usage").headers
    monkeypatch.setattr(users.time, "time", lambda: now + 171 * 24 * 3600)
    assert client.get("/api/usage").status_code == 401


def test_new_password_signs_out_other_devices(client):
    other = TestClient(app, base_url="http://localhost:8000")
    sign_in(other)
    change = {"current": PASSWORD, "new": "another long password"}
    assert client.post("/api/auth/password", json={**change, "current": "wrong"}).status_code == 400
    assert client.post("/api/auth/password", json={**change, "new": "short"}).status_code == 400
    assert client.post("/api/auth/password", json=change).status_code == 200
    assert client.get("/api/usage").status_code == 200
    assert other.get("/api/usage").status_code == 401


# People


def test_admin_changes_take_effect_at_once(client, member):
    url = f"/api/users/{member.user_id}"
    assert client.patch(url, json={"role": "admin"}).status_code == 200
    assert member.get("/api/status").status_code == 401  # signed out, so a role never changes mid-visit
    sign_in(member, "mia")
    assert member.get("/api/users").status_code == 200
    assert client.delete(url).status_code == 200
    assert member.get("/api/status").status_code == 401
    assert sign_in(member, "mia").status_code == 401


def test_the_last_admin_stays(client, member):
    assert "at least one admin" in client.patch(f"/api/users/{OWNER}", json={"role": "member"}).json()["error"]
    assert client.delete(f"/api/users/{OWNER}").status_code == 400
    assert client.get("/api/users").status_code == 200


def test_adding_someone(client):
    body = {"username": "ben", "name": "Ben", "password": PASSWORD, "role": "member"}
    assert client.post("/api/users", json=body).status_code == 201
    assert "taken" in client.post("/api/users", json={**body, "username": "BEN"}).json()["error"]
    assert client.post("/api/users", json={**body, "username": "x", "password": "short"}).status_code == 400
    assert client.post("/api/users", json={**body, "username": "x", "role": "owner"}).status_code == 422


def test_matching_name_only_suggests_the_home_assistant_user(client, member, ha_users):
    def mia():
        return client.get("/api/users").json()["users"][1]
    assert (mia()["ha_user_id"], mia()["suggested_ha_user_id"]) == (None, "mia-id")

    url = f"/api/users/{member.user_id}"
    assert client.patch(url, json={"ha_user_id": "made-up"}).status_code == 400
    assert client.patch(url, json={"ha_user_id": "mia-id"}).status_code == 200
    assert (mia()["ha_user_id"], mia()["suggested_ha_user_id"]) == ("mia-id", None)
    assert "already linked" in client.patch(f"/api/users/{OWNER}", json={"ha_user_id": "mia-id"}).json()["error"]
    client.patch(url, json={"ha_user_id": None})
    assert mia()["ha_user_id"] is None


def test_people_list_works_without_home_assistant(client, ha_users):
    ha_users.side_effect = RuntimeError("bridge down")
    body = client.get("/api/users").json()
    assert body["home_assistant_users"] is None and len(body["users"]) == 1


# Chats


def test_someone_elses_chat_does_not_exist(client, member, claude):  # noqa: F811
    sid = propose(client, claude)
    for forget in (lambda: None, restart):
        forget()
        assert member.get(f"/api/session/{sid}").status_code == 404
        assert member.delete(f"/api/session/{sid}").status_code == 204
    assert client.get(f"/api/session/{sid}").json()["automation"]["name"] == "Porch"

    fake = claude(("end_turn", text("Hello.")))
    assert chat(member, "hi", session_id=sid) != sid
    assert "porch light" not in str(fake.requests)


def test_removing_someone_removes_their_chats(client, member, claude):  # noqa: F811
    claude(("end_turn", text("Hello.")))
    sid = chat(member, "hi")
    client.delete(f"/api/users/{member.user_id}")
    restart()
    assert session.get(sid, member.user_id) is None


def test_the_model_is_told_who_is_talking(client, claude, ha_users, monkeypatch):  # noqa: F811
    client.put("/api/auth/profile", json={"name": "Olivia", "about": "My room is the office."})
    client.patch(f"/api/users/{OWNER}", json={"ha_user_id": "ann-id"})
    person = {"entity_id": "person.olivia", "state": "home", "attributes": {"user_id": "ann-id"}}
    monkeypatch.setattr(main, "get_entities", AsyncMock(
        side_effect=lambda domains=None: ([person] if domains == "person" else [], True)))
    fake = claude(("end_turn", text("Hi.")))
    chat(client, "hello")
    context = fake.requests[0][-1]["content"][0]["text"]
    assert "Name: Olivia\nIn Home Assistant: person.olivia" in context and "My room is the office." in context
    assert "Olivia" not in fake.kwargs[0]["system"][0]["text"]  # would miss the prompt cache


def test_members_cannot_change_or_read_automations(member, claude, monkeypatch):  # noqa: F811
    write = AsyncMock()
    monkeypatch.setattr(tools.versions, "deploy", write)
    fake = claude(
        ("tool_use", tool_use("hand_off", {"brief": "x"})),
        ("tool_use", tool_use("propose_automation", PROPOSAL)),
        ("tool_use", tool_use("read_existing", {"kind": "automation", "id": "1"})),
        ("tool_use", tool_use("create_automation", {"automation_id": "1"})),
        ("end_turn", text("An admin can do that.")),
    )
    sid = chat(member, "porch light at sunset", confirmed=True)
    results = [r[-1]["content"][0]["content"] for r in fake.requests[1:]]
    assert all(r.startswith("You don't have") for r in results)
    assert {t["name"] for t in fake.kwargs[0]["tools"]} == {
        "control_device", "get_entity_details", "find_entities", "get_history", "get_activity"}
    assert session.get(sid, member.user_id)["pending_automation"] is None
    write.assert_not_awaited()


# In Home Assistant's sidebar


@pytest.fixture
def sidebar(anonymous, ha_users, monkeypatch):
    monkeypatch.setattr(settings, "trusted_peer", "172.30.32.2")
    return TestClient(app, client=("172.30.32.2", 5000))


def test_sidebar_uses_home_assistants_login(sidebar):
    for _ in range(2):
        body = sidebar.get("/api/auth/status", headers={"X-Remote-User-Id": "ann-id"}).json()
        assert body["user"]["name"] == "Ann" and body["user"]["role"] == "admin"
    assert len(users.list_all()) == 1


@pytest.mark.parametrize("headers", [
    [],
    [("X-Remote-User-Name", "ann")],
    [("X-Remote-User-Id", "")],
    [("X-Remote-User-Id", "stranger")],
    [("X-Remote-User-Id", "mia-id")],  # not an administrator
    [("X-Remote-User-Id", "ann-id"), ("X-Remote-User-Id", "mia-id")],
])
def test_sidebar_refuses_everyone_else(sidebar, headers):
    assert sidebar.get("/api/usage", headers=headers).status_code == 403
    assert not users.exist()


def test_sidebar_notices_a_deactivated_user(sidebar, ha_users, monkeypatch):
    headers = {"X-Remote-User-Id": "ann-id"}
    assert sidebar.get("/api/usage", headers=headers).status_code == 200
    ha_users.return_value = [{**ANN, "is_active": False}]
    monkeypatch.setattr(auth, "_HA_USERS_SECONDS", -1)
    assert sidebar.get("/api/usage", headers=headers).status_code == 403
    ha_users.side_effect = RuntimeError("bridge down")
    assert sidebar.get("/api/usage", headers=headers).status_code == 503


def test_sidebar_ignores_our_own_accounts(sidebar):
    planted = users.create("eve", "Eve", users.ADMIN, users.hash_password(PASSWORD))
    users.update(planted["id"], ha_user_id="mia-id")
    sidebar.cookies.set(auth.COOKIE, users.sign_in(planted["id"]))
    assert sidebar.get("/api/usage").status_code == 403
    assert sidebar.get("/api/usage", headers={"X-Remote-User-Id": "mia-id"}).status_code == 403
    assert sign_in(sidebar, "eve").status_code == 403
    ann = {"X-Remote-User-Id": "ann-id"}
    assert sidebar.post("/api/auth/login", headers=ann,
                        json={"username": "eve", "password": PASSWORD}).status_code == 403
    assert sidebar.get("/api/users", headers=ann).status_code == 403


def test_remote_user_header_means_nothing_elsewhere(anonymous, ha_users):
    assert anonymous.get("/api/usage", headers={"X-Remote-User-Id": "ann-id"}).status_code == 401


# The way back in


def test_reset_password_command(client, monkeypatch, capsys):
    monkeypatch.setattr(users.getpass, "getpass", lambda _: "a brand new password")
    assert users.main(["reset-password", "nobody"]) == 1
    assert "owner" in capsys.readouterr().out
    assert users.main(["reset-password", "Owner"]) == 0
    assert client.get("/api/usage").status_code == 401
    assert sign_in(client, password="a brand new password").status_code == 200
