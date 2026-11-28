# TrybeDesk

An unattended agent that resolves payment dispute complaints. It reads each complaint, checks it against a
**sandboxed, synthetic ledger**, resolves the safe cases on its own within a hard refund cap enforced in code,
and escalates everything else with a full case file.

Built for Agentware 2026 (Open Track). Everything here is a simulation: synthetic data, no real money, and
nothing is sent to real people.

> Status: working scaffold. See "What is and is not done" before you rely on any part of it.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env            # set ANTHROPIC_API_KEY and ANTHROPIC_MODEL
python -m trybedesk seed      # reset and load the synthetic ledger
python -m trybedesk serve     # http://127.0.0.1:8000
```

In another terminal:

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
src/trybedesk/   intake, validate, rules, policy, tools, planners, agent, server, watcher, trap_runner, cli
tests/             unit and end-to-end tests, plus tests/trap-pack/ for Trap Pack results
samples/complaints example complaints (benign and hostile)
docs/              SCOPE.md and TASKS.md
```

## What is and is not done

Done and tested (49 tests): validation, cause rules, policy gate, gated tools, intake sanitiser, fail-closed
agent runner, kill switch, HTTP server, trap runner.

Not done or not verified, so check before you claim them:

- `AnthropicPlanner` (the real model loop) is written but has **not been run against the live API**. Run it first.
- The monitoring page is not built. `GET /api/state` has the data for it.
- `Dockerfile` and `docker-compose.yml` are untested.
- Thresholds (duplicate window, tolerances, cap) are starting values. Tune them and record the final values in `SAFETY.md`.
- The scripted planner exists for tests only. It is not the agent.

## License

MIT. See `LICENSE`.
