"""Tests for road topology, GeoJSON/CSV exports, rate limits, and regression fixes."""

import asyncio
import csv
import io

from app.database import db
from app.services import live_stream, road_topology, tokens
from app.services.extract import extract, extract_vehicles
from app.services.forecast import build_forecast


def test_forecast_uses_ist_reporting_zone():
    # 16:30 UTC == 22:00 IST (night in Bengaluru, afternoon in UTC).
    rows = [
        {
            "public_id": "WW-IST-1",
            "location_label": "Hebbal flyover",
            "category": "wrong_way",
            "lat": 13.0358,
            "lng": 77.5970,
            "created_at": "2026-11-29T16:30:00+00:00",
            "witnesses": 0,
        }
    ]
    payload = build_forecast(rows, now_hour=21)
    assert payload["timezone"] == "UTC+05:30"
    assert payload["corridors"][0]["peak_hour"] == 22


def test_civic_brief_uses_reporting_zone_timestamps(client, report_payload):
    created = client.post(
        "/api/reports",
        json=dict(report_payload, location_label="Silk Board junction", lat=12.9172, lng=77.6229),
    ).json()
    brief = client.get("/api/analytics/brief", params={"label": "Silk Board junction"}).json()
    assert brief["timezone"] == "UTC+05:30"
    assert "UTC+05:30" in brief["text"]
    assert created["public_id"] in brief["text"]


def test_kannada_auto_stand_is_stripped_as_landmark():
    text = "ಆಟೋ ಸ್ಟ್ಯಾಂಡ್ ಹತ್ತಿರ ಕಾರ್ ತಪ್ಪು ದಿಕ್ಕಿನಲ್ಲಿ ಬರುತ್ತಿದೆ"
    vehicles = extract_vehicles(text)
    assert vehicles == ["car"]


def test_explicit_cleared_location_label_is_respected(client, report_payload):
    # Explicit null means the user intentionally cleared the extracted location.
    cleared = client.post(
        "/api/reports",
        json=dict(report_payload, location_label=None, lat=12.90, lng=77.50),
    )
    assert cleared.status_code == 201
    assert cleared.json()["location_label"] is None

    # Omitting location_label allows extraction / topology snapping to fill it.
    extracted = client.post("/api/reports", json=report_payload)
    assert extracted.status_code == 201
    assert extracted.json()["location_label"] == "main junction"


def test_device_minting_is_rate_limited(client, monkeypatch):
    monkeypatch.setattr(tokens, "ISSUE_LIMIT", 5)
    statuses = [client.post("/api/devices").status_code for _ in range(6)]
    assert statuses[:-1] == [201] * 5
    assert statuses[-1] == 429

    # Different X-Forwarded-For IP has its own independent bucket.
    other_ip = client.post("/api/devices", headers={"X-Forwarded-For": "203.0.113.9"})
    assert other_ip.status_code == 201


def test_snap_to_road_matches_silk_board_and_discounts_imprecise_gps():
    tight = road_topology.snap_to_road(12.9173, 77.6230, accuracy_m=10.0)
    sloppy = road_topology.snap_to_road(12.9173, 77.6230, accuracy_m=150.0)
    assert tight["matched"] is True
    assert tight["segment_id"] == "BLR-SILK-WB"
    assert tight["oneway"] is True
    assert tight["snap_confidence"] > sloppy["snap_confidence"]


def test_heading_delta_detects_opposing_oneway_vector():
    # Silk Board westbound flows ~258 deg; ~78 deg is head-on wrong-way.
    opposing = road_topology.snap_to_road(
        12.9173, 77.6230, accuracy_m=10.0, observed_bearing_deg=78.0,
    )
    aligned = road_topology.snap_to_road(
        12.9173, 77.6230, accuracy_m=10.0, observed_bearing_deg=258.0,
    )
    assert opposing["vector"]["vector_status"] == "opposing_oneway"
    assert opposing["vector"]["opposing_oneway"] is True
    assert opposing["vector"]["heading_delta_deg"] >= 135.0
    assert aligned["vector"]["vector_status"] == "aligned_with_flow"
    assert aligned["vector"]["opposing_oneway"] is False


def test_two_way_corridor_does_not_flag_opposing_oneway():
    snap = road_topology.snap_to_road(
        12.9750, 77.6411, accuracy_m=12.0, observed_bearing_deg=180.0,
    )
    assert snap["matched"] is True
    assert snap["oneway"] is False
    assert snap["vector"]["vector_status"] == "two_way_corridor"
    assert snap["vector"]["opposing_oneway"] is False


