"""The home screen's list of changes: a day is read once, then only what came after."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend import activity


def change(minutes_ago, state="on", **more):
    at = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return {"when": at.isoformat(), "entity_id": "light.desk", "state": state, **more}


@pytest.fixture
def logbook(monkeypatch):
    mock = AsyncMock(return_value=[])
    monkeypatch.setattr("backend.bridge_client.get_logbook", mock)
    return mock


def hours_asked(logbook):
    return [call.args[1] for call in logbook.await_args_list]


@pytest.mark.asyncio
async def test_only_what_is_new_is_read_again(logbook):
    old, new = change(600), change(0, "off")
    logbook.return_value = [old]
    assert await activity.newest(["light.desk"]) == [old]
    logbook.return_value = [new]
    assert await activity.newest(["light.desk"]) == [new, old]
    first, second = hours_asked(logbook)
    assert first == 24 and 0.08 < second < 0.09  # 5 minutes, for what was written down late


@pytest.mark.asyncio
async def test_an_entry_read_twice_shows_once_with_what_is_known_now(logbook):
    entry = change(1)
    logbook.return_value = [entry]
    await activity.newest(["light.desk"])
    logbook.return_value = [{**entry, "context_user_id": "u1"}]
    assert await activity.newest(["light.desk"]) == [{**entry, "context_user_id": "u1"}]


@pytest.mark.asyncio
async def test_the_time_since_a_failed_read_is_not_skipped(logbook, monkeypatch):
    clock = iter([10_000, 10_600, 11_200])
    monkeypatch.setattr(activity, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    await activity.newest(["light.desk"])
    logbook.side_effect = OSError
    with pytest.raises(OSError):
        await activity.newest(["light.desk"])
    logbook.side_effect = None
    await activity.newest(["light.desk"])
    assert hours_asked(logbook)[2] == (1200 + 300) / 3600


@pytest.mark.asyncio
async def test_a_new_device_and_an_hour_later_mean_reading_the_day_again(logbook, monkeypatch):
    clock = iter([10_000, 10_001, 14_000])
    monkeypatch.setattr(activity, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    await activity.newest(["light.desk"])
    await activity.newest(["light.desk", "light.new"])
    await activity.newest(["light.new", "light.desk"])
    assert hours_asked(logbook) == [24, 24, 24]


@pytest.mark.asyncio
async def test_changes_from_yesterday_disappear(logbook, monkeypatch):
    logbook.return_value = [change(24 * 60 - 1)]
    assert len(await activity.newest(["light.desk"])) == 1
    logbook.return_value = []
    monkeypatch.setattr(activity, "HOURS", 23)
    assert await activity.newest(["light.desk"]) == []
