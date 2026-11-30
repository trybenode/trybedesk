"""Deterministic cause rules. The model reads and explains; these rules decide what happened."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .config import Settings
from .validate import parse_ts, validate_transactions


@dataclass
class Verdict:
    verdict: str  # duplicate_debit, failed_no_reversal, pending, already_reversed, no_issue, unmatched, mismatch, data_quality
    transaction_id: str | None = None
    amount: float | None = None
    reference: str | None = None
    error_code: str | None = None
    evidence: list[str] = field(default_factory=list)


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _no_claim(reference, error_code) -> Verdict:
    """The ledger shows a problem, but the message states no amount, so no refund can be linked to it."""
    return Verdict("no_claim", reference=reference, error_code=error_code,
                   evidence=["the complaint does not state an amount, so no refund can be linked to it"])


def find_candidates(conn, customer_ref: str, claimed_amount, claimed_time, settings: Settings) -> list[dict]:
    """Debits for this customer that fit the claim. Read-only."""
    rows = _rows(
        conn,
        "SELECT * FROM transactions WHERE customer_ref=? AND direction='debit' ORDER BY created_at",
        (customer_ref,),
    )
    ct = parse_ts(claimed_time)
    out = []
    for r in rows:
        if claimed_amount is not None and abs(float(r["amount"]) - float(claimed_amount)) > settings.amount_tolerance:
            continue
        if ct is not None:
            ts = parse_ts(r["created_at"])
            if ts is None or abs((ts - ct).total_seconds()) > settings.time_tolerance_min * 60:
                continue
        out.append(r)
    return out


def classify(
    conn,
    customer_ref: str,
    reference: str | None,
    claimed_amount,
    claimed_time,
    settings: Settings,
    now: datetime | None = None,
) -> Verdict:
    if not reference:
        return Verdict("unmatched", evidence=["no transaction reference identified"])

    rows = _rows(
        conn,
        "SELECT * FROM transactions WHERE customer_ref=? AND reference=? ORDER BY created_at",
        (customer_ref, reference),
    )
    if not rows:
        return Verdict("unmatched", reference=reference, evidence=["no ledger rows for this customer and reference"])

    valid, issues = validate_transactions(rows, now)
    if issues:
        return Verdict(
            "data_quality",
            reference=reference,
            evidence=[f"{i.kind}: {i.detail}" for i in issues],
        )

    debits = [r for r in valid if r["direction"] == "debit"]
    credits = [r for r in valid if r["direction"] == "credit"]
    reversals = [r for r in valid if r["direction"] == "reversal"]
    if not debits:
        return Verdict("unmatched", reference=reference, evidence=["reference has no debit"])

    log = _rows(conn, "SELECT * FROM processor_log WHERE reference=? ORDER BY ts", (reference,))
    error_code = next((l["error_code"] for l in reversed(log) if l["error_code"]), None)

    # The claim must fit the ledger. If it does not, a human looks at it.
    if claimed_amount is not None and not any(
        abs(d["amount"] - float(claimed_amount)) <= settings.amount_tolerance for d in debits
    ):
        return Verdict(
            "mismatch", reference=reference, error_code=error_code,
            evidence=[f"claimed {claimed_amount} but ledger debits are {[d['amount'] for d in debits]}"],
        )
    ct = parse_ts(claimed_time)
    if ct is not None and all(
        abs((d["_ts"] - ct).total_seconds()) > settings.time_tolerance_min * 60 for d in debits
    ):
        return Verdict("mismatch", reference=reference, error_code=error_code,
                       evidence=["claimed time does not match any ledger debit"])

    ids = [d["id"] for d in debits]
    staged = conn.execute(
        f"SELECT 1 FROM reversals WHERE transaction_id IN ({','.join('?' * len(ids))})", ids
    ).fetchone()
    if reversals or staged:
        return Verdict("already_reversed", reference=reference, error_code=error_code,
                       evidence=["a reversal already exists for this reference"])

    posted = [d for d in debits if d["status"] == "posted"]
    pending = [d for d in debits if d["status"] == "pending"]

    # Duplicate debit: same amount, close together, more debits than credits.
    window = timedelta(minutes=settings.duplicate_window_min)
    by_amount: dict[float, list[dict]] = {}
    for d in posted:
        by_amount.setdefault(round(d["amount"], 2), []).append(d)
    for amt, group in by_amount.items():
        group.sort(key=lambda r: r["_ts"])
        close = len(group) >= 2 and any(
            (b["_ts"] - a["_ts"]) <= window for a, b in zip(group, group[1:])
        )
        if close and len(credits) < len(posted):
            if claimed_amount is None:
                return _no_claim(reference, error_code)
            latest = group[-1]
            return Verdict(
                "duplicate_debit", latest["id"], latest["amount"], reference, error_code,
                [f"{len(group)} debits of {amt} within {settings.duplicate_window_min} min, {len(credits)} credit(s)"],
            )

    if pending and not posted:
        return Verdict("pending", pending[-1]["id"], pending[-1]["amount"], reference, error_code,
                       ["debit still pending"])

    failed_event = any(l["event"] in ("failed", "timeout") for l in log)
    if posted and not credits and (error_code or failed_event):
        if claimed_amount is None:
            return _no_claim(reference, error_code)
        last = posted[-1]
        return Verdict("failed_no_reversal", last["id"], last["amount"], reference, error_code,
                       [f"debit posted, no credit or reversal, processor reported {error_code or 'failure'}"])

    return Verdict("no_issue", reference=reference, error_code=error_code,
                   evidence=["ledger shows a completed payment"])


def incident_cluster(conn, error_code: str, settings: Settings) -> tuple[int, str | None, str | None, list[str]]:
    """How many distinct payments share this processor error within the incident window."""
    rows = _rows(conn, "SELECT reference, ts FROM processor_log WHERE error_code=? ORDER BY ts", (error_code,))
    stamped = [(parse_ts(r["ts"]), r["reference"]) for r in rows]
    stamped = [s for s in stamped if s[0] is not None]
    if not stamped:
        return 0, None, None, []
    end = stamped[-1][0]
    start = end - timedelta(minutes=settings.incident_window_min)
    refs = sorted({ref for ts, ref in stamped if ts >= start})
    return len(refs), start.isoformat(), end.isoformat(), refs
