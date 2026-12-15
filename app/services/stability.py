"""Does a hotspot survive a change of parameters?

`eps = 150 m` and `min_samples = 2` are judgement calls, and any clustering
result can be an artefact of them. Rather than defend the numbers in prose,
every hotspot is recomputed across a small grid of radii and seed counts and
the answer is printed with the cluster:

    stable 6/6      the same group of reports appears at 100 m and at 200 m
    holds 4-5/6     it appears at most settings, one or two split it
    sensitive <4/6  the cluster exists because of the threshold

Matching is by member overlap (Jaccard over report IDs) plus centroid
proximity, so a cluster that merely moves a few metres still counts as kept.
Cheap by construction: six DBSCAN passes over one city's reports.

Also reported: how many reports can disappear before the cluster dissolves
(`slack`) and how many members are load-bearing (removing them dissolves it).
"""

from __future__ import annotations

from .hotspot import build_hotspots, haversine_m

GRID: tuple[tuple[float, int], ...] = (
    (100.0, 2), (150.0, 2), (200.0, 2),
    (100.0, 3), (150.0, 3), (200.0, 3),
)


def _match(reference: dict, candidate: dict, eps_m: float) -> float:
    """Jaccard overlap of members, zero when the centroid is too far away."""
    if haversine_m(reference["lat"], reference["lng"],
                   candidate["lat"], candidate["lng"]) > max(75.0, eps_m * 0.5):
        return 0.0
    first = set(reference["report_ids"])
    second = set(candidate["report_ids"])
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


def stability(members: list[dict], rows: list[dict],
              base_eps: float = 150.0, base_min: int = 2) -> dict:
    """Score one cluster against the parameter grid."""
    reference = {
        "lat": sum(row["lat"] for row in members) / len(members),
        "lng": sum(row["lng"] for row in members) / len(members),
        "report_ids": [row["public_id"] for row in members],
    }

    tested: list[dict] = []
    kept = 0
    for eps_m, min_samples in GRID:
        spots = build_hotspots(rows, eps_m=eps_m, min_samples=min_samples)
        best_score = 0.0
        best_spot = None
        for spot in spots:
            score = _match(reference, spot, eps_m)
            if score > best_score:
                best_score, best_spot = score, spot
        survived = best_score >= 0.5
        kept += 1 if survived else 0
        tested.append({
            "eps_m": eps_m,
            "min_samples": min_samples,
            "members": best_spot["count"] if best_spot else 0,
            "overlap": round(best_score, 2),
            "kept": survived,
        })

    share = kept / len(GRID)
    if kept == len(GRID):
        verdict = "stable"
    elif kept >= len(GRID) - 2:
        verdict = "holds"
    else:
        verdict = "sensitive"

    # How many reports can disappear before this stops being a hotspot.
    slack = max(0, len(members) - base_min)

    # A member is load-bearing when removing it dissolves the cluster: no
    # cluster in the remaining rows still matches the original by overlap.
    critical_members = 0
    member_ids = {row["public_id"] for row in members}
    for target in members:
        remaining_rows = [row for row in rows if row["public_id"] != target["public_id"]]
        spots = build_hotspots(remaining_rows, eps_m=base_eps, min_samples=base_min)
        best = 0.0
        for spot in spots:
            score = _match(reference, spot, base_eps)
            if score > best:
                best = score
        # Removing a load-bearing member drops overlap below half.
        if best < 0.5:
            critical_members += 1

    support = "robust" if slack >= 2 else ("fragile" if slack == 0 else "holds")

    return {
        "configs": len(GRID),
        "kept": kept,
        "share": round(share, 2),
        "verdict": verdict,
        "base": {"eps_m": base_eps, "min_samples": base_min},
        "tested": tested,
        "slack": slack,
        "critical_members": critical_members,
        "support": support,
        "note": "Same reports, re-clustered at 100/150/200 m and 2/3 reports. "
                "A cluster that only exists at one setting is a threshold, not a road. "
                "slack = reports removable before the cluster dissolves; "
                "critical_members = members whose removal dissolves it.",
    }


__all__ = ["stability", "GRID"]
