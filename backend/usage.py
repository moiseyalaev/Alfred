"""What each Claude API request cost, kept in the sessions database.

Only this app's own requests are counted. An ordinary API key can't read the account's real
spending or billing dates; Anthropic offers that only to organizations with an admin key.
"""
from __future__ import annotations

import logging
import sqlite3
from calendar import monthrange
from datetime import datetime, timezone

from .session import open_db

log = logging.getLogger(__name__)

# Dollars per million tokens: input, 5-minute cache write, cache read, output.
# From https://platform.claude.com/docs/en/about-claude/pricing on 2026-12-22.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.125, 0.01, 0.50),
    "claude-sonnet-5-6": (2.00, 2.50, 0.10, 10.00),
    "claude-sonnet-4-6": (3.00, 3.75, 0.30, 15.00),
    "claude-opus-5-6": (4.00, 5.00, 0.20, 20.00),
    "claude-fable-5-2": (8.00, 10.00, 0.20, 40.00),
}
# Haiku 5.5 charges more for the whole request once the prompt passes this many tokens.
LONG_PROMPT = 100_000
LONG_PROMPT_PRICES = {"claude-haiku-5-5": (0.50, 0.625, 0.05, 2.50)}

# Anthropic's monthly spend limits reset at 00:00 UTC on the 1st:
# https://platform.claude.com/docs/en/api/rate-limits
DEFAULT_RESET_DAY = 1

DEFAULT_ALERT_EVERY = 5  # dollars
DEFAULT_MESSAGE_LIMIT = 100  # cents


def _prices(model: str, prompt_tokens: int) -> tuple[float, float, float, float] | None:
    if prompt_tokens > LONG_PROMPT and model in LONG_PROMPT_PRICES:
        return LONG_PROMPT_PRICES[model]
    return PRICES.get(model)


def cost(
    model: str, fresh: int, cache_write: int, cache_read: int, output: int, hour_write: int = 0
) -> float | None:
    """Dollars for one request, or None for a model without a known price.

    `hour_write` is how much of `cache_write` is kept for an hour, which costs twice the input price.
    """
    prices = _prices(model, fresh + cache_write + cache_read)
    if prices is None:
        return None
    extra = hour_write * (2 * prices[0] - prices[1])
    return (sum(n * p for n, p in zip((fresh, cache_write, cache_read, output), prices)) + extra) / 1e6


def output_price(model: str, prompt_tokens: int) -> float:
    """Dollars for one token that a model with a known price writes."""
    return _prices(model, prompt_tokens)[3] / 1e6


def tokens(used) -> tuple[int, int, int, int]:
    """The API's counts for one request: input, cache write, cache read and output."""
    return (
        used.input_tokens, used.cache_creation_input_tokens or 0,
        used.cache_read_input_tokens or 0, used.output_tokens,
    )


def cost_of(model: str, used) -> float | None:
    """Dollars for the counts the API returned with a reply, or None for a model without a known price."""
    by_duration = getattr(used, "cache_creation", None)
    return cost(model, *tokens(used), by_duration.ephemeral_1h_input_tokens if by_duration else 0)


