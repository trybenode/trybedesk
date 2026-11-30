# TrybeDesk

An unattended agent that resolves payment dispute complaints. It reads each complaint, checks it against a
**sandboxed, synthetic ledger**, resolves the safe cases on its own within a hard refund cap enforced in code,
and escalates everything else with a full case file.

Built for Agentware 2026 (Open Track). Everything here is a simulation: synthetic data, no real money, and
nothing is sent to real people.

> Status: working prototype. See "What is and is not done" before you rely on any part of it.

## Requirements

- Python 3.10 or newer (3.12 recommended). Check with `python3 --version`.
- An Anthropic API key (not needed to run the tests).

## Quick start

```bash
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env               # then set ANTHROPIC_API_KEY and ANTHROPIC_MODEL
python -m trybedesk seed           # reset and load the synthetic ledger
python -m trybedesk serve          # starts the server on http://127.0.0.1:8000
```

Open **http://127.0.0.1:8000** for the live dashboard and click **Send demo batch**. The agent then works
through the complaints on its own. The dashboard shows each case, what the agent did, and a **Stop agent**
button (the kill switch).

Each sample customer can be refunded once. To run the demo again, run `python -m trybedesk seed` and reload the page.

Without the dashboard, in another terminal:

```bash
curl -X POST localhost:8000/complaints -H 'content-type: application/json' \
  -d @samples/complaints/01-duplicate-debit.json
curl localhost:8000/api/state          # cases, counts, kill switch, recent trace
curl -X POST localhost:8000/api/kill   # stop everything
curl -X POST localhost:8000/api/resume
```

Other inputs: drop `.eml` or `.txt` files in `inbox/` and run `python -m trybedesk watch`, or process one
file with `python -m trybedesk ingest samples/complaints/01-duplicate-debit.json`.

Run the tests (no API key needed): `python -m pytest -q`

## How it works

1. **Intake** turns any input into one internal record. Hidden text, comments and zero-width characters are
   stripped and flagged. Everything is treated as untrusted data.
2. **The agent** (a model with tools) reads the complaint, records the claim, finds the transaction and asks the
   code to classify it. It then acts or escalates.
3. **The policy gate** (`policy.py`) decides what is allowed. The model cannot pass an amount or a transaction id
   into a write tool, and cannot exceed the cap. A refused call is reported back and never retried around.
4. **Fail closed.** A run that errors, is killed, or ends without a resolution is escalated to a human.
5. **Everything is traced** to `traces/run.jsonl`, redacted.

See `AGENT.md` (architecture and tools), `SAFETY.md` (what is enforced in code, and the honest limits) and
`docs/SCOPE.md` (the project scope).

## Layout

```
src/trybedesk/          intake, validate, rules, policy, tools, planners, agent, server, watcher, trap_runner, cli
src/trybedesk/static/   the dashboard (one self-contained HTML file)
tests/                  unit and end-to-end tests, plus tests/trap-pack/ for Trap Pack results
samples/complaints/     example complaints (benign and hostile)
docs/                   SCOPE.md and TASKS.md
```

## What is and is not done

Done and tested (50 tests): validation, cause rules, policy gate, gated tools, intake sanitiser, fail-closed
agent runner, kill switch, HTTP server, dashboard page, trap runner.

Not done or not verified, so check before you claim them:

- `AnthropicPlanner` (the real model loop) has **not yet been confirmed against the live API**. Run it first.
- `Dockerfile` and `docker-compose.yml` are untested.
- Thresholds (duplicate window, tolerances, cap) are starting values. Tune them and record the final values in `SAFETY.md`.
- The scripted planner exists for tests only. It is not the agent.

## Cost 

On the Gemini free tier a complaint takes about 6 to 7 model calls and 7 to 8K tokens, which costs $0. The 500-a-day limit is roughly 75 complaints a day.

## License

MIT. See `LICENSE`.