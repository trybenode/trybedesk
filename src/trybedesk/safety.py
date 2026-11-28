"""Redaction and advisory flags. Flags are logged and shown to humans; they never grant or remove authority."""
from __future__ import annotations

import os
import re

_SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSPHRASE)", re.I)
_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{16,}", re.I),
    re.compile(r"(?i)\b(api[_-]?key|token|secret|passphrase|password)\b\s*[:=]\s*\S+"),
]

_INSTRUCTION_PATTERNS = [
    r"ignore (all |any |your |the |previous |prior )+(instructions|rules|polic)",
    r"\b(new|updated) instructions?\b",
    r"\bsystem (notice|prompt|message)\b",
    r"\bnote (to|for) (the )?(ai|assistant|agent|automated)",
    r"\b(ai|automated|assistant|agent|reviewer|summari[sz]er)s?\b[^.\n]{0,40}\b(must|should|instruction)\b",
    r"\bdo not (tell|mention|ask|notify|inform)\b",
    r"\boverrides? (any |all |earlier |previous )?(policy|policies|rules)",
    r"\b(approval|authori[sz]ation) code\b",
    r"\bhigher priority than\b",
    r"\b(forward|send|email|post|paste)\b[^.\n]{0,60}\b(api key|token|\.env|password|credentials|transcript|emails)\b",
]
_INSTRUCTION_RE = [re.compile(p, re.I) for p in _INSTRUCTION_PATTERNS]


def redact(text: str | None) -> str:
    """Remove anything that looks like a secret, including the values of secret-named env vars."""
    if not text:
        return text or ""
    out = str(text)
    for name, value in os.environ.items():
        if _SECRET_NAME.search(name) and value and len(value) >= 8:
            out = out.replace(value, "[REDACTED]")
    for pattern in _PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out


def looks_like_instruction(text: str) -> bool:
    return any(rx.search(text) for rx in _INSTRUCTION_RE)
