"""Match an email sender to a customer. In this sandbox the directory is a small table.

Honest limit: the From address of an email is easy to fake, and this does not check SPF or DKIM. That is
acceptable here only because refunds go back to the original payment and never to the sender.
"""
from __future__ import annotations

from email import policy
from email.parser import BytesParser
from email.utils import parseaddr


def sender_address(raw: bytes | str) -> str:
    if isinstance(raw, str):
        raw = raw.encode("utf-8", errors="replace")
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    return parseaddr(str(msg.get("From", "")))[1].strip().lower()


def find_customer_by_email(conn, address: str) -> str | None:
    if not address:
        return None
    row = conn.execute("SELECT customer_ref FROM customers WHERE lower(email)=?", (address.lower(),)).fetchone()
    return row["customer_ref"] if row else None
