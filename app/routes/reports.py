"""Report creation, retrieval and extraction preview."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from functools import lru_cache
from datetime import datetime, timezone
import httpx

from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile

from ..database import db
from ..models import ExtractIn, ExtractionOut, ReportIn, WitnessIn
from ..services import evidence, live_stream, road_topology, tokens, transcribe
from ..services.duplicate import candidate_rows, find_corroborating, find_duplicate
from ..services.extract import extract
from ..services.hotspot import haversine_m
from ..services.timeutil import parse_iso

router = APIRouter(prefix="/api", tags=["reports"])

CATEGORY_ORDER = [
    "wrong_way",
    "wrong_side_parking",
    "signal_violation",
    "dangerous_driving",
    "other",
]


def _new_public_id(conn) -> str:
    day = datetime.now(timezone.utc).strftime("%y%m%d")
    for _ in range(50):
        candidate = f"WW-{day}-{uuid.uuid4().hex[:4].upper()}"
        if conn.execute("SELECT 1 FROM reports WHERE public_id = ?", (candidate,)).fetchone() is None:
            return candidate
    raise HTTPException(status_code=500, detail="could not allocate a report id")


def serialise(row) -> dict:
    record = dict(row)
    try:
        record["vehicles"] = json.loads(record["vehicles"])
    except (TypeError, ValueError):
        record["vehicles"] = []
    record["is_sample"] = bool(record["is_sample"])
    record["witnesses"] = int(record.get("witnesses") or 0)
    return record


def _insert(conn, *, public_id: str, created_at: str, description: str, language: str,
            category: str, vehicles: list[str], lat: float, lng: float,
            accuracy_m: float | None, location_source: str, location_label: str | None,
            status: str, duplicate_of: str | None, is_sample: int = 0,
            observed_bearing_deg: float | None = None,
            method: str = "rule_based",
            input_channel: str = "typed") -> None:
    conn.execute(
        """
        INSERT INTO reports (public_id, created_at, description, language, category, vehicles,
                             lat, lng, accuracy_m, location_source, location_label,
                             status, duplicate_of, method, input_channel, is_sample, observed_bearing_deg)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (public_id, created_at, description, language, category, json.dumps(vehicles),
         lat, lng, accuracy_m, location_source, location_label, status, duplicate_of,
         method, input_channel, is_sample, observed_bearing_deg),
    )


@router.post("/extract", response_model=ExtractionOut)
def extract_preview(payload: ExtractIn) -> ExtractionOut:
    """Rule-based reading of a transcript, shown as an editable suggestion."""
    reading = extract(payload.text, payload.language)
    reading["anchor"] = road_topology.find_corridor_anchor(
        f"{reading.get('location_label') or ''} {payload.text}".strip()
    )
    if reading["anchor"] is None and reading.get("location_label") and not os.getenv("PYTEST_CURRENT_TEST"):
        reading["anchor"] = geocode_india_place(reading["location_label"])
    return ExtractionOut(**reading)


@lru_cache(maxsize=256)
def geocode_india_place(query: str) -> dict | None:
    """Best-effort preview only; a geocoded area is never treated as a road match."""
    query = query.strip()[:120]
    if not query:
        return None
    try:
        key = os.getenv("GOOGLE_MAPS_API_KEY")
        if key:
            response = httpx.get("https://maps.googleapis.com/maps/api/geocode/json",
                                 params={"address": query, "components": "country:IN", "key": key}, timeout=1.8)
            response.raise_for_status()
            results = response.json().get("results", [])
            if not results:
                return None
            loc = results[0]["geometry"]["location"]
            lat, lng = float(loc["lat"]), float(loc["lng"])
        else:
            response = httpx.get("https://nominatim.openstreetmap.org/search",
                                 params={"q": query, "countrycodes": "in", "format": "json", "limit": 1},
                                 headers={"User-Agent": "wrongway-civic-app/2.0"}, timeout=1.8)
            response.raise_for_status()
            results = response.json()
            if not results:
                return None
            lat, lng = float(results[0]["lat"]), float(results[0]["lon"])
        if not (6 <= lat <= 38 and 68 <= lng <= 98):
            return None
        return {"lat": lat, "lng": lng, "corridor": query, "road_name": query, "segment_id": "GEO-IN"}
    except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError):
        return None


MAX_AUDIO_BYTES = 10 * 1024 * 1024  # 10 MB in-memory cap; raw audio is never saved on disk.


