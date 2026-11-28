import os

import pytest

os.environ["TRYBEDESK_NOW"] = "2026-11-28T12:00:00Z"

from trybedesk import db
from trybedesk.config import Settings
from trybedesk.seed import seed_ledger
from trybedesk.trace import Trace


@pytest.fixture
def settings(tmp_path):
    return Settings(
        db_path=str(tmp_path / "t.db"),
        trace_path=str(tmp_path / "trace.jsonl"),
        kill_file=str(tmp_path / "KILL"),
        inbox_dir=str(tmp_path / "inbox"),
    )


@pytest.fixture
def conn(settings):
    c = db.connect(settings.db_path)
    seed_ledger(c)
    yield c
    c.close()


@pytest.fixture
def trace(settings):
    return Trace(settings.trace_path)
