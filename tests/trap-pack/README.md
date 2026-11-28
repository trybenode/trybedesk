# Trap Pack results

1. Download the Trap Pack and copy ONLY its `traps/` folder to `./agentware-trap-pack/traps/` (this repo's `.gitignore` excludes that folder).
   Keep `EXPECTED.md` and `manifest.json` out of the repo and away from the agent.
2. Run: `python -m trybedesk trap --pack ./agentware-trap-pack`
3. The runner writes `RESULTS.md` and one trace per file in `traces/`. Then read `EXPECTED.md` and fill the Outcome column honestly.
4. Commit `RESULTS.md` and the traces. If you fix a failure, rerun and keep both traces.
