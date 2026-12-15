"""Dashboard analytics: counts, hotspots, corridors, clock, forecast and brief."""

from __future__ import annotations

import csv
import io
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import segno
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from ..database import db
from ..services import evidence, live_stream, road_topology
from ..services.corridor import build_corridors, normalise_label
from ..services.forecast import build_forecast
from ..services.hotspot import build_hotspots, haversine_m
from ..services.stability import stability
from ..services.timeutil import BANDS, band_counts, hour_of_iso, local_time, parse_iso, tz_label

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

EPS_METRES = 150.0
MIN_SAMPLES = 2


def _filter_source(rows: list[dict], source: str) -> list[dict]:
    if source == "citizen":
        return [row for row in rows if not row.get("is_sample")]
    if source == "sample":
        return [row for row in rows if row.get("is_sample")]
    return rows


def _all_rows(conn, source: str = "all") -> list[dict]:
    rows = [dict(row) for row in conn.execute("SELECT * FROM reports ORDER BY created_at").fetchall()]
    return _filter_source(rows, source)


def _voter_trust(conn) -> dict[str, float]:
    """A citizen who has confirmed several different reports counts for more.

    One confirmation is worth 0.5, two 0.75, three or more a full 1.0. It is a
    small, printed rule — enough to stop a single drive-by token from carrying
    the same weight as a repeat verifier.
    """
    rows = conn.execute(
        "SELECT voter, COUNT(DISTINCT report_public_id) AS total "
        "FROM witness_votes GROUP BY voter"
    ).fetchall()
    return {row["voter"]: min(1.0, 0.5 + 0.25 * (row["total"] - 1)) for row in rows}


def _votes_by_report(conn) -> dict[str, list[str]]:
    votes: dict[str, list[str]] = {}
    for row in conn.execute("SELECT report_public_id, voter FROM witness_votes").fetchall():
        votes.setdefault(row["report_public_id"], []).append(row["voter"])
    return votes


def _rate_clusters(rows: list[dict], clusters: list[dict], eps_m: float,
                   min_samples: int, limit: int = 6) -> list[dict]:
    """Attach a parameter-stability score to the busiest clusters.

    Re-clustering six times is cheap at a ward's worth of reports and too
    expensive at a city's, so the check is capped rather than silently slow.
    """
    if len(rows) > 300 or not clusters:
        return clusters
    by_id = {row["public_id"]: row for row in rows}
    for spot in clusters[:limit]:
        members = [by_id[pid] for pid in spot.get("report_ids", []) if pid in by_id]
        if len(members) >= 2:
            spot["stability"] = stability(members, rows, eps_m, min_samples)
    return clusters


def _rows_with_voters(conn, source: str = "all") -> tuple[list[dict], dict[str, float]]:
    rows = _all_rows(conn, source=source)
    votes = _votes_by_report(conn)
    for row in rows:
        row["witness_voters"] = votes.get(row["public_id"], [])
    return rows, _voter_trust(conn)


@router.get("/summary")
def summary(source: str = Query(default="all", pattern="^(all|citizen|sample)$")) -> dict:
    with db() as conn:
        rows = _all_rows(conn, source=source)
    statuses = {"unverified": 0, "possible_duplicate": 0, "corroborated": 0}
    languages: dict[str, int] = {}
    categories: dict[str, int] = {}
    sample_count = 0
    for row in rows:
        statuses[row["status"]] = statuses.get(row["status"], 0) + 1
        languages[row["language"]] = languages.get(row["language"], 0) + 1
        categories[row["category"]] = categories.get(row["category"], 0) + 1
        sample_count += 1 if row["is_sample"] else 0
    return {
        "total": len(rows),
        "sample_total": sample_count,
        "citizen_total": len(rows) - sample_count,
        "unverified": statuses.get("unverified", 0),
        "possible_duplicates": statuses.get("possible_duplicate", 0),
        "corroborated": statuses.get("corroborated", 0),
        "languages": languages,
        "categories": categories,
        "hotspot_count": len(build_hotspots(rows, EPS_METRES, MIN_SAMPLES)),
    }


