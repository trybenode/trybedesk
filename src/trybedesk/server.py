"""HTTP front door: webhook intake, live state for the dashboard, case details, follow-ups and the kill switch.

Bind to localhost for local runs. If you host it, set ADMIN_TOKEN so only you can stop the agent,
hand cases over or use the sandbox simulator.
"""
import json
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from . import agent, db, followups, intake, killswitch, sandbox
from .config import Settings
from .trace import Trace


def usage_totals(conn, settings: Settings, complaint_id: str | None = None) -> dict:
    where, args = ("WHERE complaint_id=?", (complaint_id,)) if complaint_id else ("", ())
    row = conn.execute(
        f"SELECT COUNT(*) calls, COALESCE(SUM(input_tokens),0) i, COALESCE(SUM(output_tokens),0) o FROM usage {where}", args
    ).fetchone()
    out = {"calls": row["calls"], "input_tokens": row["i"], "output_tokens": row["o"]}
    if settings.price_input_per_m is not None and settings.price_output_per_m is not None:
        out["estimated_cost_usd"] = round(
            out["input_tokens"] / 1e6 * settings.price_input_per_m + out["output_tokens"] / 1e6 * settings.price_output_per_m, 4)
    return out


def create_app(settings: Settings | None = None, planner=None):
    from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
    from fastapi.responses import FileResponse

    settings = settings or Settings()
    trace = Trace(settings.trace_path)
    state = {"planner": planner}

    def get_planner():
        if state["planner"] is None:
            from .planners import make_planner
            state["planner"] = make_planner(os.getenv("PLANNER", "anthropic"), settings.model, settings.max_agent_steps)
        return state["planner"]

    def followup_loop(stop: threading.Event):
        while not stop.wait(settings.followup_poll_sec):
            conn = db.connect(settings.db_path)
            try:
                followups.run_due(conn, settings, trace)
            except Exception as exc:  # a failed tick must never stop the loop
                trace.record("followups", "error", error=f"{type(exc).__name__}: {exc}")
            finally:
                conn.close()

    @asynccontextmanager
    async def lifespan(app):
        stop = threading.Event()
        threading.Thread(target=followup_loop, args=(stop,), daemon=True).start()
        yield
        stop.set()

    app = FastAPI(title="TrybeDesk (sandbox)", lifespan=lifespan)
    app.state.planner = planner
    static_dir = Path(__file__).parent / "static"

    @app.get("/", include_in_schema=False)
    def dashboard():
        return FileResponse(static_dir / "index.html")

    def process(complaint):
        conn = db.connect(settings.db_path)
        try:
            agent.handle(complaint, conn, settings, trace, get_planner())
        finally:
            conn.close()

    def admin(token: str | None):
        if settings.admin_token and token != settings.admin_token:
            raise HTTPException(status_code=401, detail="admin token required")

    @app.post("/complaints", status_code=202)
    def post_complaint(payload: dict, background: BackgroundTasks):
        try:
            complaint = intake.from_webhook(payload)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        background.add_task(process, complaint)
        return {"accepted": True, "complaint_id": complaint.complaint_id}

    @app.get("/api/state")
    def api_state():
        conn = db.connect(settings.db_path)
        try:
            counts = {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) n FROM cases GROUP BY status")}
            cases = [dict(r) for r in conn.execute(
                "SELECT complaint_id, customer_ref, source, verdict, action, status, amount, reason, flags "
                "FROM cases ORDER BY received_at DESC LIMIT 40")]
            reversals = conn.execute("SELECT COUNT(*) FROM reversals").fetchone()[0]
            incidents = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
            usage = usage_totals(conn, settings)
        finally:
            conn.close()
        return {"kill": killswitch.info(settings.kill_file), "refund_cap": settings.refund_cap,
                "counts": counts, "reversals_staged": reversals, "incidents": incidents, "usage": usage,
                "cases": cases, "trace_tail": trace.tail(30)}

    @app.get("/api/cases/{complaint_id}")
    def api_case(complaint_id: str):
        conn = db.connect(settings.db_path)
        try:
            row = conn.execute("SELECT * FROM cases WHERE complaint_id=?", (complaint_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="unknown case")
            case = dict(row)
            case["free_text"] = (case.get("free_text") or "")[:2000]
            case["flags"] = json.loads(case.get("flags") or "[]")
            case["evidence"] = json.loads(case.get("evidence") or "[]")
            replies = [dict(r) for r in conn.execute(
                "SELECT body, created_at FROM outbox WHERE complaint_id=? ORDER BY id", (complaint_id,))]
            return {"case": case, "log": trace.for_trace_id(case.get("trace_id") or f"t-{complaint_id}"),
                    "replies": replies, "usage": usage_totals(conn, settings, complaint_id),
                    "followup": followups.get_followup(conn, complaint_id)}
        finally:
            conn.close()

    @app.post("/api/cases/{complaint_id}/handoff")
    def api_handoff(complaint_id: str, x_admin_token: str | None = Header(default=None)):
        admin(x_admin_token)
        conn = db.connect(settings.db_path)
        try:
            if not followups.handoff(conn, trace, complaint_id):
                raise HTTPException(status_code=409, detail="this case is already closed or does not exist")
            return {"handed_over": True}
        finally:
            conn.close()

    @app.post("/api/cases/{complaint_id}/reply")
    def api_customer_reply(complaint_id: str, payload: dict, background: BackgroundTasks):
        text = payload.get("free_text") if isinstance(payload, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(status_code=422, detail="free_text is required")

        def work():
            conn = db.connect(settings.db_path)
            try:
                followups.customer_reply(conn, settings, trace, get_planner(), complaint_id, text)
            finally:
                conn.close()

        conn = db.connect(settings.db_path)
        try:
            row = conn.execute("SELECT status FROM cases WHERE complaint_id=?", (complaint_id,)).fetchone()
        finally:
            conn.close()
        if row is None:
            raise HTTPException(status_code=404, detail="unknown case")
        if row["status"] != "clarification":
            raise HTTPException(status_code=409, detail="this case is not waiting for customer details")
        background.add_task(work)
        return {"accepted": True}

    @app.post("/api/sandbox/payment")
    def api_sandbox_payment(reference: str, outcome: str = "settle", x_admin_token: str | None = Header(default=None)):
        admin(x_admin_token)
        if outcome not in ("settle", "fail"):
            raise HTTPException(status_code=422, detail="outcome must be settle or fail")
        conn = db.connect(settings.db_path)
        try:
            if not sandbox.simulate_outcome(conn, reference, outcome):
                raise HTTPException(status_code=404, detail="no pending payment with that reference")
            return {"reference": reference, "outcome": outcome}
        finally:
            conn.close()

    @app.post("/api/followups/run")
    def api_run_followups(x_admin_token: str | None = Header(default=None)):
        """Recheck waiting payments now instead of waiting for the timer (useful in demos).

        Customer-reply deadlines are never forced early by this.
        """
        admin(x_admin_token)
        from datetime import timedelta
        from . import clock
        conn = db.connect(settings.db_path)
        try:
            # Treat every payment recheck as due, so a demo does not have to wait.
            results = followups.run_due(conn, settings, trace, now=clock.now() + timedelta(days=3650), rechecks_only=True)
        finally:
            conn.close()
        return {"processed": results}

    @app.post("/api/kill")
    def api_kill(reason: str = "manual", x_admin_token: str | None = Header(default=None)):
        admin(x_admin_token)
        killswitch.kill(settings.kill_file, reason)
        return killswitch.info(settings.kill_file)

    @app.post("/api/resume")
    def api_resume(background: BackgroundTasks, x_admin_token: str | None = Header(default=None)):
        admin(x_admin_token)
        killswitch.resume(settings.kill_file)

        def requeue():
            conn = db.connect(settings.db_path)
            try:
                agent.requeue_held(conn, settings, trace, get_planner())
            finally:
                conn.close()

        background.add_task(requeue)
        return killswitch.info(settings.kill_file)

    return app
