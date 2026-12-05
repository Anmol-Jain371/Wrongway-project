"""Load clearly-labelled sample reports so a fresh dashboard is not empty.

    py -m app.seed            # insert samples if none exist
    py -m app.seed --reset    # delete existing samples and reload them

Every seeded row has is_sample = 1 and the UI labels it as sample data.
"""

from __future__ import annotations

import json
import pathlib
import sys
import uuid
from datetime import datetime, timedelta, timezone

from .database import ROOT, db, init_db
from .services import evidence

SAMPLE_PATH = ROOT / "data" / "sample_reports.json"


def _public_id(created_at: datetime) -> str:
    return f"WW-{created_at.strftime('%y%m%d')}-{uuid.uuid4().hex[:4].upper()}"


def seed(reset: bool = False) -> int:
    init_db()
    with db() as conn:
        if hasattr(conn, "_raw"):
            # Prevent simultaneous cold-start lambdas from double-seeding Postgres.
            conn.execute("SELECT pg_advisory_xact_lock(874201)")
        existing = conn.execute("SELECT COUNT(*) AS n FROM reports WHERE is_sample = 1").fetchone()["n"]
        if existing and not reset:
            print(f"{existing} sample reports already present; nothing to do.")
            return 0
        if reset:
            conn.execute(
                "DELETE FROM witness_votes WHERE report_public_id IN "
                "(SELECT public_id FROM reports WHERE is_sample = 1)"
            )
            conn.execute("DELETE FROM reports WHERE is_sample = 1")
            conn.execute("DELETE FROM evidence")
        payload = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
        now = datetime.now(timezone.utc)
        inserted = 0
        for item in payload:
            created = now - timedelta(hours=float(item["hours_ago"]))
            conn.execute(
                """
                INSERT INTO reports (public_id, created_at, description, language, category,
                                     vehicles, lat, lng, accuracy_m, location_source,
                                     location_label, status, duplicate_of, method, is_sample)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'rule_based', 1)
                """,
                (
                    _public_id(created),
                    created.isoformat(timespec="seconds"),
                    item["description"],
                    item["language"],
                    item["category"],
                    json.dumps(item["vehicles"]),
                    item["lat"],
                    item["lng"],
                    item.get("accuracy_m", 12.0),
                    item.get("location_source", "gps"),
                    item.get("location_label"),
                    item.get("status", "unverified"),
                ),
            )
            inserted += 1
        evidence.ensure_chain(conn)
    print(f"Inserted {inserted} sample reports (labelled as sample data).")
    return inserted


if __name__ == "__main__":
    seed(reset="--reset" in sys.argv)
