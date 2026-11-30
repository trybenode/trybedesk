"""Follow-ups for cases that were not finished in one go.

- A case that is waiting on a pending payment is rechecked on a timer. If the payment settled, the case is
  closed. If it failed, the normal refund rules apply. If it is still pending after a few checks, a human gets it.
- A case that asked the customer for details is escalated if no reply arrives before the deadline.
- A customer reply re-opens the case and runs the agent again, with a limit on how many rounds are allowed.

Every write here goes through the same gated tools as the agent, so the cap and the other rules still apply.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta

from . import clock, intake, killswitch
from .config import Settings
from .safety import redact
from .tools import Killed, Tools

REPLY_MARKER = "--- CUSTOMER REPLY (untrusted) ---"
MAX_CUSTOMER_REPLIES = 2
_RUN_LOCK = threading.Lock()

OPEN_STATES = ("open", "waiting", "clarification", "held")


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def cancel(conn, complaint_id: str) -> None:
    conn.execute("DELETE FROM followups WHERE complaint_id=?", (complaint_id,))
    conn.commit()


def _case(conn, complaint_id: str):
    return conn.execute("SELECT * FROM cases WHERE complaint_id=?", (complaint_id,)).fetchone()


def get_followup(conn, complaint_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM followups WHERE complaint_id=?", (complaint_id,)).fetchone()
    return dict(row) if row else None


def _set_status(conn, complaint_id: str, status: str) -> None:
    conn.execute("UPDATE cases SET status=? WHERE complaint_id=?", (status, complaint_id))
    conn.commit()


def handoff(conn, trace, complaint_id: str, reason: str = "") -> bool:
    """A person hands a case over from the dashboard. Returns False if the case cannot be handed over."""
    case = _case(conn, complaint_id)
    if case is None or case["status"] not in OPEN_STATES:
        return False
    text = redact(reason or "Handed to a human from the dashboard.")[:300]
    conn.execute(
        "UPDATE cases SET status='escalated', action='escalate', reason=? WHERE complaint_id=?",
        (text, complaint_id),
    )
    conn.execute("DELETE FROM followups WHERE complaint_id=?", (complaint_id,))
    conn.commit()
    trace.record(case["trace_id"] or f"t-{complaint_id}", "manual_handoff", reason=text)
    return True


def _recheck(conn, settings: Settings, trace, row, now: datetime) -> dict:
    cid = row["complaint_id"]
    case = _case(conn, cid)
    trace_id = case["trace_id"] or f"t-{cid}"
    attempt = row["attempts"] + 1
    trace.record(trace_id, "followup", kind="recheck", attempt=attempt)
    tools = Tools(conn, settings, trace, cid, trace_id)
    _set_status(conn, cid, "open")  # the gated tools only act on open cases
    try:
        v = tools.execute("classify_case", {"reference": case["reference"]})
        action = v.get("policy_action") if v.get("ok") else None
        if action == "stage_reversal":
            r = tools.execute("stage_reversal", {})
            if r.get("ok"):
                tools.execute("send_reply", {"message": f"Update: your payment had a problem and we have now started a reversal of {r['amount']:.2f}."})
            else:
                tools.execute("escalate_case", {"reason": r.get("refused", "reversal refused on recheck")})
            cancel(conn, cid)
        elif action == "reply_only":
            tools.execute("send_reply", {"message": "Update: your payment has now completed. No further action is needed."})
            cancel(conn, cid)
        elif action == "wait":
            if attempt >= settings.followup_max_attempts:
                tools.execute("escalate_case", {"reason": f"Payment still pending after {attempt} rechecks."})
                cancel(conn, cid)
            else:
                _set_status(conn, cid, "waiting")
                conn.execute(
                    "UPDATE followups SET attempts=?, due_at=? WHERE complaint_id=?",
                    (attempt, _iso(now + timedelta(seconds=settings.followup_interval_sec)), cid),
                )
                conn.commit()
        else:
            tools.execute("escalate_case", {"reason": (v.get("policy_reason") or "The recheck could not resolve the case.")})
            cancel(conn, cid)
    except Killed:
        _set_status(conn, cid, "waiting")
        raise
    return {"complaint_id": cid, "kind": "recheck", "attempt": attempt, "status": _case(conn, cid)["status"]}


def _clarification_timeout(conn, settings: Settings, trace, row) -> dict:
    cid = row["complaint_id"]
    case = _case(conn, cid)
    trace_id = case["trace_id"] or f"t-{cid}"
    trace.record(trace_id, "followup", kind="clarification_timeout")
    tools = Tools(conn, settings, trace, cid, trace_id)
    _set_status(conn, cid, "open")
    tools.execute("escalate_case", {"reason": "No reply from the customer before the deadline."})
    cancel(conn, cid)
    return {"complaint_id": cid, "kind": "clarification_timeout", "status": _case(conn, cid)["status"]}


def run_due(conn, settings: Settings, trace, now: datetime | None = None, rechecks_only: bool = False) -> list[dict]:
    """Process every follow-up that is due. Does nothing while the kill switch is on.

    rechecks_only skips customer-reply deadlines, so a "check now" button can never time out a customer early.
    """
    now = now or clock.now()
    if killswitch.is_killed(settings.kill_file):
        return []
    if not _RUN_LOCK.acquire(blocking=False):
        return []
    results = []
    try:
        kind_filter = " AND kind='recheck'" if rechecks_only else ""
        rows = conn.execute(
            f"SELECT * FROM followups WHERE due_at <= ?{kind_filter} ORDER BY due_at", (_iso(now),)
        ).fetchall()
        for row in rows:
            case = _case(conn, row["complaint_id"])
            expected = "waiting" if row["kind"] == "recheck" else "clarification"
            if case is None or case["status"] != expected:
                cancel(conn, row["complaint_id"])
                continue
            try:
                if row["kind"] == "recheck":
                    results.append(_recheck(conn, settings, trace, row, now))
                else:
                    results.append(_clarification_timeout(conn, settings, trace, row))
            except Killed:
                break
    finally:
        _RUN_LOCK.release()
    return results


def customer_reply(conn, settings: Settings, trace, planner, complaint_id: str, text: str) -> dict:
    """The customer answers a request for details. The case re-opens and the agent runs again."""
    from . import agent  # local import: agent imports tools, which this module also uses

    case = _case(conn, complaint_id)
    if case is None:
        raise LookupError("unknown case")
    if case["status"] != "clarification":
        raise ValueError("this case is not waiting for customer details")
    trace_id = case["trace_id"] or f"t-{complaint_id}"
    cleaned = intake.sanitize(str(text), max_chars=settings.max_text_chars)
    if not cleaned.text:
        raise ValueError("the reply is empty")
    if case["free_text"].count(REPLY_MARKER) >= MAX_CUSTOMER_REPLIES:
        _set_status(conn, complaint_id, "open")
        Tools(conn, settings, trace, complaint_id, trace_id).execute(
            "escalate_case", {"reason": "Too many rounds of questions. A human should take over."})
        cancel(conn, complaint_id)
        return agent._summary(conn, complaint_id)

    flags = sorted(set(json.loads(case["flags"] or "[]")) | set(cleaned.flags))
    combined = (case["free_text"] + "\n" + REPLY_MARKER + "\n" + cleaned.text)[: settings.max_text_chars * 2]
    conn.execute(
        """UPDATE cases SET free_text=?, flags=?, status='open', verdict=NULL, reference=NULL, transaction_id=NULL,
           amount=NULL, error_code=NULL, evidence='[]', action=NULL, reason=NULL WHERE complaint_id=?""",
        (combined, json.dumps(flags), complaint_id),
    )
    conn.commit()
    cancel(conn, complaint_id)
    trace.record(trace_id, "customer_reply", flags=cleaned.flags)
    return agent.rerun_case(conn, settings, trace, planner, complaint_id)
