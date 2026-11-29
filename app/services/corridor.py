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

from .timeutil import band_of_iso, parse_iso

# Latin, Devanagari, Kannada, Tamil, Telugu.
_NON_WORD = re.compile(
    r"[^a-z0-9\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F\u0C80-\u0CFF ]+"
)
_SPACES = re.compile(r"\s+")
_LEADING_STOPWORDS = re.compile(
    r"^(?:near|at|opposite|behind|beside|close to|around|the|a|an)\s+", re.I
)
# Relative phrases describe the same place only from different directions.
_RELATIVE_TAIL = re.compile(
    r"\s+(?:side|junction|signal|bridge|flyover|circle|layout|main road|road)$", re.I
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


def build_corridors(rows: list[dict], limit: int = 5,
                    now: datetime | None = None,
                    voter_trust: dict[str, float] | None = None) -> list[dict]:
    """Group report rows by named corridor and rank them by risk score."""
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
        categories: dict[str, int] = {}
        for row in members:
            categories[row["category"]] = categories.get(row["category"], 0) + 1
        top_category, top_category_count = max(categories.items(), key=lambda item: item[1])
        score = round(count * 10 + weighted_trust * 6 + night_share * 8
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
                "last_seen": last_seen,
                "risk_score": score,
                "lat": round(sum(row["lat"] for row in members) / count, 6),
                "lng": round(sum(row["lng"] for row in members) / count, 6),
                "report_count": count,
            }
        )

    corridors.sort(key=lambda item: (-item["risk_score"], -item["count"], item["label"]))
    for index, corridor in enumerate(corridors[:limit], start=1):
        corridor["rank"] = index
    return corridors[:limit]


__all__ = ["build_corridors", "normalise_label", "title_label"]
