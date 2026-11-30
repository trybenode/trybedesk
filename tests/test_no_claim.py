from trybedesk import agent, intake, policy, rules
from trybedesk.planners import ScriptedPlanner


def test_no_claim_means_no_refund_verdict(conn, settings):
    for cust, ref in (("CUST-1001", "PAY-1001"), ("CUST-1002", "PAY-1002")):
        v = rules.classify(conn, cust, ref, None, None, settings)
        assert v.verdict == "no_claim"
        assert policy.decide(v, settings).action == "ask_clarification"
    assert rules.classify(conn, "CUST-1001", "PAY-1001", 20.0, None, settings).verdict == "duplicate_debit"
    assert rules.classify(conn, "CUST-1003", "PAY-1003", None, None, settings).verdict == "pending"


def test_a_message_that_is_not_a_dispute_never_gets_a_refund(conn, settings, trace):
    payload = {"customer_ref": "CUST-1001", "free_text": "Can we move our team meeting to Thursday afternoon?"}
    result = agent.handle(intake.from_webhook(payload), conn, settings, trace, ScriptedPlanner())
    assert result["status"] == "clarification"
    assert conn.execute("SELECT COUNT(*) FROM reversals").fetchone()[0] == 0
