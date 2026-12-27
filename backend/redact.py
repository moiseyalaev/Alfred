"""Takes secrets and private details out of text before Claude reads it.

Logs can hold anything a device or service sent. This is a net, not a proof: it catches what
is labelled as a secret, what looks like a key, and who and where people are. After a label the
whole rest of the line goes, because a value can have any shape. Losing some log is fine.

A device decides what is in a log, so every pattern must stay fast on a line made to be slow:
none may start a long search at each character. test_logs.py checks that.
"""
from __future__ import annotations

import ipaddress
import re

_SECRET = "[secret]"
# Words that always name a secret, also inside a longer name such as wifi_password_2
_LABEL = (
    r"(?:pass(?:wor[dt]|wd|phrase|code)|kennwort|wachtwoord|contrase[ñn]a|mot de passe|пароль|secret|token|credential|authorization|cookie|signature|authsig|bssid|ssid"
    r"|(?:api|access|private|network|encryption|client|security|shared|link|bind)[ _-]?key|apikey"
    r"|(?:pin|setup|pairing|user|device|security|verification|alarm|lock|door|gate|entry|access|install)[ _-]?code|session[ _-]?id"
    r"|(?<![a-z])(?:pwd|pass|psk|sid|otp)(?![a-z]))"
)
_MORE = r"[\w-]{0,20}"
_REST = r"(?!\[secret\])(?:[ \t]*[>|]-?)?(?:(?:\n[ \t]*-[ \t][^\n]*)+|[ \t]*\n[^\n]*|[ \t]*\\*b?[\[{][^\]}]{0,2000}[^\n]*|[^\n]+)"
_KEYLIKE = r"(?=[\w+=-]*[A-Z])(?=[\w+=-]*[a-z])(?=[\w+=-]*\d)[\w+=-]"


def _rule(pattern: str, replacement: str, flags: int = re.IGNORECASE) -> tuple[re.Pattern, str]:
    return re.compile(pattern, flags), replacement