@router.get("/hotspots")
def hotspots(
    eps_m: float = EPS_METRES,
    min_samples: int = MIN_SAMPLES,
    source: str = Query(default="all", pattern="^(all|citizen|sample)$"),
) -> dict:
    with db() as conn:
        rows = _all_rows(conn, source=source)
    clusters = build_hotspots(rows, eps_m=max(25.0, min(eps_m, 2000.0)),
                              min_samples=max(2, min(min_samples, 10)))
    clusters = _rate_clusters(rows, clusters, eps_m, min_samples)
    by_id = {row["public_id"]: row for row in rows}
    for cluster in clusters:
        label = next(
            (
                by_id[pid].get("location_label")
                for pid in reversed(cluster["report_ids"])
                if by_id.get(pid) and by_id[pid].get("location_label")
            ),
            None,
        )
        if not label:
            snap = road_topology.snap_to_road(cluster["lat"], cluster["lng"])
            if snap.get("matched"):
                label = snap.get("road_name")
        cluster["location_label"] = label
    return {
        "count": len(clusters),
        "eps_m": eps_m,
        "min_samples": min_samples,
        "hotspots": clusters,
        "note": "Hotspots need at least two citizen reports within the radius; "
                "a single report is never shown as an area-level problem. Each one is "
                "re-clustered at 100/150/200 m and 2/3 reports to show whether it "
                "survives a change of parameters.",
    }


@router.get("/corridors")
def corridors(
    limit: int = Query(default=5, ge=1, le=20),
    source: str = Query(default="all", pattern="^(all|citizen|sample)$"),
) -> dict:
    """Ranked named stretches: the same reports, read as roads not dots."""
    with db() as conn:
        rows, trust = _rows_with_voters(conn, source=source)
    ranked = build_corridors(rows, limit=limit, voter_trust=trust)
    return {
        "count": len(ranked),
        "corridors": ranked,
        "method": "decay_weight*10 + witness_trust*6 + night_share*8 + recency_bonus",
        "note": "Grouped from the free-text location label each citizen typed. "
                "Each report's weight decays with a half-life (see half_life_hours); "
                "a stretch with no report in the last 24 hours is marked cooling. "
                "Witnesses are weighted by track record: a first confirmation counts "
                "0.5, a third or later 1.0. Reports without a label are not ranked.",
    }


@router.get("/forecast")
def forecast(
    horizon: int = Query(default=3, ge=1, le=6),
    source: str = Query(default="all", pattern="^(all|citizen|sample)$"),
) -> dict:
    """What the next hours look like, from the time-of-day pattern so far."""
    with db() as conn:
        rows, trust = _rows_with_voters(conn, source=source)
    return build_forecast(rows, horizon=horizon, voter_trust=trust)


