"""Device identity and the evidence chain, exposed for outside checking.

Two questions a reviewer is entitled to ask of a civic record:

    1. Who said this, and can the same caller say it again for free?
    2. Has anything been changed since it was saved?

The first is answered by a server-signed device token in `services/tokens.py`,
the second by a keyed hash chain in `services/evidence.py`. Both answers are
available as endpoints so they can be checked from outside the interface.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from ..database import db
from ..models import TamperCheckIn
from ..services import evidence, tokens

router = APIRouter(prefix="/api", tags=["evidence"])


@router.post("/devices", status_code=201)
def issue_device(request: Request) -> dict:
    """Mint a device identity. The client stores the token, never a secret."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client_ip = forwarded or (request.client.host if request.client else "unknown")
    with db() as conn:
        attempts = tokens.note_issue(conn, client_ip)
        if attempts > tokens.ISSUE_LIMIT:
            raise HTTPException(
                status_code=429,
                detail=f"too many device tokens minted from this address ({tokens.ISSUE_LIMIT}/hr limit)",
            )
    issued = tokens.issue()
    issued["note"] = ("Signed with a key the server holds. It identifies a device, not a "
                      "person: two browsers are still two devices.")
    return issued


@router.get("/evidence/chain")
def chain(limit: int = Query(default=25, ge=1, le=200)) -> dict:
    """Verify the ledger and show its most recent entries."""
    with db() as conn:
        result = evidence.verify(conn)
        recent = [
            {"seq": row["seq"], "kind": row["kind"], "ref": row["ref"],
             "hash": row["hash"], "prev_hash": row["prev_hash"], "at": row["at"]}
            for row in conn.execute(
                "SELECT * FROM evidence ORDER BY seq DESC LIMIT ?", (limit,)
            ).fetchall()
        ]
    result["recent"] = recent
    result["genesis"] = evidence.GENESIS
    return result


@router.get("/evidence/report/{public_id}")
def report_proof(public_id: str) -> dict:
    """The chain entry for one report, plus the neighbour links that bind it."""
    with db() as conn:
        row = conn.execute("SELECT * FROM evidence WHERE kind = 'report' AND ref = ?",
                           (public_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="no evidence entry for that report")
        state = evidence.verify(conn)
        witnesses = conn.execute(
            "SELECT ref, hash, at FROM evidence WHERE kind = 'witness' AND ref LIKE ? ORDER BY seq",
            (f"{public_id}:%",),
        ).fetchall()
    return {
        "report": public_id,
        "entry": {"seq": row["seq"], "hash": row["hash"], "prev_hash": row["prev_hash"],
                  "at": row["at"]},
        "witness_entries": [{"ref": item["ref"], "hash": item["hash"], "at": item["at"]}
                            for item in witnesses],
        "chain": {"entries": state["entries"], "head": state["head"],
                  "verified": state["verified"], "broken": state["broken"]},
    }


@router.post("/evidence/tamper-check")
def simulate_tamper(payload: TamperCheckIn) -> dict:
    """Read-only HMAC tamper dry-run proving post-hoc edits break verification without changing DB."""
    with db() as conn:
        result = evidence.tamper_dry_run(conn, payload.public_id, payload.fake_description)
    if result is None:
        raise HTTPException(status_code=404, detail="no evidence entry for that report")
    return result
