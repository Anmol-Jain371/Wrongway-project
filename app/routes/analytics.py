"""Dashboard analytics: counts, hotspots and time distribution."""

from __future__ import annotations

from fastapi import APIRouter

from ..database import db
from ..services.hotspot import build_hotspots
from ..services.timeutil import BANDS, band_counts, parse_iso

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

EPS_METRES = 150.0
MIN_SAMPLES = 2


def _all_rows(conn) -> list[dict]:
    return [dict(row) for row in conn.execute("SELECT * FROM reports ORDER BY created_at").fetchall()]


@router.get("/summary")
def summary() -> dict:
    with db() as conn:
        rows = _all_rows(conn)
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
def hotspots(eps_m: float = EPS_METRES, min_samples: int = MIN_SAMPLES) -> dict:
    with db() as conn:
        rows = _all_rows(conn)
    clusters = build_hotspots(rows, eps_m=max(25.0, min(eps_m, 2000.0)),
                              min_samples=max(2, min(min_samples, 10)))
    return {
        "count": len(clusters),
        "eps_m": eps_m,
        "min_samples": min_samples,
        "hotspots": clusters,
        "note": "Hotspots need at least two citizen reports within the radius; "
                "a single report is never shown as an area-level problem.",
    }


@router.get("/by-hour")
def by_hour() -> dict:
    with db() as conn:
        rows = _all_rows(conn)
    hours = [0] * 24
    for row in rows:
        hours[parse_iso(row["created_at"]).hour] += 1
    return {
        "total": len(rows),
        "hours": [{"hour": hour, "count": hours[hour]} for hour in range(24)],
        "bands": [{"band": name, "from": start, "to": end,
                   "count": band_counts([parse_iso(row["created_at"]).hour for row in rows])[name]}
                  for name, start, end in BANDS],
    }
