"""Time helpers shared by the analytics, corridor and duplicate modules.

Every timestamp is *stored* in UTC. Every hour-of-day judgement is made in one
configured local zone (IST by default: WRONGWAY_TZ_OFFSET_MINUTES=330), because
"night" has to mean night where the citizen is. Analysing in UTC shifted every
Indian evening report into the afternoon band.

`hour_of_iso` is also what the map sends to the browser, so the dashboard's hour
lens and the server's bands agree instead of disagreeing by 5h30m.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

OFFSET_MINUTES = int(os.environ.get("WRONGWAY_TZ_OFFSET_MINUTES", "330"))
LOCAL_TZ = timezone(timedelta(minutes=OFFSET_MINUTES))

BANDS = [
    ("morning", 6, 10),
    ("afternoon", 10, 16),
    ("evening", 16, 20),
    ("night", 20, 6),
]


def parse_iso(value: str) -> datetime:
    """Parse a stored ISO timestamp, tolerating a trailing Z."""
    text = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def local_time(value: str) -> datetime:
    """The stored instant, expressed in the reporting zone."""
    return parse_iso(value).astimezone(LOCAL_TZ)


def hour_of_iso(value: str) -> int:
    """Hour of day (0-23) in the reporting zone, not in UTC."""
    return local_time(value).hour


def band_of_hour(hour: int) -> str:
    if 6 <= hour < 10:
        return "morning"
    if 10 <= hour < 16:
        return "afternoon"
    if 16 <= hour < 20:
        return "evening"
    return "night"


def band_of_iso(value: str) -> str:
    return band_of_hour(hour_of_iso(value))


def band_counts(hours: list[int]) -> dict[str, int]:
    counts = {name: 0 for name, _, _ in BANDS}
    for hour in hours:
        counts[band_of_hour(hour)] += 1
    return counts


def tz_label() -> str:
    sign = "+" if OFFSET_MINUTES >= 0 else "-"
    hours, minutes = divmod(abs(OFFSET_MINUTES), 60)
    return f"UTC{sign}{hours:02d}:{minutes:02d}"
