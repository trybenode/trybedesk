# AGENT.md

## Model and stack

- **Model:** Gemini 3.5 Flash Lite (`gemini-3.5-flash-lite`), called through Google's OpenAI-compatible API on the free tier. Every test, demo and Trap Pack result in this repo was produced on this model.
- **Settings we ran with:** temperature 0, one case at a time, 5 seconds between model calls (the free tier allows 15 requests a minute and 500 a day).
- **Other connectors:** the code also has a connector for the Anthropic API. We wrote it and tested it only against a fake server, so we have not run it on the live API.
- **Stack:** Python 3.10 or newer (we ran 3.12), FastAPI, SQLite and plain HTTP calls. The dashboard is one HTML file with no outside dependencies.
- **Built with AI tools:** most of the code, tests and the dashboard page were written with Claude in the claude.ai chat. We ran everything ourselves, tested it on the live model, read the traces and made the decisions about what to keep.

## What the agent is

TrybeDesk resolves payment dispute complaints without anyone watching. It runs in a sandbox: the bank, the customers and the money are synthetic.

The model handles one case at a time and chooses which tool to call next. The code decides what is true and what is allowed.

| Question | Who answers it | File |
|---|---|---|
| What is the customer claiming? | The model, from messy text | `planners.py`, `planners_openai.py` |
| What actually happened to the payment? | Fixed rules over the ledger | `rules.py` |
| What is the agent allowed to do about it? | The policy | `policy.py` |
| Does a write go through? | The tools, which check the policy again | `tools.py` |

## Tools

All eight tools are tied to the one case being handled. None takes a case id, an amount or a transaction id.

| Tool | What it does |
|---|---|
| `get_complaint` | Returns the complaint text, marked as untrusted |
| `record_claim` | Writes down the amount and time the customer states. Unverified |
| `find_transactions` | Lists this customer's debits that fit the claim. Read-only |
| `classify_case` | Runs the rules, saves the verdict, returns what the policy allows |
| `stage_reversal` | Takes no arguments. The amount and payment come from the saved verdict. Needs the policy to allow it |
| `send_reply` | Writes to a sandbox outbox. Removes secrets first. Refuses before classification |
| `escalate_case` | Hands the case to a human with a short reason |
| `open_incident` | Opens one alert, and only if enough payments share the same processor error |

## What the agent cannot do

It has no shell, no file access, no environment access, no network access and no way to send email. It cannot delete anything or edit ledger history. It cannot raise its own refund limit or change a case status except through the tools above.

## One run, step by step

1. A complaint arrives (web request, a file in the inbox folder, or text). Hidden text and invisible characters are removed and flagged.
2. The model reads it and records the claim.
3. The code looks up the customer's payments and says what happened: charged twice, failed, pending, already refunded, payment fine, no match, claim does not match, broken records, or no claim.
4. The policy decides: refund (only up to the limit), wait, ask for details, reply only, or hand to a human.
5. The agent acts and writes every step to a log.

If a run errors, is stopped, or ends without a result, the case goes to a human.

## Follow-ups

These are done by code with fixed wording. The model is only used again when a customer replies.

- **Waiting on a pending payment:** rechecked on a timer. If it completed, the case closes. If it failed, the normal refund rules apply. After 3 checks a human gets it.
- **Asked the customer for details:** a human gets it if there is no reply before the deadline. A reply re-opens the case and runs the agent again, up to 2 times.
- **Hand to a human:** a button on the dashboard for any open case.

## Inputs

Web request (`POST /complaints`), `.eml` and `.txt` files in `inbox/`, plain-text transcripts and attachments. An email is matched to a customer by sender address. An unknown sender is flagged and the agent asks for details and never acts.

## Settings

| Setting | Value we used |
|---|---|
| Refund limit per case | $100.00 |
| Duplicate window | 10 minutes |
| Amount tolerance | 0.01 |
| Time tolerance | 180 minutes |
| Alert threshold | 5 payments within 60 minutes |
| Step limit per case | 12 model calls |
| Payment recheck interval | 300 seconds (we used 20 in demos) |
| Rechecks before a human takes over | 3 |
| Wait for customer details | 24 hours |
| Reply guard | on |

## What a run costs

We measured 4 complaints on the free tier: 26 model calls and 31,425 tokens. That is about 6 to 7 calls and 7 to 8 thousand tokens per complaint. On the free tier it costs nothing. The 500-a-day limit allows roughly 75 complaints a day. With the 5-second spacing, one complaint takes about 30 to 40 seconds.

Run `python -m trybedesk usage` to see the numbers for your own run.
