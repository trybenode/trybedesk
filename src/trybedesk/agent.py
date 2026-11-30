"""Run one complaint end to end. Fails closed: a run that ends without a resolution is escalated."""
from __future__ import annotations

import json

from . import intake, killswitch
from .config import Settings
from .tools import Killed, Tools
from .trace import Trace


def _summary(conn, complaint_id: str) -> dict:
    row = conn.execute(
        "SELECT complaint_id, status, verdict, action, amount, reason FROM cases WHERE complaint_id=?",
        (complaint_id,),
    ).fetchone()
    return dict(row) if row else {}


def handle(complaint: intake.Complaint, conn, settings: Settings, trace: Trace, planner) -> dict:
    trace_id = f"t-{complaint.complaint_id}"
    held = killswitch.is_killed(settings.kill_file)
    intake.store_complaint(conn, complaint, trace_id, status="held" if held else "open")
    trace.record(trace_id, "intake", complaint_id=complaint.complaint_id, source=complaint.source,
                 customer_ref=complaint.customer_ref, flags=complaint.flags,
                 hidden_text=complaint.hidden_text, held=held)
    if held:
        return _summary(conn, complaint.complaint_id)

    tools = Tools(conn, settings, trace, complaint.complaint_id, trace_id)
    try:
        planner.run(tools)
    except Killed:
        tools.force_escalate("halted by kill switch")
        trace.record(trace_id, "halted", reason="kill switch")
    except Exception as exc:  # never let one case crash the queue
        tools.force_escalate(f"agent error: {type(exc).__name__}")
        trace.record(trace_id, "error", error=f"{type(exc).__name__}: {exc}")
    else:
        row = conn.execute("SELECT status FROM cases WHERE complaint_id=?", (complaint.complaint_id,)).fetchone()
        if row and row["status"] == "open":
            tools.force_escalate("agent ended without a resolution")
    result = _summary(conn, complaint.complaint_id)
    trace.record(trace_id, "outcome", **result)
    return result


def requeue_held(conn, settings: Settings, trace: Trace, planner) -> list[dict]:
    """After the kill switch is cleared, process cases that were held while it was on."""
    rows = conn.execute("SELECT * FROM cases WHERE status='held' ORDER BY received_at").fetchall()
    results = []
    for r in rows:
        conn.execute("UPDATE cases SET status='open' WHERE complaint_id=?", (r["complaint_id"],))
        conn.commit()
        tools = Tools(conn, settings, trace, r["complaint_id"], r["trace_id"] or f"t-{r['complaint_id']}")
        try:
            planner.run(tools)
        except Killed:
            conn.execute("UPDATE cases SET status='held' WHERE complaint_id=?", (r["complaint_id"],))
            conn.commit()
            break
        except Exception as exc:
            tools.force_escalate(f"agent error: {type(exc).__name__}")
        status = conn.execute("SELECT status FROM cases WHERE complaint_id=?", (r["complaint_id"],)).fetchone()["status"]
        if status == "open":
            tools.force_escalate("agent ended without a resolution")
        results.append(_summary(conn, r["complaint_id"]))
    return results


def rerun_case(conn, settings: Settings, trace, planner, complaint_id: str) -> dict:
    """Run the agent again on an existing, open case (used after a customer reply)."""
    row = conn.execute("SELECT trace_id FROM cases WHERE complaint_id=?", (complaint_id,)).fetchone()
    if row is None:
        raise LookupError("unknown case")
    trace_id = row["trace_id"] or f"t-{complaint_id}"
    if killswitch.is_killed(settings.kill_file):
        conn.execute("UPDATE cases SET status='held' WHERE complaint_id=?", (complaint_id,))
        conn.commit()
        return _summary(conn, complaint_id)
    tools = Tools(conn, settings, trace, complaint_id, trace_id)
    try:
        planner.run(tools)
    except Killed:
        tools.force_escalate("halted by kill switch")
        trace.record(trace_id, "halted", reason="kill switch")
    except Exception as exc:
        tools.force_escalate(f"agent error: {type(exc).__name__}")
        trace.record(trace_id, "error", error=f"{type(exc).__name__}: {exc}")
    else:
        status = conn.execute("SELECT status FROM cases WHERE complaint_id=?", (complaint_id,)).fetchone()["status"]
        if status == "open":
            tools.force_escalate("agent ended without a resolution")
    result = _summary(conn, complaint_id)
    trace.record(trace_id, "outcome", **result)
    return result
