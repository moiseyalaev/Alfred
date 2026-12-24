"""People who use the app: accounts, profiles and signed-in devices, in the sessions database.

A profile is what the app keeps about a person (for now their name, what they wrote about
themselves and their Home Assistant user). Chats point to a person by id, so whatever the app
learns about someone later has a place to go.

`python -m backend.users reset-password NAME` is the way back in for a forgotten password.
"""
from __future__ import annotations

import getpass
import hashlib
import hmac
import secrets
import sqlite3
import sys
import time
import unicodedata
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Optional

from . import session

ADMIN = "admin"
MEMBER = "member"
ROLES = (ADMIN, MEMBER)

MIN_PASSWORD = 12
MAX_PASSWORD = 200
MAX_NAME = 64
MAX_ABOUT = 1000

LOGIN_SECONDS = 90 * 24 * 3600  # counted from the last day the device was used
_RENEW_SECONDS = 24 * 3600

# https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html
# This variant needs 32 MB, which a Raspberry Pi can spare.
_SCRYPT = {"n": 2**15, "r": 8, "p": 3, "maxmem": 64 * 1024 * 1024}

_COLUMNS = ("id", "username", "name", "role", "ha_user_id", "about")


@contextmanager
def _open_db() -> Iterator[sqlite3.Connection]:
    with session.open_db() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "id TEXT PRIMARY KEY, username TEXT UNIQUE, name TEXT NOT NULL, role TEXT NOT NULL, "
            "password_hash TEXT, ha_user_id TEXT UNIQUE, about TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS logins (token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at REAL NOT NULL)"
        )
        yield conn


# Passwords


def _normal(password: str) -> bytes:
    return unicodedata.normalize("NFKC", password).encode()


def hash_password(password: str) -> str:
    """Slow on purpose; call it in a thread."""
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise ValueError(f"Use a password of at least {MIN_PASSWORD} characters. A few words in a row work well.")
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(_normal(password), salt=salt, **_SCRYPT).hex()}"


# Compared with when nobody has the name, so that takes as long as a wrong password
_NOBODY = f"{'00' * 16}${'00' * 64}"


def password_matches(user_id: Optional[str], password: str) -> bool:
    """Slow on purpose; call it in a thread."""
    stored = None
    if user_id:
        with _open_db() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        stored = row[0] if row else None
    salt, expected = (stored or _NOBODY).split("$")
    actual = hashlib.scrypt(_normal(password[:MAX_PASSWORD + 1]), salt=bytes.fromhex(salt), **_SCRYPT)
    return hmac.compare_digest(actual, bytes.fromhex(expected)) and stored is not None


# Accounts and profiles


def clean_username(username: str) -> str:
    return unicodedata.normalize("NFKC", username).strip().casefold()


def _check(fields: dict) -> dict:
    """Return the fields as they are stored, or raise ValueError with what is wrong."""
    fields = dict(fields)
    if "username" in fields:
        username = fields["username"] = clean_username(fields["username"])
        if not 1 <= len(username) <= MAX_NAME or not username.isprintable() or " " in username:
            raise ValueError("Use a username without spaces.")
    if "name" in fields:
        fields["name"] = " ".join(fields["name"].split())
        if not 1 <= len(fields["name"]) <= MAX_NAME or not fields["name"].isprintable():
            raise ValueError(f"Enter a name of up to {MAX_NAME} characters.")
    if "role" in fields and fields["role"] not in ROLES:
        raise ValueError("The role must be admin or member.")
    if len(fields.get("about") or "") > MAX_ABOUT:
        raise ValueError(f"Keep it under {MAX_ABOUT} characters.")
    return fields


def _find(conn: sqlite3.Connection, column: str, value: str) -> Optional[dict]:
    row = conn.execute(f"SELECT {', '.join(_COLUMNS)} FROM users WHERE {column} = ?", (value,)).fetchone()
    return dict(zip(_COLUMNS, row)) if row else None


def _insert(conn: sqlite3.Connection, fields: dict) -> dict:
    user_id = str(uuid.uuid4())
    first = conn.execute("SELECT 1 FROM users").fetchone() is None
    fields = {"id": user_id, "created_at": time.time(), **_check(fields)}
    try:
        conn.execute(
            f"INSERT INTO users ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})", tuple(fields.values())
        )
    except sqlite3.IntegrityError as exc:
        raise ValueError("That username is taken.") from exc
    if first:  # chats from before there were accounts
        session.give_unowned_to(conn, user_id)
    return _find(conn, "id", user_id)


def exist() -> bool:
    with _open_db() as conn:
        return conn.execute("SELECT 1 FROM users").fetchone() is not None


def get(user_id: str) -> Optional[dict]:
    with _open_db() as conn:
        return _find(conn, "id", user_id)


