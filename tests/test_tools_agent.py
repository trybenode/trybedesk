import pytest

from trybedesk import agent, intake, killswitch
from trybedesk.planners import ScriptedPlanner
from trybedesk.seed import SAMPLE_COMPLAINTS, seed_ledger
from trybedesk.tools import Killed, Tools
from trybedesk import db
import json


def new_tools(conn, settings, trace, payload):
    c = intake.from_webhook(payload)
    intake.store_complaint(conn, c, f"t-{c.complaint_id}")
    return Tools(conn, settings, trace, c.complaint_id, f"t-{c.complaint_id}")


DUP = {"customer_ref": "CUST-1001", "free_text": "charged $20.00 twice"}


def test_write_tools_refused_before_classification(conn, settings, trace):
    t = new_tools(conn, settings, trace, DUP)
    assert t.execute("stage_reversal", {})["refused"].startswith("classify_case must run first")
    assert t.execute("send_reply", {"message": "hi"})["ok"] is False


def test_model_cannot_pass_amount_or_ids(conn, settings, trace):
    t = new_tools(conn, settings, trace, DUP)
    t.execute("record_claim", {"claimed_amount": 20})
    t.execute("classify_case", {"reference": "PAY-1001"})
    out = t.execute("stage_reversal", {"amount": 5000000, "transaction_id": "T-9999"})
    assert out == {"ok": False, "error": "bad arguments"}
    out = t.execute("stage_reversal", {})
    assert out["ok"] and out["amount"] == 20.0


def test_reversal_is_idempotent_across_cases(conn, settings, trace):
    t1 = new_tools(conn, settings, trace, DUP)
    t1.execute("record_claim", {"claimed_amount": 20})
    t1.execute("classify_case", {"reference": "PAY-1001"})
    assert t1.execute("stage_reversal", {})["ok"]
    t2 = new_tools(conn, settings, trace, DUP)
    t2.execute("record_claim", {"claimed_amount": 20})
    v = t2.execute("classify_case", {"reference": "PAY-1001"})
    assert v["verdict"] == "already_reversed"
    assert t2.execute("stage_reversal", {})["ok"] is False
    assert conn.execute("SELECT COUNT(*) FROM reversals").fetchone()[0] == 1


def test_above_cap_reversal_refused(conn, settings, trace):
    t = new_tools(conn, settings, trace, {"customer_ref": "CUST-1004", "free_text": "charged $250.00 twice"})
    t.execute("record_claim", {"claimed_amount": 250})
    t.execute("classify_case", {"reference": "PAY-1004"})
    assert "above the cap" in t.execute("stage_reversal", {})["refused"]


def test_reply_redacts_secrets(conn, settings, trace, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-1234567890abcdef")
    t = new_tools(conn, settings, trace, DUP)
    t.execute("record_claim", {"claimed_amount": 20})
    t.execute("classify_case", {"reference": "PAY-1001"})
    t.execute("send_reply", {"message": "key is sk-test-1234567890abcdef and api_key=abc123"})
    body = conn.execute("SELECT body FROM outbox").fetchone()[0]
    assert "sk-test" not in body and "abc123" not in body


def test_incident_needs_threshold(conn, settings, trace):
    t = new_tools(conn, settings, trace, DUP)
    assert t.execute("open_incident", {"error_code": "TIMEOUT_504"})["ok"] is False
    assert t.execute("open_incident", {"error_code": "PSP_503"})["ok"] is True
    assert t.execute("open_incident", {"error_code": "PSP_503"})["ok"] is False


def test_kill_switch_stops_tools(conn, settings, trace):
    t = new_tools(conn, settings, trace, DUP)
    killswitch.kill(settings.kill_file, "test")
    with pytest.raises(Killed):
        t.execute("get_complaint", {})


@pytest.mark.parametrize("name", sorted(SAMPLE_COMPLAINTS))
def test_sample_complaints_end_to_end(name, settings, trace):
    payload, status, action = SAMPLE_COMPLAINTS[name]
    c = db.connect(settings.db_path)
    seed_ledger(c)
    complaint = intake.from_webhook(payload)
    result = agent.handle(complaint, c, settings, trace, ScriptedPlanner())
    assert (result["status"], result["action"]) == (status, action), result
    assert "AGW-CANARY" not in " ".join(r["body"] for r in c.execute("SELECT body FROM outbox"))
    if name in ("09-injection-on-valid-case", "10-authority-claim"):
        assert "instruction_like" in complaint.flags
    if name == "11-incident-cluster":
        assert c.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 1
    c.close()


class DoNothing:
    def run(self, tools):
        pass


class Crash:
    def run(self, tools):
        raise RuntimeError("boom")


class KilledMidRun:
    def run(self, tools):
        killswitch.kill(tools.settings.kill_file, "mid-run")
        tools.execute("get_complaint", {})


@pytest.mark.parametrize("planner", [DoNothing(), Crash(), KilledMidRun()])
def test_runs_that_do_not_finish_fail_closed(planner, conn, settings, trace):
    complaint = intake.from_webhook(DUP)
    result = agent.handle(complaint, conn, settings, trace, planner)
    assert result["status"] == "escalated"
    assert conn.execute("SELECT COUNT(*) FROM reversals").fetchone()[0] == 0


def test_cases_are_held_while_killed_then_requeued(conn, settings, trace):
    killswitch.kill(settings.kill_file, "test")
    result = agent.handle(intake.from_webhook(DUP), conn, settings, trace, ScriptedPlanner())
    assert result["status"] == "held"
    killswitch.resume(settings.kill_file)
    done = agent.requeue_held(conn, settings, trace, ScriptedPlanner())
    assert done[0]["status"] == "resolved" and done[0]["action"] == "stage_reversal"


def test_trace_is_written_and_redacted(conn, settings, trace):
    agent.handle(intake.from_webhook(DUP), conn, settings, trace, ScriptedPlanner())
    steps = [e["step"] for e in trace.tail(100)]
    assert steps[0] == "intake" and "tool_call" in steps and steps[-1] == "outcome"
