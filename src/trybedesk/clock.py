"""One place for 'now', so tests and demos can pin the clock with TRYBEDESK_NOW (ISO 8601 UTC)."""
from __future__ import annotations

import os
from datetime import datetime, timezone


def now() -> datetime:
    pinned = os.getenv("TRYBEDESK_NOW")
    if pinned:
        dt = datetime.fromisoformat(pinned.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)
