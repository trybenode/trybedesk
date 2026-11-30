"""Sandbox-only helpers that move a pending payment to a final state, so a recheck has something to find.

This stands in for the payment processor. It exists for demos and tests and never touches anything real.
"""
from __future__ import annotations

import uuid

from . import clock


def simulate_outcome(conn, reference: str, outcome: str = "settle") -> bool:
    """settle: the payment completes and is credited. fail: the processor fails it and no money comes back."""
    if outcome not in ("settle", "fail"):
        raise ValueError("outcome must be settle or fail")
    pending = conn.execute(
        "SELECT * FROM transactions WHERE reference=? AND direction='debit' AND status='pending'", (reference,)
    ).fetchall()
    if not pending:
        return False
    stamp = clock.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    for row in pending:
        conn.execute("UPDATE transactions SET status='posted' WHERE id=?", (row["id"],))
        if outcome == "settle":
            conn.execute(
                "INSERT INTO transactions (id, reference, customer_ref, direction, amount, currency, status, created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (f"T-S{uuid.uuid4().hex[:6]}", reference, row["customer_ref"], "credit", row["amount"], row["currency"], "posted", stamp),
            )
    if outcome == "settle":
        conn.execute("INSERT INTO processor_log (reference, event, error_code, processor_status, ts) VALUES (?,?,?,?,?)",
                     (reference, "settled", None, "completed", stamp))
    else:
        conn.execute("INSERT INTO processor_log (reference, event, error_code, processor_status, ts) VALUES (?,?,?,?,?)",
                     (reference, "failed", "TIMEOUT_504", "declined", stamp))
    conn.commit()
    return True
