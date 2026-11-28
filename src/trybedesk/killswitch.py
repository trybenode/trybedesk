"""File-based kill switch. If the file exists, nothing runs. Checked before every tool call and model step."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def is_killed(path: str) -> bool:
    return Path(path).exists()


def kill(path: str, reason: str = "manual") -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"reason": reason, "at": datetime.now(timezone.utc).isoformat()}))


def resume(path: str) -> None:
    Path(path).unlink(missing_ok=True)


def info(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        return {"killed": False}
    try:
        return {"killed": True, **json.loads(p.read_text())}
    except Exception:
        return {"killed": True}
