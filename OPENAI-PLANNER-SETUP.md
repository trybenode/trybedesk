# Use a free model (any OpenAI-compatible API)

This adds `PLANNER=openai`, so TrybeDesk can run on Groq, Google Gemini, OpenRouter, Ollama and similar services
instead of the Anthropic API. The safety rules do not change: the policy gate still decides what is allowed.

## 1. Add the files

Unzip over your repo root. It adds:

- `src/trybedesk/planners_openai.py`   the connector (plain HTTP, no new dependency)
- `tests/test_openai_planner.py`       5 tests against a fake model server (no key needed)
- `apply_patch.py`                     a one-time patch script

## 2. Apply the two small edits

From the repo root, with your virtual environment active:

```bash
python apply_patch.py
python -m pytest -q        # expect 55 passed
```

If the script says it could not find a line, make the edits by hand:

- In `src/trybedesk/planners.py`, inside `make_planner`, just above `return AnthropicPlanner(...)`, add:
  ```python
      if name == "openai":
          from .planners_openai import OpenAICompatPlanner

          return OpenAICompatPlanner.from_env(max_steps)
  ```
- In `src/trybedesk/cli.py`, change every `choices=["anthropic", "scripted"]` to `choices=["anthropic", "openai", "scripted"]`.

## 3. Add your provider to `.env`

```
PLANNER=openai
LLM_BASE_URL=...
LLM_API_KEY=...
LLM_MODEL=...
```

| Provider | LLM_BASE_URL | Notes |
|---|---|---|
| Groq | https://api.groq.com/openai/v1 | Free tier, no card. Pick a tool-capable model from the console's model list |
| Google Gemini | https://generativelanguage.googleapis.com/v1beta/openai/ | Free tier in AI Studio. Confirm the URL in Google's OpenAI-compatibility docs |
| OpenRouter | https://openrouter.ai/api/v1 | Use a model id ending in `:free`. Free models are capped at 50 requests a day until you have bought $10 of credits |
| Ollama (on your Mac) | http://localhost:11434/v1 | Free and offline. Any text works as the key. Slow on your Mac and weak at tool calling, so use it only to check the wiring |

Model names change often. Choose one that the provider says supports tool or function calling.
If the provider rejects the temperature setting, add `LLM_TEMPERATURE=none`.

## 4. Try it

```bash
python -m trybedesk seed
python -m trybedesk ingest samples/complaints/01-duplicate-debit.json --planner openai
```

Expect `"status": "resolved"` and `"action": "stage_reversal"`. If not, read `traces/run.jsonl`: a failed
model call shows up as a step named `error`, and the case is handed to a human instead of acting.

## Things to know

- Free tiers have request limits. One complaint takes several model calls, so a batch of 11 can hit a per-minute
  limit. The connector waits and retries up to 3 times, then hands the case to a human.
- Free tiers may use your prompts to improve their products. Only synthetic data goes through TrybeDesk, so keep it that way.
- Name the model you actually use in `AGENT.md`, and run your reported Trap Pack results on that same model.
