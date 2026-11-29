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
DB_PATH = os.environ.get("WRONGWAY_DB", str(DATA_DIR / "wrongway.db"))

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
    witnesses       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_reports_created ON reports (created_at);
CREATE INDEX IF NOT EXISTS idx_reports_status ON reports (status);
CREATE TABLE IF NOT EXISTS witness_votes (
    report_public_id TEXT NOT NULL,
    voter            TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    PRIMARY KEY (report_public_id, voter)
);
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
