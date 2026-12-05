"""Server-issued device tokens.

The browser's own random value is a claim, not an identity: clearing site data
mints a new one, so a witness count built on it can be inflated by anyone who
knows where the setting lives. A token issued by the server and signed with a
key it holds is not proof of a person either, but it is proof of a device the
server has seen before, and it cannot be re-minted by the client.

    w1.<device id>.<signature>

The key lives beside the database (`evidence.key` is separate; this is
`device.key`) and never enters the repository. Rotating it invalidates every
issued token, which is the intended way to shed a bad device population.

Honest limit, printed on the page that uses it: one determined person with two
browsers still holds two devices. What this stops is the cheap version —
clearing storage, incognito, a refresh — and it makes every witness vote
attributable to a device the server issued.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import pathlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from ..database import DB_PATH

KEY_NAME = "device.key"
PREFIX = "w1"
WITNESS_WINDOW = timedelta(hours=1)
WITNESS_LIMIT = 12
ISSUE_LIMIT = 200


def key_path() -> pathlib.Path:
    """Keep the key beside the database so a temp database stays self-contained."""
    return pathlib.Path(DB_PATH).parent / KEY_NAME


def _key() -> bytes:
    override = os.environ.get("WRONGWAY_DEVICE_KEY")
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
        pass  # Windows does not always honour chmod; the file is still outside git.
    return material


def _sign(device_id: str) -> str:
    return hmac.new(_key(), device_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def issue() -> dict:
    """Mint a fresh device identity. The client stores this and nothing else."""
    device_id = uuid.uuid4().hex[:16]
    return {
        "device_id": device_id,
        "token": f"{PREFIX}.{device_id}.{_sign(device_id)}",
        "issued_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": "server_signed",
    }


def identify(token: str | None) -> str | None:
    """Return the device id for a valid token, or None when no token was sent.

    A token that is present but malformed or forged is not silently ignored:
    the caller turns InvalidToken into a 401 so a client cannot fall back to an
    unsigned identity by sending garbage.
    """
    if not token:
        return None
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        raise InvalidToken("device token is malformed")
    _, device_id, signature = parts
    if not device_id or len(device_id) != 16:
        raise InvalidToken("device token is malformed")
    if not hmac.compare_digest(_sign(device_id), signature):
        raise InvalidToken("device token signature does not verify")
    return device_id


class InvalidToken(ValueError):
    """Raised for a token the server did not issue or cannot verify."""


def note_witness(conn, device_id: str) -> int:
    """Record a witness attempt and return how many the device made this hour."""
    now = datetime.now(timezone.utc)
    conn.execute(
        "INSERT INTO device_events (device_id, kind, at) VALUES (?, 'witness', ?)",
        (device_id, now.isoformat(timespec="seconds")),
    )
    since = (now - WITNESS_WINDOW).isoformat(timespec="seconds")
    return conn.execute(
        "SELECT COUNT(*) AS n FROM device_events WHERE device_id = ? AND kind = 'witness' AND at >= ?",
        (device_id, since),
    ).fetchone()["n"]


def note_issue(conn, client_ip: str) -> int:
    """Record a device-token issuance attempt and return how many this IP made this hour."""
    now = datetime.now(timezone.utc)
    bucket = f"ip:{client_ip}"
    conn.execute(
        "INSERT INTO device_events (device_id, kind, at) VALUES (?, 'issue', ?)",
        (bucket, now.isoformat(timespec="seconds")),
    )
    since = (now - WITNESS_WINDOW).isoformat(timespec="seconds")
    return conn.execute(
        "SELECT COUNT(*) AS n FROM device_events WHERE device_id = ? AND kind = 'issue' AND at >= ?",
        (bucket, since),
    ).fetchone()["n"]


__all__ = [
    "issue", "identify", "note_witness", "note_issue",
    "InvalidToken", "WITNESS_LIMIT", "ISSUE_LIMIT", "WITNESS_WINDOW",
]