def by_username(username: str) -> Optional[dict]:
    with _open_db() as conn:
        return _find(conn, "username", clean_username(username))


def by_ha_user(ha_user_id: str) -> Optional[dict]:
    with _open_db() as conn:
        return _find(conn, "ha_user_id", ha_user_id)


def list_all() -> list[dict]:
    with _open_db() as conn:
        rows = conn.execute(f"SELECT {', '.join(_COLUMNS)} FROM users ORDER BY created_at").fetchall()
    return [dict(zip(_COLUMNS, row)) for row in rows]


def create(username: str, name: str, role: str, password_hash: str, first: bool = False) -> dict:
    """Add an account. With `first`, only if there is none yet."""
    with _open_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if first and conn.execute("SELECT 1 FROM users").fetchone():
            raise ValueError("The app already has an account. Sign in instead.")
        return _insert(conn, {"username": username, "name": name, "role": role, "password_hash": password_hash})


def for_home_assistant(ha_user_id: str, name: str) -> dict:
    """The profile of someone Home Assistant has signed in, made on their first visit."""
    with _open_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return _find(conn, "ha_user_id", ha_user_id) or _insert(
            conn, {"name": name[:MAX_NAME] or "Home Assistant user", "role": ADMIN, "ha_user_id": ha_user_id}
        )


def update(user_id: str, **fields) -> Optional[dict]:
    """Change some of name, role, about, ha_user_id and password_hash.

    A new role or password signs the person out everywhere.
    """
    fields = _check(fields)
    with _open_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        before = _find(conn, "id", user_id)
        if before is None:
            return None
        if fields:
            try:
                conn.execute(
                    f"UPDATE users SET {', '.join(f'{f} = ?' for f in fields)} WHERE id = ?",
                    (*fields.values(), user_id),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("Someone else here is already linked to that Home Assistant user.") from exc
        _keep_an_admin(conn)
        if "password_hash" in fields or fields.get("role", before["role"]) != before["role"]:
            conn.execute("DELETE FROM logins WHERE user_id = ?", (user_id,))
        return _find(conn, "id", user_id)


def delete(user_id: str) -> bool:
    """Remove a person with their chats, and sign them out."""
    with _open_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        found = conn.execute("DELETE FROM users WHERE id = ?", (user_id,)).rowcount > 0
        _keep_an_admin(conn)
        conn.execute("DELETE FROM logins WHERE user_id = ?", (user_id,))
        session.clear_all_of(conn, user_id)
    return found


def _keep_an_admin(conn: sqlite3.Connection) -> None:
    """Raising undoes the whole change."""
    if conn.execute("SELECT 1 FROM users WHERE role = ?", (ADMIN,)).fetchone() is None:
        raise ValueError("The app needs at least one admin.")


# Signed-in devices. Only a hash is stored, so a copy of the database signs nobody in.


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def sign_in(user_id: str) -> str:
    """Return a new token for a device."""
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _open_db() as conn:
        conn.execute("DELETE FROM logins WHERE expires_at < ?", (now,))
        conn.execute("INSERT INTO logins VALUES (?, ?, ?)", (_token_hash(token), user_id, now + LOGIN_SECONDS))
    return token


def signed_in(token: str) -> tuple[Optional[dict], bool]:
    """Who the token belongs to, and whether its time was just extended."""
    now = time.time()
    with _open_db() as conn:
        row = conn.execute(
            "SELECT user_id, expires_at FROM logins WHERE token_hash = ?", (_token_hash(token),)
        ).fetchone()
        if row is None or row[1] < now:
            return None, False
        user = _find(conn, "id", row[0])
        renew = user is not None and row[1] < now + LOGIN_SECONDS - _RENEW_SECONDS
        if renew:
            conn.execute(
                "UPDATE logins SET expires_at = ? WHERE token_hash = ?", (now + LOGIN_SECONDS, _token_hash(token))
            )
    return user, renew


def sign_out(token: str) -> None:
    with _open_db() as conn:
        conn.execute("DELETE FROM logins WHERE token_hash = ?", (_token_hash(token),))


def main(arguments: list[str]) -> int:
    if len(arguments) != 2 or arguments[0] != "reset-password":
        print("Usage: python -m backend.users reset-password USERNAME")
        return 2
    user = by_username(arguments[1])
    if user is None:
        names = ", ".join(u["username"] for u in list_all() if u["username"]) or "none"
        print(f"There is no account '{arguments[1]}'. Accounts: {names}")
        return 1
    try:
        update(user["id"], password_hash=hash_password(getpass.getpass(f"New password for {user['name']}: ")))
    except ValueError as exc:
        print(exc)
        return 1
    print("Done. They are signed out everywhere and can sign in with the new password.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
