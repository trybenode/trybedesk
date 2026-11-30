"""SQLite schema for the mock bank and the case store. All data is synthetic."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
  id TEXT PRIMARY KEY,
  reference TEXT NOT NULL,
  customer_ref TEXT NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('debit','credit','reversal')),
  amount REAL NOT NULL,
  currency TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tx_customer ON transactions(customer_ref, reference);

CREATE TABLE IF NOT EXISTS processor_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reference TEXT NOT NULL,
  event TEXT NOT NULL,
  error_code TEXT,
  processor_status TEXT,
  ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reversals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  transaction_id TEXT NOT NULL UNIQUE,
  amount REAL NOT NULL,
  idempotency_key TEXT NOT NULL UNIQUE,
  complaint_id TEXT NOT NULL,
  staged_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
  complaint_id TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  customer_ref TEXT NOT NULL,
  received_at TEXT NOT NULL,
  claimed_amount REAL,
  claimed_currency TEXT,
  claimed_time TEXT,
  free_text TEXT NOT NULL,
  flags TEXT NOT NULL DEFAULT '[]',
  verdict TEXT,
  reference TEXT,
  transaction_id TEXT,
  amount REAL,
  error_code TEXT,
  evidence TEXT NOT NULL DEFAULT '[]',
  action TEXT,
  status TEXT NOT NULL DEFAULT 'open',
  reason TEXT,
  trace_id TEXT
);

CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  complaint_id TEXT NOT NULL,
  to_ref TEXT NOT NULL,
  body TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  complaint_id TEXT NOT NULL,
  model TEXT,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_case ON usage(complaint_id);

CREATE TABLE IF NOT EXISTS followups (
  complaint_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('recheck','clarification')),
  due_at TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
  customer_ref TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS incidents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  error_code TEXT NOT NULL,
  window_start TEXT,
  window_end TEXT,
  case_ids TEXT NOT NULL,
  opened_at TEXT NOT NULL
);
"""


SCHEMA_VERSION = 2


def _ensure_schema(conn: sqlite3.Connection) -> None:
    """Create any missing tables. Older databases (version 0 or 1) are upgraded in place, no data is lost."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < SCHEMA_VERSION:
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()


def connect(path: str) -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    _ensure_schema(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
