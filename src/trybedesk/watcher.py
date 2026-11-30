"""Watch the inbox folder (a simulated mailbox) and process each .eml or .txt file that appears."""
from __future__ import annotations

import shutil
import time
from pathlib import Path

from . import agent, db, directory, intake
from .config import Settings
from .trace import Trace


def process_file(path: Path, conn, settings: Settings, trace: Trace, planner, customer_ref: str = "UNKNOWN") -> dict:
    data = path.read_bytes()
    if path.suffix.lower() == ".eml":
        matched = directory.find_customer_by_email(conn, directory.sender_address(data))
        complaint = intake.parse_eml(data, customer_ref=matched or customer_ref)
        if matched is None:
            complaint.flags = sorted(set(complaint.flags) | {"sender_not_matched"})
    else:
        complaint = intake.from_text_file(data.decode("utf-8", errors="replace"), customer_ref=customer_ref)
    return agent.handle(complaint, conn, settings, trace, planner)


def watch(settings: Settings, planner, poll_seconds: float = 1.0) -> None:
    inbox = Path(settings.inbox_dir)
    done = inbox / "processed"
    done.mkdir(parents=True, exist_ok=True)
    trace = Trace(settings.trace_path)
    print(f"Watching {inbox} (Ctrl+C to stop)")
    while True:
        for path in sorted(inbox.glob("*")):
            if path.is_file() and path.suffix.lower() in (".eml", ".txt"):
                conn = db.connect(settings.db_path)
                try:
                    result = process_file(path, conn, settings, trace, planner)
                    print(path.name, "->", result.get("status"), result.get("action"))
                finally:
                    conn.close()
                shutil.move(str(path), str(done / path.name))
        time.sleep(poll_seconds)
