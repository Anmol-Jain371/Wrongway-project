"""Landmarks must not be read as vehicles."""

from app.services.extract import extract


def test_bus_stop_is_a_landmark_not_a_vehicle():
    reading = extract("A car came from the wrong side near the bus stop.", "en-IN")
    assert reading["vehicles"] == ["car"]
    assert reading["category"] == "wrong_way"


def test_auto_stand_is_a_landmark_not_an_auto():
    reading = extract("Bikes parked badly near the auto stand.", "en-IN")
    assert "auto" not in reading["vehicles"]
    assert "two_wheeler" in reading["vehicles"]


def test_a_real_bus_is_still_detected():
    reading = extract("A bus came from the wrong side near the junction.", "en-IN")
    assert "bus" in reading["vehicles"]


def test_kannada_bus_stand_is_a_landmark():
    reading = extract("ಬಸ್ ನಿಲ್ದಾಣದ ಹತ್ತಿರ ಬೈಕ್ ತಪ್ಪು ದಿಕ್ಕಿನಲ್ಲಿ ಬರುತ್ತಿದೆ", "kn-IN")
    assert reading["vehicles"] == ["two_wheeler"]
    assert reading["category"] == "wrong_way"


def test_hindi_bus_stop_is_a_landmark():
    reading = extract("बस स्टॉप के पास बाइक गलत दिशा में आ रही थी", "hi-IN")
    assert "bus" not in reading["vehicles"]
    assert "two_wheeler" in reading["vehicles"]


def test_car_parking_is_a_landmark():
    reading = extract("Wrong side parking at the car parking gate.", "en-IN")
    assert "car" not in reading["vehicles"]
