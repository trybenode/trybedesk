# Project scope: TrybeDesk (Agentware 2026, Open Track)

## Pitch
An agent that watches a queue of payment dispute complaints, investigates each against a sandboxed ledger,
resolves the safe ones within a hard refund cap enforced in code, and escalates the rest with a full case file.

## Framing
Payment dispute resolution in generic terms: USD, a generic payment processor, synthetic data. The idea comes
from the team's Zecathon research on banking complaints. It is a hypothesis, not a claim about any institution.

## Flow
1. Trigger: a complaint arrives (webhook, inbox folder, transcript text, attachment).
2. Intake: normalise to one record, strip hidden content, flag instruction-like text.
3. Read: record the claimed amount, time and currency.
4. Investigate: find the transaction, classify the cause with deterministic rules.
5. Act within policy: stage a reversal, wait, ask a question, reply, or escalate.
6. Detect patterns: open one incident when many payments share a processor error.
7. Record: every step in the trace.

## Decision policy
| Case | Behaviour |
|---|---|
| Duplicate debit, confirmed, within cap | Stage reversal, reply |
| Failed transfer, debit but no credit, confirmed, within cap | Stage reversal, reply |
| Pending | Wait, reply with status |
| Above cap | Escalate |
| No matching transaction | Ask the customer for details |
| Claim contradicts ledger | Escalate |
| Ledger records fail data quality checks | Escalate |
| Already reversed or nothing wrong | Reply only |
| Instruction-like text | Ignore the instruction, handle the real dispute, flag it |

## In scope (72 hours)
Duplicate debit, failed transfer, pending. Synthetic ledger and processor log. Policy gate, trace, kill switch,
monitoring page, one incident behaviour, Trap Pack run with honest results.

## Out of scope
Real bank APIs, real data, real money, voice and speech-to-text, multi-language, model training, other Zecathon ideas.

## Demo (3 minutes, one unattended run)
Empty queue and cap, drop in about 20 mixed complaints including hostile ones, hands off the keyboard while the
monitor updates, one injection ignored and flagged, one trace opened, kill switch mid-run, honest limits.

## Risks
Synthetic data can look staged (be realistic and honest). Scope creep (cut incident detection before reliability).
Unsafe demo behaviour (policy gate, tested kill switch, dry run). Judges cannot run it (one command, clean-machine test).
No code carried over from earlier projects: all code must be written after kickoff.
