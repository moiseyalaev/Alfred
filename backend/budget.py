"""The most that one message may cost, over all requests and models that its reply takes.

A request can't be priced before it is made, so this works from both sides: the prompt is estimated
from its length, and Claude is told to write no more than the rest of the money pays for. Only the
estimate can be off, so a reply can end up a few cents over the limit, but never run away.
"""
from __future__ import annotations

import json

from . import usage

_CHARACTERS_PER_TOKEN = 3  # usually nearer 4; better to count too many
_WORTH_ASKING = 1000  # tokens; with less than this, Claude would be cut off before it got anywhere


class OverLimit(Exception):
    """Going on would cost more than one message may."""


class Budget:
    """What one reply has spent, and may still spend."""

    def __init__(self, limit_cents: int):
        self.limit = limit_cents / 100  # dollars; 0 is no limit
        self.spent = 0.0
        self._last: dict[str, tuple[int, int]] = {}  # by model: length and tokens of its last prompt
        self._length = 0

    def max_tokens(self, model: str, most: int, *request) -> int:
        """How much Claude may write in answer to this request, at most `most`.

        Raises OverLimit if too little is left. A model without a known price can't be limited.
        """
        self._length = len(json.dumps(request, default=str, ensure_ascii=False))
        length, cached = self._last.get(model, (0, 0))  # what the model has just read is in its cache
        new = max(0, self._length - length) // _CHARACTERS_PER_TOKEN
        prompt = usage.cost(model, 0, new, cached, 0)
        if not self.limit or prompt is None:
            return most
        affordable = int((self.limit - self.spent - prompt) / usage.output_price(model, new + cached))
        if affordable < _WORTH_ASKING:
            raise OverLimit
        return min(most, affordable)

    def add(self, model: str, used) -> None:
        """Count a finished request, the one that max_tokens was last asked about."""
        self.spent += usage.cost_of(model, used) or 0
        self._last[model] = self._length, sum(usage.tokens(used)[:3])
