"""Named corridors and the risk clock."""

from datetime import datetime, timezone

from app.services.corridor import build_corridors, normalise_label


def _row(public_id, label, category="wrong_way", lat=12.95, lng=77.70,
         created_at="2026-11-29T12:00:00+00:00", witnesses=0):
    return {
        "public_id": public_id,
        "location_label": label,
        "category": category,
        "lat": lat,
        "lng": lng,
        "created_at": created_at,
        "witnesses": witnesses,
    }


def test_label_normalisation_merges_the_same_place():
    assert normalise_label("Near Marathahalli Bridge") == "marathahalli bridge"
    assert normalise_label("near  marathahalli   bridge!") == "marathahalli bridge"
    assert normalise_label("") is None
    assert normalise_label("a") is None


def test_reports_on_one_stretch_form_one_corridor():
    rows = [
        _row("WW-1", "Marathahalli bridge"),
        _row("WW-2", "near Marathahalli Bridge!"),
        _row("WW-3", "Silk Board"),
    ]
    corridors = build_corridors(rows)
    assert corridors[0]["label"] == "Marathahalli Bridge"
    assert corridors[0]["count"] == 2


def test_unlabelled_reports_are_not_ranked():
    corridors = build_corridors([_row("WW-1", None), _row("WW-2", "")])
    assert corridors == []


def test_witnesses_raise_the_score():
    plain = build_corridors([_row("WW-1", "Hebbal flyover")])[0]
    witnessed = build_corridors([_row("WW-1", "Hebbal flyover", witnesses=2)])[0]
    assert witnessed["risk_score"] == plain["risk_score"] + 12


def test_night_reports_raise_the_score():
    # Fixed reference time: the recency bonus is time-dependent, so a test that
    # uses the wall clock passes or fails depending on when it is run.
    now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    day = build_corridors([_row("WW-1", "Hebbal flyover")], now=now)[0]
    night = build_corridors(
        [_row("WW-1", "Hebbal flyover", created_at="2026-11-29T23:00:00+00:00")], now=now
    )[0]
    assert night["night_share"] == 1.0
    assert day["night_share"] == 0.0
    # Night adds 8 points on top of the (newer, less-decayed) base, so the gap
    # is at least the night bonus.
    assert night["risk_score"] >= day["risk_score"] + 8


def test_corridors_are_ranked_and_capped():
    rows = [_row(f"WW-{i}", "Silk Board") for i in range(3)]
    rows += [_row(f"WW-x{i}", "Tin Factory") for i in range(2)]
    rows += [_row("WW-y", "K R Puram")]
    corridors = build_corridors(rows, limit=2)
    assert len(corridors) == 2
    assert [c["rank"] for c in corridors] == [1, 2]
    assert corridors[0]["label"] == "Silk Board"


def test_clock_reports_busiest_window(client, report_payload):
    for lat in (12.90, 12.91, 12.92):
        client.post("/api/reports", json=dict(report_payload, lat=lat, lng=77.50))

    payload = client.get("/api/analytics/clock").json()
    assert payload["total"] == 3
    assert len(payload["hours"]) == 24
    assert payload["peak"]["count"] >= 1
    assert 0 <= payload["peak"]["from"] <= 23
    assert 0.0 <= payload["night_share"] <= 1.0


def test_temporal_decay_weights_recent_reports_more():
    now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    recent = build_corridors(
        [_row("WW-1", "Hebbal flyover", created_at="2026-11-30T10:00:00+00:00")], now=now
    )[0]
    old = build_corridors(
        [_row("WW-1", "Hebbal flyover", created_at="2026-11-20T10:00:00+00:00")], now=now
    )[0]
    assert recent["decay_weight"] > old["decay_weight"]
    assert recent["risk_score"] > old["risk_score"]
    assert old["cooling"] is True
    assert recent["cooling"] is False


def test_contested_stretch_is_flagged_when_categories_disagree():
    rows = [
        _row("WW-1", "Silk Board", category="wrong_way"),
        _row("WW-2", "Silk Board", category="wrong_side_parking"),
    ]
    corridor = build_corridors(rows)[0]
    assert corridor["contested"] is True
    assert corridor["disagreement"] >= 1
    assert "wrong_way" in corridor["categories"]
    assert "wrong_side_parking" in corridor["categories"]


def test_unanimous_stretch_is_not_contested():
    rows = [_row(f"WW-{i}", "Silk Board", category="wrong_way") for i in range(3)]
    corridor = build_corridors(rows)[0]
    assert corridor["contested"] is False
    assert corridor["disagreement"] == 0
