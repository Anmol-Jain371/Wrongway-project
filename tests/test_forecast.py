"""Forecast, witness trust and the civic brief."""

from app.services.corridor import build_corridors
from app.services.forecast import build_forecast


def _row(pid, label, hour, witnesses=0):
    return {
        "public_id": pid,
        "location_label": label,
        "category": "wrong_way",
        "lat": 12.95,
        "lng": 77.60,
        "created_at": f"2026-11-29T{hour:02d}:10:00+05:30",
        "witnesses": witnesses,
    }


def test_forecast_has_a_full_day_of_risk_per_corridor():
    payload = build_forecast([_row("WW-1", "Hebbal flyover", 2)], now_hour=1)
    corridor = payload["corridors"][0]
    assert len(corridor["hourly"]) == 24
    assert corridor["window_from"] == 2
    assert corridor["window_to"] == 5
    assert payload["horizon"] == 3


def test_one_report_is_never_confident():
    payload = build_forecast([_row("WW-1", "Hebbal flyover", 2)], now_hour=1)
    assert payload["corridors"][0]["confidence"] <= 0.3


def test_more_reports_sharpen_confidence():
    few = build_forecast([_row("WW-1", "Hebbal flyover", 2)], now_hour=1)
    many = build_forecast(
        [_row(f"WW-{i}", "Hebbal flyover", 2) for i in range(8)], now_hour=1
    )
    assert many["corridors"][0]["confidence"] > few["corridors"][0]["confidence"]


def test_forecast_is_ranked_and_shares_sum_to_about_100():
    rows = [_row(f"WW-a{i}", "Silk Board", 2) for i in range(3)]
    rows += [_row("WW-b", "Tin Factory", 14)]
    payload = build_forecast(rows, now_hour=1)
    assert payload["corridors"][0]["label"] == "Silk Board"
    total = sum(c["share_of_risk"] for c in payload["corridors"])
    assert 99 <= total <= 101


def test_unlabelled_reports_are_not_forecast():
    assert build_forecast([_row("WW-1", "", 3)], now_hour=1)["corridors"] == []


def test_witness_trust_weights_a_first_time_voter_at_half():
    rows = [_row("WW-1", "Hebbal flyover", 2)]
    rows[0]["witness_voters"] = ["newcomer"]
    trusted = build_corridors(rows, voter_trust={"newcomer": 0.5})
    plain = build_corridors([_row("WW-1", "Hebbal flyover", 2)])
    assert trusted[0]["witnesses"] == 1
    assert trusted[0]["witness_trust"] == 0.5
    assert trusted[0]["risk_score"] == plain[0]["risk_score"] + 3.0


def test_a_repeat_verifier_weighs_a_full_point():
    rows = [_row("WW-1", "Hebbal flyover", 2)]
    rows[0]["witness_voters"] = ["regular"]
    trusted = build_corridors(rows, voter_trust={"regular": 1.0})
    plain = build_corridors([_row("WW-1", "Hebbal flyover", 2)])
    assert trusted[0]["risk_score"] == plain[0]["risk_score"] + 6.0


def test_forecast_endpoint_serves_the_dashboard(client, report_payload):
    client.post("/api/reports", json=dict(report_payload, location_label="Hebbal flyover",
                                          lat=13.03, lng=77.59))
    payload = client.get("/api/analytics/forecast").json()
    assert payload["method"] == "smoothed_time_of_day_baseline"
    assert payload["corridors"][0]["label"] == "Hebbal Flyover"


def test_civic_brief_quotes_real_ids(client, report_payload):
    created = client.post(
        "/api/reports",
        json=dict(report_payload, location_label="Silk Board", lat=12.917, lng=77.622),
    ).json()
    brief = client.get("/api/analytics/brief", params={"label": "silk board"}).json()
    assert brief["count"] == 1
    assert created["public_id"] in brief["text"]
    assert "Not an official record" in brief["text"]


def test_civic_brief_rejects_unknown_places(client):
    assert client.get("/api/analytics/brief", params={"label": "nowhere at all"}).status_code == 404
