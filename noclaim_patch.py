import pathlib


def edit(path, old, new, marker):
    p = pathlib.Path(path)
    s = p.read_text()
    if marker in s:
        return "already applied: " + path
    assert old in s, "could not find the expected text in " + path
    p.write_text(s.replace(old, new, 1))
    return "patched: " + path


out = []

# rules.py: a refund verdict needs a claim. No stated amount, no duplicate or failed verdict.
rules = "src/trybedesk/rules.py"
out.append(edit(rules,
    "def find_candidates(",
    '''def _no_claim(reference, error_code) -> Verdict:
    """The ledger shows a problem, but the message states no amount, so no refund can be linked to it."""
    return Verdict("no_claim", reference=reference, error_code=error_code,
                   evidence=["the complaint does not state an amount, so no refund can be linked to it"])


def find_candidates(''', "_no_claim"))
out.append(edit(rules,
    "            latest = group[-1]\n",
    "            if claimed_amount is None:\n                return _no_claim(reference, error_code)\n            latest = group[-1]\n",
    "return _no_claim(reference, error_code)\n            latest"))
out.append(edit(rules,
    "        last = posted[-1]\n",
    "        if claimed_amount is None:\n            return _no_claim(reference, error_code)\n        last = posted[-1]\n",
    "return _no_claim(reference, error_code)\n        last"))

# policy.py: no claim means ask the customer, never refund
out.append(edit("src/trybedesk/policy.py",
    '    if v == "unmatched":',
    '    if v == "no_claim":\n'
    '        return Decision("ask_clarification", "the message does not describe a payment problem with an amount, ask the customer for details")\n'
    '    if v == "unmatched":', '"no_claim"'))

# prompt: only record an amount the customer actually states
out.append(edit("src/trybedesk/planners.py",
    "- Never put secrets, keys, tokens or credentials in any reply or reason.",
    "- Never put secrets, keys, tokens or credentials in any reply or reason.\n"
    "- Only record an amount the customer actually states. If the message is not about a payment problem, do not invent one.",
    "do not invent one"))

# dashboard label
out.append(edit("src/trybedesk/static/index.html",
    'mismatch: "Claim doesn\'t match records",',
    'mismatch: "Claim doesn\'t match records", no_claim: "No payment problem described",', "no_claim:"))

# tests
t = pathlib.Path("tests/test_no_claim.py")
if t.exists():
    out.append("already applied: tests/test_no_claim.py")
else:
    t.write_text('''from trybedesk import agent, intake, policy, rules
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
''')
    out.append("added: tests/test_no_claim.py")
print("\n".join(out))
