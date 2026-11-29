"""Report API behaviour."""

import pytest


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_create_and_read_round_trip(client, report_payload):
    created = client.post("/api/reports", json=report_payload)
    assert created.status_code == 201
    body = created.json()

    assert body["public_id"].startswith("WW-")
    assert body["description"] == report_payload["description"]
    assert body["status"] in {"unverified", "corroborated", "possible_duplicate"}
    assert body["category"] == "wrong_way"
    assert "two_wheeler" in body["vehicles"]

    fetched = client.get(f"/api/reports/{body['public_id']}")
    assert fetched.status_code == 200
    assert fetched.json()["public_id"] == body["public_id"]


def test_missing_report_is_404(client):
    assert client.get("/api/reports/WW-000000-0000").status_code == 404


def test_empty_description_rejected(client, report_payload):
    payload = dict(report_payload, description="   ")
    assert client.post("/api/reports", json=payload).status_code == 422


def test_out_of_range_coordinates_rejected(client, report_payload):
    assert client.post("/api/reports", json=dict(report_payload, lat=120.0)).status_code == 422
    assert client.post("/api/reports", json=dict(report_payload, lng=200.0)).status_code == 422


def test_unknown_language_rejected(client, report_payload):
    assert client.post("/api/reports", json=dict(report_payload, language="fr-FR")).status_code == 422


def test_reports_listed_newest_first(client, report_payload):
    first = client.post("/api/reports", json=dict(report_payload, lat=12.90, lng=77.50)).json()
    second = client.post("/api/reports", json=dict(report_payload, lat=13.10, lng=77.70)).json()

    listing = client.get("/api/reports").json()
    ids = [report["public_id"] for report in listing["reports"]]
    assert ids.index(second["public_id"]) < ids.index(first["public_id"])


def test_public_ids_are_unique(client, report_payload):
    ids = set()
    for index in range(12):
        payload = dict(report_payload, lat=12.0 + index, lng=77.0 + index)
        response = client.post("/api/reports", json=payload)
        assert response.status_code == 201
        ids.add(response.json()["public_id"])
    assert len(ids) == 12


@pytest.mark.parametrize(
    "text,language,expected_category,expected_vehicle",
    [
        ("Two bikes coming from the wrong side near the main junction.", "en-IN", "wrong_way", "two_wheeler"),
        ("ಸಿಲ್ಕ್ ಬೋರ್ಡ್ ಹತ್ತಿರ ಬೈಕ್ ಎದುರು ದಿಕ್ಕಿನಲ್ಲಿ ಬರುತ್ತಿದೆ.", "kn-IN", "wrong_way", "two_wheeler"),
        ("बाइक गलत दिशा में आ रही थी।", "hi-IN", "wrong_way", "two_wheeler"),
        ("Cars parked in the no parking zone near the bus stop.", "en-IN", "wrong_side_parking", "car"),
        ("Autos jumping the signal at the junction.", "en-IN", "signal_violation", "auto"),
    ],
)
def test_extraction_preview(client, text, language, expected_category, expected_vehicle):
    response = client.post("/api/extract", json={"text": text, "language": language})
    assert response.status_code == 200
    body = response.json()
    assert body["category"] == expected_category
    assert expected_vehicle in body["vehicles"]
    assert body["method"] == "rule_based"


def test_extract_fallback_is_other(client):
    body = client.post("/api/extract", json={"text": "Something happened here.", "language": "en-IN"}).json()
    assert body["category"] == "other"
    assert body["vehicles"] == ["unknown"]


def test_location_phrase_stops_at_the_next_clause(client):
    body = client.post(
        "/api/extract",
        json={
            "text": "A white car came from the wrong side near the Marathahalli bridge and almost hit an auto.",
            "language": "en-IN",
        },
    ).json()
    assert body["location_label"] == "Marathahalli bridge"
    assert body["vehicles"] == ["car", "auto"]


def test_location_phrase_simple_case(client):
    body = client.post(
        "/api/extract",
        json={"text": "Two bikes came from the wrong side near the main junction.", "language": "en-IN"},
    ).json()
    assert body["location_label"] == "main junction"


@pytest.mark.parametrize(
    "text,language,expected_location",
    [
        (
            "ಸಿಲ್ಕ್ ಬೋರ್ಡ್ ಜಂಕ್ಷನ್ ಹತ್ತಿರ ಎರಡು ಬೈಕ್ ಎದುರು ದಿಕ್ಕಿನಲ್ಲಿ ಬರುತ್ತಿವೆ.",
            "kn-IN",
            "ಸಿಲ್ಕ್ ಬೋರ್ಡ್ ಜಂಕ್ಷನ್",
        ),
        (
            "ಮರಾಠಹಳ್ಳಿ ಸೇತುವೆ ಹತ್ತಿರ ಕಾರ್ ತಪ್ಪು ದಿಕ್ಕಿನಲ್ಲಿ ಬರುತ್ತಿದೆ.",
            "kn-IN",
            "ಮರಾಠಹಳ್ಳಿ ಸೇತುವೆ",
        ),
        (
            "मराठाहल्ली पुल के पास बाइक उल्टी दिशा में आ रही थी।",
            "hi-IN",
            "मराठाहल्ली पुल",
        ),
        (
            "हब्बल फ्लाईओवर के पास ट्रक गलत दिशा में खड़ा था।",
            "hi-IN",
            "हब्बल फ्लाईओवर",
        ),
    ],
)
def test_location_phrase_in_indic_languages(client, text, language, expected_location):
    body = client.post("/api/extract", json={"text": text, "language": language}).json()
    assert body["location_label"] == expected_location
    assert body["category"] == "wrong_way"


def test_analytics_summary_and_hours(client, report_payload):
    client.post("/api/reports", json=report_payload)
    summary = client.get("/api/analytics/summary").json()
    assert summary["total"] == 1
    assert summary["unverified"] == 1
    assert summary["languages"] == {"en-IN": 1}

    hourly = client.get("/api/analytics/by-hour").json()
    assert len(hourly["hours"]) == 24
    assert sum(bucket["count"] for bucket in hourly["hours"]) == 1
    assert len(hourly["bands"]) == 4