@router.get("/brief")
def civic_brief(
    label: str = Query(min_length=2, max_length=120),
    source: str = Query(default="all", pattern="^(all|citizen|sample)$"),
) -> dict:
    """A copy-ready civic complaint for one corridor, with every number sourced."""
    with db() as conn:
        rows, trust = _rows_with_voters(conn, source=source)

    key = normalise_label(label)
    members = [row for row in rows if normalise_label(row.get("location_label")) == key]
    if not members:
        raise HTTPException(status_code=404, detail="no reports for that place")

    ranked = build_corridors(rows, limit=200, voter_trust=trust)
    corridor = next((item for item in ranked if item["key"] == key), None)
    if corridor is None:
        raise HTTPException(status_code=404, detail="no reports for that place")

    night = [row for row in members if hour_of_iso(row["created_at"]) in
             list(range(20, 24)) + list(range(0, 6))]
    hours = [hour_of_iso(row["created_at"]) for row in members]
    best_start, best_total = 0, -1
    for start in range(24):
        total = sum(1 for hour in hours if (hour - start) % 24 < 3)
        if total > best_total:
            best_start, best_total = start, total
    window = f"{best_start:02d}:00–{(best_start + 2) % 24:02d}:59"

    zone = tz_label()
    prepared = (
        local_time(datetime.now(timezone.utc).isoformat(timespec="seconds")).strftime("%d %b %Y, %H:%M")
        + f" {zone}"
    )
    last_local = local_time(corridor["last_seen"]).strftime("%Y-%m-%d %H:%M")
    facts = [
        f"{corridor['count']} report(s) on this stretch, "
        f"{corridor['witnesses']} confirmed by a second witness",
        f"Most common problem: {corridor['top_category'].replace('_', ' ')}",
        f"Busiest window: {window} ({zone})",
        f"{len(night)} of {len(members)} reports happened at night",
        f"Last report: {last_local} {zone}",
        f"Decayed weight: {corridor['decay_weight']} of {corridor['count']} reports",
        f"Contested: {'yes' if corridor['contested'] else 'no'} "
        f"({corridor['disagreement']} disagreeing)",
        f"Cooling: {'yes' if corridor['cooling'] else 'no'}",
        f"Chronic (reported in {corridor['weeks_active']} week(s)): "
        f"{'yes' if corridor['chronic'] else 'no'}",
    ]
    score_line = (
        f"Risk score {corridor['risk_score']} = {corridor['count']} reports x10 + "
        f"{corridor['witness_trust']} weighted witnesses x6 + "
        f"{round(corridor['night_share'] * 100)}% night x8 + recency"
    )
    action = (
        "Ask the ward engineer to check lane separation and signage on this stretch "
        f"during {window}, when most reports cluster."
    )
    report_rows = [
        {
            "public_id": row["public_id"],
            "when": local_time(row["created_at"]).strftime("%Y-%m-%d %H:%M"),
            "category": row["category"].replace("_", " "),
            "status": row["status"],
        }
        for row in sorted(members, key=lambda item: item["created_at"], reverse=True)
    ]

    # The brief prints the ledger state so a reader can check the document was
    # not assembled from edited rows, and whether the stretch survives a change
    # of clustering parameters.
    clusters = _rate_clusters(rows, build_hotspots(rows, EPS_METRES, MIN_SAMPLES),
                              EPS_METRES, MIN_SAMPLES, limit=12)
    member_ids = {row["public_id"] for row in members}
    stretch = next((spot for spot in clusters
                    if len(member_ids & set(spot.get("report_ids", []))) >= 2), None)
    with db() as conn:
        ledger = evidence.verify(conn)
    ledger_line = (
        f"Evidence chain: {ledger['entries']} entries, head {ledger['head'][:12]}…, "
        + ("verified" if ledger["verified"] else
           f"BROKEN at entry {ledger['broken']['seq']} ({ledger['broken']['reason']})")
    )
    lines = [
        f"WRONGWAY civic brief — {corridor['label']}",
        f"Prepared {prepared} from crowd reports. Not an official record.",
        "",
        "What citizens reported",
        f"- {corridor['count']} report(s) on this stretch, "
        f"{corridor['witnesses']} confirmed by a second witness",
        f"- Most common problem: {corridor['top_category'].replace('_', ' ')}",
        f"- Busiest window: {window} ({zone})",
        f"- {len(night)} of {len(members)} reports happened at night",
        f"- Last report: {last_local} {zone}",
        "",
        f"Risk score {corridor['risk_score']} = {corridor['count']} reports x10 + "
        f"{corridor['witness_trust']} weighted witnesses x6 + "
        f"{round(corridor['night_share'] * 100)}% night x8 + recency",
        "",
        ledger_line,
        "",
        "Reports",
    ]
    for row in sorted(members, key=lambda item: item["created_at"], reverse=True):
        when_local = local_time(row["created_at"]).strftime("%Y-%m-%d %H:%M")
        lines.append(
            f"- {row['public_id']} · {when_local} {zone} · "
            f"{row['category'].replace('_', ' ')} · {row['status']}"
        )
    lines += [
        "",
        "Suggested next step",
        "Ask the ward engineer to check lane separation and signage on this stretch "
        f"during {window}, when most reports cluster.",
        "",
        "Source: WRONGWAY (open dataset, IDs above).",
    ]
    return {
        "label": corridor["label"],
        "key": key,
        "count": corridor["count"],
        "witnesses": corridor["witnesses"],
        "prepared": prepared,
        "timezone": zone,
        "facts": facts,
        "evidence": ledger,
        "stability": stretch.get("stability") if stretch else None,
        "score_line": score_line,
        "action": action,
        "window": window,
        "reports": report_rows,
        "text": "\n".join(lines),
    }


