"""What each Claude API request cost, kept in the sessions database."""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone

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


def cost(model: str, fresh: int, cache_write: int, cache_read: int, output: int) -> float | None:
    """Dollars for one request, or None for a model without a known price."""
    prices = PRICES.get(model)
    if fresh + cache_write + cache_read > LONG_PROMPT:
        prices = LONG_PROMPT_PRICES.get(model, prices)
    if prices is None:
        return None
    return sum(n * p for n, p in zip((fresh, cache_write, cache_read, output), prices)) / 1e6


def _create_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS usage ("
        "at TEXT NOT NULL, role TEXT NOT NULL, model TEXT NOT NULL, input INTEGER NOT NULL, "
        "cache_write INTEGER NOT NULL, cache_read INTEGER NOT NULL, output INTEGER NOT NULL, cost REAL)"
    )


def record(role: str, model: str, used) -> None:
    """Save the token counts the API returned with a reply. Never fails the reply."""
    tokens = (
        used.input_tokens, used.cache_creation_input_tokens or 0,
        used.cache_read_input_tokens or 0, used.output_tokens,
    )
    dollars = cost(model, *tokens)
    log.info("usage: %s %s fresh=%d cache_write=%d cache_read=%d output=%d cost=%s",
             role, model, *tokens, "unknown" if dollars is None else f"${dollars:.5f}")
    try:
        with open_db() as conn:
            _create_table(conn)
            conn.execute(
                "INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (datetime.now(timezone.utc).isoformat(), role, model, *tokens, dollars),
            )
    except (sqlite3.Error, OSError):
        log.exception("could not save usage")


def summary(days: int) -> dict:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with open_db() as conn:
        _create_table(conn)
        rows = conn.execute(
            "SELECT role, model, COUNT(*), SUM(input), SUM(cache_write), SUM(cache_read), "
            "SUM(output), COALESCE(SUM(cost), 0), SUM(cost IS NULL) "
            "FROM usage WHERE at >= ? GROUP BY role, model ORDER BY 8 DESC", (since,),
        ).fetchall()
    keys = ("role", "model", "requests", "input_tokens", "cache_write_tokens", "cache_read_tokens",
            "output_tokens", "cost_usd", "requests_without_price")
    models = [dict(zip(keys, row)) for row in rows]
    return {"days": days, "cost_usd": sum(m["cost_usd"] for m in models), "models": models}
