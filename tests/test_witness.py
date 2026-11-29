"""Witness confirmation: citizens confirming each other."""

VOTER = "test-voter-0001"


def _report(client, payload, **overrides):
    body = dict(payload)
    body.update(overrides)
    response = client.post("/api/reports", json=body)
    assert response.status_code == 201
    return response.json()


def test_witness_confirms_an_unverified_report(client, report_payload):
    report = _report(client, report_payload, location_label="Marathahalli bridge",
                     lat=12.9560, lng=77.7010)
    assert report["status"] == "unverified"
    assert report["witnesses"] == 0

    confirmed = client.post(f"/api/reports/{report['public_id']}/witness", json={"voter": VOTER})
    assert confirmed.status_code == 200
    body = confirmed.json()
    assert body["witnesses"] == 1
    assert body["status"] == "corroborated"
    assert body["already_confirmed"] is False

    stored = client.get(f"/api/reports/{report['public_id']}").json()
    assert stored["witnesses"] == 1
    assert stored["status"] == "corroborated"


def test_the_same_device_cannot_count_twice(client, report_payload):
    report = _report(client, report_payload, location_label="Silk Board", lat=12.9170, lng=77.6220)

    first = client.post(f"/api/reports/{report['public_id']}/witness", json={"voter": VOTER}).json()
    second = client.post(f"/api/reports/{report['public_id']}/witness", json={"voter": VOTER}).json()

    assert first["witnesses"] == 1
    assert second["witnesses"] == 1
    assert second["already_confirmed"] is True


def test_two_devices_both_count(client, report_payload):
    report = _report(client, report_payload, location_label="Hebbal flyover",
                     lat=13.0358, lng=77.5970)

    client.post(f"/api/reports/{report['public_id']}/witness", json={"voter": "device-aaaa1111"})
    body = client.post(
        f"/api/reports/{report['public_id']}/witness", json={"voter": "device-bbbb2222"}
    ).json()

    assert body["witnesses"] == 2


def test_witness_on_unknown_report_is_404(client):
    response = client.post("/api/reports/WW-000000-ZZZZ/witness", json={"voter": VOTER})
    assert response.status_code == 404


def test_voter_token_is_validated(client, report_payload):
    report = _report(client, report_payload, location_label="K R Puram", lat=13.00, lng=77.68)
    assert client.post(
        f"/api/reports/{report['public_id']}/witness", json={"voter": "short"}
    ).status_code == 422
    assert client.post(
        f"/api/reports/{report['public_id']}/witness", json={"voter": "bad token with spaces"}
    ).status_code == 422