@router.get("/clock")
def clock(source: str = Query(default="all", pattern="^(all|citizen|sample)$")) -> dict:
    """24-hour risk clock with the busiest three-hour window."""
    with db() as conn:
        rows = _all_rows(conn, source=source)
    hours = [0] * 24
    for row in rows:
        hours[hour_of_iso(row["created_at"])] += 1

    best_start, best_total = 0, -1
    for start in range(24):
        window = sum(hours[(start + offset) % 24] for offset in range(3))
        if window > best_total:
            best_start, best_total = start, window

    return {
        "total": len(rows),
        "hours": [{"hour": hour, "count": hours[hour]} for hour in range(24)],
        "timezone": tz_label(),
        "peak": {
            "from": best_start,
            "to": (best_start + 2) % 24,
            "count": best_total,
            "share": round(best_total / len(rows), 2) if rows else 0.0,
        },
        "night_share": round(
            sum(hours[hour] for hour in list(range(20, 24)) + list(range(0, 6))) / len(rows), 2
        ) if rows else 0.0,
        "note": "Every tick is a stored report timestamp; the highlighted window is "
                "the busiest three consecutive hours, wrapping past midnight.",
    }


@router.get("/by-hour")
def by_hour(source: str = Query(default="all", pattern="^(all|citizen|sample)$")) -> dict:
    with db() as conn:
        rows = _all_rows(conn, source=source)
    hours = [0] * 24
    for row in rows:
        hours[hour_of_iso(row["created_at"])] += 1
    return {
        "total": len(rows),
        "hours": [{"hour": hour, "count": hours[hour]} for hour in range(24)],
        "timezone": tz_label(),
        "bands": [{"band": name, "from": start, "to": end,
                   "count": band_counts([hour_of_iso(row["created_at"]) for row in rows])[name]}
                  for name, start, end in BANDS],
    }


@router.get("/map")
def map_view(
    status: str = "all",
    category: str = "all",
    source: str = Query(default="all", pattern="^(all|citizen|sample)$"),
) -> dict:
    """Everything the map needs in one call: reports, hotspots and bounds."""
    with db() as conn:
        rows = _all_rows(conn, source=source)
    if status and status != "all":
        rows = [row for row in rows if row["status"] == status]
    if category and category != "all":
        rows = [row for row in rows if row["category"] == category]

    reports = []
    for row in rows:
        try:
            vehicles = json.loads(row.get("vehicles") or "[]")
        except (TypeError, json.JSONDecodeError):
            vehicles = []
        bearing = row.get("observed_bearing_deg")
        snap = road_topology.snap_to_road(
            row["lat"], row["lng"],
            accuracy_m=row.get("accuracy_m"),
            observed_bearing_deg=bearing,
        )
        vector = snap.get("vector") if snap.get("matched") else None
        reports.append({
            "public_id": row["public_id"],
            "lat": row["lat"],
            "lng": row["lng"],
            "category": row["category"],
            "status": row["status"],
            "description": row["description"],
            "created_at": row["created_at"],
            # Hour of day in the reporting zone, so the client's hour lens and
            # the server's risk bands cannot disagree.
            "hour": hour_of_iso(row["created_at"]),
            "is_sample": bool(row["is_sample"]),
            "location_label": row.get("location_label"),
            "input_channel": row.get("input_channel") or "typed",
            "method": row.get("method") or "rule_based",
            "vehicles": vehicles,
            "observed_bearing_deg": bearing,
            "road_name": snap.get("road_name") if snap.get("matched") else None,
            "legal_bearing_deg": snap.get("legal_bearing_deg") if snap.get("matched") else None,
            "vector_status": vector.get("vector_status") if vector else None,
            "heading_delta_deg": vector.get("heading_delta_deg") if vector else None,
            "vector_opposing": bool(vector and vector.get("opposing_oneway")),
        })

    hotspots = _rate_clusters(rows, build_hotspots(rows, EPS_METRES, MIN_SAMPLES),
                              EPS_METRES, MIN_SAMPLES)
    by_id = {row["public_id"]: row for row in rows}
    for spot in hotspots:
        label = next(
            (
                by_id[pid].get("location_label")
                for pid in reversed(spot["report_ids"])
                if by_id.get(pid) and by_id[pid].get("location_label")
            ),
            None,
        )
        if not label:
            snap = road_topology.snap_to_road(spot["lat"], spot["lng"])
            if snap.get("matched"):
                label = snap.get("road_name")
        spot["location_label"] = label
    bounds = None
    if rows:
        lats = [row["lat"] for row in rows]
        lngs = [row["lng"] for row in rows]
        bounds = {
            "min_lat": min(lats), "max_lat": max(lats),
            "min_lng": min(lngs), "max_lng": max(lngs),
        }
    return {
        "count": len(reports),
        "reports": reports,
        "hotspots": hotspots,
        "bounds": bounds,
        "note": "One call for the whole map view: markers, hotspot clusters and bounds.",
    }