_RULES = [
    _rule(r"-----BEGIN [^-]{1,40}-----(?:[^-]|-(?!----))*(?:-----END [^-]{1,40}-----)?", "[key]"),
    # In an address: the login, secret paths and parameters
    _rule(r"://[^\s\"'<>]{1,200}@", "://[login]@"),
    _rule(r"((?:hooks\.slack\.com/services|discord(?:app)?\.com/api/webhooks|api\.telegram\.org"
          r"|/webhook|/hassio_ingress|/camera_proxy_stream|/camera_proxy|/tts_proxy)/)[^\s\"'?]+", rf"\1{_SECRET}"),
    _rule(rf"([?&](?:{_LABEL}|key|code|auth|sig|state|pin|pw){_MORE}=)[^\s&\"'<>]+", rf"\1{_SECRET}"),
    _rule(r"\b([\w-]{1,63}\.ui\.nabu\.casa)", "[address].ui.nabu.casa"),
    # After a label: the rest of the line, a whole list, or the next line
    _rule(rf"(<[\w:]{{0,40}}{_LABEL}{_MORE}(?:\s[^>\n]{{0,200}})?>)[^<\n]+", rf"\1{_SECRET}"),
    _rule(rf"({_LABEL}{_MORE}[\"'\\\]]{{0,4}}[ \t]{{0,8}}(?:=>|[:=])){_REST}", rf"\1{_SECRET}"),
    _rule(rf"({_LABEL}{_MORE}[\"'],\s{{0,4}}b?)[\"'][^\n]+", rf"\1{_SECRET}"),
    _rule(rf"({_LABEL}{_MORE}\s+(?:is|was)\s+)(?!(?:in|un)\w|wrong|expired|required|missing|not\b|empty|no\b|too\b)[^\n]+",
          rf"\1{_SECRET}"),
    _rule(rf"(--?{_LABEL}{_MORE}[ =]+)[^\n]+", rf"\1{_SECRET}"),
    _rule(r"(\s-P\s+)\S+", rf"\1{_SECRET}", 0),
    _rule(r"((?:passcode|ssid)[ \t]+)(?=['\"]?\S*[\d'\"])[^\n]+", rf"\1{_SECRET}"),
    _rule(r"'[^'\n]{1,40}'(\s+wi-?fi)", rf"{_SECRET}\1"),
    # Words that are often harmless, such as an error code, so only with a value that looks secret
    _rule(r"((?<![a-z])pin[\"']?\s{0,4}[:= ]\s{0,4}[\"']?)\d{4,}", rf"\1{_SECRET}"),
    _rule(r"((?:alarm|lock|door|gate|entry|access)[ _-]?code[ \t]+)\d{4,}", rf"\1{_SECRET}"),
    _rule(r"((?<![a-z])code[\"']?\s{0,4}[:=]\s{0,4}[\"'])\d{4,}", rf"\1{_SECRET}"),
    _rule(r"((?<![a-z])(?:key|code|auth)[\"']?\s{0,4}[:= ]\s{0,4}b?[\"']?)(?=[\w+/=-]*\d)(?=[\w+/=-]*[a-z])[\w+/=-]{8,}",
          rf"\1{_SECRET}"),
    _rule(r"\b(Bearer|Basic|Digest|Token|ApiKey)\s+(?=\S*[\d=])[\w.~+/=-]{8,}", rf"\1 {_SECRET}", 0),
    # What looks like a key without any label
    _rule(r"(?<![\w-])eyJ[\w-]+\.[\w.-]+", _SECRET, 0),
    _rule(r"\b(?:AKIA|ASIA)[0-9A-Z]{12,}|\b(?:sk|pk|ghp|gho|xox[a-z])[-_][\w-]{10,}|\bMT:[A-Z0-9.-]{10,}", _SECRET, 0),
    _rule(r"\b\d{3}-\d{2}-\d{3}\b|\b\d{4}-\d{3}-\d{4}\b|\b(?:\d{11}|\d{21})\b", "[code]"),
    _rule(r"\b[0-9a-f]{32,}\b", "[key]"),
    # Longer than a device's address, which has 6 or 8 pairs
    _rule(r"\b[0-9a-f]{2}(?:[:-][0-9a-f]{2}){11,}\b", "[key]"),
    _rule(rf"(?<![\w+=-]){_KEYLIKE}{{24,}}", "[key]", 0),
    # Who and where
    _rule(r"(?<![\w.+-])[\w.+-]+(?:@|%40)[\w-]+(?:\.[\w-]+)+", "[email]"),
    _rule(r"((?<![a-z])(?:lat|lon|lng|latitude|longitude)[\"']?\s{0,4}[:= ]\s{0,4})-?\d+(?:\.\d+)?", r"\1[location]"),
    _rule(r"(?<![\d.])-?\d{1,3}\.\d{4,}\s{0,4}[,;]\s{0,4}-?\d{1,3}\.\d{4,}", "[location]"),
]
# Colours and invisible characters can sit inside a label and hide it from the rules
_INVISIBLE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|[\u00ad\u200b-\u200f\u2060\ufeff]")
_IPV4 = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w.])")
_IPV6 = re.compile(r"(?<![\w:])[0-9a-f]{4}:[0-9a-f:]{2,34}(?![\w:])", re.IGNORECASE)


def _public_address(match: re.Match) -> str:
    try:
        # Addresses inside the home are needed to find what is offline
        return "[public address]" if ipaddress.ip_address(match[0]).is_global else match[0]
    except ValueError:
        return match[0]


_SECRET_NAME = re.compile(rf"{_LABEL}|^(?:code|pin|key|auth)$|usercode", re.IGNORECASE)


def is_secret(name: str) -> bool:
    """Whether a field with this name holds a secret, whatever its value looks like."""
    return bool(_SECRET_NAME.search(name))


def redact(text: str) -> str:
    text = _INVISIBLE.sub("", text)
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return _IPV6.sub(_public_address, _IPV4.sub(_public_address, text))
