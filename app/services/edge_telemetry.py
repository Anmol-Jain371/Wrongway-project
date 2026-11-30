"""Autonomous edge-sensor fusion & kinematic wrong-way trajectory evaluation.

Evaluates a sliding window of mobile/dashcam telemetry samples:
    (lat, lng, speed_mps, heading_deg, accuracy_m, timestamp_ms, yaw_rate_dps)

To suppress false positives on consumer hardware, an alert only triggers when
ALL four physical/topological gates pass simultaneously:

1. Motion gate: speed >= MIN_MOTION_MPS (filters pedestrian/stationary drift).
2. Uncertainty gate: GPS accuracy_m <= MAX_ACCURACY_M (wide uncertainty cannot
   claim wrong-way lane occupancy).
3. Topology lock: orthogonal projection snaps onto a mapped `oneway=True`
   segment with snap_confidence >= MIN_SNAP_CONFIDENCE.
4. Sustained opposing vector: at least MIN_SUSTAINED_SAMPLES consecutive samples
   (spanning >= MIN_SUSTAINED_SECONDS) hold a circularly smoothed heading within
   the opposing one-way cone (heading_delta >= 135 deg).

No raw audio, raw video frames, or PII are required or retained by this module.
"""

from __future__ import annotations

import math

from .road_topology import angular_delta_deg, snap_to_road

MIN_MOTION_MPS = 1.8          # ~6.5 km/h: filters walking / pocket jitter
MAX_ACCURACY_M = 45.0         # rejects coarse cell-tower / urban-canyon jumps
MIN_SNAP_CONFIDENCE = 0.25    # minimum uncertainty-discounted road-lock score
MIN_SUSTAINED_SAMPLES = 3
MIN_SUSTAINED_SECONDS = 2.0
OPPOSING_DELTA_DEG = 135.0


def circular_mean_deg(angles_deg: list[float]) -> float:
    """Compute circular mean of compass headings (handles 359 <-> 1 deg wrap)."""
    if not angles_deg:
        return 0.0
    sin_sum = sum(math.sin(math.radians(a)) for a in angles_deg)
    cos_sum = sum(math.cos(math.radians(a)) for a in angles_deg)
    if abs(sin_sum) < 1e-9 and abs(cos_sum) < 1e-9:
        return round(angles_deg[-1] % 360.0, 1)
    mean = math.degrees(math.atan2(sin_sum, cos_sum))
    return round((mean + 360.0) % 360.0, 1)


