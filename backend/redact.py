"""Takes secrets and private details out of text before Claude reads it.

Logs can hold anything a device or service sent. This is a net, not a proof: it catches what
is labelled as a secret, what looks like a key, and who and where people are.
"""
from __future__ import annotations

import ipaddress
import re

# The lengths are limited because a device decides what is in a log, and an unlimited
# search takes minutes on a line made for it.
_LABEL = (
    r"[\w.-]{0,40}?(?:passw(?:or)?d|passphrase|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|network[_-]?key"
    r"|psk|credentials?|authorization|cookie|session[_-]?id|auth[_-]?sig|signature|pin[_-]?code|user[_-]?code"
    r"|latitude|longitude|ssid)[\w-]{0,20}"
)
_VALUE = r"""(?:"[^"]*"|'[^']*'|(?:(?:Bearer|Basic|Digest)\s+)?[^\s,;&"'}\])]+)"""

_RULES = [
    (re.compile(r"-----BEGIN [^-]+-----.*?(?:-----END [^-]+-----|\Z)", re.DOTALL), "[key]"),
    (re.compile(r"(?<=://)[^\s/@]+@"), "[login]@"),
    (re.compile(r"(/(?:webhook|hassio_ingress|camera_proxy_stream|tts_proxy)/)[^\s/?\"']+"), r"\1[secret]"),
    (re.compile(rf"""(?i)(\b{_LABEL}["']?\s*(?:[:=]|=>)\s*){_VALUE}"""), r"\1[secret]"),
    (re.compile(r"(?i)\b(Bearer|Basic)\s+[\w.~+/=-]{8,}"), r"\1 [secret]"),
    (re.compile(r"(?<![\w-])eyJ[\w-]+\.[\w-]+(?:\.[\w-]*)?"), "[secret]"),
    (re.compile(r"\b[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+"), "[email]"),
    (re.compile(r"\b[\w-]{1,63}\.ui\.nabu\.casa\b"), "[address].ui.nabu.casa"),
    (re.compile(r"-?\b\d{1,3}\.\d{4,}\s*,\s*-?\d{1,3}\.\d{4,}\b"), "[location]"),
    (re.compile(r"\b[0-9a-fA-F]{32,}\b"), "[key]"),
    # Long and with capitals, small letters and digits: a key, and not a path or a name
    (re.compile(r"(?<![\w/.-])(?=[\w+=-]*[A-Z])(?=[\w+=-]*[a-z])(?=[\w+=-]*\d)[\w+=-]{32,}"), "[key]"),
]
_IPV4 = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w.]*\d)")


def _public_address(match: re.Match) -> str:
    try:
        # Addresses inside the home are needed to find what is offline
        return "[public address]" if ipaddress.ip_address(match[0]).is_global else match[0]
    except ValueError:
        return match[0]


def redact(text: str) -> str:
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return _IPV4.sub(_public_address, text)