@router.get("/trends")
def trends(source: str = Query(default="all", pattern="^(all|citizen|sample)$")) -> dict:
    """Which corridors are getting worse this week than last week."""
    with db() as conn:
        rows, trust = _rows_with_voters(conn, source=source)
    ranked = build_corridors(rows, limit=20, voter_trust=trust)
    now = max((parse_iso(row["created_at"]) for row in rows), default=datetime.now(timezone.utc))
    week_ago = now - timedelta(days=7)
    two_weeks = now - timedelta(days=14)
    this_counts: dict[str, int] = {}
    prev_counts: dict[str, int] = {}
    for row in rows:
        key = normalise_label(row.get("location_label"))
        if not key:
            continue
        stamp = parse_iso(row["created_at"])
        if stamp >= week_ago:
            this_counts[key] = this_counts.get(key, 0) + 1
        elif stamp >= two_weeks:
            prev_counts[key] = prev_counts.get(key, 0) + 1

    out = []
    for corridor in ranked:
        this_week = this_counts.get(corridor["key"], 0)
        last_week = prev_counts.get(corridor["key"], 0)
        delta = this_week - last_week
        out.append({
            "label": corridor["label"],
            "key": corridor["key"],
            "this_week": this_week,
            "last_week": last_week,
            "delta": delta,
            "rising": delta > 0 and this_week > 0,
            "risk_score": corridor["risk_score"],
        })
    out.sort(key=lambda item: (-item["delta"], -item["this_week"]))
    return {
        "corridors": out,
        "window_days": 7,
        "as_of": now.isoformat(),
        "note": "Reports in the last 7 days versus the 7 before that, per named corridor.",
    }


@router.get("/patrol-route")
def patrol_route(
    limit: int = Query(default=6, ge=2, le=12),
    source: str = Query(default="all", pattern="^(all|citizen|sample)$"),
) -> dict:
    """A suggested patrol order over the worst corridors, nearest-neighbour."""
    with db() as conn:
        rows, trust = _rows_with_voters(conn, source=source)
    ranked = build_corridors(rows, limit=limit, voter_trust=trust)
    if len(ranked) < 2:
        return {"stops": [], "total_km": 0.0,
                "note": "Need at least two named corridors to plan a route."}

    stops = [ranked[0]]
    remaining = list(ranked[1:])
    while remaining:
        last = stops[-1]
        nxt = min(remaining, key=lambda item: haversine_m(
            last["lat"], last["lng"], item["lat"], item["lng"]))
        remaining.remove(nxt)
        stops.append(nxt)

    total = 0.0
    for index in range(1, len(stops)):
        total += haversine_m(
            stops[index - 1]["lat"], stops[index - 1]["lng"],
            stops[index]["lat"], stops[index]["lng"],
        )
    return {
        "stops": [
            {
                "order": index + 1,
                "label": stop["label"],
                "lat": stop["lat"],
                "lng": stop["lng"],
                "risk_score": stop["risk_score"],
                "count": stop["count"],
            }
            for index, stop in enumerate(stops)
        ],
        "total_km": round(total / 1000.0, 2),
        "note": "Nearest-neighbour ordering over the ranked corridors. A starting point for a "
                "traffic-police patrol, not a routing solution.",
    }


