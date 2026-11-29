"""Dashboard analytics: counts, hotspots, corridors, clock, forecast and brief."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query

from ..database import db
from ..services.corridor import build_corridors, normalise_label
from ..services.forecast import build_forecast
from ..services.hotspot import build_hotspots
from ..services.timeutil import BANDS, band_counts, parse_iso

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

EPS_METRES = 150.0
MIN_SAMPLES = 2


def _all_rows(conn) -> list[dict]:
    return [dict(row) for row in conn.execute("SELECT * FROM reports ORDER BY created_at").fetchall()]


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


def _rows_with_voters(conn) -> tuple[list[dict], dict[str, float]]:
    rows = _all_rows(conn)
    votes = _votes_by_report(conn)
    for row in rows:
        row["witness_voters"] = votes.get(row["public_id"], [])
    return rows, _voter_trust(conn)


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


@router.get("/corridors")
def corridors(limit: int = Query(default=5, ge=1, le=20)) -> dict:
    """Ranked named stretches: the same reports, read as roads not dots."""
    with db() as conn:
        rows, trust = _rows_with_voters(conn)
    ranked = build_corridors(rows, limit=limit, voter_trust=trust)
    return {
        "count": len(ranked),
        "corridors": ranked,
        "method": "count*10 + witness_trust*6 + night_share*8 + recency_bonus",
        "note": "Grouped from the free-text location label each citizen typed. "
                "Witnesses are weighted by track record: a first confirmation counts "
                "0.5, a third or later 1.0. Reports without a label are not ranked.",
    }


@router.get("/forecast")
def forecast(horizon: int = Query(default=3, ge=1, le=6)) -> dict:
    """What the next hours look like, from the time-of-day pattern so far."""
    with db() as conn:
        rows, trust = _rows_with_voters(conn)
    return build_forecast(rows, horizon=horizon, voter_trust=trust)


@router.get("/brief")
def civic_brief(label: str = Query(min_length=2, max_length=120)) -> dict:
    """A copy-ready civic complaint for one corridor, with every number sourced."""
    with db() as conn:
        rows, trust = _rows_with_voters(conn)

    key = normalise_label(label)
    members = [row for row in rows if normalise_label(row.get("location_label")) == key]
    if not members:
        raise HTTPException(status_code=404, detail="no reports for that place")

    ranked = build_corridors(rows, limit=200, voter_trust=trust)
    corridor = next((item for item in ranked if item["key"] == key), None)
    if corridor is None:
        raise HTTPException(status_code=404, detail="no reports for that place")

    night = [row for row in members if parse_iso(row["created_at"]).hour in
             list(range(20, 24)) + list(range(0, 6))]
    hours = [parse_iso(row["created_at"]).hour for row in members]
    best_start, best_total = 0, -1
    for start in range(24):
        total = sum(1 for hour in hours if (hour - start) % 24 < 3)
        if total > best_total:
            best_start, best_total = start, total
    window = f"{best_start:02d}:00–{(best_start + 2) % 24:02d}:59"

    prepared = datetime.now(timezone.utc).astimezone().strftime("%d %b %Y, %H:%M %Z")
    facts = [
        f"{corridor['count']} report(s) on this stretch, "
        f"{corridor['witnesses']} confirmed by a second witness",
        f"Most common problem: {corridor['top_category'].replace('_', ' ')}",
        f"Busiest window: {window}",
        f"{len(night)} of {len(members)} reports happened at night",
        f"Last report: {corridor['last_seen'][:16].replace('T', ' ')} UTC",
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
            "when": row["created_at"][:16].replace("T", " "),
            "category": row["category"].replace("_", " "),
            "status": row["status"],
        }
        for row in sorted(members, key=lambda item: item["created_at"], reverse=True)
    ]

    lines = [
        f"WRONGWAY civic brief — {corridor['label']}",
        f"Prepared {prepared} from crowd reports. Not an official record.",
        "",
        "What citizens reported",
        f"- {corridor['count']} report(s) on this stretch, "
        f"{corridor['witnesses']} confirmed by a second witness",
        f"- Most common problem: {corridor['top_category'].replace('_', ' ')}",
        f"- Busiest window: {window}",
        f"- {len(night)} of {len(members)} reports happened at night",
        f"- Last report: {corridor['last_seen'][:16].replace('T', ' ')} UTC",
        "",
        f"Risk score {corridor['risk_score']} = {corridor['count']} reports x10 + "
        f"{corridor['witness_trust']} weighted witnesses x6 + "
        f"{round(corridor['night_share'] * 100)}% night x8 + recency",
        "",
        "Reports",
    ]
    for row in sorted(members, key=lambda item: item["created_at"], reverse=True):
        lines.append(
            f"- {row['public_id']} · {row['created_at'][:16].replace('T', ' ')} UTC · "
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
        "facts": facts,
        "score_line": score_line,
        "action": action,
        "window": window,
        "reports": report_rows,
        "text": "\n".join(lines),
    }


@router.get("/clock")
def clock() -> dict:
    """24-hour risk clock with the busiest three-hour window."""
    with db() as conn:
        rows = _all_rows(conn)
    hours = [0] * 24
    for row in rows:
        hours[parse_iso(row["created_at"]).hour] += 1

    best_start, best_total = 0, -1
    for start in range(24):
        window = sum(hours[(start + offset) % 24] for offset in range(3))
        if window > best_total:
            best_start, best_total = start, window

    return {
        "total": len(rows),
        "hours": [{"hour": hour, "count": hours[hour]} for hour in range(24)],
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