@router.post("/transcribe")
async def transcribe_voice(
    file: UploadFile = File(...),
    language: str = Form("en-IN"),
) -> dict:
    """Optional server-side transcription for recorded MediaRecorder audio blobs."""
    audio_bytes = await file.read(MAX_AUDIO_BYTES + 1)
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="audio clip exceeds 10 MB limit")
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="empty audio clip")
    return transcribe.transcribe_audio(
        audio_bytes,
        filename=file.filename or "voice.webm",
        content_type=file.content_type or "audio/webm",
        language=language,
    )


@router.post("/reports", status_code=201)
def create_report(payload: ReportIn) -> dict:
    reading = extract(payload.description, payload.language)
    category = payload.category or reading["category"]
    vehicles = payload.vehicles or reading["vehicles"]
    road_match = road_topology.snap_to_road(
        payload.lat, payload.lng,
        accuracy_m=payload.accuracy_m,
        observed_bearing_deg=payload.observed_bearing_deg,
    )
    # Respect an explicit empty/null location_label if the citizen cleared a wrong guess.
    if "location_label" in payload.model_fields_set:
        location_label = payload.location_label
    elif reading["location_label"]:
        location_label = reading["location_label"]
    elif road_match.get("matched"):
        location_label = road_match["corridor"]
    else:
        location_label = None
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with db() as conn:
        public_id = _new_public_id(conn)
        duplicate = find_duplicate(conn, category, payload.lat, payload.lng, created_at,
                                   payload.description, accuracy_m=payload.accuracy_m,
                                   exclude_public_id=public_id)
        status = "unverified"
        duplicate_of = None
        corroborated_ids: list[str] = []

        if duplicate is not None:
            status = "possible_duplicate"
            duplicate_of = duplicate["row"]["public_id"]
        else:
            # Same category and different wording only: a parking report cannot
            # confirm a wrong-way incident, and a copied sentence is one voice.
            corroborating = find_corroborating(
                conn, payload.lat, payload.lng, created_at,
                category=category, description=payload.description,
                accuracy_m=payload.accuracy_m, exclude_public_id=public_id,
            )
            if corroborating:
                status = "corroborated"
                corroborated_ids = [row["public_id"] for row in corroborating]

        _insert(conn, public_id=public_id, created_at=created_at, description=payload.description,
                language=payload.language, category=category, vehicles=vehicles,
                lat=payload.lat, lng=payload.lng, accuracy_m=payload.accuracy_m,
                location_source=payload.location_source, location_label=location_label,
                status=status, duplicate_of=duplicate_of,
                observed_bearing_deg=payload.observed_bearing_deg,
                input_channel=payload.input_channel)

        # An independent second report confirms the first one too.
        for prior in corroborated_ids:
            conn.execute(
                "UPDATE reports SET status = 'corroborated' WHERE public_id = ? AND status = 'unverified'",
                (prior,),
            )

        row = conn.execute("SELECT * FROM reports WHERE public_id = ?", (public_id,)).fetchone()
        # Appended in the same transaction as the report itself: a saved row with
        # no chain entry cannot exist, so a missing entry means a deletion.
        entry = evidence.append(conn, "report", public_id, evidence.report_payload(row))

    record = serialise(row)
    record["evidence"] = {"seq": entry["seq"], "hash": entry["hash"], "at": entry["at"]}
    record["road_match"] = road_match
    live_stream.publish("report_created", public_id=public_id, category=category, status=status)
    record["duplicate_detail"] = (
        {"public_id": duplicate["row"]["public_id"], "distance_m": duplicate["distance_m"],
         "tolerance_m": duplicate["tolerance_m"], "similarity": duplicate["similarity"],
         "confidence": duplicate["confidence"], "created_at": duplicate["row"]["created_at"]}
        if duplicate else None
    )
    record["corroboration"] = (
        {"count": len(corroborated_ids), "public_ids": corroborated_ids}
        if corroborated_ids else None
    )
    return record


@router.get("/reports")
def list_reports(limit: int = Query(default=50, ge=1, le=500),
                 status: str | None = Query(default=None),
                 category: str | None = Query(default=None),
                 source: str | None = Query(default=None)) -> dict:
    clauses, params = [], []
    if status and status != "all":
        clauses.append("status = ?")
        params.append(status)
    if category and category != "all":
        clauses.append("category = ?")
        params.append(category)
    if source == "citizen":
        clauses.append("is_sample = 0")
    elif source == "sample":
        clauses.append("is_sample = 1")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with db() as conn:
        rows = conn.execute(
            f"SELECT * FROM reports {where} ORDER BY created_at DESC, id DESC LIMIT ?", params
        ).fetchall()
    return {"count": len(rows), "reports": [serialise(row) for row in rows]}


