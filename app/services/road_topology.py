"""Road-topology snapping and one-way vector verification.

Combines:
1. 20 curated Bengaluru arterial & flyover stretches (`SEGMENTS`) with canonical
   corridor labels.
2. 280 real OpenStreetMap `oneway=yes` polylines (`data/blr_oneway.json`) covering
   Electronic City, Silk Board–Bellandur, CBD–Indiranagar, and Kengeri–Jayanagar,
   indexed in a 0.01-degree (~1.1 km) spatial grid for sub-millisecond snapping.

Computes orthogonal point-to-segment projection, GPS-uncertainty-discounted snap
confidence, and heading-delta verification (`delta >= 135 deg` opposes one-way flow).
"""

from __future__ import annotations

import json
import math
import pathlib
from dataclasses import dataclass

from .duplicate import ACCURACY_FLOOR_M, uncertainty_radius
from .hotspot import haversine_m

_METRES_PER_DEG_LAT = 111_320.0
DEFAULT_SNAP_MAX_M = 120.0
OPPOSING_ANGLE_DEG = 135.0
ALIGNED_ANGLE_DEG = 45.0
GRID_STEP_DEG = 0.01
OSM_DATA_PATH = pathlib.Path(__file__).resolve().parent.parent.parent / "data" / "blr_oneway.json"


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


# Major Bengaluru stretches, flyovers, ramps and service roads aligned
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
    RoadSegment(
        segment_id="DEL-CP-CIR",
        road_name="New Delhi Connaught Place Outer Circle (Clockwise)",
        corridor="Connaught Place Delhi",
        start_lat=28.6341, start_lng=77.2167,
        end_lat=28.6348, end_lng=77.2215,
        oneway=True, road_type="circle_oneway",
    ),
    RoadSegment(
        segment_id="MUM-MAR-NB",
        road_name="Mumbai Marine Drive Northbound Corridor",
        corridor="Marine Drive Mumbai",
        start_lat=18.9322, start_lng=72.8258,
        end_lat=18.9405, end_lng=72.8235,
        oneway=True, road_type="coastal_oneway",
    ),
    RoadSegment(
        segment_id="HYD-HITEC-EB",
        road_name="Hyderabad HITEC City Cyber Towers Loop",
        corridor="HITEC City Hyderabad",
        start_lat=17.4488, start_lng=78.3788,
        end_lat=17.4508, end_lng=78.3832,
        oneway=True, road_type="junction_oneway",
    ),
    RoadSegment(
        segment_id="CHE-ANNA-SW",
        road_name="Chennai Anna Salai One-Way Stretch",
        corridor="Anna Salai Chennai",
        start_lat=13.0604, start_lng=80.2584,
        end_lat=13.0568, end_lng=80.2544,
        oneway=True, road_type="arterial_oneway",
    ),
    RoadSegment(
        segment_id="PUN-FC-NB",
        road_name="Pune Fergusson College (FC) Road One-Way",
        corridor="FC Road Pune",
        start_lat=18.5182, start_lng=73.8412,
        end_lat=18.5236, end_lng=73.8414,
        oneway=True, road_type="arterial_oneway",
    ),
    RoadSegment(
        segment_id="KOL-PARK-EB",
        road_name="Kolkata Park Street One-Way Eastbound",
        corridor="Park Street Kolkata",
        start_lat=22.5535, start_lng=88.3508,
        end_lat=22.5518, end_lng=88.3558,
        oneway=True, road_type="arterial_oneway",
    ),
)


def _cell_of(lat: float, lng: float) -> tuple[int, int]:
    return (int(math.floor(lat / GRID_STEP_DEG)), int(math.floor(lng / GRID_STEP_DEG)))


def _load_osm_segments() -> tuple[tuple[RoadSegment, ...], dict[tuple[int, int], list[RoadSegment]], tuple[dict, ...]]:
    if not OSM_DATA_PATH.exists():
        return (), {}, ()
    try:
        ways = json.loads(OSM_DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return (), {}, ()

    segs: list[RoadSegment] = []
    grid: dict[tuple[int, int], list[RoadSegment]] = {}
    overlay: list[dict] = []
    for way in ways:
        pts = way.get("points") or []
        name = (way.get("name") or "Mapped One-Way Stretch").strip()
        hw = way.get("highway") or "road"
        wid = way.get("id")
        if len(pts) >= 2:
            overlay.append({
                "id": wid,
                "name": name,
                "highway": hw,
                "zone": way.get("zone") or "",
                "points": [[round(float(p[0]), 5), round(float(p[1]), 5)] for p in pts],
            })
        for idx in range(len(pts) - 1):
            a_lat, a_lng = float(pts[idx][0]), float(pts[idx][1])
            b_lat, b_lng = float(pts[idx + 1][0]), float(pts[idx + 1][1])
            if abs(a_lat - b_lat) < 1e-7 and abs(a_lng - b_lng) < 1e-7:
                continue
            seg = RoadSegment(
                segment_id=f"OSM-{wid}-{idx}",
                road_name=name,
                corridor=name,
                start_lat=a_lat, start_lng=a_lng,
                end_lat=b_lat, end_lng=b_lng,
                oneway=True,
                road_type=f"osm_{hw}",
                max_snap_m=75.0,
            )
            segs.append(seg)
            cells = {_cell_of(a_lat, a_lng), _cell_of(b_lat, b_lng)}
            for cell in cells:
                grid.setdefault(cell, []).append(seg)
    return tuple(segs), grid, tuple(overlay)


OSM_SEGMENTS, OSM_GRID, OSM_OVERLAY = _load_osm_segments()
OSM_WAYS_COUNT = len(OSM_OVERLAY)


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


def _best_in(lat: float, lng: float, candidates: list[RoadSegment] | tuple[RoadSegment, ...]):
    best = None
    for seg in candidates:
        s_lat, s_lng, dist_m = _project_point(lat, lng, seg)
        if best is None or dist_m < best[0]:
            best = (dist_m, seg, s_lat, s_lng)
    return best


def snap_to_road(lat: float, lng: float, *,
                 accuracy_m: float | None = None,
                 observed_bearing_deg: float | None = None,
                 segments: tuple[RoadSegment, ...] | None = None) -> dict:
    """Snap coordinates to curated corridors first, then Bengaluru OSM one-way grid."""
    radius_m = uncertainty_radius(accuracy_m)
    curated = SEGMENTS if segments is None else segments
    best = _best_in(lat, lng, curated)

    # Check if a curated stretch already matches cleanly; otherwise consult local OSM grid.
    use_osm = segments is None and OSM_GRID
    if best is not None:
        dist_c, seg_c, _, _ = best
        if dist_c <= seg_c.max_snap_m + radius_m * 0.5:
            use_osm = False

    if use_osm:
        cx, cy = _cell_of(lat, lng)
        nearby: list[RoadSegment] = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                nearby.extend(OSM_GRID.get((cx + dx, cy + dy), ()))
        osm_best = _best_in(lat, lng, nearby)
        if osm_best is not None and (best is None or osm_best[0] < best[0]):
            best = osm_best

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
    """Return curated road segments with legal headings and live incident counts."""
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
        "osm_ways_loaded": OSM_WAYS_COUNT,
        "osm_subsegments": len(OSM_SEGMENTS),
        "segments": out,
        "osm_ways": list(OSM_OVERLAY),
        "note": f"{len(out)} pan-India curated corridors + {OSM_WAYS_COUNT} OpenStreetMap oneway=yes ways "
                f"({len(OSM_SEGMENTS)} indexed sub-segments). Snap confidence is discounted by GPS uncertainty.",
    }


