"""二维自由泳规则。所有阈值按版本随运行记录。"""

from math import atan2, degrees, dist
from statistics import fmean
from uuid import uuid4

import numpy as np

from .pose import coco_points

RULES = {
    "association": "torso-v3",
    "confidence": 0.3,
    "margin": 0.12,
    "jump": 1.2,
    "visibility_weight": 0.35,
    "orientation_weight": 0.35,
    "relative_length_weight": 0.15,
    "continuity_weight": 0.15,
    "horizontal_angle_limit_deg": 90,
    "max_gap_samples": 2.5,
    "duplicate_radius": 0.3,
    "side": "direction-v1",
    "direction_min_frames": 20,
    "direction_min_fraction": 0.2,
    "review_threshold": 0.8,
    "peak": "wrist-v3",
    "window_s": 8.0,
    "step_s": 4.0,
    "min_window_frames": 20,
    "min_window_span": 0.6,
    "min_samples": 40,
    "min_rate": 15,
    "max_rate": 75,
    "coarse_step": 0.5,
    "fine_step": 0.25,
    "fine_fraction": 0.2,
    "min_r2": 0.3,
    "r2_sample_factor": 20,
    "rival_ratio": 2.0,
    "far_hz": 0.1,
    "far_fraction": 0.15,
}
SIDES = ("left", "right")


def _center(points, indices):
    available = [points[i] for i in indices if points[i] is not None]
    if not available:
        return None
    return tuple(fmean(point[axis] for point in available) for axis in range(2))


def associate(rows, desc, fps):
    previous = None
    segment = 0
    track = []
    for row in rows:
        t = row["t_ms"]
        if previous and t - previous[0] > 1000 * RULES["max_gap_samples"] / fps:
            previous = None
        candidates = []
        for person in row["persons"]:
            raw = coco_points(desc, person)
            points = [
                (p["x"], p["y"])
                if not p["missing"]
                and p["confidence"] >= RULES["confidence"]
                and 0 <= p["x"] < row["width"]
                and 0 <= p["y"] < row["height"]
                else None
                for p in raw
            ]
            shoulders = _center(points, (5, 6))
            hips = _center(points, (11, 12))
            if shoulders is None or hips is None:
                continue
            length = dist(shoulders, hips)
            if length <= 0:
                continue
            center = tuple((a + b) / 2 for a, b in zip(shoulders, hips, strict=True))
            angle = degrees(
                atan2(abs(hips[1] - shoulders[1]), abs(hips[0] - shoulders[0]))
            )
            orientation = max(
                0.0, 1.0 - angle / RULES["horizontal_angle_limit_deg"]
            )
            motion = dist(center, previous[1]) / previous[2] if previous else 0.0
            continuity = max(0.0, 1.0 - motion / RULES["jump"])
            visibility = sum(points[i] is not None for i in (5, 6, 11, 12)) / 4
            candidates.append(
                {
                    "person_index": person["person_index"],
                    "center": center,
                    "torso_length": length,
                    "orientation_deg": angle,
                    "visibility_score": visibility,
                    "orientation_score": orientation,
                    "relative_length_score": 0.0,
                    "motion_ratio": motion,
                    "continuity_score": continuity,
                    "points": points,
                }
            )
        longest = max((candidate["torso_length"] for candidate in candidates), default=1)
        for candidate in candidates:
            candidate["relative_length_score"] = (
                candidate["torso_length"] / longest
            )
            candidate["score"] = (
                RULES["visibility_weight"] * candidate["visibility_score"]
                + RULES["orientation_weight"] * candidate["orientation_score"]
                + RULES["relative_length_weight"]
                * candidate["relative_length_score"]
                + RULES["continuity_weight"] * candidate["continuity_score"]
            )
        candidates.sort(key=lambda item: (-item["score"], item["person_index"]))
        candidate_log = [
            {key: value for key, value in candidate.items() if key != "points"}
            for candidate in candidates
        ]
        item = {
            "frame_index": row["frame_index"],
            "t_ms": t,
            "candidates": candidate_log,
            "merged_person_indices": [],
            "selected": None,
            "segment": None,
            "association_reason": "no_candidate",
            "points": [None] * 17,
        }
        if candidates:
            top = candidates[0]
            if len(candidates) > 1 and top["score"] - candidates[1]["score"] <= RULES["margin"]:
                radius = RULES["duplicate_radius"] * top["torso_length"]
                distinct = [top]
                for other in candidates[1:]:
                    if dist(top["center"], other["center"]) < radius:
                        item["merged_person_indices"].append(other["person_index"])
                    else:
                        distinct.append(other)
                candidates = distinct
            if len(candidates) > 1 and top["score"] - candidates[1]["score"] <= RULES["margin"]:
                item["association_reason"] = "ambiguous"
            elif top["motion_ratio"] > RULES["jump"]:
                item["association_reason"] = "jump"
            else:
                if previous is None:
                    segment += 1
                item.update(
                    selected=top["person_index"],
                    segment=segment,
                    association_reason="selected",
                    points=top["points"],
                )
                previous = t, top["center"], top["torso_length"]
        if item["selected"] is None:
            previous = None
        track.append(item)
    return track


