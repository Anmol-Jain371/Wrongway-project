"""Likely-duplicate detection and independent corroboration.

Three rules keep this honest:

1. **Never merge or delete.** A match is a flag for review; both rows stay.
2. **Uncertainty is part of the distance.** A fix reported as ±180 m cannot
   support the same claim as one reported as ±8 m, so the positional tolerance
   grows with the reported accuracy (half of the combined radius) — and the
   match carries a confidence value instead of a bare true/false.
3. **A repeat is not a witness.** Corroboration requires the same incident
   category and *different* wording. Identical text is the same person (or a
   copy), so it must not be counted as an independent second sighting.

The accuracy floor (15 m) and cap (200 m) are printed parameters: unknown
accuracy is treated as ordinary urban GPS, and a wildly inaccurate fix can only
widen the search so far.
"""

from __future__ import annotations

import difflib
import math

from .hotspot import haversine_m
from .timeutil import parse_iso

MAX_DISTANCE_M = 300.0
MAX_TIME_DIFF_S = 60 * 60
MIN_SIMILARITY = 0.5

CORROBORATION_DISTANCE_M = 150.0
CORROBORATION_WINDOW_S = 3 * 60 * 60
# Above this text similarity two reports are the same wording, not two witnesses.
INDEPENDENT_TEXT_SIMILARITY = 0.8

ACCURACY_FLOOR_M = 15.0
ACCURACY_CAP_M = 200.0

_METRES_PER_DEGREE = 111_320.0


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower().strip(), b.lower().strip()).ratio()


def uncertainty_radius(accuracy_m: float | None) -> float:
    """How much slack a reported GPS accuracy buys, in metres."""
    if accuracy_m is None:
        return ACCURACY_FLOOR_M
    return max(ACCURACY_FLOOR_M, min(float(accuracy_m), ACCURACY_CAP_M))


def positional_tolerance(base_m: float, radius_a: float, radius_b: float) -> float:
    """Base threshold plus half of the combined uncertainty."""
    return base_m + (radius_a + radius_b) / 2.0


def spatial_confidence(distance_m: float, tolerance_m: float) -> float:
    """1.0 at the same point, 0.0 at the edge of the tolerance."""
    if tolerance_m <= 0:
        return 0.0
    return round(max(0.0, min(1.0, 1.0 - distance_m / tolerance_m)), 3)


def match_confidence(distance_m: float, tolerance_m: float,
                     radius_a: float, radius_b: float) -> float:
    """Positional agreement, discounted by how imprecise the fixes were.

    A wider tolerance would otherwise reward a sloppy fix with more confidence,
    which is backwards: two ±200 m pins say much less than two ±10 m pins even
    when they happen to land closer together.
    """
    spatial = spatial_confidence(distance_m, tolerance_m)
    precision = min(1.0, (2 * ACCURACY_FLOOR_M) / (radius_a + radius_b))
    return round(spatial * precision, 3)


def candidate_rows(conn, lat: float, lng: float, radius_m: float) -> list:
    """Rows inside a bounding box, so a match never scans the whole table."""
    dlat = radius_m / _METRES_PER_DEGREE
    cos_lat = max(0.01, math.cos(math.radians(lat)))
    dlng = radius_m / (_METRES_PER_DEGREE * cos_lat)
    return conn.execute(
        "SELECT * FROM reports WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?",
        (lat - dlat, lat + dlat, lng - dlng, lng + dlng),
    ).fetchall()


def find_duplicate(conn, category: str, lat: float, lng: float, created_at: str,
                   description: str, accuracy_m: float | None = None,
                   exclude_public_id: str | None = None) -> dict | None:
    """Return the closest likely repeat of this report, or None."""
    reference = parse_iso(created_at)
    radius_new = uncertainty_radius(accuracy_m)
    best: tuple[float, dict] | None = None

    for row in candidate_rows(conn, lat, lng, MAX_DISTANCE_M + ACCURACY_CAP_M):
        if exclude_public_id and row["public_id"] == exclude_public_id:
            continue
        if row["category"] != category:
            continue
        distance = haversine_m(lat, lng, row["lat"], row["lng"])
        tolerance = positional_tolerance(
            MAX_DISTANCE_M, radius_new, uncertainty_radius(row["accuracy_m"])
        )
        if distance > tolerance:
            continue
        seconds = abs((reference - parse_iso(row["created_at"])).total_seconds())
        if seconds > MAX_TIME_DIFF_S:
            continue
        score = similarity(description, row["description"])
        if score < MIN_SIMILARITY:
            continue
        if best is None or distance < best[0]:
            best = (distance, {
                "row": dict(row),
                "distance_m": round(distance, 1),
                "tolerance_m": round(tolerance, 1),
                "similarity": round(score, 2),
                "confidence": round(
                    match_confidence(
                        distance, tolerance, radius_new,
                        uncertainty_radius(row["accuracy_m"]),
                    ) * score, 3
                ),
            })
    return best[1] if best else None


def find_corroborating(conn, lat: float, lng: float, created_at: str,
                       category: str | None = None,
                       description: str | None = None,
                       accuracy_m: float | None = None,
                       exclude_public_id: str | None = None) -> list[dict]:
    """Independent reports close in space and time that corroborate this one.

    Same category is required when a category is supplied: a parking report
    cannot confirm a wrong-way incident. Text that is all but identical is
    rejected as a repeat of one voice rather than a second witness.
    """
    reference = parse_iso(created_at)
    radius_new = uncertainty_radius(accuracy_m)
    matches: list[dict] = []

    for row in candidate_rows(conn, lat, lng, CORROBORATION_DISTANCE_M + ACCURACY_CAP_M):
        if exclude_public_id and row["public_id"] == exclude_public_id:
            continue
        if category is not None and row["category"] != category:
            continue
        distance = haversine_m(lat, lng, row["lat"], row["lng"])
        tolerance = positional_tolerance(
            CORROBORATION_DISTANCE_M, radius_new, uncertainty_radius(row["accuracy_m"])
        )
        if distance > tolerance:
            continue
        seconds = abs((reference - parse_iso(row["created_at"])).total_seconds())
        if seconds > CORROBORATION_WINDOW_S:
            continue
        if description is not None:
            if similarity(description, row["description"]) >= INDEPENDENT_TEXT_SIMILARITY:
                continue
        record = dict(row)
        record["distance_m"] = round(distance, 1)
        record["tolerance_m"] = round(tolerance, 1)
        record["confidence"] = match_confidence(
            distance, tolerance, radius_new, uncertainty_radius(row["accuracy_m"])
        )
        matches.append(record)

    matches.sort(key=lambda item: item["confidence"], reverse=True)
    return matches
