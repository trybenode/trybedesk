.PHONY: setup seed serve watch test samples trap
setup:
	python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
seed:
	python -m trybedesk seed
serve:
	python -m trybedesk serve
watch:
	python -m trybedesk watch
test:
	python -m pytest -q
samples:
	python -m trybedesk samples
# Copy ONLY the traps/ folder of the trap pack next to this repo (keep EXPECTED.md and manifest.json away from the agent):
trap:
	python -m trybedesk trap --pack ./agentware-trap-pack
