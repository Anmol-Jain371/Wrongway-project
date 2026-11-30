"""Test fixtures: every test run uses a throwaway SQLite file."""

import os
import pathlib
import tempfile

_TEST_DIR = pathlib.Path(tempfile.mkdtemp(prefix="wrongway-tests-"))
os.environ["WRONGWAY_DB"] = str(_TEST_DIR / "test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import db, init_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    init_db()
    with db() as conn:
        conn.execute("DELETE FROM reports")
        conn.execute("DELETE FROM witness_votes")
        conn.execute("DELETE FROM evidence")
        conn.execute("DELETE FROM device_events")
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def report_payload():
    return {
        "description": "Two bikes coming from the wrong side near the main junction.",
        "language": "en-IN",
        "lat": 12.9172,
        "lng": 77.6229,
        "accuracy_m": 12.0,
        "location_source": "gps",
    }
