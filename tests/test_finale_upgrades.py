"""Tests for the finale upgrades: OSM topology, Postgres compat, /api/transcribe, QR SVG, hotspots label."""

from __future__ import annotations

import types

from app import database
from app.services import road_topology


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
