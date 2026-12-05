"""Autonomous edge-sensor telemetry ingestion and dead-zone bundle sync."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException

from ..database import db
from ..models import TelemetryBundleIn, TelemetryIngestIn
from ..services import edge_telemetry, evidence, live_stream, tokens
from ..services.duplicate import find_corroborating, find_duplicate
from .reports import _insert, _new_public_id, serialise

router = APIRouter(prefix="/api/telemetry", tags=["telemetry"])


def _ingest_one(payload: TelemetryIngestIn, device_id: str | None) -> dict:
    evaluation = edge_telemetry.evaluate_trajectory([s.model_dump() for s in payload.samples])
    if not evaluation["triggered"] or not payload.auto_submit:
        return {"triggered": evaluation["triggered"], "evaluation": evaluation, "report": None}

    road = evaluation["road_match"]
    lat = evaluation["lat"]
    lng = evaluation["lng"]
    accuracy_m = evaluation["accuracy_m"]
    bearing = evaluation["mean_heading_deg"]
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    description = (
        f"Autonomous edge alert ({evaluation['sustained_seconds']}s opposing flow, "
        f"{evaluation['heading_delta_deg']} deg delta, score {evaluation['anomaly_score']}) "
        f"on {road['road_name']}."
    )

    valid_peers: list[str] = []
    for peer_token in payload.peer_witness_tokens:
        try:
            pid = tokens.identify(peer_token)
        except tokens.InvalidToken:
            continue
        if pid and pid != device_id and pid not in valid_peers:
            valid_peers.append(pid)

    with db() as conn:
        public_id = _new_public_id(conn)
        duplicate = find_duplicate(
            conn, "wrong_way", lat, lng, created_at, description,
            accuracy_m=accuracy_m, exclude_public_id=public_id,
        )
        status = "unverified"
        duplicate_of = None
        corroborated_ids: list[str] = []

        if duplicate is not None:
            status = "possible_duplicate"
            duplicate_of = duplicate["row"]["public_id"]
        else:
            corroborating = find_corroborating(
                conn, lat, lng, created_at, category="wrong_way",
                description=description, accuracy_m=accuracy_m,
                exclude_public_id=public_id,
            )
            if corroborating:
                status = "corroborated"
                corroborated_ids = [row["public_id"] for row in corroborating]

        _insert(
            conn,
            public_id=public_id,
            created_at=created_at,
            description=description,
            language=payload.language,
            category="wrong_way",
            vehicles=[payload.vehicle_hint],
            lat=lat,
            lng=lng,
            accuracy_m=accuracy_m,
            location_source="gps",
            location_label=road["corridor"],
            status=status,
            duplicate_of=duplicate_of,
            is_sample=1 if payload.is_simulated else 0,
            observed_bearing_deg=bearing,
            method="edge_sensor_fusion",
            input_channel="edge_sensor",
        )

        for prior in corroborated_ids:
            conn.execute(
                "UPDATE reports SET status = 'corroborated' WHERE public_id = ? AND status = 'unverified'",
                (prior,),
            )

        row = conn.execute("SELECT * FROM reports WHERE public_id = ?", (public_id,)).fetchone()
        entry = evidence.append(conn, "report", public_id, evidence.report_payload(row))

        peer_entries = []
        for peer_id in valid_peers:
            voter = f"dev:{peer_id}"
            conn.execute(
                "INSERT INTO witness_votes (report_public_id, voter, created_at, device_id) "
                "VALUES (?, ?, ?, ?)",
                (public_id, voter, created_at, peer_id),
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
            peer_entries.append(
                evidence.append(conn, "witness", f"{public_id}:{voter}", evidence.witness_payload(vote))
            )

        row = conn.execute("SELECT * FROM reports WHERE public_id = ?", (public_id,)).fetchone()

    record = serialise(row)
    record["evidence"] = {"seq": entry["seq"], "hash": entry["hash"], "at": entry["at"]}
    record["road_match"] = road
    record["peer_witnesses_chained"] = len(peer_entries)
    live_stream.publish("telemetry_triggered", public_id=public_id, category="wrong_way", status=status)
    return {
        "triggered": True,
        "evaluation": evaluation,
        "report": record,
    }


@router.post("/ingest")
def ingest_telemetry(
    payload: TelemetryIngestIn,
    x_wrongway_device: str | None = Header(default=None, alias="X-Wrongway-Device"),
) -> dict:
    """Evaluate a kinematic sensor window and emit a zero-PII report when sustained."""
    try:
        device_id = tokens.identify(x_wrongway_device)
    except tokens.InvalidToken as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from None
    return _ingest_one(payload, device_id)


@router.post("/sync-bundle")
def sync_bundle(
    bundle: TelemetryBundleIn,
    x_wrongway_device: str | None = Header(default=None, alias="X-Wrongway-Device"),
) -> dict:
    """Delay-tolerant upload of dead-zone telemetry events when connectivity returns."""
    try:
        device_id = tokens.identify(x_wrongway_device)
    except tokens.InvalidToken as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from None

    results = [_ingest_one(event, device_id) for event in bundle.events]
    triggered = sum(1 for item in results if item["triggered"])
    saved = sum(1 for item in results if item["report"] is not None)
    return {
        "bundle_id": bundle.bundle_id,
        "events_received": len(bundle.events),
        "triggered": triggered,
        "reports_saved": saved,
        "suppressed": len(bundle.events) - triggered,
        "results": results,
    }
