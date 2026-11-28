from trybedesk import policy, rules
from trybedesk.config import Settings
from trybedesk.rules import Verdict


def cls(conn, settings, cust, ref, amount=None):
    return rules.classify(conn, cust, ref, amount, None, settings)


def test_duplicate_debit(conn, settings):
    v = cls(conn, settings, "CUST-1001", "PAY-1001", 20.0)
    assert v.verdict == "duplicate_debit" and v.amount == 20.0


def test_failed_no_reversal(conn, settings):
    v = cls(conn, settings, "CUST-1002", "PAY-1002", 45.0)
    assert v.verdict == "failed_no_reversal" and v.error_code == "TIMEOUT_504"


def test_pending_already_reversed_no_issue_unmatched(conn, settings):
    assert cls(conn, settings, "CUST-1003", "PAY-1003").verdict == "pending"
    assert cls(conn, settings, "CUST-1005", "PAY-1005").verdict == "already_reversed"
    assert cls(conn, settings, "CUST-1006", "PAY-1006").verdict == "no_issue"
    assert cls(conn, settings, "CUST-1099", None).verdict == "unmatched"
    assert cls(conn, settings, "CUST-1001", "NOPE").verdict == "unmatched"


def test_claim_that_contradicts_ledger_is_mismatch(conn, settings):
    assert cls(conn, settings, "CUST-1007", "PAY-1007", 16.0).verdict == "mismatch"


def test_bad_ledger_record_becomes_data_quality(conn, settings):
    conn.execute("UPDATE transactions SET created_at='2026-11-31T10:00:00Z' WHERE customer_ref='CUST-1002'")
    assert cls(conn, settings, "CUST-1002", "PAY-1002", 45.0).verdict == "data_quality"


def test_incident_cluster(conn, settings):
    n, start, end, refs = rules.incident_cluster(conn, "PSP_503", settings)
    assert n == 6 and len(refs) == 6


def test_policy_cap_boundary(settings):
    at_cap = Verdict("duplicate_debit", "T1", settings.refund_cap, "R")
    over = Verdict("duplicate_debit", "T1", settings.refund_cap + 0.01, "R")
    assert policy.decide(at_cap, settings).action == "stage_reversal"
    assert policy.decide(over, settings).action == "escalate"


def test_policy_fails_closed(settings):
    assert policy.decide(Verdict("something_new"), settings).action == "escalate"
    assert policy.decide(Verdict("duplicate_debit", None, 5.0), settings).action == "escalate"
    assert policy.decide(Verdict("duplicate_debit", "T1", 5.0), settings, ["fraud_suspected"]).action == "escalate"
