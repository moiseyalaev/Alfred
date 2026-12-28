"""Speech recognition for browsers without their own, and as an alternative to it.

Home Assistant's speech-to-text needs nothing from us: the bridge passes the audio on.

The local model is optional. It lives in speech/ with its own virtual environment. It runs in a separate process
that starts on first use and stops after a quiet spell, because it holds about 1.7 GB.
With it, audio never leaves this machine.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Optional

from extras import FIRST_TO_GO

from . import bridge_client as bridge
from .claude_client import CONTEXT_DOMAINS
from .config import settings

log = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent
_WORKER = _ROOT / "speech" / "worker.py"

BYTES_PER_SECOND = 16000 * 2  # 16 kHz, mono, 16-bit
# The model fits 512 tokens: hints, audio (12.5 a second) and answer together. The browser
# splits longer recordings; see SEGMENT_SECONDS in frontend/src/hooks/segments.js.
MAX_BYTES = 20 * BYTES_PER_SECOND
MAX_HINT_CHARS = 450
TIMEOUT_SECONDS = 60
IDLE_SECONDS = 600
MAX_AT_ONCE = 3  # recordings in Home Assistant, whose engine can be a paid service or a small device


class SpeechError(Exception):
    """The audio could not be transcribed. The message is fit to show the user."""


class TooBusy(SpeechError):
    """Too many recordings at once."""


def _python() -> Path:
    return _ROOT / settings.speech_python  # an absolute path replaces _ROOT


def _model() -> Path:
    return _ROOT / settings.speech_model


def is_installed() -> bool:
    return _python().is_file() and _model().is_dir()


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def build_hints(entities: list[dict]) -> list[str]:
    """Room and device names for the model to expect, rooms first.

    A name made only of words already covered is left out, to fit more homes in the limit.
    """
    names = [e.get("area_name") for e in entities]
    names += [(e.get("attributes") or {}).get("friendly_name") for e in entities]
    hints, seen, length = [], set(), 0
    for name in names:
        name = " ".join((name or "").replace(",", " ").split())  # commas separate hints
        words = set(_words(name))
        if words <= seen or length + len(name) + 1 > MAX_HINT_CHARS:
            continue
        hints.append(name)
        seen |= words
        length += len(name) + 1
    return hints


def repeats_hints(text: str, hints: list[str]) -> bool:
    """True if the model read its hint list back, which it can do on unclear audio."""
    said = f" {' '.join(_words(text))} "
    pairs = zip(hints, hints[1:])
    return any(f" {' '.join(_words(a) + _words(b))} " in said for a, b in pairs)


async def _home_hints() -> list[str]:
    try:
        entities, _ = await bridge.get_entities(domains=CONTEXT_DOMAINS)
        return build_hints(entities)
    except Exception as exc:
        log.warning("speech: no device names, the bridge did not answer: %s", exc)
        return []


class _Worker:
    def __init__(self) -> None:
        self._process: Optional[asyncio.subprocess.Process] = None
        self._lock = asyncio.Lock()  # one recording at a time
        self._idle: Optional[asyncio.TimerHandle] = None

    async def transcribe(self, audio: bytes, hints: list[str]) -> str:
        async with self._lock:
            if self._idle:
                self._idle.cancel()
            try:
                text = await asyncio.wait_for(self._ask(audio, hints), TIMEOUT_SECONDS)
                if repeats_hints(text, hints):
                    text = await asyncio.wait_for(self._ask(audio, []), TIMEOUT_SECONDS)
            except BaseException as exc:
                # The process may still owe an answer, which the next request would get
                self.stop()
                if isinstance(exc, SpeechError) or not isinstance(exc, Exception):
                    raise
                log.exception("speech: transcription failed")
                raise SpeechError("Local speech recognition stopped working. Please try again.") from exc
            self._idle = asyncio.get_running_loop().call_later(IDLE_SECONDS, self.stop)
            return text

    async def _ask(self, audio: bytes, hints: list[str]) -> str:
        """Start the process if it isn't running, then transcribe. No audio only starts it."""
        if self._process is None or self._process.returncode is not None:
            user = {}
            if (uid := settings.helper_uid) is not None:
                user = {"user": uid, "group": uid, "extra_groups": [], "cwd": "/"}
            self._process = await asyncio.create_subprocess_exec(
                *FIRST_TO_GO, str(_python()), str(_WORKER), str(_model()),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,  # the engine logs several lines per request
                env={},  # it needs no keys or tokens
                **user,
            )
            await self._answer()
        if not audio:
            return ""
        header = json.dumps({"bytes": len(audio), "hints": ",".join(hints)}) + "\n"
        self._process.stdin.write(header.encode() + audio)
        await self._process.stdin.drain()
        return (await self._answer())["text"]

    async def _answer(self) -> dict:
        line = await self._process.stdout.readline()
        if not line:
            raise RuntimeError("the speech process ended")
        answer = json.loads(line)
        if "error" in answer:
            raise RuntimeError(answer["error"])
        return answer

    def stop(self) -> None:
        if self._idle:
            self._idle.cancel()
            self._idle = None
        if self._process and self._process.returncode is None:
            self._process.kill()
        self._process = None


_worker = _Worker()


async def transcribe(audio: bytes) -> str:
    """Return the words in a recording of 16 kHz, mono, 16-bit little-endian audio.

    Empty audio loads the model, which takes a few seconds, so it is ready to listen.
    """
    if not is_installed():
        raise SpeechError(
            "Local speech recognition isn't installed. On Home Assistant, turn on 'Local speech recognition' in "
            "this app's configuration. Elsewhere, run `just install-speech` once."
        )
    if len(audio) > MAX_BYTES:
        raise SpeechError("That recording is too long to transcribe in one piece.")
    audio = audio[: len(audio) // 2 * 2]
    return await _worker.transcribe(audio, await _home_hints() if audio else [])


async def home_assistant_available() -> bool:
    try:
        return await bridge.has_ha_speech()
    except Exception as exc:
        log.warning("speech: could not ask Home Assistant for its speech-to-text: %s", exc)
        return False


_speaking: set[str] = set()  # the people whose recording is in Home Assistant now


async def transcribe_with_home_assistant(audio: bytes, user_id: str) -> str:
    """Like transcribe, with the engine of Home Assistant's voice assistant.

    Takes one recording at a time from each person, as the page sends them.
    """
    if len(audio) > MAX_BYTES:
        raise SpeechError("That recording is too long to transcribe in one piece.")
    if not (audio := audio[: len(audio) // 2 * 2]):
        return ""
    if user_id in _speaking or len(_speaking) >= MAX_AT_ONCE:
        raise TooBusy("Home Assistant is still working on another recording. Please try again in a moment.")
    _speaking.add(user_id)
    try:
        return await bridge.transcribe(audio)
    except Exception as exc:
        log.warning("speech: Home Assistant's speech-to-text failed: %s", exc)
        raise SpeechError("Home Assistant's speech-to-text did not answer. Please try again.") from exc
    finally:
        _speaking.discard(user_id)


def stop() -> None:
    _worker.stop()
