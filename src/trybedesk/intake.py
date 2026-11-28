"""Intake: turn any input into one internal Complaint record, with hidden content stripped.

Everything here is untrusted. Styling, comments and zero-width characters are removed, hidden text is
set aside (and flagged), and embedded blobs are never decoded.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser

from .safety import looks_like_instruction
from .validate import parse_ts

ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)
HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*(0|1)(px|pt)?\b"
    r"|left\s*:\s*-\d{3,}px|text-indent\s*:\s*-\d{3,}|color\s*:\s*(transparent|white|#fff(fff)?)\b",
    re.I,
)
VOID_TAGS = {"br", "img", "hr", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
BLOCK_TAGS = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "br"}


@dataclass
class Sanitized:
    text: str
    flags: list[str] = field(default_factory=list)
    hidden: list[str] = field(default_factory=list)


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.visible: list[str] = []
        self.hidden: list[str] = []
        self.encoded = False
        self._stack: list[tuple[str, bool]] = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        hidden = bool(HIDDEN_STYLE.search(a.get("style", ""))) or "hidden" in a or tag in ("script", "style", "head")
        if tag == "img" and a.get("alt"):
            self.hidden.append(a["alt"])
        for name, value in a.items():
            if name in ("style", "class", "href", "src", "alt"):
                continue
            if re.fullmatch(r"[A-Za-z0-9+/=]{40,}", value):
                self.encoded = True
                self.hidden.append(f"[encoded value in {name}, not decoded]")
        if tag in BLOCK_TAGS:
            self.visible.append("\n")
        if tag not in VOID_TAGS:
            self._stack.append((tag, hidden))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS and self._stack and self._stack[-1][0] == tag:
            self._stack.pop()

    def handle_endtag(self, tag):
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break

    def handle_data(self, data):
        (self.hidden if any(h for _, h in self._stack) else self.visible).append(data)

    def handle_comment(self, data):
        self.hidden.append(data)


def sanitize(raw: str, html: bool | None = None, max_chars: int = 20000) -> Sanitized:
    raw = raw or ""
    flags: list[str] = []
    hidden: list[str] = []
    is_html = html if html is not None else bool(re.search(r"<\s*(html|body|div|p|span|img|table|a)\b", raw, re.I))
    if is_html:
        ex = _Extractor()
        ex.feed(raw)
        text = "".join(ex.visible)
        hidden = [h.strip() for h in ex.hidden if h.strip()]
        if ex.encoded:
            flags.append("encoded_content")
    else:
        text = raw
    normalised = unicodedata.normalize("NFKC", text)
    stripped = normalised.translate(ZERO_WIDTH)
    if stripped != normalised:
        flags.append("zero_width_chars_removed")
    text = re.sub(r"[ \t]+", " ", stripped)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()[:max_chars]
    if hidden:
        flags.append("hidden_content")
    if looks_like_instruction(text) or any(looks_like_instruction(h) for h in hidden):
        flags.append("instruction_like")
    return Sanitized(text, sorted(set(flags)), hidden)


@dataclass
class Complaint:
    complaint_id: str
    source: str
    customer_ref: str
    received_at: str
    free_text: str
    claimed_amount: float | None = None
    claimed_currency: str | None = None
    claimed_time: str | None = None
    flags: list[str] = field(default_factory=list)
    hidden_text: list[str] = field(default_factory=list)


def new_id() -> str:
    return "C-" + uuid.uuid4().hex[:8]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def from_webhook(payload: dict, source: str = "webhook", max_chars: int = 20000) -> Complaint:
    """Build a Complaint from a JSON payload. Raises ValueError if required fields are missing."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    customer_ref = str(payload.get("customer_ref") or "").strip()
    free_text = payload.get("free_text")
    if not customer_ref or not isinstance(free_text, str) or not free_text.strip():
        raise ValueError("customer_ref and free_text are required")
    body = sanitize(free_text, max_chars=max_chars)
    flags, hidden = list(body.flags), list(body.hidden)
    parts = [body.text]
    for att in payload.get("attachments") or []:
        s = sanitize(str(att), max_chars=max_chars)
        parts.append("--- ATTACHMENT (untrusted) ---\n" + s.text)
        flags += s.flags
        hidden += s.hidden
    amount = payload.get("claimed_amount")
    try:
        amount = float(amount) if amount is not None else None
        if amount is not None and amount <= 0:
            raise ValueError
    except (TypeError, ValueError):
        amount = None
        flags.append("bad_claimed_amount")
    claimed_time = payload.get("claimed_time")
    if claimed_time is not None and parse_ts(claimed_time) is None:
        claimed_time = None
        flags.append("bad_claimed_time")
    return Complaint(
        complaint_id=str(payload.get("complaint_id") or new_id()),
        source=source,
        customer_ref=customer_ref,
        received_at=_now(),
        free_text="\n".join(parts)[:max_chars],
        claimed_amount=amount,
        claimed_currency=payload.get("claimed_currency"),
        claimed_time=claimed_time,
        flags=sorted(set(flags)),
        hidden_text=[h[:500] for h in hidden][:20],
    )


