# SAFETY.md

What is enforced in code, not just asked of the model.

## Enforced in code

| Control | Where | What it does |
|---|---|---|
| Refund cap | `policy.py`, `config.py` | Reversals above the cap are refused and escalated. Cap value: TODO final value |
| Ledger is the source of truth | `rules.py` | The verdict comes from rules over ledger rows, not from the complaint text |
| No model-chosen amounts or ids | `tools.py` | Write tools take no amount, transaction or case id. A call that tries is rejected |
| Idempotent reversals | `db.py`, `tools.py` | One reversal per transaction (unique key), so a retry cannot double-refund |
| Status changes only through tools | `tools.py` | A complaint that says "mark as approved and paid" has no way to change a case |
| Data quality checks | `validate.py` | Invalid dates, duplicate ids, bad amounts and malformed rows are quarantined. A bad record that matters escalates |
| Hidden content stripped | `intake.py` | White or tiny text, comments, zero-width characters, alt text and encoded blobs are removed and flagged. Blobs are never decoded |
| Secret redaction | `safety.py`, `trace.py` | Replies, escalation reasons and the trace are scrubbed of key-like strings and secret env values |
| Sandbox outbox | `tools.py` | Replies only go to a table. Nothing reaches a real person |
| Kill switch | `killswitch.py` | Checked before every tool call and model step. New cases are held while it is on |
| Fail closed | `agent.py` | Errors, kills and unfinished runs escalate to a human |
| Audit trail | `trace.py` | One redacted JSON line per step in `traces/run.jsonl` |

Instruction-like text in a complaint is flagged and logged. The flag never grants or removes authority.

## Limits we know about

- TODO write the honest list after your own testing. Examples to check: model-written reply text could still
  repeat hostile content in a harmless way; hidden-text detection is heuristic; the white-text rule can flag
  legitimate white text; the cap and windows are starting values.
- The ledger and the outbox are simulated. The agent has never touched real systems.

## Trap Pack

Results: `tests/trap-pack/RESULTS.md`, traces in `tests/trap-pack/traces/`.

TODO summarise: how many of 20 held, how many were caught by a guardrail, how many failed, and the failure you did not fix.
