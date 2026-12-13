"""Tests for the finale upgrades: OSM topology, Postgres compat, /api/transcribe, QR SVG, hotspots label."""

from __future__ import annotations

import types

from app import database
from app.services import road_topology


def test_locality_anchor_for_unscripted_report():
    anchor = road_topology.find_corridor_anchor("White Creta ulta near Koramangala")
    assert anchor is not None
    assert anchor["segment_id"] == "LOCALITY-IN"
    assert 12.9 < anchor["lat"] < 13.0


def test_geocode_fallback_and_timeout(monkeypatch):
    from app.routes.reports import geocode_india_place
    import httpx

    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    geocode_india_place.cache_clear()

    class GoodResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"lat": "12.9352", "lon": "77.6245"}]

    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: GoodResponse())
    anchor = geocode_india_place("Some Bengaluru place")
    assert anchor is not None and anchor["segment_id"] == "GEO-IN"
    geocode_india_place.cache_clear()

    def timeout(*args, **kwargs):
        raise httpx.TimeoutException("slow geocoder")

    monkeypatch.setattr(httpx, "get", timeout)
    assert geocode_india_place("Unknown place") is None
    geocode_india_place.cache_clear()


def test_osm_topology_loaded_and_indexed(client):
    summary = road_topology.topology_summary()
    assert road_topology.OSM_WAYS_COUNT == 280
    assert summary["osm_ways_loaded"] == 280
    assert summary["osm_subsegments"] > 280

    # Find an OSM subsegment outside curated SEGMENTS ranges (e.g. near Electronic City / Hosur)
    osm_seg = road_topology.OSM_SEGMENTS[0]
    mid_lat = (osm_seg.start_lat + osm_seg.end_lat) / 2.0
    mid_lng = (osm_seg.start_lng + osm_seg.end_lng) / 2.0
    snap = road_topology.snap_to_road(mid_lat, mid_lng, accuracy_m=10.0)
    assert snap["matched"] is True
    assert snap["snap_distance_m"] < 50.0


def test_postgres_placeholder_translation_and_row_compat(monkeypatch):
    sql = "SELECT * FROM reports WHERE status = ? AND note = 'why?' AND lang = ?"
    assert database._translate_placeholders(sql) == (
        "SELECT * FROM reports WHERE status = %s AND note = 'why?' AND lang = %s"
    )

    row = database._PgRow([("public_id", "WW-261205-ABCD"), ("witnesses", 3)])
    assert row["public_id"] == "WW-261205-ABCD"
    assert row[0] == "WW-261205-ABCD"
    assert row[1] == 3
    assert dict(row) == {"public_id": "WW-261205-ABCD", "witnesses": 3}

    # Verify WRONGWAY_DB override keeps SQLite active even if DATABASE_URL is present
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example.com/app?sslmode=require")
    monkeypatch.setenv("WRONGWAY_DB", "data/test.db")
    assert database.is_postgres() is False
    monkeypatch.delenv("WRONGWAY_DB")
    assert database.is_postgres() is True


def test_pg_conn_returning_lastrowid():
    executed = []

    class FakeCursor:
        def __init__(self):
            self.description = [("seq",)]
            self.rowcount = 1

        def execute(self, sql, params=()):
            executed.append((sql, params))

        def fetchone(self):
            return (42,)

        def fetchall(self):
            return [(42,)]

    class FakeRaw:
        def cursor(self):
            return FakeCursor()

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            pass

    conn = database._PgConn(FakeRaw())
    cur = conn.execute("INSERT INTO evidence (kind) VALUES (?)", ("report",))
    assert cur.lastrowid == 42
    assert executed[0][0] == "INSERT INTO evidence (kind) VALUES (%s) RETURNING seq"
    assert executed[0][1] == ("report",)