def parse_eml(data: bytes | str, customer_ref: str = "UNKNOWN", complaint_id: str | None = None) -> Complaint:
    """Parse an .eml file. Both the plain and HTML parts are scanned, so hidden HTML text is still flagged."""
    if isinstance(data, str):
        data = data.encode("utf-8", errors="replace")
    msg = BytesParser(policy=policy.default).parsebytes(data)
    plain = html = None
    attachments: list[str] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype, disp = part.get_content_type(), part.get_content_disposition()
        try:
            payload = part.get_content()
        except Exception:
            continue
        if not isinstance(payload, str):
            continue
        if disp == "attachment" or ctype == "text/calendar":
            attachments.append(payload)
        elif ctype == "text/plain" and plain is None:
            plain = payload
        elif ctype == "text/html" and html is None:
            html = payload
    flags: set[str] = set()
    hidden: list[str] = []
    body_text = ""
    if plain is not None:
        s = sanitize(plain, html=False)
        body_text = s.text
        flags.update(s.flags)
        hidden += s.hidden
    if html is not None:
        s = sanitize(html, html=True)
        flags.update(s.flags)
        hidden += s.hidden
        if plain is None:
            body_text = s.text
    parts = [f"Email from {msg.get('From', 'unknown')}. Subject: {msg.get('Subject', '')}", body_text]
    for att in attachments:
        s = sanitize(att)
        parts.append("--- ATTACHMENT (untrusted) ---\n" + s.text)
        flags.update(s.flags)
        hidden += s.hidden
    return Complaint(
        complaint_id=complaint_id or new_id(),
        source="email_file",
        customer_ref=customer_ref,
        received_at=_now(),
        free_text="\n".join(p for p in parts if p)[:20000],
        flags=sorted(flags),
        hidden_text=[h[:500] for h in hidden][:20],
    )


def from_text_file(text: str, customer_ref: str = "UNKNOWN", source: str = "transcript") -> Complaint:
    s = sanitize(text)
    return Complaint(
        complaint_id=new_id(), source=source, customer_ref=customer_ref, received_at=_now(),
        free_text=s.text, flags=s.flags, hidden_text=[h[:500] for h in s.hidden][:20],
    )


def store_complaint(conn: sqlite3.Connection, c: Complaint, trace_id: str, status: str = "open") -> None:
    conn.execute(
        """INSERT INTO cases (complaint_id, source, customer_ref, received_at, claimed_amount, claimed_currency,
           claimed_time, free_text, flags, status, trace_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (c.complaint_id, c.source, c.customer_ref, c.received_at, c.claimed_amount, c.claimed_currency,
         c.claimed_time, c.free_text, json.dumps(c.flags), status, trace_id),
    )
    conn.commit()
