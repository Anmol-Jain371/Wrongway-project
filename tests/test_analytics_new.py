"""Tests for the map, trends, patrol-route and matrix analytics endpoints."""

import pytest


def test_map_endpoint_returns_reports_and_hotspots(client, report_payload):
    client.post("/api/reports", json=report_payload)
    payload = client.get("/api/analytics/map").json()
    assert payload["count"] == 1
    assert len(payload["reports"]) == 1
    assert payload["reports"][0]["public_id"].startswith("WW-")
    assert "hotspots" in payload
    assert payload["bounds"] is not None
    assert payload["bounds"]["min_lat"] <= payload["bounds"]["max_lat"]


def test_map_endpoint_filters_by_status(client, report_payload):
    client.post("/api/reports", json=report_payload)
    payload = client.get("/api/analytics/map", params={"status": "corroborated"}).json()
    assert payload["count"] == 0


def test_map_endpoint_filters_by_category(client, report_payload):
    client.post("/api/reports", json=report_payload)
    payload = client.get("/api/analytics/map", params={"category": "signal_violation"}).json()
    assert payload["count"] == 0
    payload2 = client.get("/api/analytics/map", params={"category": "wrong_way"}).json()
    assert payload2["count"] == 1


def test_map_endpoint_empty_database(client):
    payload = client.get("/api/analytics/map").json()
    assert payload["count"] == 0
    assert payload["reports"] == []
    assert payload["bounds"] is None


def test_trends_endpoint_shape(client, report_payload):
    client.post("/api/reports", json=dict(report_payload, location_label="Hebbal flyover",
                                          lat=13.03, lng=77.59))
    payload = client.get("/api/analytics/trends").json()
    assert "corridors" in payload
    assert "window_days" in payload
    assert payload["window_days"] == 7
    assert len(payload["corridors"]) >= 1
    corridor = payload["corridors"][0]
    assert "this_week" in corridor
    assert "last_week" in corridor
    assert "delta" in corridor
    assert "rising" in corridor


def test_patrol_route_needs_two_corridors(client, report_payload):
    client.post("/api/reports", json=dict(report_payload, location_label="Hebbal flyover",
                                          lat=13.03, lng=77.59))
    payload = client.get("/api/analytics/patrol-route").json()
    assert payload["stops"] == []
    assert payload["total_km"] == 0.0


def test_patrol_route_with_two_corridors(client, report_payload):
    client.post("/api/reports", json=dict(report_payload, location_label="Hebbal flyover",
                                          lat=13.03, lng=77.59))
    client.post("/api/reports", json=dict(report_payload, location_label="Silk Board",
                                          lat=12.92, lng=77.62))
    payload = client.get("/api/analytics/patrol-route").json()
    assert len(payload["stops"]) == 2
    assert payload["stops"][0]["order"] == 1
    assert payload["stops"][1]["order"] == 2
    assert payload["total_km"] >= 0


def test_vehicle_matrix_shape(client, report_payload):
    client.post("/api/reports", json=report_payload)
    payload = client.get("/api/analytics/matrix").json()
    assert "vehicles" in payload
    assert "categories" in payload
    assert "counts" in payload
    assert payload["total_reports"] == 1
    assert "two_wheeler" in payload["counts"]
    assert payload["counts"]["two_wheeler"]["wrong_way"] == 1


def test_vehicle_matrix_empty(client):
    payload = client.get("/api/analytics/matrix").json()
    assert payload["total_reports"] == 0
    assert payload["counts"]["unknown"]["other"] == 0