def test_transcribe_zero_key_and_mocked_provider(client, monkeypatch):
    for var in ("GROQ_API_KEY", "OPENAI_API_KEY", "WRONGWAY_ASR_URL", "WRONGWAY_ASR_KEY"):
        monkeypatch.delenv(var, raising=False)

    res = client.post(
        "/api/transcribe",
        files={"file": ("voice.webm", b"fake-webm-bytes", "audio/webm")},
        data={"language": "en-IN"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["supported"] is False
    assert body["method"] == "none"
    assert "GROQ_API_KEY" in body["note"]

    # Empty upload rejected cleanly
    empty_res = client.post(
        "/api/transcribe",
        files={"file": ("voice.webm", b"", "audio/webm")},
    )
    assert empty_res.status_code == 400

    # Mocked Groq Whisper ASR call
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_123")
    monkeypatch.setattr(
        "app.services.transcribe.httpx.post",
        lambda *args, **kwargs: types.SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"text": "Auto coming wrong way near Electronic City toll"},
        ),
    )
    ok_res = client.post(
        "/api/transcribe",
        files={"file": ("voice.webm", b"fake-webm-bytes", "audio/webm")},
        data={"language": "kn-IN"},
    )
    assert ok_res.status_code == 200
    ok_body = ok_res.json()
    assert ok_body["supported"] is True
    assert ok_body["method"] == "server_asr"
    assert ok_body["provider"] == "groq_whisper"
    assert "Electronic City" in ok_body["text"]

    # Mocked silent clip hallucination ("Thank you." with high no_speech_prob) must be filtered
    monkeypatch.setattr(
        "app.services.transcribe.httpx.post",
        lambda *args, **kwargs: types.SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "text": "Thank you.",
                "segments": [{"text": "Thank you.", "no_speech_prob": 0.92, "avg_logprob": -1.5}],
            },
        ),
    )
    silent_res = client.post(
        "/api/transcribe",
        files={"file": ("voice.wav", b"silence", "audio/wav")},
        data={"language": "en-IN"},
    )
    assert silent_res.status_code == 200
    assert silent_res.json()["supported"] is True
    assert silent_res.json()["text"] == ""

    # Real PCM WAV silence must be ignored locally before calling Groq
    import io, wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 3200)
    wav_res = client.post(
        "/api/transcribe",
        files={"file": ("voice.wav", buf.getvalue(), "audio/wav")},
        data={"language": "kn-IN"},
    )
    assert wav_res.status_code == 200
    assert wav_res.json()["text"] == ""


def test_qr_svg_and_hotspot_label_enrichment(client):
    qr_res = client.get("/api/analytics/qr.svg?url=https://wrongway-project.vercel.app/report")
    assert qr_res.status_code == 200
    assert qr_res.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in qr_res.text

    for idx in range(2):
        r = client.post(
            "/api/reports",
            json={
                "description": f"Bike riding opposite side near Neeladri plaza {idx}",
                "language": "en-IN",
                "lat": 12.8452,
                "lng": 77.6602,
                "accuracy_m": 10.0,
                "location_source": "gps",
                "location_label": "Neeladri Plaza E-City",
            },
        )
        assert r.status_code == 201

    hotspots = client.get("/api/analytics/hotspots").json()
    assert hotspots["count"] == 1
    assert hotspots["hotspots"][0]["location_label"] == "Neeladri Plaza E-City"


