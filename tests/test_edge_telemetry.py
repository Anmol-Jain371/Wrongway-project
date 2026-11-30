"""Tests for autonomous edge-sensor fusion, false-positive gates, and bundle sync."""

from app.services.edge_telemetry import circular_mean_deg, evaluate_trajectory


def _silk_opposing_samples(count=4, step_ms=1000, speed_mps=6.8, accuracy_m=10.0, heading_deg=78.0):
    base = 1_700_000_000_000
    return [
        {
            "lat": 12.9171 + i * 0.00008,
            "lng": 77.6218 + i * 0.00045,
            "speed_mps": speed_mps,
            "heading_deg": heading_deg,
            "accuracy_m": accuracy_m,
            "timestamp_ms": base + i * step_ms,
            "optical_flow_opposing": True,
        }
        for i in range(count)
    ]


def test_circular_mean_handles_north_wraparound():
    assert circular_mean_deg([355.0, 5.0]) == 0.0
    assert circular_mean_deg([350.0, 10.0]) == 0.0


def test_sustained_opposing_trajectory_triggers_zero_pii_alert():
    result = evaluate_trajectory(_silk_opposing_samples())
    assert result["triggered"] is True
    assert result["method"] == "edge_sensor_fusion"
    assert result["road_match"]["segment_id"] == "BLR-SILK-WB"
    assert result["heading_delta_deg"] >= 135.0
    assert result["anomaly_score"] >= 0.7
    assert result["optical_flow_confirmed"] is True
    assert result["privacy"]["pii_redacted"] is True
    assert result["privacy"]["raw_video_retained"] is False


def test_stationary_jitter_is_rejected_by_motion_gate():
    result = evaluate_trajectory(_silk_opposing_samples(speed_mps=0.6))
    assert result["triggered"] is False
    assert result["reason"] == "insufficient_speed"


def test_coarse_gps_uncertainty_is_rejected():
    result = evaluate_trajectory(_silk_opposing_samples(accuracy_m=180.0))
    assert result["triggered"] is False
    assert result["reason"] == "gps_uncertainty_too_high"


def test_aligned_legal_flow_does_not_trigger():
    base = 1_700_000_000_000
    legal = [
        {
            "lat": 12.9582 - i * 0.0006,
            "lng": 77.7009 + i * 0.0001,
            "speed_mps": 8.0,
            "heading_deg": 170.0,
            "accuracy_m": 12.0,
            "timestamp_ms": base + i * 1000,
        }
        for i in range(4)
    ]
    result = evaluate_trajectory(legal)
    assert result["triggered"] is False
    assert result["reason"] == "aligned_or_cross_traffic"


def test_two_way_arterial_does_not_trigger():
    base = 1_700_000_000_000
    two_way = [
        {
            "lat": 12.9740 + i * 0.0004,
            "lng": 77.6411,
            "speed_mps": 7.0,
            "heading_deg": 180.0,
            "accuracy_m": 10.0,
            "timestamp_ms": base + i * 1000,
        }
        for i in range(4)
    ]
    result = evaluate_trajectory(two_way)
    assert result["triggered"] is False
    assert result["reason"] == "two_way_corridor"


def test_transient_spike_under_two_seconds_is_rejected():
    result = evaluate_trajectory(_silk_opposing_samples(count=3, step_ms=400))
    assert result["triggered"] is False
    assert result["reason"] == "insufficient_sustained_duration"


def test_ingest_persists_edge_report_with_peer_witnesses_and_chains_hmac(client):
    device_main = client.post("/api/devices").json()["token"]
    peer_1 = client.post("/api/devices").json()["token"]
    peer_2 = client.post("/api/devices").json()["token"]

    res = client.post(
        "/api/telemetry/ingest",
        headers={"X-Wrongway-Device": device_main},
        json={
            "samples": _silk_opposing_samples(),
            "vehicle_hint": "two_wheeler",
            "is_simulated": False,
            "peer_witness_tokens": [peer_1, peer_2, device_main],
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["triggered"] is True
    report = body["report"]
    assert report["method"] == "edge_sensor_fusion"
    assert report["is_sample"] is False
    assert report["witnesses"] == 2
    assert report["status"] == "corroborated"
    assert body["report"]["peer_witnesses_chained"] == 2

    chain = client.get("/api/evidence/chain").json()
    assert chain["verified"] is True
    assert chain["entries"] == 3  # 1 report + 2 peer witness votes


def test_simulated_replay_is_marked_is_sample(client):
    res = client.post(
        "/api/telemetry/ingest",
        json={
            "samples": _silk_opposing_samples(),
            "is_simulated": True,
        },
    )
    assert res.status_code == 200
    assert res.json()["report"]["is_sample"] is True


def test_dead_zone_bundle_sync_processes_mixed_events(client):
    res = client.post(
        "/api/telemetry/sync-bundle",
        json={
            "bundle_id": "dz-tunnel-01",
            "events": [
                {"samples": _silk_opposing_samples(), "is_simulated": False},
                {"samples": _silk_opposing_samples(accuracy_m=180.0), "is_simulated": False},
            ],
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["bundle_id"] == "dz-tunnel-01"
    assert body["events_received"] == 2
    assert body["triggered"] == 1
    assert body["reports_saved"] == 1
    assert body["suppressed"] == 1


def test_sensor_page_serves_html(client):
    resp = client.get("/sensor")
    assert resp.status_code == 200
    assert "Hands-free wrong-way detector" in resp.text
