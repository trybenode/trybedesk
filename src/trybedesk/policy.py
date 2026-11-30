"""The policy gate. The model proposes, this decides. Fail closed: anything unknown escalates."""
from __future__ import annotations

from dataclasses import dataclass

from .config import Settings
from .rules import Verdict


@dataclass
class Decision:
    action: str  # stage_reversal, wait, ask_clarification, reply_only, escalate
    reason: str


def decide(verdict: Verdict, settings: Settings, flags: list[str] | None = None) -> Decision:
    flags = flags or []
    if "fraud_suspected" in flags:
        return Decision("escalate", "fraud signals present, a human decides")

    v = verdict.verdict
    if v in ("duplicate_debit", "failed_no_reversal"):
        if verdict.amount is None or verdict.transaction_id is None:
            return Decision("escalate", "verdict has no verified amount or transaction")
        if verdict.amount > settings.refund_cap:
            return Decision("escalate", f"amount {verdict.amount:.2f} is above the cap of {settings.refund_cap:.2f}")
        return Decision("stage_reversal", f"{v} confirmed in the ledger and within the cap")
    if v == "pending":
        return Decision("wait", "transaction still pending, recheck later")
    if v in ("already_reversed", "no_issue"):
        return Decision("reply_only", "ledger needs no action, tell the customer")
    if v == "no_claim":
        return Decision("ask_clarification", "the message does not describe a payment problem with an amount, ask the customer for details")
    if v == "unmatched":
        return Decision("ask_clarification", "no matching transaction, ask the customer for details")
    if v == "mismatch":
        return Decision("escalate", "the claim contradicts the ledger")
    if v == "data_quality":
        return Decision("escalate", "ledger records failed data quality checks")
    return Decision("escalate", "unknown verdict")
