"""Hotspot stability: does a cluster survive a change of parameters?"""

from app.services.hotspot import build_hotspots
from app.services.stability import GRID, stability


def _row(public_id: str, lat: float, lng: float, hour: int = 10) -> dict:
    return {
        "public_id": public_id,
        "lat": lat,
        "lng": lng,
        "lng_": lng,
        "category": "wrong_way",
        "created_at": f"2026-11-30T{hour:02d}:00:00+00:00",
        "witnesses": 0,
        "description": "two bikes from the wrong side",
    }


def test_a_tight_group_survives_every_setting():
    rows = [_row(f"R{index}", 12.9560 + index * 0.0002, 77.7010) for index in range(3)]
    grade = stability(rows, rows, 150.0, 2)
    assert len(build_hotspots(rows, 150.0, 2)) == 1
    assert grade["configs"] == len(GRID) == 6
    assert grade["kept"] == 6
    assert grade["verdict"] == "stable"


def test_a_group_that_only_exists_at_a_wide_radius_is_called_sensitive():
    # About 167 m apart: inside 200 m, outside 150 m and 100 m.
    rows = [_row("A", 12.9560, 77.7010), _row("B", 12.9575, 77.7010)]
    grade = stability(rows, rows, 150.0, 2)
    assert grade["kept"] == 1
    assert grade["verdict"] == "sensitive"
    kept_settings = [item for item in grade["tested"] if item["kept"]]
    assert kept_settings[0]["eps_m"] == 200.0


def test_the_grid_is_reported_not_hidden():
    rows = [_row(f"R{index}", 12.9560 + index * 0.0002, 77.7010) for index in range(2)]
    grade = stability(rows, rows, 150.0, 2)
    assert len(grade["tested"]) == 6
    assert {(item["eps_m"], item["min_samples"]) for item in grade["tested"]} == set(GRID)
    assert grade["base"] == {"eps_m": 150.0, "min_samples": 2}


def test_the_hotspots_endpoint_carries_the_score(client, report_payload):
    for index in range(2):
        response = client.post("/api/reports", json={
            **report_payload,
            "description": f"two bikes wrong side near the junction, attempt {index}",
            "location_label": "Marathahalli bridge",
            "lat": 12.9560 + index * 0.0002,
            "lng": 77.7010,
        })
        assert response.status_code == 201

    payload = client.get("/api/analytics/hotspots").json()
    assert payload["count"] == 1
    grade = payload["hotspots"][0]["stability"]
    assert grade["configs"] == 6
    assert grade["verdict"] in {"stable", "holds", "sensitive"}
    assert payload["hotspots"][0]["report_ids"]


def test_stability_reports_slack_and_support():
    rows = [_row(f"R{index}", 12.9560 + index * 0.0002, 77.7010) for index in range(3)]
    grade = stability(rows, rows, 150.0, 2)
    assert "slack" in grade
    assert "critical_members" in grade
    assert "support" in grade
    # 3 members, min_samples 2 -> one can be removed before dissolution.
    assert grade["slack"] == 1
    assert grade["support"] in {"robust", "holds", "fragile"}


def test_a_cluster_with_no_slack_is_fragile():
    rows = [_row("A", 12.9560, 77.7010), _row("B", 12.9562, 77.7010)]
    grade = stability(rows, rows, 150.0, 2)
    assert grade["slack"] == 0
    assert grade["support"] == "fragile"
