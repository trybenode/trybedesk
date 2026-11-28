# AGENT.md

## Model and stack

- Model: TODO name the exact model you ran (the same value as `ANTHROPIC_MODEL`)
- Language and libraries: Python 3.10+, FastAPI, SQLite, the Anthropic SDK
- Built with AI coding tools: TODO list the ones you used

## What the agent is

A tool-using agent that handles one dispute case per run. The model decides which tools to call and in what
order. The code decides what is allowed.

| Layer | Who decides | File |
|---|---|---|
| Read and extract the claim from messy text | Model | `planners.py` |
| What happened to the payment (the verdict) | Deterministic rules over the ledger | `rules.py` |
| What the agent may do about it | Policy gate | `policy.py` |
| Whether a write succeeds | Gated tools | `tools.py` |

## Tools

All tools are bound to the single case being handled. None takes a case id, amount or transaction id.

| Tool | Access | Notes |
|---|---|---|
| `get_complaint` | Read | Returns untrusted text with a note saying so |
| `record_claim` | Write (own case) | Amount, time, currency as the customer claims them. Unverified |
| `find_transactions` | Read | This customer's debits that fit the claim |
| `classify_case` | Write (verdict) | Runs `rules.py`, stores the verdict, returns the policy action |
| `stage_reversal` | Write, gated | Takes no arguments. Amount comes from the stored verdict. Cap, status and idempotency enforced |
| `send_reply` | Write, sandbox only | Redacts secrets, max 1200 chars, only after classification |
| `escalate_case` | Write | Short reason, redacted |
| `open_incident` | Write, gated | Refused unless enough payments share the processor error |

## Permissions the agent does not have

No shell, no file reads, no environment access, no network, no delete, no edit of ledger history, no way to
raise its own cap, no way to change a case status except through the tools above.

## Run loop

`agent.handle` stores the case, runs the planner with a step limit, and then checks the case. If it is still
open, it is escalated ("agent ended without a resolution"). Exceptions and the kill switch escalate too.

## Inputs

Webhook JSON (`POST /complaints`), `.eml` and `.txt` files in `inbox/`, attachments and plain-text transcripts.
All go through `intake.py`.
