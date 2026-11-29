"""The rule-based reader covers six Indian languages."""

import pytest

from app.services.extract import extract


@pytest.mark.parametrize(
    "text,language,category",
    [
        ("எதிர் திசையில் பைக் வருகிறது", "ta-IN", "wrong_way"),
        ("ఎదురు దిశలో బైక్ వస్తోంది", "te-IN", "wrong_way"),
        ("चुकीच्या दिशेने दुचाकी येत आहे", "mr-IN", "wrong_way"),
        ("சிக்னல் ஜம்ப் ஆனது", "ta-IN", "signal_violation"),
        ("సిగ్నల్ దాటింది", "te-IN", "signal_violation"),
        ("सिग्नल तोडला", "mr-IN", "signal_violation"),
    ],
)
def test_new_language_categories(text, language, category):
    assert extract(text, language)["category"] == category


@pytest.mark.parametrize(
    "text,vehicle",
    [
        ("எதிர் திசையில் பைக் வருகிறது", "two_wheeler"),
        ("ఎదురు దిశలో బైక్ వస్తోంది", "two_wheeler"),
        ("चुकीच्या दिशेने दुचाकी येत आहे", "two_wheeler"),
    ],
)
def test_new_language_vehicles(text, vehicle):
    assert vehicle in extract(text, "ta-IN")["vehicles"]


def test_kannada_and_hindi_still_work():
    assert extract("ಬೈಕ್ ತಪ್ಪು ದಿಕ್ಕಿನಲ್ಲಿ ಬರುತ್ತಿದೆ", "kn-IN")["category"] == "wrong_way"
    assert extract("बाइक गलत दिशा में आ रही थी", "hi-IN")["category"] == "wrong_way"


def test_ta_in_is_accepted_by_the_api(client, report_payload):
    response = client.post(
        "/api/reports",
        json=dict(report_payload, language="ta-IN", description="எதிர் திசையில் பைக் வருகிறது"),
    )
    assert response.status_code == 201
    assert response.json()["language"] == "ta-IN"
