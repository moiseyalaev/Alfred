"""Reading what the simulator's process wrote. Needs no simulator."""
import os

import pytest

from backend.simulator import _read_results


def test_reads_the_results(tmp_path):
    results = tmp_path / "results.jsonl"
    assert _read_results(results) == []
    results.write_text('{"name": "a"}\n{"name": "b"}\n')
    assert _read_results(results) == [{"name": "a"}, {"name": "b"}]


@pytest.mark.parametrize("plant", ["link", "pipe"])
def test_follows_no_link_and_waits_for_no_pipe(tmp_path, plant):
    """The simulator's packages could otherwise have the app read its own secrets out to the chat."""
    secret, results = tmp_path / "options.json", tmp_path / "results.jsonl"
    secret.write_text('{"anthropic_api_key": "secret"}\n')
    results.symlink_to(secret) if plant == "link" else os.mkfifo(results)
    assert _read_results(results) == []
