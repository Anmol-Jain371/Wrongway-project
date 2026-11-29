"""Time helpers shared by the analytics and duplicate modules."""

from __future__ import annotations

from datetime import datetime, timezone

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


def band_of_hour(hour: int) -> str:
    if 6 <= hour < 10:
        return "morning"
    if 10 <= hour < 16:
        return "afternoon"
    if 16 <= hour < 20:
        return "evening"
    return "night"


def band_of_iso(value: str) -> str:
    return band_of_hour(parse_iso(value).hour)


def band_counts(hours: list[int]) -> dict[str, int]:
    counts = {name: 0 for name, _, _ in BANDS}
    for hour in hours:
        counts[band_of_hour(hour)] += 1
    return counts
