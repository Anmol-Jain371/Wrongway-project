"""Likely-duplicate detection.

A match is flagged for review, never merged or dropped: two people can
legitimately witness different incidents 200 m apart. Callers store the flag
alongside the new report and keep the row.
"""

from __future__ import annotations

import difflib

from .hotspot import haversine_m
from .timeutil import parse_iso

MAX_DISTANCE_M = 300.0
MAX_TIME_DIFF_S = 60 * 60
MIN_SIMILARITY = 0.5
CORROBORATION_DISTANCE_M = 150.0
CORROBORATION_WINDOW_S = 3 * 60 * 60


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower().strip(), b.lower().strip()).ratio()


def find_duplicate(conn, category: str, lat: float, lng: float, created_at: str,
                   description: str, exclude_public_id: str | None = None) -> dict | None:
    """Return the closest matching existing report, or None."""
    reference = parse_iso(created_at)
    best: tuple[float, dict] | None = None
    rows = conn.execute("SELECT * FROM reports").fetchall()
    for row in rows:
        if exclude_public_id and row["public_id"] == exclude_public_id:
            continue
        if row["category"] != category:
            continue
        distance = haversine_m(lat, lng, row["lat"], row["lng"])
        if distance > MAX_DISTANCE_M:
            continue
        seconds = abs((reference - parse_iso(row["created_at"])).total_seconds())
        if seconds > MAX_TIME_DIFF_S:
            continue
        score = similarity(description, row["description"])
        if score < MIN_SIMILARITY:
            continue
        if best is None or distance < best[0]:
            best = (distance, {"row": dict(row), "distance_m": round(distance, 1), "similarity": round(score, 2)})
    return best[1] if best else None


def find_corroborating(conn, lat: float, lng: float, created_at: str,
                       exclude_public_id: str | None = None) -> list[dict]:
    """Independent reports close in space and time that corroborate each other."""
    reference = parse_iso(created_at)
    matches = []
    for row in conn.execute("SELECT * FROM reports").fetchall():
        if exclude_public_id and row["public_id"] == exclude_public_id:
            continue
        distance = haversine_m(lat, lng, row["lat"], row["lng"])
        if distance > CORROBORATION_DISTANCE_M:
            continue
        seconds = abs((reference - parse_iso(row["created_at"])).total_seconds())
        if seconds > CORROBORATION_WINDOW_S:
            continue
        matches.append(dict(row))
    return matches
