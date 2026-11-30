"""Uncertainty-aware matching, independent witnesses and reporting-zone time.

These tests exist because of three defects found in review:

* corroboration ignored the incident category, so a parking report could
  "confirm" a wrong-way report;
* identical wording counted as an independent second witness;
* every hour-of-day judgement was made in UTC, which moved Indian evening
  reports into the afternoon band (and out of step with the browser).
"""

from datetime import datetime, timedelta, timezone

from app.database import db
from app.routes.reports import _insert
from app.services.duplicate import (
    ACCURACY_CAP_M,
    ACCURACY_FLOOR_M,
    find_corroborating,
    find_duplicate,
    match_confidence,
    uncertainty_radius,
)
from app.services.timeutil import band_of_iso, hour_of_iso

BASE_LAT = 12.9172
BASE_LNG = 77.6229
TEXT = "Two bikes coming from the wrong side near the main junction."
NOW = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)


def _row(client, **overrides):
    data = dict(
        public_id="WW-TEST-0001",
        created_at=NOW.isoformat(timespec="seconds"),
        description=TEXT,
        language="en-IN",
        category="wrong_way",
        vehicles=["two_wheeler"],
        lat=BASE_LAT,
        lng=BASE_LNG,
        accuracy_m=10.0,
        location_source="gps",
        location_label="Main junction",
        status="unverified",
        duplicate_of=None,
    )
    data.update(overrides)
    with db() as conn:
        _insert(conn, **data)
    return data


def test_uncertainty_radius_is_bounded():
    assert uncertainty_radius(None) == ACCURACY_FLOOR_M
    assert uncertainty_radius(3.0) == ACCURACY_FLOOR_M
    assert uncertainty_radius(120.0) == 120.0
    assert uncertainty_radius(99_999.0) == ACCURACY_CAP_M


def test_corroboration_requires_the_same_category(client):
    _row(client)
    later = (NOW + timedelta(minutes=20)).isoformat(timespec="seconds")

    with db() as conn:
        wrong_category = find_corroborating(
            conn, BASE_LAT, BASE_LNG, later,
            category="wrong_side_parking",
            description="Cars parked across the footpath outside the bakery.",
        )
        same_category = find_corroborating(
            conn, BASE_LAT, BASE_LNG, later,
            category="wrong_way",
            description="A scooter came straight at us on the one-way stretch.",
        )

    assert wrong_category == []
    assert len(same_category) == 1
    assert same_category[0]["public_id"] == "WW-TEST-0001"


def test_identical_text_is_not_an_independent_witness(client):
    _row(client)
    later = (NOW + timedelta(minutes=20)).isoformat(timespec="seconds")

    with db() as conn:
        assert find_corroborating(
            conn, BASE_LAT, BASE_LNG, later, category="wrong_way", description=TEXT,
        ) == []
        assert len(find_corroborating(
            conn, BASE_LAT, BASE_LNG, later, category="wrong_way",
            description="A bus reversed out of the wrong lane at the same signal.",
        )) == 1


def test_imprecise_fixes_earn_less_confidence(client):
    _row(client)
    later = (NOW + timedelta(minutes=30)).isoformat(timespec="seconds")

    with db() as conn:
        precise = find_corroborating(
            conn, BASE_LAT + 0.001, BASE_LNG, later,
            category="wrong_way", description="Another angle on the same junction.",
            accuracy_m=10.0,
        )
        sloppy = find_corroborating(
            conn, BASE_LAT + 0.001, BASE_LNG, later,
            category="wrong_way", description="Another angle on the same junction.",
            accuracy_m=180.0,
        )

    assert len(precise) == 1 and len(sloppy) == 1
    assert precise[0]["confidence"] > sloppy[0]["confidence"]


def test_match_confidence_never_exceeds_one():
    assert match_confidence(0.0, 150.0, 15.0, 15.0) == 1.0
    assert match_confidence(500.0, 150.0, 15.0, 15.0) == 0.0


def test_reported_accuracy_widens_the_duplicate_window(client):
    _row(client)
    later = (NOW + timedelta(minutes=15)).isoformat(timespec="seconds")
    # ~390 m north of the stored report: outside the fixed 300 m window.
    displaced = BASE_LAT + 0.0035

    with db() as conn:
        tight = find_duplicate(
            conn, "wrong_way", displaced, BASE_LNG, later,
            "Two bikes from the wrong side at the same signal.", accuracy_m=10.0,
        )
        loose = find_duplicate(
            conn, "wrong_way", displaced, BASE_LNG, later,
            "Two bikes from the wrong side at the same signal.", accuracy_m=200.0,
        )

    assert tight is None
    assert loose is not None
    assert loose["tolerance_m"] > 300.0
    assert loose["confidence"] < 0.6


def test_a_far_report_is_never_a_duplicate(client):
    _row(client)
    later = (NOW + timedelta(minutes=15)).isoformat(timespec="seconds")
    with db() as conn:
        assert find_duplicate(
            conn, "wrong_way", BASE_LAT + 0.02, BASE_LNG, later, TEXT, accuracy_m=200.0,
        ) is None


def test_bands_use_india_time_not_utc():
    # 15:30 UTC is 21:00 in India: an evening report, not an afternoon one.
    assert hour_of_iso("2026-11-29T15:30:00+00:00") == 21
    assert band_of_iso("2026-11-29T15:30:00+00:00") == "night"
    # 23:00 UTC is 04:30 IST: still night, but on the next local day.
    assert band_of_iso("2026-11-29T23:00:00+00:00") == "night"
    # 03:00 UTC is 08:30 IST: the morning band.
    assert band_of_iso("2026-11-30T03:00:00+00:00") == "morning"


def test_map_payload_carries_the_reporting_zone_hour(client, report_payload):
    created = client.post("/api/reports", json=report_payload).json()
    payload = client.get("/api/analytics/map").json()

    assert payload["reports"][0]["hour"] == hour_of_iso(created["created_at"])
    assert payload["reports"][0]["hour"] != datetime.fromisoformat(
        created["created_at"]
    ).hour  # UTC and IST differ; the API must send the local one.
