"""Planner for any OpenAI-compatible chat API: Groq, Google Gemini, OpenRouter, Ollama and others.

Same job as AnthropicPlanner: the model chooses tools, the policy gate in tools.py decides what is allowed.
Uses plain HTTP (httpx), so there is no extra dependency.

Environment:
  LLM_BASE_URL   e.g. https://api.groq.com/openai/v1
  LLM_API_KEY    your key (for Ollama any non-empty text works)
  LLM_MODEL      a model that supports tool calling (check the provider's model list)
  LLM_TEMPERATURE  optional, default 0. Set to "none" if the provider rejects it.
"""
from __future__ import annotations

import json
import os
import time

from .planners import SYSTEM_PROMPT
from .tools import Tools

RETRY_STATUS = (429, 500, 502, 503, 504)


class OpenAICompatPlanner:
    def __init__(self, base_url: str, api_key: str, model: str, max_steps: int = 12,
                 timeout: float = 90.0, max_retries: int = 3, backoff: float = 2.0,
                 temperature: float | None = 0.0):
        import httpx  # already installed as a dependency of the Anthropic SDK

        if not (base_url and api_key and model):
            raise RuntimeError("Set LLM_BASE_URL, LLM_API_KEY and LLM_MODEL in .env to use PLANNER=openai.")
        self.client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        self.model, self.max_steps = model, max_steps
        self.max_retries, self.backoff, self.temperature = max_retries, backoff, temperature

    @classmethod
    def from_env(cls, max_steps: int = 12) -> "OpenAICompatPlanner":
        temp = os.getenv("LLM_TEMPERATURE", "0").strip().lower()
        return cls(
            base_url=os.getenv("LLM_BASE_URL", ""), api_key=os.getenv("LLM_API_KEY", ""),
            model=os.getenv("LLM_MODEL", ""), max_steps=max_steps,
            temperature=None if temp in ("", "none") else float(temp),
        )

    def _wait(self, response, attempt: int) -> float:
        header = response.headers.get("retry-after")
        try:
            if header is not None:
                return min(float(header), 30.0)
        except ValueError:
            pass
        return min((2 ** attempt) * self.backoff, 20.0)

    def _post(self, payload: dict, tools: Tools) -> dict:
        # Retries are capped on purpose: free tiers have daily request limits, and a retry loop can burn them.
        for attempt in range(self.max_retries + 1):
            tools.check_kill()
            r = self.client.post("/chat/completions", json=payload)
            if r.status_code in RETRY_STATUS and attempt < self.max_retries:
                time.sleep(self._wait(r, attempt))
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError("unreachable")

    def run(self, tools: Tools) -> None:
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