def angle(a, b, c):
    u, v = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
    if not any(u) or not any(v):
        return None
    return degrees(atan2(abs(u[0] * v[1] - u[1] * v[0]), u[0] * v[0] + u[1] * v[1]))


def _direction(points):
    shoulders = _center(points, (5, 6))
    hips = _center(points, (11, 12))
    if not shoulders or not hips or shoulders[0] == hips[0]:
        return None
    return "left" if shoulders[0] < hips[0] else "right"


def _wrist_difference(points):
    if any(points[i] is None for i in (5, 6, 9, 10)):
        return None
    hips = _center(points, (11, 12))
    length = dist(_center(points, (5, 6)), hips) if hips else 0
    if not length:
        return None
    left = (points[9][1] - points[5][1]) / length
    right = (points[10][1] - points[6][1]) / length
    return left - right


def _power(t, y, grid):
    # 带常数项的单频最小二乘，用正交投影计算解释平方和。
    centered = y - y.mean()
    power = []
    for frequency in grid:
        phase = 2 * np.pi * frequency * t
        basis, _ = np.linalg.qr(np.c_[np.ones_like(t), np.cos(phase), np.sin(phase)])
        power.append(((basis.T @ centered) ** 2).sum())
    return np.array(power), (centered**2).sum()


def cycle_data(rows):
    samples = [
        (row["t_ms"], dy)
        for row in rows
        if (dy := _wrist_difference(row["points"])) is not None and np.isfinite(dy)
    ]
    n = len(samples)
    info = {"samples": n, "r2": 0.0, "rival": 0.0, "windows": []}
    if n < RULES["min_samples"]:
        return None, info
    ms, dy = zip(*samples, strict=True)
    t = np.asarray(ms) / 1000
    y = np.asarray(dy, dtype=float)
    width, step = RULES["window_s"], RULES["step_s"]
    span = t[-1] - t[0]
    starts = [t[0]] if span <= width else np.arange(t[0], t[-1] - width + step, step)
    coarse = np.arange(
        RULES["min_rate"], RULES["max_rate"] + RULES["coarse_step"], RULES["coarse_step"]
    ) / 60
    total = np.zeros_like(coarse)
    energy = 0.0
    used = []
    for start in starts:
        indices = np.flatnonzero((t >= start) & (t < start + width))
        if len(indices) < RULES["min_window_frames"]:
            continue
        if t[indices[-1]] - t[indices[0]] < RULES["min_window_span"] * min(width, span):
            continue
        power, variance = _power(t[indices], y[indices], coarse)
        total += power
        energy += variance
        used.append(indices)
    if not used or energy <= 0:
        return None, info
    scores = total / energy
    i = scores.argmax()
    peak = coarse[i]
    far = abs(coarse - peak) > max(RULES["far_hz"], RULES["far_fraction"] * peak)
    info.update(r2=float(scores[i]), rival=float(scores[far].max()))
    if (
        i in (0, len(coarse) - 1)
        or scores[i] < max(RULES["min_r2"], RULES["r2_sample_factor"] / n)
        or scores[i] < RULES["rival_ratio"] * info["rival"]
    ):
        return None, info
    delta = RULES["fine_fraction"]
    fine = np.arange((1 - delta) * peak, (1 + delta) * peak, RULES["fine_step"] / 60)
    for indices in used:
        power, _ = _power(t[indices], y[indices], fine)
        info["windows"].append({
            "start_ms": ms[indices[0]],
            "end_ms": ms[indices[-1]],
            "rate": float(fine[power.argmax()] * 60),
        })
    return float(np.median([window["rate"] for window in info["windows"]])), info


