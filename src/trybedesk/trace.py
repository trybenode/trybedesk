"""Audit trail: one JSON line per step, redacted. This is what judges read."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from .safety import redact


class Trace:
    def __init__(self, path: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def record(self, trace_id: str, step: str, **fields) -> None:
        entry = {"ts": datetime.now(timezone.utc).isoformat(), "trace_id": trace_id, "step": step, **fields}
        line = redact(json.dumps(entry, default=str, ensure_ascii=False))
        with self._lock, self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def tail(self, n: int = 50) -> list[dict]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()[-n:]
        out = []
        for ln in lines:
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
        return out

    def for_trace_id(self, trace_id: str) -> list[dict]:
        """Every step recorded for one case, oldest first (not just the last few lines)."""
        if not self.path.exists():
            return []
        out = []
        with self.path.open(encoding="utf-8") as fh:
            for ln in fh:
                if trace_id not in ln:
                    continue
                try:
                    entry = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if entry.get("trace_id") == trace_id:
                    out.append(entry)
        return out