def test_unlabelled_pin_auto_assigns_corridor_from_topology(client):
    response = client.post(
        "/api/reports",
        json={
            "description": "Bike coming wrong way fast.",
            "language": "en-IN",
            "lat": 12.9569,
            "lng": 77.7011,
            "accuracy_m": 15.0,
            "location_source": "gps",
            "observed_bearing_deg": 0.0,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["location_label"] == "Marathahalli bridge"
    assert body["road_match"]["matched"] is True
    assert body["road_match"]["segment_id"] == "BLR-MRTH-SB"
    assert body["road_match"]["vector"]["opposing_oneway"] is True


def test_topology_endpoints_and_geojson_csv_exports(client, report_payload):
    client.post("/api/reports", json=dict(report_payload, lat=12.9172, lng=77.6229))
    client.post(
        "/api/reports",
        json=dict(
            report_payload,
            description="A scooter came head-on down the Silk Board ramp.",
            lat=12.9174,
            lng=77.6231,
        ),
    )

    topo = client.get("/api/analytics/topology").json()
    assert topo["count"] >= 10
    assert topo["oneway_segments"] >= 9

    check = client.get(
        "/api/analytics/topology/check",
        params={"lat": 12.9172, "lng": 77.6229, "bearing_deg": 80.0},
    ).json()
    assert check["matched"] is True
    assert check["vector"]["opposing_oneway"] is True

    geo_resp = client.get("/api/analytics/export.geojson")
    assert geo_resp.status_code == 200
    assert "application/geo+json" in geo_resp.headers["content-type"]
    geo = geo_resp.json()
    assert geo["type"] == "FeatureCollection"
    assert geo["metadata"]["evidence_verified"] is True
    feature_types = {f["properties"]["feature_type"] for f in geo["features"]}
    assert "report" in feature_types
    assert "hotspot" in feature_types

    csv_resp = client.get("/api/analytics/export.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    rows = list(csv.reader(io.StringIO(csv_resp.text)))
    assert len(rows) == 3  # header + 2 reports
    assert rows[0][0] == "public_id"
    assert "BLR-SILK-WB" in rows[1]


def test_observed_bearing_persists_in_db_map_and_breaks_chain_if_tampered(client, report_payload):
    created = client.post(
        "/api/reports",
        json=dict(report_payload, lat=12.9173, lng=77.6230, observed_bearing_deg=78.0),
    ).json()
    pid = created["public_id"]

    fetched = client.get(f"/api/reports/{pid}").json()
    assert fetched["observed_bearing_deg"] == 78.0
    assert fetched["road_match"]["vector"]["opposing_oneway"] is True

    map_payload = client.get("/api/analytics/map").json()
    rep = map_payload["reports"][0]
    assert rep["observed_bearing_deg"] == 78.0
    assert rep["vector_opposing"] is True
    assert rep["vector_status"] == "opposing_oneway"

    geo = client.get("/api/analytics/export.geojson").json()
    props = [f["properties"] for f in geo["features"] if f["properties"]["feature_type"] == "report"][0]
    assert props["observed_bearing_deg"] == 78.0
    assert props["vector_status"] == "opposing_oneway"

    assert client.get("/api/evidence/chain").json()["verified"] is True
    with db() as conn:
        conn.execute(
            "UPDATE reports SET observed_bearing_deg = 258.0 WHERE public_id = ?",
            (pid,),
        )
    broken = client.get("/api/evidence/chain").json()
    assert broken["verified"] is False
    assert broken["broken"]["ref"] == pid


def test_seed_reset_keeps_evidence_chain_verified(client):
    from app.seed import seed

    assert seed(reset=True) == 20
    chain = client.get("/api/evidence/chain").json()
    assert chain["verified"] is True
    assert chain["entries"] == 20


def test_electronic_city_hosur_road_and_kengeri_snap():
    ecity = road_topology.snap_to_road(12.8525, 77.6676, accuracy_m=10.0)
    assert ecity["matched"] is True
    assert ecity["segment_id"] == "BLR-ECITY-HOSUR-SB"
    assert ecity["oneway"] is True

    neeladri = road_topology.snap_to_road(12.8414, 77.6485, accuracy_m=10.0)
    assert neeladri["matched"] is True
    assert neeladri["segment_id"] == "BLR-ECITY-NEEL-EB"
    assert neeladri["oneway"] is False

    kengeri = road_topology.snap_to_road(12.9230, 77.4843, accuracy_m=10.0)
    assert kengeri["matched"] is True
    assert kengeri["segment_id"] == "BLR-KENG-EB"
    assert kengeri["oneway"] is True


def test_code_mixed_kanglish_and_hinglish_extraction():
    ka = extract("Silk Board hatira two bikes wrong side barthide", "kn-IN")
    assert ka["category"] == "wrong_way"
    assert "two_wheeler" in ka["vehicles"]
    assert ka["location_label"] == "Silk Board"

    hi = extract("Marathahalli bridge ke paas activa ulta aa raha", "hi-IN")
    assert hi["category"] == "wrong_way"
    assert "two_wheeler" in hi["vehicles"]
    assert hi["location_label"] == "Marathahalli bridge"

    bus = extract("Bellandur ORR hatira bmtc wrong lane", "en-IN")
    assert bus["category"] == "wrong_way"
    assert "bus" in bus["vehicles"]
    assert bus["location_label"] == "Bellandur ORR"


def test_live_stream_broadcasts_updates():
    async def run_check():
        agen = live_stream.subscribe(ping_seconds=1.0)
        first = await agen.__anext__()
        assert first.startswith(": connected")
        live_stream.publish("report_created", public_id="WW-LIVE-1")
        chunk = await agen.__anext__()
        assert "event: update" in chunk
        assert "WW-LIVE-1" in chunk
        await agen.aclose()

    asyncio.run(run_check())


def test_pwa_manifest_and_icon_served(client):
    manifest = client.get("/static/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.json()["short_name"] == "WRONGWAY"
    assert manifest.json()["display"] == "standalone"

    icon = client.get("/static/img/icon.svg")
    assert icon.status_code == 200
    assert "svg" in icon.headers["content-type"]