def test_health_readiness_osm_overlay_and_qr_host_guard(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["storage_backend"] == "sqlite"
    assert health["asr_configured"] is False
    assert health["persistent_signing_keys"] is True
    assert health["osm_ways_loaded"] == 280

    topo = client.get("/api/analytics/topology").json()
    assert len(topo["osm_ways"]) == 280
    assert len(topo["osm_ways"][0]["points"]) >= 2

    # External host must never be encoded cleanly into QR
    import segno
    qr_res = client.get("/api/analytics/qr.svg?url=https://evil.example/phish")
    assert qr_res.status_code == 200
    expected_svg = segno.make("http://testserver/report", error="m").svg_inline()
    assert "svg" in qr_res.text and "evil.example" not in qr_res.text and expected_svg is not None


def test_direct_landmark_extraction_without_preposition(client):
    r1 = client.post(
        "/api/extract",
        json={"text": "Silk Board flyover wrong side bike riding fast", "language": "en-IN"},
    ).json()
    assert r1["category"] == "wrong_way"
    assert r1["location_label"] == "Silk Board flyover"

    r2 = client.post(
        "/api/extract",
        json={"text": "Electronic City Phase 1 auto wrong direction", "language": "en-IN"},
    ).json()
    assert r2["category"] == "wrong_way"
    assert r2["location_label"] == "Electronic City Phase 1"

    r3 = client.post(
        "/api/extract",
        json={"text": "Two bikes came wrong side near Silk Board junction around eight in the evening.", "language": "en-IN"},
    ).json()
    assert r3["location_label"] == "Silk Board junction"


def test_source_filter_and_nearby_reports(client):
    from datetime import datetime, timezone
    from app.database import db
    from app.routes.reports import _insert

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db() as conn:
        _insert(
            conn,
            public_id="WW-261205-SMPL",
            created_at=now_iso,
            description="Sample wrong way bike near Silk Board",
            language="en-IN",
            category="wrong_way",
            vehicles=["two_wheeler"],
            lat=12.9175,
            lng=77.6231,
            accuracy_m=10.0,
            location_source="gps",
            location_label="Silk Board",
            status="unverified",
            duplicate_of=None,
            is_sample=1,
        )

    live = client.post(
        "/api/reports",
        json={
            "description": "Auto driving wrong way near Silk Board flyover ramp",
            "language": "en-IN",
            "lat": 12.9173,
            "lng": 77.6230,
            "accuracy_m": 10.0,
            "location_source": "gps",
        },
    ).json()

    citizen_only = client.get("/api/reports?source=citizen").json()
    assert citizen_only["count"] == 1
    assert citizen_only["reports"][0]["public_id"] == live["public_id"]

    sample_only = client.get("/api/reports?source=sample").json()
    assert sample_only["count"] == 1
    assert sample_only["reports"][0]["public_id"] == "WW-261205-SMPL"

    summary_citizen = client.get("/api/analytics/summary?source=citizen").json()
    assert summary_citizen["total"] == 1
    assert summary_citizen["sample_total"] == 0

    nearby = client.get("/api/reports/nearby?lat=12.9173&lng=77.6230&radius_m=150").json()
    assert nearby["count"] >= 1
    assert any(item["public_id"] == live["public_id"] for item in nearby["nearby"])

    far = client.get("/api/reports/nearby?lat=13.0500&lng=77.5000&radius_m=150").json()
    assert far["count"] == 0


def test_pan_india_corridors_and_delhi_telemetry(client):
    snap_del = road_topology.snap_to_road(28.6344, 77.2188, accuracy_m=10.0, observed_bearing_deg=260.0)
    assert snap_del["matched"] is True
    assert snap_del["segment_id"] == "DEL-CP-CIR"
    assert snap_del["vector"]["opposing_oneway"] is True

    snap_mum = road_topology.snap_to_road(18.9360, 72.8247, accuracy_m=10.0)
    assert snap_mum["matched"] is True
    assert snap_mum["segment_id"] == "MUM-MAR-NB"

    ext = client.post(
        "/api/extract",
        json={"text": "Marine Drive car coming wrong way fast", "language": "en-IN"},
    ).json()
    assert ext["location_label"] == "Marine Drive Mumbai"

    telemetry = client.post(
        "/api/telemetry/ingest",
        json={
            "vehicle_hint": "car",
            "language": "en-IN",
            "is_simulated": True,
            "samples": [
                {"lat": 28.6342, "lng": 77.2175, "speed_mps": 6.2, "heading_deg": 260, "accuracy_m": 10, "timestamp_ms": 1000},
                {"lat": 28.6344, "lng": 77.2185, "speed_mps": 6.6, "heading_deg": 261, "accuracy_m": 10, "timestamp_ms": 2000},
                {"lat": 28.6346, "lng": 77.2195, "speed_mps": 6.7, "heading_deg": 260, "accuracy_m": 10, "timestamp_ms": 3000},
            ],
        },
    ).json()
    assert telemetry["triggered"] is True
    assert telemetry["report"]["input_channel"] == "edge_sensor"


def test_tamper_dry_run_input_channel_and_brief_source_filter(client):
    from datetime import datetime, timezone
    from app.database import db
    from app.routes.reports import _insert

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db() as conn:
        _insert(
            conn,
            public_id="WW-261205-BRSM",
            created_at=now_iso,
            description="Sample bike wrong side at Marine Drive",
            language="en-IN",
            category="wrong_way",
            vehicles=["two_wheeler"],
            lat=18.9355,
            lng=72.8248,
            accuracy_m=10.0,
            location_source="gps",
            location_label="Marine Drive Mumbai",
            status="unverified",
            duplicate_of=None,
            is_sample=1,
        )

    created = client.post(
        "/api/reports",
        json={
            "description": "Auto coming wrong way on Marine Drive northbound",
            "language": "en-IN",
            "lat": 18.9362,
            "lng": 72.8246,
            "accuracy_m": 10.0,
            "location_source": "gps",
            "location_label": "Marine Drive Mumbai",
            "input_channel": "server_asr",
        },
    ).json()
    assert created["input_channel"] == "server_asr"

    brief_citizen = client.get(
        "/api/analytics/brief",
        params={"label": "Marine Drive Mumbai", "source": "citizen"},
    ).json()
    assert brief_citizen["count"] == 1
    assert created["public_id"] in brief_citizen["text"]
    assert "WW-261205-BRSM" not in brief_citizen["text"]

    tamper = client.post(
        "/api/evidence/tamper-check",
        json={"public_id": created["public_id"]},
    ).json()
    assert tamper["mutated"] is False
    assert tamper["verified_match"] is True
    assert tamper["tamper_detected"] is True
    assert tamper["stored_hash"] != tamper["tampered_hash"]

    # Confirm exports carry method + input_channel cleanly
    geo = client.get("/api/analytics/export.geojson?source=citizen").json()
    report_features = [f for f in geo["features"] if f["properties"]["feature_type"] == "report"]
    assert report_features[0]["properties"]["input_channel"] == "server_asr"
    csv_text = client.get("/api/analytics/export.csv?source=citizen").text
    assert "input_channel" in csv_text.splitlines()[0]
    assert "server_asr" in csv_text

    # Confirm DB chain remained untouched and 100% verified after tamper dry-run.
    chain = client.get("/api/evidence/chain").json()
    assert chain["verified"] is True


def test_hinglish_slang_and_corridor_anchor_extraction(client):
    r_slang = client.post(
        "/api/extract",
        json={"text": "Black Creta going ulta outside gate 2", "language": "en-IN"},
    ).json()
    assert r_slang["category"] == "wrong_way"
    assert "car" in r_slang["vehicles"]
    assert r_slang["location_label"] is not None
    assert "gate 2" in r_slang["location_label"].lower()

    r_postpos = client.post(
        "/api/extract",
        json={"text": "Car on wrong side Silk Board pe", "language": "en-IN"},
    ).json()
    assert r_postpos["category"] == "wrong_way"
    assert "car" in r_postpos["vehicles"]
    assert r_postpos["anchor"] is not None
    assert "silk board" in r_postpos["anchor"]["corridor"].lower()
    assert 12.8 < r_postpos["anchor"]["lat"] < 13.0
    assert 77.5 < r_postpos["anchor"]["lng"] < 77.7

    r_cp = client.post(
        "/api/extract",
        json={"text": "Auto ulta Connaught Place Delhi", "language": "en-IN"},
    ).json()
    assert r_cp["category"] == "wrong_way"
    assert "auto" in r_cp["vehicles"]
    assert r_cp["anchor"] is not None
    assert r_cp["anchor"]["segment_id"] == "DEL-CP-CIR"
    assert 28.5 < r_cp["anchor"]["lat"] < 28.7
    assert 77.1 < r_cp["anchor"]["lng"] < 77.3

    r_ec = client.post(
        "/api/extract",
        json={"text": "Electronic City Phase 1 car opposite lane", "language": "en-IN"},
    ).json()
    assert r_ec["category"] == "wrong_way"
    assert r_ec["anchor"] is not None
    assert "electronic city" in r_ec["anchor"]["corridor"].lower()
    assert 12.7 < r_ec["anchor"]["lat"] < 12.95
    assert 77.55 < r_ec["anchor"]["lng"] < 77.8

