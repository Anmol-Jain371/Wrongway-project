"""A keyed, append-only evidence chain over every saved report.

The civic brief claims that each number can be recomputed from the report IDs
printed under it. That claim is only worth something if the rows cannot be
edited quietly afterwards. Every saved report and every witness confirmation is
therefore appended to a hash chain:

    h_n = HMAC-SHA256(key, kind | ref | h_(n-1) | canonical payload)

`verify()` walks the chain, rebuilds each payload from the current rows and
recomputes the hash. One edited description, one deleted report or one
back-dated witness vote breaks the chain at that position, and the endpoint
reports where.

What this does and does not prove: it detects edits made to the database or the
app after the fact by anyone who does not also hold `evidence.key`. Someone who
owns the machine, the key and the code can rebuild the whole chain, and the
product says so rather than implying a blockchain guarantee.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import pathlib
import secrets
from datetime import datetime, timezone

from ..database import DB_PATH

GENESIS = "0" * 64
KEY_NAME = "evidence.key"

# Fields that describe the submission itself. Anything the workflow is allowed
# to change later (status, witness count, duplicate pointer) is deliberately
# excluded, otherwise a legitimate corroboration would look like tampering.
REPORT_FIELDS = (
    "public_id", "created_at", "description", "language", "category",
    "lat", "lng", "accuracy_m", "location_source", "location_label",
    "method", "is_sample",
)


def key_path() -> pathlib.Path:
    return pathlib.Path(DB_PATH).parent / KEY_NAME


def _key() -> bytes:
    override = os.environ.get("WRONGWAY_EVIDENCE_KEY")
    if override:
        return override.encode("utf-8")
    path = key_path()
    if path.exists():
        return path.read_bytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    material = secrets.token_bytes(32)
    path.write_bytes(material)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return material


def report_payload(row) -> dict:
    """Canonical, immutable view of a report row."""
    record = dict(row)
    vehicles = record.get("vehicles") or "[]"
    try:
        parsed = sorted(json.loads(vehicles))
    except (TypeError, ValueError):
        parsed = []
    payload = {field: record.get(field) for field in REPORT_FIELDS}
    payload["vehicles"] = parsed
    for field in ("lat", "lng", "accuracy_m"):
        if payload[field] is not None:
            payload[field] = round(float(payload[field]), 6)
    if record.get("observed_bearing_deg") is not None:
        payload["observed_bearing_deg"] = round(float(record["observed_bearing_deg"]), 1)
    payload["is_sample"] = int(payload["is_sample"] or 0)
    return payload


def witness_payload(row) -> dict:
    return {
        "report": row["report_public_id"],
        "voter": row["voter"],
        "created_at": row["created_at"],
    }


def _digest(kind: str, ref: str, prev_hash: str, payload: dict) -> str:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    message = f"{kind}|{ref}|{prev_hash}|{body}".encode("utf-8")
    return hmac.new(_key(), message, hashlib.sha256).hexdigest()


def head(conn) -> str:
    row = conn.execute("SELECT hash FROM evidence ORDER BY seq DESC LIMIT 1").fetchone()
    return row["hash"] if row else GENESIS


def append(conn, kind: str, ref: str, payload: dict) -> dict:
    """Append one entry inside the caller's transaction."""
    prev = head(conn)
    digest = _digest(kind, ref, prev, payload)
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cursor = conn.execute(
        "INSERT INTO evidence (kind, ref, payload, prev_hash, hash, at) VALUES (?, ?, ?, ?, ?, ?)",
        (kind, ref, json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str),
         prev, digest, at),
    )
    return {"seq": cursor.lastrowid, "hash": digest, "prev_hash": prev, "at": at, "ref": ref, "kind": kind}


