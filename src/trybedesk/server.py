"""HTTP front door: webhook intake, live state for the monitoring page, and the kill switch.

Bind to localhost for local runs. If you host it, set ADMIN_TOKEN so only you can flip the kill switch.
"""

from pathlib import Path

from . import agent, db, intake, killswitch
from .config import Settings
from .trace import Trace


def create_app(settings: Settings | None = None, planner=None):
    from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
    from fastapi.responses import FileResponse

    settings = settings or Settings()
    trace = Trace(settings.trace_path)
    app = FastAPI(title="TrybeDesk (sandbox)")
    app.state.planner = planner

    @app.get("/")
    def index():
        return FileResponse(Path(__file__).resolve().parent / "static" / "index.html")

    def get_planner():
        if app.state.planner is None:
            from .planners import make_planner
            import os
            app.state.planner = make_planner(os.getenv("PLANNER", "anthropic"), settings.model, settings.max_agent_steps)
        return app.state.planner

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
    def state():
        conn = db.connect(settings.db_path)
        try:
            counts = {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) n FROM cases GROUP BY status")}
            cases = [dict(r) for r in conn.execute(
                "SELECT complaint_id, customer_ref, source, verdict, action, status, amount, reason, flags "
                "FROM cases ORDER BY received_at DESC LIMIT 25")]
            reversals = conn.execute("SELECT COUNT(*) FROM reversals").fetchone()[0]
            incidents = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
        finally:
            conn.close()
        return {"kill": killswitch.info(settings.kill_file), "refund_cap": settings.refund_cap,
                "counts": counts, "reversals_staged": reversals, "incidents": incidents,
                "cases": cases, "trace_tail": trace.tail(30)}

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