LOCALITY_ANCHORS = {
    "koramangala": (12.9352, 77.6245, "Bengaluru"),
    "indiranagar": (12.9784, 77.6408, "Bengaluru"),
    "hsr layout": (12.9116, 77.6389, "Bengaluru"),
    "btm layout": (12.9166, 77.6101, "Bengaluru"),
    "jayanagar": (12.9250, 77.5938, "Bengaluru"),
    "whitefield": (12.9698, 77.7500, "Bengaluru"),
    "mg road": (12.9756, 77.6066, "Bengaluru"),
    "hebbal": (13.0358, 77.5970, "Bengaluru"),
    "yelahanka": (13.1007, 77.5963, "Bengaluru"),
    "bandra": (19.0596, 72.8295, "Mumbai"),
    "andheri": (19.1136, 72.8697, "Mumbai"),
    "dadar": (19.0178, 72.8478, "Mumbai"),
    "gachibowli": (17.4401, 78.3489, "Hyderabad"),
    "madhapur": (17.4483, 78.3915, "Hyderabad"),
    "jubilee hills": (17.4326, 78.4071, "Hyderabad"),
    "cyber hub": (28.4948, 77.0887, "Gurugram"),
    "noida sector 18": (28.5708, 77.3261, "Noida"),
    "anna nagar": (13.0850, 80.2101, "Chennai"),
    "t nagar": (13.0418, 80.2341, "Chennai"),
}


def find_corridor_anchor(text: str | None) -> dict | None:
    """Resolve a spoken corridor/road hint to a map anchor (lat, lng) across India."""
    if not text or not text.strip():
        return None
    norm = " ".join(re_sub for re_sub in text.lower().replace("-", " ").split())
    best: tuple[int, dict] | None = None

    for seg in SEGMENTS:
        candidates = (seg.corridor.lower(), seg.road_name.lower())
        for cand in candidates:
            tokens = [t for t in cand.replace("(", " ").replace(")", " ").split() if len(t) >= 3]
            if cand in norm or (len(tokens) >= 2 and all(t in norm for t in tokens[:2])):
                score = len(cand) + (20 if cand in norm else 0)
                if best is None or score > best[0]:
                    best = (
                        score,
                        {
                            "lat": round((seg.start_lat + seg.end_lat) / 2.0, 6),
                            "lng": round((seg.start_lng + seg.end_lng) / 2.0, 6),
                            "corridor": seg.corridor,
                            "road_name": seg.road_name,
                            "segment_id": seg.segment_id,
                        },
                    )

    if best is None and OSM_OVERLAY:
        for way in OSM_OVERLAY:
            name = (way.get("name") or "").strip()
            if len(name) < 5 or name.lower() == "mapped one-way stretch":
                continue
            low = name.lower()
            if low in norm and (best is None or len(low) > best[0]):
                pts = way["points"]
                mid = pts[len(pts) // 2]
                best = (
                    len(low),
                    {
                        "lat": mid[0],
                        "lng": mid[1],
                        "corridor": name,
                        "road_name": name,
                        "segment_id": f"OSM-{way['id']}",
                    },
                )
    if best is None:
        import re
        for name, (lat, lng, city) in LOCALITY_ANCHORS.items():
            if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", norm):
                best = (len(name), {"lat": lat, "lng": lng, "corridor": f"{name.title()}, {city}",
                                    "road_name": name.title(), "segment_id": "LOCALITY-IN"})
                break
    return best[1] if best else None


__all__ = [
    "OSM_SEGMENTS",
    "OSM_WAYS_COUNT",
    "RoadSegment",
    "SEGMENTS",
    "LOCALITY_ANCHORS",
    "angular_delta_deg",
    "compass_label",
    "find_corridor_anchor",
    "segment_bearing_deg",
    "snap_to_road",
    "topology_summary",
    "verify_heading_anomaly",
]