def _payload_for(conn, entry) -> dict | None:
    """Reconstruct an entry's payload from live rows, or None if the row is gone."""
    if entry["kind"] == "report":
        row = conn.execute("SELECT * FROM reports WHERE public_id = ?", (entry["ref"],)).fetchone()
        return report_payload(row) if row else None
    if entry["kind"] == "witness":
        try:
            stored = json.loads(entry["payload"])
        except (TypeError, ValueError):
            return None
        row = conn.execute(
            "SELECT * FROM witness_votes WHERE report_public_id = ? AND voter = ?",
            (stored.get("report"), stored.get("voter")),
        ).fetchone()
        return witness_payload(row) if row else None
    return None


def verify(conn) -> dict:
    """Walk the whole chain, in order, and report the first position that fails."""
    entries = conn.execute("SELECT * FROM evidence ORDER BY seq").fetchall()
    prev = GENESIS
    broken = None
    checked = 0

    for entry in entries:
        checked += 1
        payload = _payload_for(conn, entry)
        if payload is None:
            broken = {"seq": entry["seq"], "ref": entry["ref"],
                      "reason": "the row this entry covers is missing"}
            break
        if entry["prev_hash"] != prev:
            broken = {"seq": entry["seq"], "ref": entry["ref"],
                      "reason": "previous-hash link broken"}
            break
        if not hmac.compare_digest(_digest(entry["kind"], entry["ref"], prev, payload),
                                   entry["hash"]):
            broken = {"seq": entry["seq"], "ref": entry["ref"],
                      "reason": "content does not match its hash"}
            break
        prev = entry["hash"]

    return {
        "entries": checked,
        "head": prev,
        "verified": broken is None,
        "broken": broken,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "note": "Each entry is an HMAC over the report, the previous hash and the entry itself. "
                "A key held outside the database is what makes an edit detectable.",
    }


def ensure_chain(conn) -> int:
    """Backfill entries for rows saved before the chain existed.

    Called once at startup. Ordered by time so the backfilled chain is the
    order in which the reports were made, not the order they were migrated.
    """
    if hasattr(conn, "_raw"):
        conn.execute("SELECT pg_advisory_xact_lock(874202)")
    written = 0
    known = {(row["kind"], row["ref"]) for row in
             conn.execute("SELECT kind, ref FROM evidence").fetchall()}

    for row in conn.execute("SELECT * FROM reports ORDER BY created_at, id").fetchall():
        if ("report", row["public_id"]) in known:
            continue
        append(conn, "report", row["public_id"], report_payload(row))
        written += 1

    for row in conn.execute("SELECT * FROM witness_votes ORDER BY created_at").fetchall():
        ref = f"{row['report_public_id']}:{row['voter']}"
        if ("witness", ref) in known:
            continue
        append(conn, "witness", ref, witness_payload(row))
        written += 1

    return written


def tamper_dry_run(conn, public_id: str, fake_description: str | None = None) -> dict | None:
    """In-memory-only simulation proving HMAC catches description edits without touching DB."""
    entry = conn.execute(
        "SELECT * FROM evidence WHERE kind = 'report' AND ref = ?", (public_id,)
    ).fetchone()
    row = conn.execute("SELECT * FROM reports WHERE public_id = ?", (public_id,)).fetchone()
    if entry is None or row is None:
        return None
    clean = report_payload(row)
    verified_digest = _digest("report", public_id, entry["prev_hash"], clean)
    mutated = dict(clean)
    mutated["description"] = (
        fake_description.strip()
        if fake_description and fake_description.strip()
        else f"{clean['description']} [tampered]"
    )
    tampered_digest = _digest("report", public_id, entry["prev_hash"], mutated)
    return {
        "public_id": public_id,
        "seq": entry["seq"],
        "stored_hash": entry["hash"],
        "verified_match": hmac.compare_digest(verified_digest, entry["hash"]),
        "tampered_hash": tampered_digest,
        "tamper_detected": not hmac.compare_digest(tampered_digest, entry["hash"]),
        "mutated": False,
        "note": "Simulated in memory only — the database row and ledger remain completely unmodified.",
    }


__all__ = [
    "append", "verify", "ensure_chain", "tamper_dry_run",
    "report_payload", "witness_payload", "head", "GENESIS",
]
