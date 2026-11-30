"""Planner for any OpenAI-compatible chat API: Groq, Google Gemini, OpenRouter, Ollama and others.

Same job as AnthropicPlanner: the model chooses tools, the policy gate in tools.py decides what is allowed.
Uses plain HTTP (httpx), so there is no extra dependency.

Environment:
  LLM_BASE_URL   e.g. https://api.groq.com/openai/v1
  LLM_API_KEY    your key (for Ollama any non-empty text works)
  LLM_MODEL      a model that supports tool calling (check the provider's model list)
  LLM_TEMPERATURE  optional, default 0. Set to "none" if the provider rejects it.
  LLM_MIN_INTERVAL_SECONDS  optional pause between model calls, shared by every case. Use it on free tiers
                            with a requests-per-minute limit (15 per minute: use 5).
  LLM_ONE_AT_A_TIME  optional. "true" handles one case at a time, so a batch finishes case by case
                     instead of every case slowing down together.
"""
from __future__ import annotations

import json
import os
import threading
import time

from .planners import SYSTEM_PROMPT
from .tools import Tools

RETRY_STATUS = (429, 500, 502, 503, 504)


class OpenAICompatPlanner:
    def __init__(self, base_url: str, api_key: str, model: str, max_steps: int = 12,
                 timeout: float = 90.0, max_retries: int = 3, backoff: float = 2.0,
                 temperature: float | None = 0.0, min_interval: float = 0.0, one_at_a_time: bool = False):
        import httpx  # already installed as a dependency of the Anthropic SDK

        if not (base_url and api_key and model):
            raise RuntimeError("Set LLM_BASE_URL, LLM_API_KEY and LLM_MODEL in .env to use PLANNER=openai.")
        self.client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        self.model, self.max_steps = model, max_steps
        self.max_retries, self.backoff, self.temperature = max_retries, backoff, temperature
        self.min_interval = max(0.0, float(min_interval))
        self._gate = threading.Lock()
        self._last_call = 0.0
        self._run_lock = threading.Lock() if one_at_a_time else None

    @classmethod
    def from_env(cls, max_steps: int = 12) -> "OpenAICompatPlanner":
        temp = os.getenv("LLM_TEMPERATURE", "0").strip().lower()
        return cls(
            base_url=os.getenv("LLM_BASE_URL", ""), api_key=os.getenv("LLM_API_KEY", ""),
            model=os.getenv("LLM_MODEL", ""), max_steps=max_steps,
            temperature=None if temp in ("", "none") else float(temp),
            min_interval=float(os.getenv("LLM_MIN_INTERVAL_SECONDS", "0") or 0),
            one_at_a_time=os.getenv("LLM_ONE_AT_A_TIME", "").strip().lower() in ("1", "true", "yes", "on"),
        )

    def _wait(self, response, attempt: int) -> float:
        header = response.headers.get("retry-after")
        try:
            if header is not None:
                return min(float(header), 30.0)
        except ValueError:
            pass
        return min((2 ** attempt) * self.backoff, 20.0)

    def _pace(self) -> None:
        """Keep at least min_interval seconds between model calls, across all cases and threads."""
        if self.min_interval <= 0:
            return
        with self._gate:
            wait = self._last_call + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()

    def _post(self, payload: dict, tools: Tools) -> dict:
        # Retries are capped on purpose: free tiers have daily request limits, and a retry loop can burn them.
        for attempt in range(self.max_retries + 1):
            tools.check_kill()
            self._pace()
            r = self.client.post("/chat/completions", json=payload)
            if r.status_code in RETRY_STATUS and attempt < self.max_retries:
                time.sleep(self._wait(r, attempt))
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError("unreachable")

    def run(self, tools: Tools) -> None:
        if self._run_lock is None:
            return self._run(tools)
        with self._run_lock:
            return self._run(tools)

    def _run(self, tools: Tools) -> None:
        oa_tools = [
            {"type": "function", "function": {"name": s["name"], "description": s["description"], "parameters": s["input_schema"]}}
            for s in Tools.specs()
        ]
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "Handle the dispute case now. Begin with get_complaint."},
        ]
        for _ in range(self.max_steps):
            payload = {"model": self.model, "messages": messages, "tools": oa_tools}
            if self.temperature is not None:
                payload["temperature"] = self.temperature
            data = self._post(payload, tools)
            tools.check_kill()
            usage = data.get("usage") or {}
            tools.record_usage(self.model, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
            choices = data.get("choices")
            if not choices:
                raise RuntimeError("unexpected response: " + json.dumps(data)[:200])
            msg = choices[0].get("message") or {}
            calls = msg.get("tool_calls") or []
            messages.append({"role": "assistant", "content": msg.get("content") or "", **({"tool_calls": calls} if calls else {})})
            if not calls:
                return
            for call in calls:
                fn = call.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                out = tools.execute(fn.get("name", ""), args)
                messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": json.dumps(out, default=str)})
