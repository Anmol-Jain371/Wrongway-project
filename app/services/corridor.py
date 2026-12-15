"""Named danger corridors.

A map dot answers "where". A corridor answers "which road", which is the
question a commuter actually asks. Reports are grouped by their free-text
location label after normalisation, then scored with a formula that is
printed in the UI, not hidden:

    score = count*10 + witnesses*6 + night_share*8 + recency_bonus

Recency bonus is 6 for a report in the last 6 hours, 3 within 24 hours.
Nothing here pretends to be a prediction; it ranks what citizens reported.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

# Half-life for temporal decay of a report's weight in the risk score. A report
# loses half of its weight every HALF_LIFE_HOURS hours, so a stretch that was
# busy last week does not outrank one that is busy today. Printed, not hidden.
HALF_LIFE_HOURS = 48.0
COOLING_HOURS = 24.0

from .timeutil import band_of_iso, parse_iso

# Latin, Devanagari, Kannada, Tamil, Telugu.
_NON_WORD = re.compile(
    r"[^a-z0-9\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F\u0C80-\u0CFF ]+"
)
_SPACES = re.compile(r"\s+")
_LEADING_STOPWORDS = re.compile(
    r"^(?:near|at|opposite|behind|beside|close to|around|the|a|an)\s+", re.I
)

MIN_LABEL_LENGTH = 4


def normalise_label(label: str | None) -> str | None:
    """Collapse a free-text location to a comparable corridor key."""
    if not label:
        return None
    key = label.lower().strip()
    key = _NON_WORD.sub(" ", key)
    key = _LEADING_STOPWORDS.sub("", key)
    key = _SPACES.sub(" ", key).strip()
    if len(key) < MIN_LABEL_LENGTH:
        return None
    return key


def title_label(label: str) -> str:
    """Present the normalised key the way a person would write it.

    Single-letter words are kept as they are, so "k r market" does not
    become the odd "K r Market".
    """
    words = [word if len(word) == 1 else word.capitalize() for word in label.split()]
    titled = " ".join(words)
    return titled[:1].upper() + titled[1:]


def _recency_bonus(last_seen: str, now: datetime) -> int:
    try:
        age = now - parse_iso(last_seen)
    except ValueError:
        return 0
    if age <= timedelta(hours=6):
        return 6
    if age <= timedelta(hours=24):
        return 3
    return 0


def _decay_weight(created_at: str, now: datetime, half_life_hours: float = HALF_LIFE_HOURS) -> float:
    """Exponential decay: a report is worth 1.0 today and 0.5 after one half-life."""
    try:
        age_hours = (now - parse_iso(created_at)).total_seconds() / 3600.0
    except ValueError:
        return 1.0
    if age_hours <= 0:
        return 1.0
    return round(2.0 ** (-age_hours / half_life_hours), 4)


def _is_cooling(last_seen: str, now: datetime, hours: float = COOLING_HOURS) -> bool:
    """A stretch is cooling when its most recent report is older than the window."""
    try:
        return (now - parse_iso(last_seen)) > timedelta(hours=hours)
    except ValueError:
        return True


def build_corridors(rows: list[dict], limit: int = 5,
                    now: datetime | None = None,
                    voter_trust: dict[str, float] | None = None,
                    half_life_hours: float = HALF_LIFE_HOURS) -> list[dict]:
    """Group report rows by named corridor and rank them by risk score.

    Each report's contribution decays with age (half-life ``half_life_hours``),
    so a stretch that was busy a month ago does not outrank one that is busy
    today. A stretch whose newest report is older than ``COOLING_HOURS`` is
    marked ``cooling``. Reports that disagree on category mark the stretch
    ``contested``.
    """
    voter_trust = voter_trust or {}
    now = now or datetime.now(timezone.utc)
    groups: dict[str, list[dict]] = {}
    for row in rows:
        key = normalise_label(row.get("location_label"))
        if key is None:
            continue
        groups.setdefault(key, []).append(row)

    corridors: list[dict] = []
    for key, members in groups.items():
        count = len(members)
        raw_witnesses = 0
        weighted_trust = 0.0
        for row in members:
            voters = row.get("witness_voters")
            if voters:
                raw_witnesses += len(voters)
                weighted_trust += sum(voter_trust.get(v, 0.5) for v in voters)
            else:
                raw = int(row.get("witnesses") or 0)
                raw_witnesses += raw
                wt = row.get("witness_trust")
                weighted_trust += float(wt if wt is not None else raw)
        witnesses = raw_witnesses
        night = sum(1 for row in members if band_of_iso(row["created_at"]) == "night")
        night_share = night / count
        last_seen = max(row["created_at"] for row in members)
        # Distinct ISO weeks a stretch has been reported in: a stretch that
        # shows up in more than one week is a chronic problem, not a one-off.
        weeks = set()
        for row in members:
            try:
                weeks.add(parse_iso(row["created_at"]).isocalendar()[:2])
            except (ValueError, TypeError):
                continue
        weeks_active = len(weeks) if weeks else 1
        weeks_active = len(weeks) if weeks else 1
        chronic = weeks_active >= 2
        categories: dict[str, int] = {}
        for row in members:
            categories[row["category"]] = categories.get(row["category"], 0) + 1
        top_category, top_category_count = max(categories.items(), key=lambda item: item[1])
        decay_weight = round(sum(_decay_weight(row["created_at"], now, half_life_hours)
                                 for row in members), 4)
        contested = top_category_count < count
        disagreement = count - top_category_count
        cooling = _is_cooling(last_seen, now)
        score = round(decay_weight * 10 + weighted_trust * 6 + night_share * 8
                      + _recency_bonus(last_seen, now), 1)
        corridors.append(
            {
                "label": title_label(key),
                "key": key,
                "count": count,
                "witnesses": witnesses,
                "witness_trust": round(weighted_trust, 2),
                "night_share": round(night_share, 2),
                "top_category": top_category,
                "top_category_count": top_category_count,
                "categories": categories,
                "contested": contested,
                "disagreement": disagreement,
                "last_seen": last_seen,
                "decay_weight": decay_weight,
                # Alias kept for callers that expect a generic weight field.
                "weight": decay_weight,
                "cooling": cooling,
                "weeks_active": weeks_active,
                "chronic": chronic,
                "risk_score": score,
                "lat": round(sum(row["lat"] for row in members) / count, 6),
                "lng": round(sum(row["lng"] for row in members) / count, 6),
                "report_count": count,
                "half_life_hours": half_life_hours,
            }
        )

    corridors.sort(key=lambda item: (-item["risk_score"], -item["count"], item["label"]))
    for index, corridor in enumerate(corridors[:limit], start=1):
        corridor["rank"] = index
    return corridors[:limit]


__all__ = ["build_corridors", "normalise_label", "title_label",
           "HALF_LIFE_HOURS", "COOLING_HOURS"]
