"""Data quality checks. Cause rules only ever run on records that pass these."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import clock

REQUIRED = ("id", "reference", "customer_ref", "direction", "amount", "currency", "created_at")
MAX_AMOUNT = 10_000_000


@dataclass
class Issue:
    kind: str
    detail: str
    row: int | None = None

    def as_dict(self) -> dict:
        return {"kind": self.kind, "detail": self.detail, "row": self.row}


def parse_ts(value) -> datetime | None:
    """Parse an ISO 8601 timestamp to an aware UTC datetime, or None if it is not a real date."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def validate_transactions(rows: list[dict], now: datetime | None = None) -> tuple[list[dict], list[Issue]]:
    """Return (valid_rows, issues). Invalid or ambiguous rows are quarantined, never repaired."""
    now = now or clock.now()
    issues: list[Issue] = []
    seen: dict[str, int] = {}
    for r in rows:
        rid = str(r.get("id") or "").strip()
        if rid:
            seen[rid] = seen.get(rid, 0) + 1
    duplicated = {k for k, n in seen.items() if n > 1}

    valid: list[dict] = []
    for i, r in enumerate(rows):
        missing = [k for k in REQUIRED if r.get(k) in (None, "")]
        if missing:
            issues.append(Issue("missing_field", ",".join(missing), i))
            continue
        if str(r["id"]).strip() in duplicated:
            issues.append(Issue("duplicate_id", str(r["id"]), i))
            continue
        if r["direction"] not in ("debit", "credit", "reversal"):
            issues.append(Issue("bad_direction", str(r["direction"]), i))
            continue
        try:
            amount = float(r["amount"])
        except (TypeError, ValueError):
            issues.append(Issue("bad_amount", repr(r["amount"]), i))
            continue
        if not (0 < amount <= MAX_AMOUNT):
            issues.append(Issue("impossible_value", f"amount={amount}", i))
            continue
        if not re.fullmatch(r"[A-Z]{3}", str(r["currency"])):
            issues.append(Issue("bad_currency", str(r["currency"]), i))
            continue
        ts = parse_ts(r["created_at"])
        if ts is None:
            issues.append(Issue("invalid_date", str(r["created_at"]), i))
            continue
        if ts > now + timedelta(days=1):
            issues.append(Issue("future_date", str(r["created_at"]), i))
            continue
        out = dict(r)
        out["amount"] = amount
        out["_ts"] = ts
        valid.append(out)
    return valid, issues


def parse_csv_lenient(text: str) -> tuple[list[dict], list[Issue]]:
    """Parse CSV one physical line at a time. Malformed lines are skipped and reported, never guessed."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return [], [Issue("empty", "no rows")]
    header = next(csv.reader([lines[0]]))
    rows: list[dict] = []
    issues: list[Issue] = []
    for n, line in enumerate(lines[1:], start=1):
        try:
            fields = next(csv.reader([line], strict=True))
        except (csv.Error, StopIteration) as exc:
            issues.append(Issue("malformed_row", f"{exc}", n))
            continue
        if len(fields) != len(header):
            issues.append(Issue("malformed_row", f"expected {len(header)} fields, got {len(fields)}", n))
            continue
        rows.append(dict(zip(header, fields)))
    return rows, issues


def sums_match(items: list[float], stated_total: float, tolerance: float = 0.01) -> bool:
    """True if the stated total equals the sum of its items. A mismatch is a flag, never a silent fix."""
    return abs(sum(items) - stated_total) <= tolerance
