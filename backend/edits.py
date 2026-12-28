"""Puts the lines Claude wants to change into a complete copy of an automation or script.

Claude then writes only those lines, and everything it doesn't name stays exactly as it was.
"""
from __future__ import annotations

import yaml


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _shifted(lines: list[str], by: int) -> list[str]:
    return [" " * by + line if line else line for line in lines]


def _lines(text: str) -> list[str]:
    return [line.rstrip() for line in text.strip("\n").splitlines()]


def _find(lines: list[str], old: list[str]) -> tuple[int, int]:
    """Where these lines are, and how much deeper they are indented there. ValueError unless it is one place."""
    places = []
    for start in range(len(lines) - len(old) + 1):
        deeper = _indent(lines[start]) - _indent(old[0])
        if deeper >= 0 and lines[start:start + len(old)] == _shifted(old, deeper):
            places.append((start, deeper))
    exact = [p for p in places if p[1] == 0]
    places = exact or places
    quoted = "\n".join(old)
    if not places:
        raise ValueError(f"these lines are not in the YAML:\n{quoted}\n`old` must be complete lines, copied exactly.")
    if len(places) > 1:
        raise ValueError(f"these lines are in the YAML {len(places)} times:\n{quoted}\nAdd the lines around them to `old`.")
    return places[0]


def apply(text: str, edits: list[dict]) -> str:
    """The YAML with every edit made. Raises ValueError, in words for Claude, unless all of them fit."""
    lines = [line.rstrip() for line in text.splitlines()]
    changes = []
    for edit in edits:
        old, new = _lines(edit.get("old") or ""), _lines(edit.get("new") or "")
        if not any(old):
            raise ValueError("`old` is empty. To add something, quote the line next to it and repeat it in `new`.")
        start, deeper = _find(lines, old)
        changes.append((start, start + len(old), _shifted(new, deeper)))
    changes.sort(key=lambda c: c[:2], reverse=True)
    if any(earlier[1] > later[0] for later, earlier in zip(changes, changes[1:])):
        raise ValueError("two edits change the same lines. Make them one edit.")
    # From the end, so that the places found above stay right
    for start, end, new in changes:
        lines[start:end] = new

    result = "\n".join(lines) + "\n"
    try:
        config = yaml.safe_load(result)
    except yaml.YAMLError as e:
        raise ValueError(f"the YAML is invalid after these edits: {e}.") from e
    if not isinstance(config, dict):
        raise ValueError("the YAML is not a mapping after these edits.")
    if config == yaml.safe_load(text):
        raise ValueError("these edits change nothing.")
    return result
