"""Clustering, duplicate detection and hotspot aggregation."""

from datetime import datetime, timedelta, timezone

from app.services.duplicate import find_duplicate
from app.services.hotspot import build_hotspots, dbscan, haversine_m
from app.database import db
from app.routes.reports import _insert


def _row(lat, lng, category="wrong_way", created_at=None, description="two bikes wrong side", public_id=None):
    return {
        "public_id": public_id or f"T-{lat}-{lng}",
        "created_at": created_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "category": category,
        "lat": lat,
        "lng": lng,
        "description": description,
        "status": "unverified",
        "is_sample": 0,
    }


def test_haversine_known_distance():
    # 0.001 degrees of latitude is about 111 m at any longitude.
    distance = haversine_m(12.9716, 77.5946, 12.9726, 77.5946)
    assert 105 < distance < 118


def test_two_close_points_form_one_cluster():
    clusters = dbscan([(12.9172, 77.6229), (12.9176, 77.6232)], eps_m=150, min_samples=2)
    assert len(clusters) == 1
    assert sorted(clusters[0]) == [0, 1]


def test_distant_points_do_not_cluster():
    assert dbscan([(12.9172, 77.6229), (12.9569, 77.7011)], eps_m=150, min_samples=2) == []


def test_single_report_is_never_a_hotspot():
    assert build_hotspots([_row(12.9172, 77.6229)]) == []


def test_hotspot_summary_fields():
    rows = [_row(12.9172, 77.6229), _row(12.9175, 77.6234)]
    hotspots = build_hotspots(rows)
    assert len(hotspots) == 1
    spot = hotspots[0]
    assert spot["count"] == 2
    assert spot["corroborated"] is True
    assert spot["peak_band"] in {"morning", "afternoon", "evening", "night"}
    assert spot["radius_m"] >= 25


def test_hotspot_endpoint_needs_two_reports(client):
    payload = {
        "description": "Bike on the wrong side near the junction.",
        "language": "en-IN",
        "lat": 12.9172,
        "lng": 77.6229,
        "location_source": "gps",
    }
    client.post("/api/reports", json=payload)
    assert client.get("/api/analytics/hotspots").json()["count"] == 0

    second = dict(payload, lat=12.9176, lng=77.6234,
                  description="Scooter came from the wrong direction at the same junction.")
    client.post("/api/reports", json=second)
    body = client.get("/api/analytics/hotspots").json()
    assert body["count"] == 1
    assert body["hotspots"][0]["count"] == 2


def _insert_report(conn, lat, lng, category, description, created_at, public_id):
    _insert(
        conn,
        public_id=public_id,
        created_at=created_at,
        description=description,
        language="en-IN",
        category=category,
        vehicles=["two_wheeler"],
        lat=lat,
        lng=lng,
        accuracy_m=10.0,
        location_source="gps",
        location_label=None,
        status="unverified",
        duplicate_of=None,
    )


def test_duplicate_fires_for_close_similar_report(client):
    now = datetime.now(timezone.utc)
    with db() as conn:
        _insert_report(conn, 12.9172, 77.6229, "wrong_way",
                       "Two bikes coming from the wrong side", now.isoformat(timespec="seconds"), "WW-1")

    with db() as conn:
        match = find_duplicate(
            conn, "wrong_way", 12.9174, 77.6230,
            (now + timedelta(minutes=10)).isoformat(timespec="seconds"),
            "Two bikes coming from the wrong side",
        )
    assert match is not None
    assert match["row"]["public_id"] == "WW-1"
    assert match["distance_m"] < 50


def test_duplicate_ignores_different_category(client):
    now = datetime.now(timezone.utc)
    with db() as conn:
        _insert_report(conn, 12.9172, 77.6229, "wrong_way",
                       "Two bikes coming from the wrong side", now.isoformat(timespec="seconds"), "WW-1")

    with db() as conn:
        match = find_duplicate(
            conn, "signal_violation", 12.9174, 77.6230,
            (now + timedelta(minutes=5)).isoformat(timespec="seconds"),
            "Two bikes coming from the wrong side",
        )
    assert match is None


def test_duplicate_ignores_old_and_distant_reports(client):
    now = datetime.now(timezone.utc)
    with db() as conn:
        _insert_report(conn, 12.9172, 77.6229, "wrong_way",
                       "Two bikes coming from the wrong side", now.isoformat(timespec="seconds"), "WW-1")

    with db() as conn:
        too_late = find_duplicate(
            conn, "wrong_way", 12.9174, 77.6230,
            (now + timedelta(hours=3)).isoformat(timespec="seconds"),
            "Two bikes coming from the wrong side",
        )
        too_far = find_duplicate(
            conn, "wrong_way", 13.1000, 77.9000,
            (now + timedelta(minutes=5)).isoformat(timespec="seconds"),
            "Two bikes coming from the wrong side",
        )
    assert too_late is None
    assert too_far is None


def test_repeated_submission_is_flagged_and_kept(client):
    payload = {
        "description": "Two bikes coming from the wrong side near the main junction.",
        "language": "en-IN",
        "lat": 12.9172,
        "lng": 77.6229,
        "location_source": "gps",
    }
    first = client.post("/api/reports", json=payload).json()
    second = client.post("/api/reports", json=payload).json()

    assert first["status"] == "unverified"
    assert second["status"] == "possible_duplicate"
    assert second["duplicate_of"] == first["public_id"]
    assert second["duplicate_detail"]["public_id"] == first["public_id"]
    # Still stored: nothing is silently discarded.
    assert client.get(f"/api/reports/{second['public_id']}").status_code == 200


def test_second_report_corroborates_the_first(client):
    base = {
        "description": "Truck parked on the wrong side blocking the lane near the flyover.",
        "language": "en-IN",
        "lat": 13.0358,
        "lng": 77.5970,
        "location_source": "gps",
    }
    first = client.post("/api/reports", json=base).json()
    # A different witness in a different language: independent text, not a duplicate.
    second = client.post(
        "/api/reports",
        json=dict(
            base,
            lat=13.0362,
            lng=77.5975,
            language="kn-IN",
            description="ಟ್ರಕ್ ಎದುರು ದಿಕ್ಕಿನಲ್ಲಿ ನಿಂತಿತು ಮತ್ತು ಪೂರ್ತಿ ಲೇನ್ ಬ್ಲಾಕ್ ಆಯಿತು.",
        ),
    ).json()

    assert second["status"] == "corroborated"
    assert client.get(f"/api/reports/{first['public_id']}").json()["status"] == "corroborated"
