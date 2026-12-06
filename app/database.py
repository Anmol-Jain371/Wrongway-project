"""Database storage for WRONGWAY reports (SQLite by default, Postgres via DATABASE_URL).

By default, the database is a single SQLite file on disk so the whole app runs
with no external services and no credentials. Set WRONGWAY_DB to move the
SQLite file, or set DATABASE_URL (postgres:// / postgresql://) for shared
persistent cloud storage (e.g. Neon or Supabase on Vercel).
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import ssl
from contextlib import contextmanager
from urllib.parse import parse_qs, unquote, urlparse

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
    input_channel   TEXT NOT NULL DEFAULT 'typed',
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

PG_SCHEMA = (
    SCHEMA.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
    .replace("REAL", "DOUBLE PRECISION")
)


def _pg_url() -> str:
    """Return configured Postgres URL unless WRONGWAY_DB explicitly forces SQLite."""
    if os.environ.get("WRONGWAY_DB"):
        return ""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url.startswith(("postgres://", "postgresql://")):
        return url
    return ""


def is_postgres() -> bool:
    return bool(_pg_url())


def storage_backend() -> str:
    return "postgres" if is_postgres() else "sqlite"


def _translate_placeholders(sql: str) -> str:
    """Convert SQLite `?` bind placeholders to DBAPI `%s` outside string literals."""
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class _PgRow(dict):
    """Dict-like row supporting both column-name lookup and positional indexing."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class _PgCursor:
    """sqlite3.Cursor-compatible wrapper around a pg8000 DBAPI cursor."""

    def __init__(self, cur, lastrowid: int | None = None):
        self._cur = cur
        self.lastrowid = lastrowid

    @property
    def rowcount(self) -> int:
        return getattr(self._cur, "rowcount", -1)

    def _wrap(self, row) -> _PgRow | None:
        if row is None:
            return None
        cols = [d[0] for d in (self._cur.description or [])]
        return _PgRow(zip(cols, row))

    def fetchone(self) -> _PgRow | None:
        return self._wrap(self._cur.fetchone())

    def fetchall(self) -> list[_PgRow]:
        cols = [d[0] for d in (self._cur.description or [])]
        return [_PgRow(zip(cols, r)) for r in self._cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class _PgConn:
    """sqlite3.Connection-compatible wrapper around pg8000.dbapi."""

    def __init__(self, raw):
        self._raw = raw

    def execute(self, sql: str, params=()) -> _PgCursor:
        pg_sql = _translate_placeholders(sql).strip()
        upper_norm = " ".join(pg_sql.upper().split())
        returning_col = None
        if upper_norm.startswith("INSERT INTO EVIDENCE") and "RETURNING" not in upper_norm:
            pg_sql = f"{pg_sql.rstrip(';')} RETURNING seq"
            returning_col = "seq"
        elif upper_norm.startswith("INSERT INTO REPORTS") and "RETURNING" not in upper_norm:
            pg_sql = f"{pg_sql.rstrip(';')} RETURNING id"
            returning_col = "id"

        cur = self._raw.cursor()
        cur.execute(pg_sql, tuple(params) if params is not None else ())
        lastrowid = None
        if returning_col:
            row = cur.fetchone()
            if row:
                lastrowid = int(row[0])
        return _PgCursor(cur, lastrowid=lastrowid)

    def executescript(self, script: str) -> None:
        for stmt in script.split(";"):
            stmt = stmt.strip()
            if stmt:
                cur = self._raw.cursor()
                cur.execute(stmt)

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        self._raw.close()


def _connect_postgres(url: str) -> _PgConn:
    import pg8000.dbapi

    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    sslmode = (qs.get("sslmode", [""])[0] or "").lower()
    host = parsed.hostname or "localhost"
    use_ssl = sslmode != "disable" and (
        sslmode in {"require", "verify-ca", "verify-full"}
        or host not in {"localhost", "127.0.0.1", "::1"}
    )
    ssl_ctx = ssl.create_default_context() if use_ssl else None
    raw = pg8000.dbapi.connect(
        user=unquote(parsed.username or "postgres"),
        password=unquote(parsed.password or ""),
        host=host,
        port=parsed.port or 5432,
        database=unquote((parsed.path or "").lstrip("/")) or "postgres",
        ssl_context=ssl_ctx,
    )
    return _PgConn(raw)


def get_connection():
    pg_url = _pg_url()
    if pg_url:
        return _connect_postgres(pg_url)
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
        if isinstance(conn, _PgConn):
            conn.executescript(PG_SCHEMA)
            conn.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS witnesses INTEGER NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS observed_bearing_deg DOUBLE PRECISION")
            conn.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS input_channel TEXT NOT NULL DEFAULT 'typed'")
            conn.execute("ALTER TABLE witness_votes ADD COLUMN IF NOT EXISTS device_id TEXT")
            return
        conn.executescript(SCHEMA)
        # Databases created before the witness feature need the column added.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(reports)")}
        if "witnesses" not in columns:
            conn.execute("ALTER TABLE reports ADD COLUMN witnesses INTEGER NOT NULL DEFAULT 0")
        if "observed_bearing_deg" not in columns:
            conn.execute("ALTER TABLE reports ADD COLUMN observed_bearing_deg REAL")
        if "input_channel" not in columns:
            conn.execute("ALTER TABLE reports ADD COLUMN input_channel TEXT NOT NULL DEFAULT 'typed'")
        # device_id was added with server-signed tokens; older votes keep NULL.
        vote_columns = {row["name"] for row in conn.execute("PRAGMA table_info(witness_votes)")}
        if "device_id" not in vote_columns:
            conn.execute("ALTER TABLE witness_votes ADD COLUMN device_id TEXT")
