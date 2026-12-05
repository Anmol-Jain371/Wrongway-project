"""Road-topology snapping and one-way vector verification.

A GPS pin in isolation only states where a phone stood; it does not state
whether the road itself is a divided one-way carriageway or which direction
legal traffic flows. This module provides a transparent, pure-Python local
topology table for major Bengaluru corridors and computes:

1. Orthogonal point-to-segment projection onto the nearest carriageway.
2. Uncertainty-bounded snap confidence (imprecise GPS pins discount certainty).
3. Heading-delta vector check when an observed vehicle bearing is supplied:
   comparing observed motion against legal one-way flow (delta >= 135 deg
   indicates an opposing wrong-way vector).

Like everything else in WRONGWAY, this is a deterministic geometry check—not
a hidden routing black box—and its parameters are returned alongside every match.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .duplicate import ACCURACY_FLOOR_M, uncertainty_radius
from .hotspot import haversine_m

_METRES_PER_DEG_LAT = 111_320.0
DEFAULT_SNAP_MAX_M = 120.0
OPPOSING_ANGLE_DEG = 135.0
ALIGNED_ANGLE_DEG = 45.0


@dataclass(frozen=True)
class RoadSegment:
    segment_id: str
    road_name: str
    corridor: str
    start_lat: float
    start_lng: float
    end_lat: float
    end_lng: float
    oneway: bool
    road_type: str
    max_snap_m: float = DEFAULT_SNAP_MAX_M


# Major Bengaluru one-way stretches, flyovers, ramps and service roads aligned
# with OpenStreetMap arterial geometry. Bearing is computed from start -> end.
SEGMENTS: tuple[RoadSegment, ...] = (
    RoadSegment(
        segment_id="BLR-SILK-WB",
        road_name="Silk Board Flyover / ORR Westbound",
        corridor="Silk Board junction",
        start_lat=12.9178, start_lng=77.6258,
        end_lat=12.9168, end_lng=77.6208,
        oneway=True, road_type="flyover_oneway",
    ),
    RoadSegment(
        segment_id="BLR-SILK-SR",
        road_name="Silk Board Service Road (Hosur Rd)",
        corridor="Silk Board service road",
        start_lat=12.9192, start_lng=77.6252,
        end_lat=12.9176, end_lng=77.6234,
        oneway=True, road_type="service_road_oneway",
    ),
    RoadSegment(
        segment_id="BLR-MRTH-SB",
        road_name="Marathahalli Bridge ORR Southbound",
        corridor="Marathahalli bridge",
        start_lat=12.9588, start_lng=77.7008,
        end_lat=12.9548, end_lng=77.7016,
        oneway=True, road_type="bridge_oneway",
    ),
    RoadSegment(
        segment_id="BLR-HBBL-SB",
        road_name="Hebbal Flyover Ramp Southbound",
        corridor="Hebbal flyover",
        start_lat=13.0382, start_lng=77.5964,
        end_lat=13.0338, end_lng=77.5976,
        oneway=True, road_type="flyover_oneway",
    ),
    RoadSegment(
        segment_id="BLR-KRMT-EB",
        road_name="KR Market Junction One-Way Loop",
        corridor="KR Market junction",
        start_lat=12.9598, start_lng=77.5742,
        end_lat=12.9616, end_lng=77.5774,
        oneway=True, road_type="junction_oneway",
    ),
    RoadSegment(
        segment_id="BLR-JYN4-EB",
        road_name="Jayanagar 4th Block 11th Main",
        corridor="Jayanagar 4th block",
        start_lat=12.9308, start_lng=77.5818,
        end_lat=12.9312, end_lng=77.5852,
        oneway=True, road_type="arterial_oneway",
    ),
    RoadSegment(
        segment_id="BLR-WTFD-EB",
        road_name="Whitefield Main Road One-Way Stretch",
        corridor="Whitefield main road",
        start_lat=12.9702, start_lng=77.7478,
        end_lat=12.9694, end_lng=77.7522,
        oneway=True, road_type="arterial_oneway",
    ),
    RoadSegment(
        segment_id="BLR-ECITY-SE",
        road_name="Electronic City Phase 1 Toll Approach",
        corridor="Electronic City phase 1 toll",
        start_lat=12.8472, start_lng=77.6584,
        end_lat=12.8438, end_lng=77.6616,
        oneway=True, road_type="toll_oneway",
    ),
    RoadSegment(
        segment_id="BLR-YSHW-SE",
        road_name="Yeshwanthpur Circle Tumkur Rd Ramp",
        corridor="Yeshwanthpur circle",
        start_lat=13.0304, start_lng=77.5532,
        end_lat=13.0272, end_lng=77.5554,
        oneway=True, road_type="circle_oneway",
    ),
    RoadSegment(
        segment_id="BLR-MGRD-EB",
        road_name="MG Road (Brigade–Trinity One-Way)",
        corridor="MG Road metro",
        start_lat=12.9754, start_lng=77.6042,
        end_lat=12.9759, end_lng=77.6094,
        oneway=True, road_type="cbd_oneway",
    ),
    RoadSegment(
        segment_id="BLR-TINF-EB",
        road_name="Tin Factory Flyover Eastbound",
        corridor="Tin Factory",
        start_lat=12.9964, start_lng=77.6584,
        end_lat=12.9978, end_lng=77.6632,
        oneway=True, road_type="flyover_oneway",
    ),
    RoadSegment(
        segment_id="BLR-IND100-NB",
        road_name="Indiranagar 100 Feet Road",
        corridor="Indiranagar 100ft road",
        start_lat=12.9712, start_lng=77.6412,
        end_lat=12.9792, end_lng=77.6410,
        oneway=False, road_type="divided_arterial",
    ),
    RoadSegment(
        segment_id="BLR-ECITY-HOSUR-SB",
        road_name="Electronic City Hosur Rd Southbound Service Rd",
        corridor="Electronic City Hosur road",
        start_lat=12.8552, start_lng=77.6660,
        end_lat=12.8498, end_lng=77.6692,
        oneway=True, road_type="service_road_oneway",
    ),
    RoadSegment(
        segment_id="BLR-ECITY-HOSUR-NB",
        road_name="Electronic City Konappana Agrahara Northbound",
        corridor="Konappana Agrahara",
        start_lat=12.8498, start_lng=77.6666,
        end_lat=12.8554, end_lng=77.6634,
        oneway=True, road_type="service_road_oneway",
    ),
    RoadSegment(
        segment_id="BLR-ECITY-NEEL-EB",
        road_name="Neeladri Road Electronic City Phase 1",
        corridor="Neeladri road",
        start_lat=12.8415, start_lng=77.6445,
        end_lat=12.8413, end_lng=77.6525,
        oneway=False, road_type="divided_arterial",
    ),
    RoadSegment(
        segment_id="BLR-BELL-ORR-NB",
        road_name="Bellandur Outer Ring Road Northbound",
        corridor="Bellandur ORR",
        start_lat=12.9345, start_lng=77.6928,
        end_lat=12.9398, end_lng=77.6958,
        oneway=True, road_type="orr_oneway",
    ),
    RoadSegment(
        segment_id="BLR-MEKH-SB",
        road_name="Mekhri Circle Underpass Southbound",
        corridor="Mekhri Circle",
        start_lat=13.0222, start_lng=77.5832,
        end_lat=13.0185, end_lng=77.5842,
        oneway=True, road_type="underpass_oneway",
    ),
    RoadSegment(
        segment_id="BLR-KENG-EB",
        road_name="Kengeri Mysore Road Eastbound",
        corridor="Kengeri Main Road",
        start_lat=12.9218, start_lng=77.4810,
        end_lat=12.9242, end_lng=77.4875,
        oneway=True, road_type="arterial_oneway",
    ),
    RoadSegment(
        segment_id="BLR-BRIG-NB",
        road_name="Brigade Road One-Way Northbound",
        corridor="Brigade Road",
        start_lat=12.9698, start_lng=77.6068,
        end_lat=12.9748, end_lng=77.6066,
        oneway=True, road_type="cbd_oneway",
    ),
    RoadSegment(
        segment_id="BLR-DOML-EB",
        road_name="Domlur Flyover Inner Ring Road",
        corridor="Domlur flyover",
        start_lat=12.9602, start_lng=77.6372,
        end_lat=12.9614, end_lng=77.6416,
        oneway=True, road_type="flyover_oneway",
    ),
)


def _to_local_m(lat: float, lng: float, ref_lat: float, ref_lng: float) -> tuple[float, float]:
    """Local tangent-plane offsets (east_m, north_m) around (ref_lat, ref_lng)."""
    cos_lat = max(0.01, math.cos(math.radians(ref_lat)))
    east = (lng - ref_lng) * _METRES_PER_DEG_LAT * cos_lat
    north = (lat - ref_lat) * _METRES_PER_DEG_LAT
    return east, north


def segment_bearing_deg(seg: RoadSegment) -> float:
    """Initial compass bearing (0..360, clockwise from true north) along the segment."""
    dx, dy = _to_local_m(seg.end_lat, seg.end_lng, seg.start_lat, seg.start_lng)
    angle = math.degrees(math.atan2(dx, dy))
    return round((angle + 360.0) % 360.0, 1)


def compass_label(bearing_deg: float) -> str:
    dirs = ("Northbound", "NE-bound", "Eastbound", "SE-bound",
            "Southbound", "SW-bound", "Westbound", "NW-bound")
    idx = int(((bearing_deg + 22.5) % 360.0) // 45.0)
    return dirs[idx]


def _project_point(lat: float, lng: float, seg: RoadSegment) -> tuple[float, float, float]:
    """Project (lat, lng) onto segment AB. Returns (snap_lat, snap_lng, distance_m)."""
    ax, ay = _to_local_m(seg.start_lat, seg.start_lng, lat, lng)
    bx, by = _to_local_m(seg.end_lat, seg.end_lng, lat, lng)
    abx, aby = bx - ax, by - ay
    denom = abx * abx + aby * aby
    if denom <= 1e-9:
        t = 0.0
    else:
        t = max(0.0, min(1.0, -(ax * abx + ay * aby) / denom))
    snap_lat = seg.start_lat + t * (seg.end_lat - seg.start_lat)
    snap_lng = seg.start_lng + t * (seg.end_lng - seg.start_lng)
    dist_m = haversine_m(lat, lng, snap_lat, snap_lng)
    return snap_lat, snap_lng, dist_m


def angular_delta_deg(bearing_a: float, bearing_b: float) -> float:
    """Smallest angle between two compass headings in [0, 180] degrees."""
    diff = abs((bearing_a - bearing_b + 180.0) % 360.0 - 180.0)
    return round(diff, 1)


def verify_heading_anomaly(observed_bearing_deg: float | None,
                           legal_bearing_deg: float,
                           oneway: bool) -> dict:
    """Check whether an observed vehicle heading opposes legal one-way traffic."""
    if observed_bearing_deg is None:
        return {
            "checked": False,
            "vector_status": "heading_not_provided",
            "heading_delta_deg": None,
        }
    delta = angular_delta_deg(observed_bearing_deg, legal_bearing_deg)
    if not oneway:
        status = "two_way_corridor"
    elif delta >= OPPOSING_ANGLE_DEG:
        status = "opposing_oneway"
    elif delta <= ALIGNED_ANGLE_DEG:
        status = "aligned_with_flow"
    else:
        status = "cross_traffic"
    return {
        "checked": True,
        "observed_bearing_deg": round(float(observed_bearing_deg) % 360.0, 1),
        "heading_delta_deg": delta,
        "vector_status": status,
        "opposing_oneway": status == "opposing_oneway",
    }


def snap_to_road(lat: float, lng: float, *,
                 accuracy_m: float | None = None,
                 observed_bearing_deg: float | None = None,
                 segments: tuple[RoadSegment, ...] = SEGMENTS) -> dict:
    """Snap coordinates to the closest mapped corridor and verify one-way geometry."""
    radius_m = uncertainty_radius(accuracy_m)
    best: tuple[float, RoadSegment, float, float] | None = None
    for seg in segments:
        s_lat, s_lng, dist_m = _project_point(lat, lng, seg)
        if best is None or dist_m < best[0]:
            best = (dist_m, seg, s_lat, s_lng)

    if best is None:
        return {"matched": False, "reason": "no_topology_segments"}

    dist_m, seg, snap_lat, snap_lng = best
    effective_limit = seg.max_snap_m + radius_m * 0.5
    legal_bearing = segment_bearing_deg(seg)
    matched = dist_m <= effective_limit

    if not matched:
        return {
            "matched": False,
            "nearest_segment_id": seg.segment_id,
            "nearest_road": seg.road_name,
            "distance_m": round(dist_m, 1),
            "effective_limit_m": round(effective_limit, 1),
            "reason": "outside_mapped_corridors",
        }

    spatial = max(0.0, 1.0 - dist_m / effective_limit)
    precision = min(1.0, ACCURACY_FLOOR_M / radius_m)
    snap_confidence = round(spatial * precision, 3)
    vector = verify_heading_anomaly(observed_bearing_deg, legal_bearing, seg.oneway)

    return {
        "matched": True,
        "segment_id": seg.segment_id,
        "road_name": seg.road_name,
        "corridor": seg.corridor,
        "road_type": seg.road_type,
        "oneway": seg.oneway,
        "legal_bearing_deg": legal_bearing,
        "legal_direction": compass_label(legal_bearing),
        "snap_lat": round(snap_lat, 6),
        "snap_lng": round(snap_lng, 6),
        "snap_distance_m": round(dist_m, 1),
        "effective_limit_m": round(effective_limit, 1),
        "snap_confidence": snap_confidence,
        "vector": vector,
    }


def topology_summary(rows: list[dict] | None = None) -> dict:
    """Return all mapped road segments with legal headings and live incident counts."""
    rows = rows or []
    counts: dict[str, int] = {}
    wrong_way_counts: dict[str, int] = {}
    for row in rows:
        snap = snap_to_road(row["lat"], row["lng"], accuracy_m=row.get("accuracy_m"))
        if snap.get("matched"):
            sid = snap["segment_id"]
            counts[sid] = counts.get(sid, 0) + 1
            if row.get("category") == "wrong_way":
                wrong_way_counts[sid] = wrong_way_counts.get(sid, 0) + 1

    out = []
    for seg in SEGMENTS:
        bearing = segment_bearing_deg(seg)
        out.append({
            "segment_id": seg.segment_id,
            "road_name": seg.road_name,
            "corridor": seg.corridor,
            "oneway": seg.oneway,
            "road_type": seg.road_type,
            "legal_bearing_deg": bearing,
            "legal_direction": compass_label(bearing),
            "start": [seg.start_lat, seg.start_lng],
            "end": [seg.end_lat, seg.end_lng],
            "report_count": counts.get(seg.segment_id, 0),
            "wrong_way_count": wrong_way_counts.get(seg.segment_id, 0),
        })
    return {
        "count": len(out),
        "oneway_segments": sum(1 for s in out if s["oneway"]),
        "segments": out,
        "note": "Orthogonal point-to-segment projection over mapped Bengaluru arterial segments. "
                "Snap confidence is discounted by reported GPS uncertainty.",
    }


__all__ = [
    "RoadSegment",
    "SEGMENTS",
    "angular_delta_deg",
    "compass_label",
    "segment_bearing_deg",
    "snap_to_road",
    "topology_summary",
    "verify_heading_anomaly",
]
