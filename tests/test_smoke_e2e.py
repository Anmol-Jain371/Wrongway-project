"""Full-system smoke tests across all pages, static assets, and API routes."""


def test_all_html_pages_and_static_assets_serve_cleanly(client):
    pages = ["/", "/report", "/dashboard", "/history", "/brief", "/sensor"]
    for path in pages:
        resp = client.get(path)
        assert resp.status_code == 200, f"{path} failed with {resp.status_code}"
        assert "text/html" in resp.headers["content-type"]

    assets = [
        "/static/css/style.css",
        "/static/js/common.js",
        "/static/js/voice.js",
        "/static/js/report.js",
        "/static/js/dashboard.js",
        "/static/js/history.js",
        "/static/js/brief.js",
        "/static/js/sensor.js",
        "/static/js/basemap.js",
        "/static/sw.js",
        "/static/manifest.webmanifest",
        "/static/img/icon.svg",
    ]
    for path in assets:
        resp = client.get(path)
        assert resp.status_code == 200, f"Asset {path} failed with {resp.status_code}"


def test_all_analytics_endpoints_survive_empty_database(client):
    endpoints = [
        "/api/health",
        "/api/reports",
        "/api/evidence/chain",
        "/api/analytics/summary",
        "/api/analytics/map",
        "/api/analytics/hotspots",
        "/api/analytics/corridors",
        "/api/analytics/forecast",
        "/api/analytics/clock",
        "/api/analytics/by-hour",
        "/api/analytics/trends",
        "/api/analytics/patrol-route",
        "/api/analytics/matrix",
        "/api/analytics/topology",
        "/api/analytics/export.geojson",
        "/api/analytics/export.csv",
    ]
    for path in endpoints:
        resp = client.get(path)
        assert resp.status_code == 200, f"Empty DB failed on {path}: {resp.text}"


def test_stream_returns_serverless_notice_when_vercel_env_set(client, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    resp = client.get("/api/analytics/stream")
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]
    assert '"mode":"serverless"' in resp.text


def test_full_seeded_pipeline_and_exports_work_without_errors(client):
    from app.seed import seed

    assert seed(reset=True) == 20
    summary = client.get("/api/analytics/summary").json()
    assert summary["total"] == 20
    assert summary["sample_total"] == 20
    assert summary["hotspot_count"] >= 5

    brief = client.get("/api/analytics/brief", params={"label": "Silk Board junction"}).json()
    assert brief["count"] >= 2
    assert brief["evidence"]["verified"] is True

    geojson = client.get("/api/analytics/export.geojson").json()
    assert geojson["metadata"]["evidence_verified"] is True
    assert len(geojson["features"]) >= 20