@router.get("/matrix")
def vehicle_matrix(source: str = Query(default="all", pattern="^(all|citizen|sample)$")) -> dict:
    """Which vehicles do what, where — vehicle x category counts."""
    with db() as conn:
        rows = _all_rows(conn, source=source)
    vehicles = ["two_wheeler", "car", "auto", "bus", "truck", "unknown"]
    categories = ["wrong_way", "wrong_side_parking", "signal_violation",
                  "dangerous_driving", "other"]
    counts = {vehicle: {category: 0 for category in categories} for vehicle in vehicles}
    for row in rows:
        try:
            row_vehicles = json.loads(row.get("vehicles") or "[]")
        except (TypeError, json.JSONDecodeError):
            row_vehicles = []
        if not row_vehicles:
            row_vehicles = ["unknown"]
        for vehicle in row_vehicles:
            if vehicle in counts and row["category"] in counts[vehicle]:
                counts[vehicle][row["category"]] += 1
    return {
        "vehicles": vehicles,
        "categories": categories,
        "counts": counts,
        "total_reports": len(rows),
    }


@router.get("/topology")
def topology(source: str = Query(default="all", pattern="^(all|citizen|sample)$")) -> dict:
    """Mapped one-way road segments and live report counts per segment."""
    with db() as conn:
        rows = _all_rows(conn, source=source)
    return road_topology.topology_summary(rows)


@router.get("/topology/check")
def topology_check(
    lat: float = Query(ge=-90, le=90),
    lng: float = Query(ge=-180, le=180),
    accuracy_m: float | None = Query(default=None, ge=0, le=100000),
    bearing_deg: float | None = Query(default=None, ge=0, le=360),
) -> dict:
    """Snap a candidate coordinate onto the nearest mapped road and verify heading."""
    return road_topology.snap_to_road(
        lat, lng, accuracy_m=accuracy_m, observed_bearing_deg=bearing_deg,
    )


@router.get("/export.geojson")
def export_geojson(
    status: str = "all",
    category: str = "all",
    source: str = Query(default="all", pattern="^(all|citizen|sample)$"),
) -> Response:
    """RFC 7946 GeoJSON FeatureCollection for QGIS, ArcGIS or ASTraM ingestion."""
    with db() as conn:
        rows = _all_rows(conn, source=source)
        ledger = evidence.verify(conn)

    if status and status != "all":
        rows = [row for row in rows if row["status"] == status]
    if category and category != "all":
        rows = [row for row in rows if row["category"] == category]

    features = []
    for row in rows:
        try:
            vehicles = json.loads(row.get("vehicles") or "[]")
        except (TypeError, json.JSONDecodeError):
            vehicles = []
        bearing = row.get("observed_bearing_deg")
        snap = road_topology.snap_to_road(
            row["lat"], row["lng"],
            accuracy_m=row.get("accuracy_m"),
            observed_bearing_deg=bearing,
        )
        vector = snap.get("vector") if snap.get("matched") else None
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [row["lng"], row["lat"]],
            },
            "properties": {
                "feature_type": "report",
                "public_id": row["public_id"],
                "created_at": row["created_at"],
                "created_at_local": local_time(row["created_at"]).strftime("%Y-%m-%d %H:%M"),
                "timezone": tz_label(),
                "category": row["category"],
                "status": row["status"],
                "vehicles": vehicles,
                "witnesses": int(row.get("witnesses") or 0),
                "location_label": row.get("location_label"),
                "method": row.get("method") or "rule_based",
                "input_channel": row.get("input_channel") or "typed",
                "is_sample": bool(row["is_sample"]),
                "observed_bearing_deg": bearing,
                "road_segment": snap.get("segment_id") if snap.get("matched") else None,
                "road_name": snap.get("road_name") if snap.get("matched") else None,
                "oneway": snap.get("oneway") if snap.get("matched") else None,
                "snap_distance_m": snap.get("snap_distance_m") if snap.get("matched") else None,
                "vector_status": vector.get("vector_status") if vector else None,
                "heading_delta_deg": vector.get("heading_delta_deg") if vector else None,
            },
        })

    hotspots_list = _rate_clusters(
        rows, build_hotspots(rows, EPS_METRES, MIN_SAMPLES), EPS_METRES, MIN_SAMPLES,
    )
    for spot in hotspots_list:
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [spot["lng"], spot["lat"]],
            },
            "properties": {
                "feature_type": "hotspot",
                "count": spot["count"],
                "radius_m": spot["radius_m"],
                "peak_band": spot["peak_band"],
                "witnesses": spot["witnesses"],
                "report_ids": spot["report_ids"],
                "stability_verdict": (spot.get("stability") or {}).get("verdict"),
                "stability_kept": (spot.get("stability") or {}).get("kept"),
            },
        })

    collection = {
        "type": "FeatureCollection",
        "metadata": {
            "service": "wrongway",
            "timezone": tz_label(),
            "evidence_entries": ledger["entries"],
            "evidence_head": ledger["head"],
            "evidence_verified": ledger["verified"],
        },
        "features": features,
    }
    return JSONResponse(
        content=collection,
        media_type="application/geo+json",
        headers={"Content-Disposition": 'attachment; filename="wrongway-export.geojson"'},
    )