def _contiguous_ranges(track, rows):
    chosen = {id(row) for row in rows}
    result = []
    active = []
    prior_index = None
    prior_segment = None
    for index, row in enumerate(track):
        if id(row) not in chosen:
            if active:
                result.append(active)
                active = []
            prior_index = prior_segment = None
            continue
        if active and (index != prior_index + 1 or row["segment"] != prior_segment):
            result.append(active)
            active = []
        active.append(row)
        prior_index = index
        prior_segment = row["segment"]
    if active:
        result.append(active)
    return result


def measure(track, media_ref_id):
    metrics = []
    diagnostics = []
    evidence = []
    ratios = []
    zeros = {}
    selected_rows = [row for row in track if row["segment"] is not None]

    directions = {side: [] for side in SIDES}
    for row in selected_rows:
        direction = _direction(row["points"])
        if direction:
            directions[direction].append(row)
    counts = {side: len(group) for side, group in directions.items()}
    if min(counts.values()) >= max(
        RULES["direction_min_frames"], RULES["direction_min_fraction"] * len(selected_rows)
    ):
        near = "both"
    elif counts["left"] == counts["right"]:
        near = None
    else:
        near = max(counts, key=counts.get)

    def add_range(rows):
        return add_times(rows[0]["t_ms"], rows[-1]["t_ms"])

    def add_times(start, end):
        ref = str(uuid4())
        evidence.append(
            {
                "evidence_id": ref,
                "kind": "time_range",
                "media_ref_id": media_ref_id,
                "start_ms": start,
                "end_ms": end,
            }
        )
        return ref

    def refs_for(rows):
        selected = _contiguous_ranges(track, rows)
        if not selected:
            selected = _contiguous_ranges(track, selected_rows) or ([track] if track else [])
        return [add_range(group) for group in selected]

    full_refs = refs_for(selected_rows)
    if not track:
        full_refs = []

    for k, side in enumerate(SIDES):
        indices = range(5 + k, 17, 2)
        rows = directions[side] if near == "both" else track
        ratios.append(
            sum(row["points"][j] is not None for row in rows for j in indices)
            / max(1, 6 * len(rows))
        )
        for joint, index in (("elbow", 5 + k), ("knee", 11 + k)):
            key = side + "_" + joint + "_mean"
            values = []
            contributing = []
            considered = []
            zeros[key] = 0
            for row in rows:
                trio = row["points"][index : index + 5 : 2]
                if row["segment"] is not None and any(trio):
                    considered.append(row)
                if all(trio):
                    value = angle(*trio)
                    if value is None:
                        zeros[key] += 1
                    else:
                        values.append(value)
                        contributing.append(row)
            refs = refs_for(contributing if contributing else considered)
            metrics.append(
                {
                    "metric_key": "freestyle." + key,
                    "unit": "deg",
                    "evidence_refs": refs,
                    **(
                        {"availability": "available", "value": fmean(values)}
                        if values
                        else {
                            "availability": "unavailable",
                            "reason_code": (
                                "zero_length" if zeros[key] else "insufficient_points"
                            ),
                        }
                    ),
                }
            )

    cycle_value, cycle_support = cycle_data(selected_rows)
    cycle_refs = [
        add_times(window["start_ms"], window["end_ms"])
        for window in cycle_support["windows"]
    ] or refs_for(selected_rows)
    metrics.append(
        {
            "metric_key": "freestyle.cycle_rate",
            "unit": "{cycle}.min-1",
            "evidence_refs": cycle_refs,
            **(
                {"availability": "available", "value": cycle_value}
                if cycle_value is not None
                else {
                    "availability": "unavailable",
                    "reason_code": "insufficient_cycles",
                }
            ),
        }
    )
    support_confidence = min(1.0, max(0.0, cycle_support["r2"]))
    cycle_support["confidence"] = support_confidence
    core = metrics[:5]
    if near in SIDES:
        offset = SIDES.index(near) * 2
        core = [metrics[offset], metrics[offset + 1], metrics[4]]
    available = sum("value" in metric for metric in core)
    gate = (
        "blocked"
        if not available
        else "passed"
        if available == len(core)
        else "degraded"
    )
    for key, unit in (("speed", "m.s-1"), ("stroke_length", "m")):
        metrics.append(
            {
                "metric_key": "freestyle." + key,
                "unit": unit,
                "availability": "unavailable",
                "reason_code": "uncalibrated",
                "evidence_refs": full_refs or cycle_refs,
            }
        )

    diagnostic_core = [metric["metric_key"] for metric in core]
    ambiguous_rows = [
        row for row in track if row.get("association_reason") == "ambiguous"
    ]
    if ambiguous_rows:
        diagnostics.append(
            {
                "diagnostic_key": "freestyle.target_ambiguous",
                "rule_version": RULES["association"],
                "severity": "major",
                "confidence": len(ambiguous_rows) / max(1, len(track)),
                "review_state": "needs_review",
                "metric_refs": diagnostic_core,
                "evidence_refs": refs_for(ambiguous_rows),
            }
        )
    if near is None:
        diagnostics.append(
            {
                "diagnostic_key": "freestyle.side_uncertain",
                "rule_version": RULES["side"],
                "severity": "minor",
                "confidence": 0,
                "review_state": "needs_review",
                "metric_refs": diagnostic_core,
                "evidence_refs": full_refs or cycle_refs,
            }
        )
    elif near == "both":
        diagnostics.append(
            {
                "diagnostic_key": "freestyle.direction_changed",
                "rule_version": RULES["side"],
                "severity": "minor",
                "confidence": min(counts.values()) / len(selected_rows),
                "review_state": "needs_review",
                "metric_refs": diagnostic_core[:4],
                "evidence_refs": [ref for group in directions.values() for ref in refs_for(group)],
            }
        )
    visibility_ratio = ratios[SIDES.index(near)] if near in SIDES else min(ratios)
    if visibility_ratio < RULES["review_threshold"]:
        diagnostics.append(
            {
                "diagnostic_key": "freestyle.visibility",
                "rule_version": "coverage-v2",
                "severity": "minor",
                "confidence": visibility_ratio,
                "review_state": "needs_review",
                "metric_refs": diagnostic_core,
                "evidence_refs": full_refs or cycle_refs,
            }
        )
    if support_confidence < RULES["review_threshold"]:
        diagnostics.append(
            {
                "diagnostic_key": "freestyle.cycle_support",
                "rule_version": RULES["peak"],
                "severity": "minor",
                "confidence": support_confidence,
                "review_state": "needs_review",
                "metric_refs": ["freestyle.cycle_rate"],
                "evidence_refs": cycle_refs,
            }
        )
    return (
        {
            "status": gate,
            "checks": [
                {
                    "check_key": "freestyle.core",
                    "status": gate,
                    "detail_code": "core_" + gate,
                }
            ],
        },
        metrics,
        diagnostics,
        {
            "near": near,
            "ratios": ratios,
            "zero_lengths": zeros,
            "direction_counts": counts,
            "cycle_support": cycle_support,
        },
        evidence,
    )
