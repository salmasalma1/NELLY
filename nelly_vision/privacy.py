"""Keep private values out of logs and verification evidence.

redact() masks things that look like secrets (API keys, tokens, card numbers, long hex / base64
strings); redact_args() masks tool arguments whose name says they are private, or all of them
when the call is marked sensitive. Used by verification.py.
"""
from __future__ import annotations

import re
from typing import Any

MASK = "[redacted]"
SENSITIVE_KEYS = ("password", "passwd", "pwd", "passcode", "pin", "otp", "token", "secret", "api_key", "apikey",
                  "auth", "cookie", "session", "card", "cvv", "iban", "ssn", "credential", "private")
SENSITIVE_TOOLS = ("password", "login", "sign_in", "credential", "otp")
_PATTERNS = [
    re.compile(r"\b(gsk|sk|pk|rk|ghp|gho|xox[abpr])[-_][A-Za-z0-9_\-]{16,}"),      # vendor API keys
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                                             # AWS access key id
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),  # JWT
    re.compile(r"\b(?:\d[ -]?){13,19}\b"),                                           # card-like digit runs
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),                                             # long hex
    re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}"),                                       # long base64
    re.compile(r"(?i)\b(password|passwd|pwd|token|secret|api[_-]?key)\s*[:=]\s*\S+"),
]


def redact(text: str) -> str:
    if not text:
        return text
    for pat in _PATTERNS:
        text = pat.sub(MASK, text)
    return text


def is_sensitive_key(key: str) -> bool:
    k = key.lower()
    return any(s in k for s in SENSITIVE_KEYS)


def is_sensitive_call(tool: str, args: dict[str, Any] | None = None, flagged: bool = False) -> bool:
    """True when a tool call may carry private values (never log, store or echo its args)."""
    if flagged or any(s in tool.lower() for s in SENSITIVE_TOOLS):
        return True
    return any(is_sensitive_key(k) for k in (args or {}))


def redact_args(args: dict[str, Any], sensitive: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in args.items():
        if sensitive or is_sensitive_key(k):
            out[k] = MASK
        elif isinstance(v, str):
            out[k] = redact(v)
        elif isinstance(v, dict):
            out[k] = redact_args(v)
        else:
            out[k] = v
    return out
