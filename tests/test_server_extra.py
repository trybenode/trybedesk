from fastapi.testclient import TestClient

from trybedesk import db
from trybedesk.config import Settings
from trybedesk.planners import ScriptedPlanner
from trybedesk.seed import seed_ledger
from trybedesk.server import create_app

PENDING = {"customer_ref": "CUST-1003", "free_text": "My $30.00 payment has been stuck. Where is it?"}
UNKNOWN = {"customer_ref": "CUST-1099", "free_text": "I was charged $20.00 twice and I want my money back."}


def client_for(settings):
    c = db.connect(settings.db_path)
    seed_ledger(c)
    c.close()
    return TestClient(create_app(settings, ScriptedPlanner()))


def post(client, payload):
    r = client.post("/complaints", json=payload)
    assert r.status_code == 202
    return r.json()["complaint_id"]


def test_state_includes_usage_and_estimated_cost(tmp_path):
    s = Settings(db_path=str(tmp_path / "a.db"), trace_path=str(tmp_path / "t.jsonl"), kill_file=str(tmp_path / "K"),
                 price_input_per_m=1.0, price_output_per_m=2.0)
    client = client_for(s)
    cid = post(client, PENDING)
    conn = db.connect(s.db_path)
    conn.execute("INSERT INTO usage (complaint_id, model, input_tokens, output_tokens, ts) VALUES (?,?,?,?,?)",
                 (cid, "m", 1_000_000, 500_000, "2026-11-29T00:00:00Z"))
    conn.commit(); conn.close()
    u = client.get("/api/state").json()["usage"]
    assert (u["calls"], u["input_tokens"], u["output_tokens"], u["estimated_cost_usd"]) == (1, 1_000_000, 500_000, 2.0)
    assert client.get(f"/api/cases/{cid}").json()["usage"]["calls"] == 1


def test_case_detail_returns_the_full_log_and_replies(settings):
    client = client_for(settings)
    cid = post(client, PENDING)
    from trybedesk.trace import Trace
    tr = Trace(settings.trace_path)
    for i in range(40):
        tr.record(f"t-{cid}", "tool_call", tool="x", n=i)
    detail = client.get(f"/api/cases/{cid}").json()
    assert len(detail["log"]) > 40 and len(client.get("/api/state").json()["trace_tail"]) <= 30
    assert detail["case"]["status"] == "waiting" and detail["followup"]["kind"] == "recheck"
    assert len(detail["replies"]) == 1
    assert client.get("/api/cases/C-nope").status_code == 404


def test_handoff_endpoint(settings):
    client = client_for(settings)
    cid = post(client, PENDING)
    assert client.post(f"/api/cases/{cid}/handoff").status_code == 200
    assert client.get(f"/api/cases/{cid}").json()["case"]["status"] == "escalated"
    assert client.post(f"/api/cases/{cid}/handoff").status_code == 409
    assert client.post("/api/cases/C-nope/handoff").status_code == 409


def test_new_admin_endpoints_need_the_token_when_one_is_set(tmp_path):
    s = Settings(db_path=str(tmp_path / "b.db"), trace_path=str(tmp_path / "t.jsonl"), kill_file=str(tmp_path / "K"),
                 admin_token="tok")
    client = client_for(s)
    cid = post(client, PENDING)
    for url in (f"/api/cases/{cid}/handoff", "/api/followups/run", "/api/sandbox/payment?reference=PAY-1003"):
        assert client.post(url).status_code == 401
    assert client.post(f"/api/cases/{cid}/handoff", headers={"X-Admin-Token": "tok"}).status_code == 200


def test_customer_reply_endpoint(settings):
    client = client_for(settings)
    cid = post(client, UNKNOWN)
    assert client.get(f"/api/cases/{cid}").json()["case"]["status"] == "clarification"
    assert client.post(f"/api/cases/{cid}/reply", json={"free_text": "It was Monday."}).status_code == 200
    assert "It was Monday." in client.get(f"/api/cases/{cid}").json()["case"]["free_text"]
    assert client.post(f"/api/cases/{cid}/reply", json={"free_text": " "}).status_code == 422
    other = post(client, PENDING)
    assert client.post(f"/api/cases/{other}/reply", json={"free_text": "hi"}).status_code == 409
    assert client.post("/api/cases/C-nope/reply", json={"free_text": "hi"}).status_code == 404


def test_sandbox_payment_then_run_followups_now(settings):
    client = client_for(settings)
    cid = post(client, PENDING)
    assert client.post("/api/sandbox/payment?reference=PAY-9999").status_code == 404
    assert client.post("/api/sandbox/payment?reference=PAY-1003&outcome=nope").status_code == 422
    assert client.post("/api/sandbox/payment?reference=PAY-1003&outcome=settle").status_code == 200
    processed = client.post("/api/followups/run").json()["processed"]
    assert processed and processed[0]["status"] == "resolved"
    assert client.get(f"/api/cases/{cid}").json()["case"]["status"] == "resolved"


def test_check_now_endpoint_leaves_customer_deadlines_alone(settings):
    client = client_for(settings)
    asking = post(client, UNKNOWN)
    client.post("/api/followups/run")
    assert client.get(f"/api/cases/{asking}").json()["case"]["status"] == "clarification"


def test_background_timer_rechecks_payments_by_itself(tmp_path):
    """Runs the real follow-up loop (not a manual call): a settled payment closes the case on its own."""
    import time
    s = Settings(db_path=str(tmp_path / "loop.db"), trace_path=str(tmp_path / "t.jsonl"), kill_file=str(tmp_path / "K"),
                 followup_interval_sec=0, followup_poll_sec=1)
    c = db.connect(s.db_path)
    seed_ledger(c)
    c.close()
    with TestClient(create_app(s, ScriptedPlanner())) as client:   # entering the context starts the timer thread
        cid = post(client, PENDING)
        assert client.post("/api/sandbox/payment?reference=PAY-1003&outcome=settle").status_code == 200
        status = ""
        for _ in range(60):
            status = client.get(f"/api/cases/{cid}").json()["case"]["status"]
            if status == "resolved":
                break
            time.sleep(0.1)
        assert status == "resolved"


def test_email_samples_work_from_the_command_line_path(tmp_path):
    from trybedesk.trace import Trace
    from trybedesk.watcher import process_file
    from pathlib import Path
    s = Settings(db_path=str(tmp_path / "e.db"), trace_path=str(tmp_path / "t.jsonl"), kill_file=str(tmp_path / "K"))
    c = db.connect(s.db_path)
    seed_ledger(c)
    t = Trace(s.trace_path)
    known = process_file(Path("samples/email/01-known-customer.eml"), c, s, t, ScriptedPlanner())
    stranger = process_file(Path("samples/email/02-unknown-sender.eml"), c, s, t, ScriptedPlanner())
    assert known["status"] == "resolved" and stranger["status"] == "clarification"
