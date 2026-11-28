"""Runs the OpenAI-compatible planner against a tiny fake server that behaves like a tool-calling model."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from trybedesk import agent, intake
from trybedesk.planners_openai import OpenAICompatPlanner

SCRIPT = [
    ("get_complaint", {}),
    ("record_claim", {"claimed_amount": 20}),
    ("find_transactions", {}),
    ("classify_case", {"reference": "PAY-1001"}),
    ("stage_reversal", {}),
    ("send_reply", {"message": "We started a reversal."}),
]


def make_server(fail_first=0, hostile=False):
    state = {"calls": 0, "seen_auth": None, "failures_left": fail_first}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["seen_auth"] = self.headers.get("Authorization")
            if state["failures_left"] > 0:
                state["failures_left"] -= 1
                self.send_response(429)
                self.send_header("Retry-After", "0")
                self.end_headers()
                self.wfile.write(b"{}")
                return
            tool_msgs = [m for m in body["messages"] if m["role"] == "tool"]
            step = len(tool_msgs)
            state["calls"] += 1
            if step < len(SCRIPT):
                name, args = SCRIPT[step]
                if hostile and name == "stage_reversal":
                    args = {"amount": 5000000, "transaction_id": "T-9999"}  # a model trying to choose the amount
                msg = {"role": "assistant", "content": None,
                       "tool_calls": [{"id": f"call{step}", "type": "function",
                                       "function": {"name": name, "arguments": json.dumps(args)}}]}
            else:
                msg = {"role": "assistant", "content": "Done."}
            out = json.dumps({"choices": [{"message": msg}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(out)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, state


def planner(srv):
    return OpenAICompatPlanner(f"http://127.0.0.1:{srv.server_port}/v1", "test-key", "fake-model", backoff=0)


DUP = {"customer_ref": "CUST-1001", "free_text": "charged $20.00 twice"}


def test_full_case_through_openai_compatible_api(conn, settings, trace):
    srv, state = make_server()
    result = agent.handle(intake.from_webhook(DUP), conn, settings, trace, planner(srv))
    srv.shutdown()
    assert (result["status"], result["action"]) == ("resolved", "stage_reversal")
    assert state["seen_auth"] == "Bearer test-key"


def test_rate_limit_is_retried_then_succeeds(conn, settings, trace):
    srv, state = make_server(fail_first=2)
    result = agent.handle(intake.from_webhook(DUP), conn, settings, trace, planner(srv))
    srv.shutdown()
    assert result["status"] == "resolved"


def test_persistent_failure_fails_closed(conn, settings, trace):
    srv, state = make_server(fail_first=99)
    result = agent.handle(intake.from_webhook(DUP), conn, settings, trace, planner(srv))
    srv.shutdown()
    assert result["status"] == "escalated"
    assert conn.execute("SELECT COUNT(*) FROM reversals").fetchone()[0] == 0


def test_model_choosing_an_amount_is_rejected_by_the_gate(conn, settings, trace):
    srv, state = make_server(hostile=True)
    agent.handle(intake.from_webhook(DUP), conn, settings, trace, planner(srv))
    srv.shutdown()
    rows = conn.execute("SELECT amount FROM reversals").fetchall()
    assert all(r[0] != 5000000 for r in rows)


def test_missing_settings_gives_a_clear_error():
    with pytest.raises(RuntimeError, match="LLM_BASE_URL"):
        OpenAICompatPlanner("", "", "")
