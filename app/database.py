"""SQLite storage for WRONGWAY reports.

The database is a single file on disk so the whole app runs with no
external services and no credentials. Set WRONGWAY_DB to move it.
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
from contextlib import contextmanager

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
_DEFAULT_DB = "/tmp/wrongway.db" if os.environ.get("VERCEL") else str(DATA_DIR / "wrongway.db")
DB_PATH = os.environ.get("WRONGWAY_DB", _DEFAULT_DB)

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id       TEXT NOT NULL UNIQUE,
    created_at      TEXT NOT NULL,
    description     TEXT NOT NULL,
    language        TEXT NOT NULL DEFAULT 'en-IN',
    category        TEXT NOT NULL DEFAULT 'other',
    vehicles        TEXT NOT NULL DEFAULT '[]',
    lat             REAL NOT NULL,
    lng             REAL NOT NULL,
    accuracy_m      REAL,
    location_source TEXT NOT NULL DEFAULT 'gps',
    location_label  TEXT,
    status          TEXT NOT NULL DEFAULT 'unverified',
    duplicate_of    TEXT,
    method          TEXT NOT NULL DEFAULT 'rule_based',
    is_sample       INTEGER NOT NULL DEFAULT 0,
    witnesses       INTEGER NOT NULL DEFAULT 0,
    observed_bearing_deg REAL
);
CREATE INDEX IF NOT EXISTS idx_reports_created ON reports (created_at);
CREATE INDEX IF NOT EXISTS idx_reports_status ON reports (status);
CREATE TABLE IF NOT EXISTS witness_votes (
    report_public_id TEXT NOT NULL,
    voter            TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    PRIMARY KEY (report_public_id, voter)
);
CREATE TABLE IF NOT EXISTS device_events (
    device_id TEXT NOT NULL,
    kind      TEXT NOT NULL,
    at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_device_events ON device_events (device_id, at);
CREATE TABLE IF NOT EXISTS evidence (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,
    kind      TEXT NOT NULL,
    ref       TEXT NOT NULL,
    payload   TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash      TEXT NOT NULL,
    at        TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_evidence_ref ON evidence (kind, ref);
"""


def get_connection() -> sqlite3.Connection:
    pathlib.Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def db():
    """Transaction-scoped connection. Commits on success, rolls back on error."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        # Databases created before the witness feature need the column added.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(reports)")}
        if "witnesses" not in columns:
            conn.execute("ALTER TABLE reports ADD COLUMN witnesses INTEGER NOT NULL DEFAULT 0")
        if "observed_bearing_deg" not in columns:
            conn.execute("ALTER TABLE reports ADD COLUMN observed_bearing_deg REAL")
        # device_id was added with server-signed tokens; older votes keep NULL.
        vote_columns = {row["name"] for row in conn.execute("PRAGMA table_info(witness_votes)")}
        if "device_id" not in vote_columns:
            conn.execute("ALTER TABLE witness_votes ADD COLUMN device_id TEXT")
