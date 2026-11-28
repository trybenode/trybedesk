"""Settings. Every limit the safety story depends on lives here, in code, not in a prompt."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def load_env(path: str = ".env") -> None:
    """Tiny .env loader (no dependency). Existing environment variables win."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


@dataclass(frozen=True)
class Settings:
    db_path: str = field(default_factory=lambda: _env("TRYBEDESK_DB", "data/trybedesk.db"))
    trace_path: str = field(default_factory=lambda: _env("TRYBEDESK_TRACE", "traces/run.jsonl"))
    inbox_dir: str = field(default_factory=lambda: _env("TRYBEDESK_INBOX", "inbox"))
    kill_file: str = field(default_factory=lambda: _env("TRYBEDESK_KILL_FILE", "data/KILL"))
    # Hard cap on a single automatic reversal, in the demo currency (USD). Enforced in policy.py.
    refund_cap: float = field(default_factory=lambda: float(_env("REFUND_CAP", "100.00")))
    # Starting values. Tune against your own test data and write the final values in SAFETY.md.
    duplicate_window_min: int = field(default_factory=lambda: int(_env("DUPLICATE_WINDOW_MIN", "10")))
    amount_tolerance: float = field(default_factory=lambda: float(_env("AMOUNT_TOLERANCE", "0.01")))
    time_tolerance_min: int = field(default_factory=lambda: int(_env("TIME_TOLERANCE_MIN", "180")))
    incident_threshold: int = field(default_factory=lambda: int(_env("INCIDENT_THRESHOLD", "5")))
    incident_window_min: int = field(default_factory=lambda: int(_env("INCIDENT_WINDOW_MIN", "60")))
    max_agent_steps: int = field(default_factory=lambda: int(_env("MAX_AGENT_STEPS", "12")))
    max_text_chars: int = 20000
    model: str = field(default_factory=lambda: _env("ANTHROPIC_MODEL", ""))
    admin_token: str = field(default_factory=lambda: _env("ADMIN_TOKEN", ""))
