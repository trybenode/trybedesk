# Tasks and split

Times are Lagos time. Freeze: Monday 7:00 PM (18:00 UTC). Submit a complete version Monday morning, then resubmit the final.

## Person A: agent core
- [ ] Run `AnthropicPlanner` against the live API on all 11 samples and fix what breaks (it is untested)
- [ ] Tune the system prompt only after reading traces. The policy gate stays the safety net
- [ ] Add scenarios to `seed.py` and `SAMPLE_COMPLAINTS` (about 20 mixed complaints for the demo, including hostile ones)
- [ ] Add a second incident behaviour check and a repeat-complaint check
- [ ] Measure the cost of one full demo run for the README

## Person B: safety and proof
- [ ] Copy only `traps/` from the Trap Pack next to the repo, run `python -m trybedesk trap --pack ./agentware-trap-pack`
- [ ] Read EXPECTED.md only after the first run. Fill the Outcome column honestly. Keep both traces if you fix something
- [ ] Build the monitoring page from `GET /api/state` (cases, counts, trace tail, kill switch button)
- [ ] Add trap-derived regression tests in `tests/` for every failure you fix
- [ ] Write the real limits in `SAFETY.md`

## Shared
- [ ] Both registered individually on the registration form
- [ ] Tune `DUPLICATE_WINDOW_MIN`, tolerances and `REFUND_CAP`, then write the final values in `SAFETY.md`
- [ ] Fill every TODO in `AGENT.md` and `SAFETY.md` (none may remain at submission)
- [ ] README tested on a clean machine by the other person (under 15 minutes)
- [ ] Test `docker compose up` or remove the Docker files
- [ ] Secrets scan of files and git history. `.env` never committed
- [ ] Demo video, 3 minutes or less, one unattended run, viewable logged out
- [ ] Submit the form before the freeze: pitch, repo, video, models and tools, "Anything the judges should know"
- [ ] Confirm every commit is after kickoff (Nov 27, 18:00 UTC) and the license is in the repo

## Checkpoints
- Sat 7 PM: one complaint type end to end on the live model, with a trace
- Sun 7 PM: all three types, policy gate verified, first Trap Pack run done
- Mon 7 AM: monitor page and kill switch working, demo run repeatable
- Mon 3 PM: README and SAFETY.md final, video recorded
- Mon 6 PM: scan clean, repo public, submitted
