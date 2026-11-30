"""Time-of-day risk forecast.

Nothing here is a trained model, and it never pretends to be. The forecast is
a smoothed time-of-day baseline over the timestamps citizens already saved:
"at 02:00 on Hebbal Flyover, wrong-way reports happened before, so they are
likely again". Confidence widens with more reports and a more peaked
distribution, so a corridor with one report is never sold as a prediction.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime

from .timeutil import LOCAL_TZ, hour_of_iso, tz_label

NIGHT_HOURS = set(range(20, 24)) | set(range(0, 6))


def _hour_of(iso: str) -> int:
    try:
        return hour_of_iso(iso)
    except (ValueError, TypeError):
        return 0


def _smooth(hist: list[float], radius: int = 2) -> list[float]:
    """Circular smoothing, so one report at 03:00 also warms 01:00–05:00."""
    n = len(hist)
    out = [0.0] * n
    for i in range(n):
        acc = 0.0
        weight_sum = 0.0
        for offset in range(-radius, radius + 1):
            weight = 1.0 / (abs(offset) + 1)
            acc += hist[(i + offset) % n] * weight
            weight_sum += weight
        out[i] = acc / weight_sum
    return out


def _score_at(prob: list[float], count: int, trust: float, night_share: float, hour: int) -> float:
    base = prob[hour] * count * 10.0
    bonus = trust * 2.0                       # witness lift, already weighted
    if hour in NIGHT_HOURS:
        bonus += 8.0 * night_share
    return round(base + bonus, 2)


def build_forecast(rows: list[dict], now_hour: int | None = None,
                   horizon: int = 3, voter_trust: dict[str, float] | None = None) -> dict:
    """Per-corridor risk surface plus what the next `horizon` hours look like."""
    from app.services.corridor import normalise_label, title_label

    voter_trust = voter_trust or {}
    now_hour = datetime.now(LOCAL_TZ).hour if now_hour is None else now_hour
    horizon = max(1, min(6, int(horizon)))

    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        key = normalise_label(row.get("location_label") or "")
        if key:
            groups[key].append(row)

    corridors: list[dict] = []
    for key, members in groups.items():
        count = len(members)
        hist = [0.0] * 24
        trust = 0.0
        night = 0
        for member in members:
            hour = _hour_of(member.get("created_at", ""))
            hist[hour] += 1.0
            night += 1 if hour in NIGHT_HOURS else 0
            voters = member.get("witness_voters")
            if voters:
                trust += sum(voter_trust.get(v, 0.5) for v in voters)
            else:
                trust += float(member.get("witness_trust") or member.get("witnesses") or 0)

        smoothed = _smooth(hist)
        total = sum(smoothed) or 1.0
        prob = [value / total for value in smoothed]
        night_share = night / count if count else 0.0

        hourly = [_score_at(prob, count, trust, night_share, hour) for hour in range(24)]
        ahead = [(now_hour + step + 1) % 24 for step in range(horizon)]
        now_score = _score_at(prob, count, trust, night_share, now_hour)
        forecast_score = round(sum(hourly[hour] for hour in ahead) / len(ahead), 2)
        peak_hour = max(range(24), key=lambda hour: (prob[hour], -hour))

        entropy = -sum(p * math.log(p + 1e-12) for p in prob)
        peakedness = 1.0 - entropy / math.log(24)
        # n/(n+5) keeps one report near 0.15 — never a confident prediction.
        confidence = round(min(0.95, max(0.1, (count / (count + 5.0)) * (0.4 + 0.6 * peakedness))), 2)

        corridors.append({
            "key": key,
            "label": title_label(key),
            "count": count,
            "witness_trust": round(trust, 2),
            "now_score": now_score,
            "forecast_score": forecast_score,
            "confidence": confidence,
            "peak_hour": peak_hour,
            "window_from": ahead[0],
            "window_to": (ahead[-1] + 1) % 24,
            "hourly": hourly,
            "share_of_risk": 0.0,
        })

    total_forecast = sum(c["forecast_score"] for c in corridors) or 1.0
    # A 0-100 index reads better than a raw score whose magnitude depends on
    # how many reports exist; the raw number stays available in the payload.
    peak = max((c["forecast_score"] for c in corridors), default=0.0) or 1.0
    for corridor in corridors:
        corridor["share_of_risk"] = round(corridor["forecast_score"] / total_forecast * 100)
        corridor["index"] = round(corridor["forecast_score"] / peak * 100)
        corridor["now_index"] = round(corridor["now_score"] / peak * 100)
    corridors.sort(key=lambda c: (-c["forecast_score"], c["label"]))
    for index, corridor in enumerate(corridors, start=1):
        corridor["rank"] = index

    return {
        "now_hour": now_hour,
        "horizon": horizon,
        "timezone": tz_label(),
        "corridors": corridors,
        "method": "smoothed_time_of_day_baseline",
        "note": "Not a trained model: a smoothed share of past reports at each hour of "
                "the day, lifted by witness confirmations and night exposure. Confidence "
                "grows with the number of reports and how peaked the pattern is.",
    }