@router.get("/reports/nearby")
def nearby_reports(
    lat: float = Query(ge=-90, le=90),
    lng: float = Query(ge=-180, le=180),
    radius_m: float = Query(default=150.0, ge=25.0, le=1000.0),
    hours: float = Query(default=3.0, ge=0.25, le=24.0),
    limit: int = Query(default=3, ge=1, le=10),
) -> dict:
    """Return active recent reports near (lat, lng) so a second witness can confirm directly."""
    now = datetime.now(timezone.utc)
    max_age_s = hours * 3600.0
    matches: list[tuple[float, dict]] = []
    with db() as conn:
        for row in candidate_rows(conn, lat, lng, radius_m):
            try:
                age_s = abs((now - parse_iso(row["created_at"])).total_seconds())
            except ValueError:
                continue
            if age_s > max_age_s:
                continue
            dist = haversine_m(lat, lng, row["lat"], row["lng"])
            if dist <= radius_m:
                matches.append((
                    dist,
                    {
                        "public_id": row["public_id"],
                        "category": row["category"],
                        "status": row["status"],
                        "description": row["description"],
                        "location_label": row["location_label"],
                        "distance_m": round(dist, 1),
                        "witnesses": int(row["witnesses"] or 0),
                        "created_at": row["created_at"],
                        "is_sample": bool(row["is_sample"]),
                    },
                ))
    matches.sort(key=lambda pair: (pair[0], -pair[1]["witnesses"]))
    nearby = [item for _, item in matches[:limit]]
    return {"count": len(nearby), "nearby": nearby}


@router.post("/reports/{public_id}/witness")
def add_witness(
    public_id: str,
    payload: WitnessIn | None = None,
    x_wrongway_device: str | None = Header(default=None, alias="X-Wrongway-Device"),
) -> dict:
    """A second citizen confirms they saw the same thing.

    Identity comes from a server-signed device token when one is sent, and from
    the older browser token otherwise. One confirmation per identity, twelve an
    hour per device, so neither a refresh nor a script turns one witness into
    ten.
    """
    try:
        device_id = tokens.identify(x_wrongway_device)
    except tokens.InvalidToken as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from None

    if device_id:
        voter = f"dev:{device_id}"
    elif payload and payload.voter:
        voter = payload.voter
    else:
        raise HTTPException(
            status_code=422,
            detail="send a device token (POST /api/devices) or a voter token",
        )

    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db() as conn:
        row = conn.execute("SELECT * FROM reports WHERE public_id = ?", (public_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="report not found")

        if device_id:
            attempts = tokens.note_witness(conn, device_id)
            if attempts > tokens.WITNESS_LIMIT:
                raise HTTPException(
                    status_code=429,
                    detail=f"this device has confirmed {tokens.WITNESS_LIMIT} reports in the last "
                           "hour; confirmations reset hourly",
                )

        already = conn.execute(
            "SELECT 1 FROM witness_votes WHERE report_public_id = ? AND voter = ?",
            (public_id, voter),
        ).fetchone() is not None
        entry = None
        if not already:
            conn.execute(
                "INSERT INTO witness_votes (report_public_id, voter, created_at, device_id) "
                "VALUES (?, ?, ?, ?)",
                (public_id, voter, created_at, device_id),
            )
            conn.execute(
                "UPDATE reports SET witnesses = witnesses + 1, status = 'corroborated' "
                "WHERE public_id = ?",
                (public_id,),
            )
            vote = conn.execute(
                "SELECT * FROM witness_votes WHERE report_public_id = ? AND voter = ?",
                (public_id, voter),
            ).fetchone()
            entry = evidence.append(conn, "witness", f"{public_id}:{voter}",
                                    evidence.witness_payload(vote))
        row = conn.execute("SELECT * FROM reports WHERE public_id = ?", (public_id,)).fetchone()

    record = serialise(row)
    record["already_confirmed"] = already
    record["identity"] = {
        "mode": "device_token" if device_id else "browser_token",
        "device_id": device_id,
    }
    if entry:
        record["evidence"] = {"seq": entry["seq"], "hash": entry["hash"], "at": entry["at"]}
        live_stream.publish("witness_added", public_id=public_id, witnesses=record["witnesses"])
    return record


@router.get("/reports/{public_id}")
def get_report(public_id: str) -> dict:
    with db() as conn:
        row = conn.execute("SELECT * FROM reports WHERE public_id = ?", (public_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="report not found")
    record = serialise(row)
    record["road_match"] = road_topology.snap_to_road(
        record["lat"], record["lng"], accuracy_m=record.get("accuracy_m"),
        observed_bearing_deg=record.get("observed_bearing_deg"),
    )
    return record