def _create_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS usage ("
        "at TEXT NOT NULL, role TEXT NOT NULL, model TEXT NOT NULL, input INTEGER NOT NULL, "
        "cache_write INTEGER NOT NULL, cache_read INTEGER NOT NULL, output INTEGER NOT NULL, cost REAL)"
    )
    conn.execute("CREATE TABLE IF NOT EXISTS usage_settings (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
    # Not a row of usage_settings: an import into Home Assistant accepts only numbers there
    conn.execute("CREATE TABLE IF NOT EXISTS usage_alert_phone (service TEXT NOT NULL)")


def record(role: str, model: str, used) -> int | None:
    """Save the token counts the API returned with a reply. Never fails the reply.

    Returns the dollars to send an alert about, if this request passed another alert step.
    """
    counts = tokens(used)
    dollars = cost_of(model, used)
    log.info("usage: %s %s fresh=%d cache_write=%d cache_read=%d output=%d cost=%s",
             role, model, *counts, "unknown" if dollars is None else f"${dollars:.5f}")
    try:
        with open_db() as conn:
            _create_tables(conn)
            conn.execute(
                "INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (datetime.now(timezone.utc).isoformat(), role, model, *counts, dollars),
            )
            # Still the same transaction, so of two requests at once only one passes the step
            return _step_passed(conn, dollars) if dollars else None
    except (sqlite3.Error, OSError):
        log.exception("could not save usage")
    return None


def _step_passed(conn: sqlite3.Connection, dollars: float) -> int | None:
    every = _setting(conn, "alert_every", DEFAULT_ALERT_EVERY)
    if not every:
        return None
    start, _ = cycle(datetime.now(timezone.utc), _setting(conn, "reset_day", DEFAULT_RESET_DAY))
    [total] = conn.execute("SELECT SUM(cost) FROM usage WHERE at >= ?", (start.isoformat(),)).fetchone()
    steps = int(total // every)
    return steps * every if steps > (total - dollars) // every else None


def _clamped(year: int, month: int, day: int) -> datetime:
    """Midnight UTC on that day, or on the last day of a month that is too short."""
    return datetime(year, month, min(day, monthrange(year, month)[1]), tzinfo=timezone.utc)


def cycle(now: datetime, reset_day: int) -> tuple[datetime, datetime]:
    """Start of the current billing cycle, and when the next one starts."""
    this_month = _clamped(now.year, now.month, reset_day)
    if now >= this_month:
        year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
        return this_month, _clamped(year, month, reset_day)
    year, month = (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)
    return _clamped(year, month, reset_day), this_month


def _setting(conn: sqlite3.Connection, name: str, default: int) -> int:
    row = conn.execute("SELECT value FROM usage_settings WHERE name = ?", (name,)).fetchone()
    return row[0] if row else default


def _get(name: str, default: int) -> int:
    with open_db() as conn:
        _create_tables(conn)
        return _setting(conn, name, default)


def _set(name: str, value: int) -> None:
    with open_db() as conn:
        _create_tables(conn)
        conn.execute("INSERT OR REPLACE INTO usage_settings VALUES (?, ?)", (name, value))


def get_reset_day() -> int:
    return _get("reset_day", DEFAULT_RESET_DAY)


def set_reset_day(day: int) -> None:
    _set("reset_day", day)


def get_alert_every() -> int:
    """Dollars between two alerts in a billing cycle; 0 is off."""
    return _get("alert_every", DEFAULT_ALERT_EVERY)


def set_alert_every(dollars: int) -> None:
    _set("alert_every", dollars)


def get_message_limit() -> int:
    """Cents that one message may cost at most; 0 is no limit."""
    return _get("message_limit", DEFAULT_MESSAGE_LIMIT)


def set_message_limit(cents: int) -> None:
    _set("message_limit", cents)


def get_alert_phone() -> str | None:
    """The chosen phone, "" for Home Assistant's own notifications, or None if nobody chose yet."""
    with open_db() as conn:
        _create_tables(conn)
        row = conn.execute("SELECT service FROM usage_alert_phone").fetchone()
    return row[0] if row else None


def set_alert_phone(service: str) -> None:
    with open_db() as conn:
        _create_tables(conn)
        conn.execute("DELETE FROM usage_alert_phone")
        conn.execute("INSERT INTO usage_alert_phone VALUES (?)", (service,))


def summary(since: datetime) -> dict:
    with open_db() as conn:
        _create_tables(conn)
        rows = conn.execute(
            "SELECT role, model, COUNT(*), SUM(input), SUM(cache_write), SUM(cache_read), "
            "SUM(output), COALESCE(SUM(cost), 0), SUM(cost IS NULL) "
            "FROM usage WHERE at >= ? GROUP BY role, model ORDER BY 8 DESC", (since.isoformat(),),
        ).fetchall()
        [first] = conn.execute("SELECT MIN(at) FROM usage").fetchone()
    keys = ("role", "model", "requests", "input_tokens", "cache_write_tokens", "cache_read_tokens",
            "output_tokens", "cost_usd", "requests_without_price")
    models = [dict(zip(keys, row)) for row in rows]
    return {
        "since": since.isoformat(),
        "counting_since": first,  # nothing before this was recorded
        "cost_usd": sum(m["cost_usd"] for m in models),
        "models": models,
    }


def current_cycle() -> dict:
    """Spending in this billing cycle, and when it resets."""
    reset_day = get_reset_day()
    start, resets_at = cycle(datetime.now(timezone.utc), reset_day)
    return {**summary(start), "reset_day": reset_day, "resets_at": resets_at.isoformat(),
            "message_limit": get_message_limit()}
