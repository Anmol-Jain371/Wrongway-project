"""Server-signed device identity, witness rate limiting and the evidence chain."""

from app.database import db
from app.routes.reports import _insert
from app.services import evidence


def _report(client, payload, **overrides):
    body = dict(payload)
    body.update(overrides)
    response = client.post("/api/reports", json=body)
    assert response.status_code == 201
    return response.json()


def _device(client) -> str:
    response = client.post("/api/devices")
    assert response.status_code == 201
    return response.json()["token"]


def test_a_device_token_is_issued_and_signed(client):
    issued = client.post("/api/devices").json()
    assert issued["token"].startswith("w1.")
    assert issued["method"] == "server_signed"
    assert len(issued["device_id"]) == 16
    assert issued["token"].split(".")[1] == issued["device_id"]


def test_a_signed_device_can_confirm_and_is_named_in_the_response(client, report_payload):
    token = _device(client)
    report = _report(client, report_payload, location_label="Bellandur",
                     lat=12.9300, lng=77.6700)
    response = client.post(f"/api/reports/{report['public_id']}/witness", json={},
                           headers={"X-Wrongway-Device": token})
    assert response.status_code == 200
    body = response.json()
    assert body["witnesses"] == 1
    assert body["identity"]["mode"] == "device_token"
    assert body["identity"]["device_id"] == token.split(".")[1]
    assert body["evidence"]["seq"] >= 2

    again = client.post(f"/api/reports/{report['public_id']}/witness", json={},
                        headers={"X-Wrongway-Device": token})
    assert again.status_code == 200
    assert again.json()["already_confirmed"] is True
    assert again.json()["witnesses"] == 1


def test_a_forged_device_token_is_refused_rather_than_ignored(client, report_payload):
    report = _report(client, report_payload, location_label="Domlur", lat=12.9600, lng=77.6400)
    forged = "w1." + "a" * 16 + "." + "0" * 32
    assert client.post(f"/api/reports/{report['public_id']}/witness", json={},
                       headers={"X-Wrongway-Device": forged}).status_code == 401
    assert client.post(f"/api/reports/{report['public_id']}/witness", json={},
                       headers={"X-Wrongway-Device": "not-a-token"}).status_code == 401


def test_no_identity_at_all_is_a_validation_error(client, report_payload):
    report = _report(client, report_payload, location_label="Jayanagar",
                     lat=12.9300, lng=77.5800)
    assert client.post(f"/api/reports/{report['public_id']}/witness", json={}).status_code == 422


def test_one_device_cannot_confirm_more_than_its_hourly_limit(client, report_payload):
    token = _device(client)
    ids = []
    for index in range(13):
        report = _report(
            client, report_payload,
            description=f"wrong side movement near junction {index}",
            location_label=f"stretch {index}",
            lat=12.90 + index * 0.004, lng=77.60 + index * 0.004,
        )
        ids.append(report["public_id"])

    statuses = [
        client.post(f"/api/reports/{public_id}/witness", json={},
                    headers={"X-Wrongway-Device": token}).status_code
        for public_id in ids
    ]
    assert statuses.count(200) == 12
    assert statuses[-1] == 429


def test_a_fresh_report_is_chained_and_verifies(client, report_payload):
    report = _report(client, report_payload, location_label="Marathahalli bridge",
                     lat=12.9560, lng=77.7010)
    chain = client.get("/api/evidence/chain").json()
    assert chain["verified"] is True
    assert chain["entries"] >= 1
    assert chain["recent"][0]["ref"] == report["public_id"]
    assert report["evidence"]["hash"] == chain["head"]


def test_editing_a_stored_report_breaks_the_chain(client, report_payload):
    report = _report(client, report_payload, location_label="Hebbal",
                     lat=13.0358, lng=77.5970)
    with db() as conn:
        conn.execute("UPDATE reports SET description = ? WHERE public_id = ?",
                     ("a sentence that was never submitted", report["public_id"]))

    chain = client.get("/api/evidence/chain").json()
    assert chain["verified"] is False
    assert chain["broken"]["ref"] == report["public_id"]
    assert chain["broken"]["reason"] == "content does not match its hash"


def test_deleting_a_report_breaks_the_chain(client, report_payload):
    report = _report(client, report_payload, location_label="Silk Board",
                     lat=12.9170, lng=77.6220)
    with db() as conn:
        conn.execute("DELETE FROM reports WHERE public_id = ?", (report["public_id"],))

    chain = client.get("/api/evidence/chain").json()
    assert chain["verified"] is False
    assert chain["broken"]["seq"] >= 1


def test_a_witness_vote_is_chained_too(client, report_payload):
    report = _report(client, report_payload, location_label="K R Puram",
                     lat=13.0000, lng=77.6800)
    client.post(f"/api/reports/{report['public_id']}/witness", json={"voter": "browser-token-1"})

    chain = client.get("/api/evidence/chain").json()
    assert chain["recent"][0]["kind"] == "witness"
    assert chain["recent"][0]["ref"].startswith(report["public_id"])
    assert chain["verified"] is True


def test_the_proof_endpoint_returns_the_entry_and_the_head(client, report_payload):
    report = _report(client, report_payload, location_label="Bellandur",
                     lat=12.9300, lng=77.6700)
    proof = client.get(f"/api/evidence/report/{report['public_id']}").json()
    assert proof["entry"]["hash"] == report["evidence"]["hash"]
    assert proof["chain"]["verified"] is True
    assert len(proof["chain"]["head"]) == 64

    assert client.get("/api/evidence/report/WW-000000-NOPE").status_code == 404


def test_backfill_chains_rows_that_predate_the_ledger(client):
    with db() as conn:
        _insert(conn, public_id="WW-000000-OLD1", created_at="2026-01-01T10:00:00+00:00",
                description="two bikes from the wrong side near the old junction",
                language="en-IN", category="wrong_way", vehicles=[], lat=12.9100,
                lng=77.6200, accuracy_m=10.0, location_source="gps",
                location_label="Old stretch", status="unverified", duplicate_of=None)

    with db() as conn:
        written = evidence.ensure_chain(conn)
        state = evidence.verify(conn)

    assert written == 1
    assert state["verified"] is True
    assert state["entries"] == 1
