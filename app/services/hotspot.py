"""Spatial clustering without third-party dependencies.

A small DBSCAN implementation over haversine distance. Keeping it in plain
Python means the threshold logic can be read and defended line by line, and
the app installs with no compiled packages.
"""

from __future__ import annotations

import math

from .timeutil import band_of_iso, band_of_hour

EARTH_RADIUS_M = 6371008.8


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def dbscan(points: list[tuple[float, float]], eps_m: float = 150.0, min_samples: int = 2) -> list[list[int]]:
    """Cluster (lat, lng) points. Returns clusters as lists of indices.

    Noise points are omitted. A cluster always has at least `min_samples`
    members, so one citizen report can never become a hotspot.
    """
    size = len(points)
    labels = [-1] * size
    visited = [False] * size

    def neighbours(index: int) -> list[int]:
        lat, lng = points[index]
        return [
            other
            for other in range(size)
            if haversine_m(lat, lng, points[other][0], points[other][1]) <= eps_m
        ]

    cluster_id = 0
    for index in range(size):
        if visited[index]:
            continue
        visited[index] = True
        seeds = neighbours(index)
        if len(seeds) < min_samples:
            continue
        labels[index] = cluster_id
        queue = list(seeds)
        while queue:
            current = queue.pop()
            if not visited[current]:
                visited[current] = True
                current_neighbours = neighbours(current)
                if len(current_neighbours) >= min_samples:
                    queue.extend(current_neighbours)
            if labels[current] == -1:
                labels[current] = cluster_id
        cluster_id += 1

    clusters: list[list[int]] = [[] for _ in range(cluster_id)]
    for index, label in enumerate(labels):
        if label >= 0:
            clusters[label].append(index)
    return [cluster for cluster in clusters if len(cluster) >= min_samples]


def summarise_cluster(rows: list[dict], eps_m: float = 150.0) -> dict:
    """Turn a cluster of report rows into a dashboard-friendly hotspot."""
    count = len(rows)
    lat = sum(row["lat"] for row in rows) / count
    lng = sum(row["lng"] for row in rows) / count
    radius = max(haversine_m(lat, lng, row["lat"], row["lng"]) for row in rows)
    categories: dict[str, int] = {}
    for row in rows:
        categories[row["category"]] = categories.get(row["category"], 0) + 1
    times = sorted(row["created_at"] for row in rows)
    bands: dict[str, int] = {}
    for row in rows:
        band = band_of_iso(row["created_at"])
        bands[band] = bands.get(band, 0) + 1
    peak_band = max(bands.items(), key=lambda item: item[1])[0]
    latest = max(rows, key=lambda row: row["created_at"])
    return {
        "lat": round(lat, 6),
        "lng": round(lng, 6),
        "count": count,
        # Member IDs let the stability check match clusters across parameters
        # without re-deriving them from coordinates.
        "report_ids": [row["public_id"] for row in rows],
        "witnesses": sum(int(row.get("witnesses") or 0) for row in rows),
        "latest_report_id": latest["public_id"],
        "latest_category": latest["category"],
        "radius_m": round(max(radius, 25.0)),
        "categories": categories,
        "first_seen": times[0],
        "last_seen": times[-1],
        "peak_band": peak_band,
        "corroborated": count >= 2,
        "eps_m": eps_m,
    }


def build_hotspots(rows: list[dict], eps_m: float = 150.0, min_samples: int = 2) -> list[dict]:
    """Cluster report rows and return hotspot summaries, busiest first."""
    if len(rows) < min_samples:
        return []
    points = [(row["lat"], row["lng"]) for row in rows]
    clusters = dbscan(points, eps_m=eps_m, min_samples=min_samples)
    hotspots = [summarise_cluster([rows[i] for i in cluster], eps_m=eps_m) for cluster in clusters]
    hotspots.sort(key=lambda item: (-item["count"], item["first_seen"]))
    return hotspots


__all__ = ["haversine_m", "dbscan", "build_hotspots", "summarise_cluster", "band_of_hour"]