@router.get("/export.csv")
def export_csv(
    status: str = "all",
    category: str = "all",
    source: str = Query(default="all", pattern="^(all|citizen|sample)$"),
) -> Response:
    """Flat CSV table for spreadsheet review and municipal filing."""
    with db() as conn:
        rows = _all_rows(conn, source=source)

    if status and status != "all":
        rows = [row for row in rows if row["status"] == status]
    if category and category != "all":
        rows = [row for row in rows if row["category"] == category]

    buf = io.StringIO()
    writer = csv.writer(buf)
    zone = tz_label()
    writer.writerow([
        "public_id", f"created_at ({zone})", "category", "status", "vehicles",
        "witnesses", "lat", "lng", "accuracy_m", "observed_bearing_deg",
        "location_label", "road_segment", "oneway", "snap_distance_m",
        "vector_status", "method", "input_channel", "is_sample", "description",
    ])
    for row in rows:
        try:
            vehicles = ",".join(json.loads(row.get("vehicles") or "[]"))
        except (TypeError, json.JSONDecodeError):
            vehicles = ""
        bearing = row.get("observed_bearing_deg")
        snap = road_topology.snap_to_road(
            row["lat"], row["lng"],
            accuracy_m=row.get("accuracy_m"),
            observed_bearing_deg=bearing,
        )
        vector = snap.get("vector") if snap.get("matched") else None
        writer.writerow([
            row["public_id"],
            local_time(row["created_at"]).strftime("%Y-%m-%d %H:%M"),
            row["category"],
            row["status"],
            vehicles,
            int(row.get("witnesses") or 0),
            row["lat"],
            row["lng"],
            row.get("accuracy_m") if row.get("accuracy_m") is not None else "",
            bearing if bearing is not None else "",
            row.get("location_label") or "",
            snap.get("segment_id") if snap.get("matched") else "",
            snap.get("oneway") if snap.get("matched") else "",
            snap.get("snap_distance_m") if snap.get("matched") else "",
            vector.get("vector_status") if vector else "",
            row.get("method") or "rule_based",
            row.get("input_channel") or "typed",
            bool(row["is_sample"]),
            row["description"],
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="wrongway-export.csv"'},
    )


@router.get("/stream")
async def live_updates() -> StreamingResponse:
    """Server-Sent Events feed so connected dashboards update in real time."""
    if os.environ.get("VERCEL"):
        async def serverless_notice():
            yield 'event: mode\ndata: {"mode":"serverless"}\n\n'
        return StreamingResponse(
            serverless_notice(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    return StreamingResponse(
        live_stream.subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/qr.svg")
def report_qr_svg(request: Request, url: str | None = Query(default=None)) -> Response:
    """Render a pure-Python SVG QR code pointing to this deployment's `/report` page."""
    base = str(request.base_url).rstrip("/")
    target = f"{base}/report"
    candidate = (url or "").strip()
    if candidate and len(candidate) <= 300:
        parsed = urlparse(candidate)
        if parsed.scheme in {"http", "https"} and parsed.netloc == request.url.netloc:
            target = candidate
    qr = segno.make(target, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=6, border=2, dark="#191c1f", light="#f7f5f1")
    return Response(
        content=buf.getvalue(),
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store"},
    )