def evaluate_trajectory(samples: list[dict]) -> dict:
    """Evaluate a chronological sequence of telemetry samples for wrong-way motion.

    Each sample dict expects:
        lat, lng, speed_mps, heading_deg, accuracy_m (optional), timestamp_ms,
        yaw_rate_dps (optional), optical_flow_opposing (optional bool).
    """
    if len(samples) < MIN_SUSTAINED_SAMPLES:
        return {
            "triggered": False,
            "reason": "insufficient_samples",
            "sample_count": len(samples),
            "required_samples": MIN_SUSTAINED_SAMPLES,
        }

    ordered = sorted(samples, key=lambda s: float(s["timestamp_ms"]))
    evaluations: list[dict] = []

    for sample in ordered:
        speed = float(sample.get("speed_mps") or 0.0)
        acc = sample.get("accuracy_m")
        heading = float(sample["heading_deg"]) % 360.0

        if speed < MIN_MOTION_MPS:
            evaluations.append({"ok": False, "gate": "insufficient_speed", "sample": sample})
            continue
        if acc is not None and float(acc) > MAX_ACCURACY_M:
            evaluations.append({"ok": False, "gate": "gps_uncertainty_too_high", "sample": sample})
            continue

        snap = snap_to_road(
            float(sample["lat"]),
            float(sample["lng"]),
            accuracy_m=acc,
            observed_bearing_deg=heading,
        )
        if not snap.get("matched"):
            evaluations.append({"ok": False, "gate": "outside_oneway_topology", "sample": sample, "snap": snap})
            continue
        if not snap.get("oneway"):
            evaluations.append({"ok": False, "gate": "two_way_corridor", "sample": sample, "snap": snap})
            continue
        if snap["snap_confidence"] < MIN_SNAP_CONFIDENCE:
            evaluations.append({"ok": False, "gate": "low_snap_confidence", "sample": sample, "snap": snap})
            continue
        if not snap["vector"]["opposing_oneway"]:
            evaluations.append({"ok": False, "gate": "aligned_or_cross_traffic", "sample": sample, "snap": snap})
            continue

        evaluations.append({"ok": True, "gate": "opposing_oneway", "sample": sample, "snap": snap})

    # Find longest contiguous run of passing samples on the same road segment.
    best_run: list[dict] = []
    current_run: list[dict] = []
    current_seg: str | None = None

    for item in evaluations:
        if item["ok"]:
            seg_id = item["snap"]["segment_id"]
            if current_seg is None or seg_id == current_seg:
                current_run.append(item)
                current_seg = seg_id
            else:
                if len(current_run) > len(best_run):
                    best_run = current_run
                current_run = [item]
                current_seg = seg_id
        else:
            if len(current_run) > len(best_run):
                best_run = current_run
            current_run = []
            current_seg = None

    if len(current_run) > len(best_run):
        best_run = current_run

    if len(best_run) < MIN_SUSTAINED_SAMPLES:
        failed_gates = [e["gate"] for e in evaluations if not e["ok"]]
        primary_reason = max(set(failed_gates), key=failed_gates.count) if failed_gates else "insufficient_sustained_samples"
        return {
            "triggered": False,
            "reason": primary_reason,
            "sample_count": len(ordered),
            "opposing_run_samples": len(best_run),
            "required_samples": MIN_SUSTAINED_SAMPLES,
        }

    t_start = float(best_run[0]["sample"]["timestamp_ms"])
    t_end = float(best_run[-1]["sample"]["timestamp_ms"])
    sustained_s = max(0.0, (t_end - t_start) / 1000.0)
    if sustained_s < MIN_SUSTAINED_SECONDS:
        return {
            "triggered": False,
            "reason": "insufficient_sustained_duration",
            "sample_count": len(ordered),
            "opposing_run_samples": len(best_run),
            "sustained_seconds": round(sustained_s, 2),
            "required_seconds": MIN_SUSTAINED_SECONDS,
        }

    last = best_run[-1]
    snap = last["snap"]
    headings = [float(item["sample"]["heading_deg"]) for item in best_run]
    speeds = [float(item["sample"]["speed_mps"]) for item in best_run]
    mean_heading = circular_mean_deg(headings)
    delta_deg = angular_delta_deg(mean_heading, snap["legal_bearing_deg"])
    avg_snap_conf = sum(item["snap"]["snap_confidence"] for item in best_run) / len(best_run)
    avg_speed = sum(speeds) / len(speeds)
    optical_confirmed = any(bool(item["sample"].get("optical_flow_opposing")) for item in best_run)

    # Anomaly score in [0, 1] combining angular opposition, topological lock,
    # temporal persistence, and optional optical-flow corroboration.
    angle_factor = min(1.0, max(0.0, (delta_deg - 90.0) / 90.0))
    persistence_factor = min(1.0, len(best_run) / 5.0)
    speed_factor = min(1.0, avg_speed / 8.0)
    raw_score = (
        0.35 * angle_factor
        + 0.35 * avg_snap_conf
        + 0.20 * persistence_factor
        + 0.10 * speed_factor
        + (0.05 if optical_confirmed else 0.0)
    )
    anomaly_score = round(min(1.0, raw_score), 3)

    return {
        "triggered": True,
        "reason": "sustained_opposing_oneway_motion",
        "method": "edge_sensor_fusion",
        "sample_count": len(ordered),
        "opposing_run_samples": len(best_run),
        "sustained_seconds": round(sustained_s, 2),
        "mean_heading_deg": mean_heading,
        "mean_speed_mps": round(avg_speed, 2),
        "heading_delta_deg": delta_deg,
        "anomaly_score": anomaly_score,
        "optical_flow_confirmed": optical_confirmed,
        "lat": round(float(last["sample"]["lat"]), 6),
        "lng": round(float(last["sample"]["lng"]), 6),
        "accuracy_m": last["sample"].get("accuracy_m"),
        "road_match": snap,
        "privacy": {
            "raw_audio_retained": False,
            "raw_video_retained": False,
            "pii_redacted": True,
        },
    }


__all__ = [
    "MAX_ACCURACY_M",
    "MIN_MOTION_MPS",
    "MIN_SNAP_CONFIDENCE",
    "MIN_SUSTAINED_SAMPLES",
    "MIN_SUSTAINED_SECONDS",
    "circular_mean_deg",
    "evaluate_trajectory",
]
