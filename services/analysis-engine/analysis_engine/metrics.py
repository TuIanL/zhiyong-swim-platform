"""二维自由泳规则。所有阈值按版本随运行记录。"""

from itertools import pairwise
from math import atan2, degrees, dist
from statistics import fmean, median
from uuid import uuid4

import numpy as np

from .pose import coco_points

RULES = {
    "association": "torso-v2",
    "confidence": 0.3,
    "margin": 0.12,
    "jump": 1.2,
    "visibility_weight": 0.35,
    "orientation_weight": 0.35,
    "relative_length_weight": 0.15,
    "continuity_weight": 0.15,
    "horizontal_angle_limit_deg": 90,
    "side": "near-valid-v1",
    "peak": "wrist-v2",
    "min_interval_ms": 300,
    "min_intervals": 2,
    "max_gap_samples": 2.5,
    "peak_prominence_ratio": 0.2,
    "peak_window_ms": 700,
    "peak_smooth_weights": [1, 2, 1],
    "cycle_support_full_intervals": 4,
    "cycle_support_iqr_ratio_limit": 0.5,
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
            "selected": None,
            "segment": None,
            "association_reason": "no_candidate",
            "points": [None] * 17,
        }
        if candidates:
            top = candidates[0]
            ambiguous = len(candidates) > 1 and (
                top["score"] - candidates[1]["score"] <= RULES["margin"]
            )
            if ambiguous:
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


def _runs(track, predicate):
    runs = []
    current = []
    segment = None
    for row in track:
        valid = row["segment"] is not None and predicate(row)
        if current and (not valid or row["segment"] != segment):
            runs.append(current)
            current = []
        if valid:
            current.append(row)
        segment = row["segment"] if valid else None
    if current:
        runs.append(current)
    return runs


def cycle_data(track, i):
    runs = _runs(track, lambda row: row["points"][i] and row["points"][i + 4])
    peaks = []
    gaps = []
    for run_number, run in enumerate(runs):
        signal = [row["points"][i + 4][1] - row["points"][i][1] for row in run]
        values = np.asarray(signal, dtype=float)
        padded = np.pad(values, (1, 1), mode="edge")
        left_weight, center_weight, right_weight = RULES["peak_smooth_weights"]
        smooth = (
            left_weight * padded[:-2]
            + center_weight * padded[1:-1]
            + right_weight * padded[2:]
        ) / sum(RULES["peak_smooth_weights"])
        accepted = []
        for index in range(1, len(run) - 1):
            t = run[index]["t_ms"]
            if smooth[index - 1] >= smooth[index] or smooth[index] < smooth[index + 1]:
                continue
            left = [
                j
                for j in range(index)
                if t - run[j]["t_ms"] <= RULES["peak_window_ms"]
            ]
            right = [
                j
                for j in range(index + 1, len(run))
                if run[j]["t_ms"] - t <= RULES["peak_window_ms"]
            ]
            if not left or not right:
                continue
            # At a run edge only one side has a complete local trough. Use the
            # deeper available return so a short, otherwise valid segment can
            # contribute without joining it to another segment.
            prominence = float(
                smooth[index] - min(min(smooth[left]), min(smooth[right]))
            )
            torso_length = dist(
                _center(run[index]["points"], (5, 6)),
                _center(run[index]["points"], (11, 12)),
            )
            threshold = RULES["peak_prominence_ratio"] * torso_length
            if prominence < threshold:
                continue
            peak = {
                "segment": run[0]["segment"],
                "run": run_number,
                "frame_index": run[index]["frame_index"],
                "t_ms": t,
                "prominence": prominence,
            }
            if (
                accepted
                and t - accepted[-1]["t_ms"] < RULES["min_interval_ms"]
            ):
                if prominence > accepted[-1]["prominence"]:
                    accepted[-1] = peak
                continue
            accepted.append(peak)
        peaks.extend(accepted)
        gaps.extend(
            later["t_ms"] - earlier["t_ms"]
            for earlier, later in pairwise(accepted)
        )
    return peaks, gaps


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
    cycles = []
    zeros = {}
    selected_rows = [row for row in track if row["segment"] is not None]

    def add_range(rows):
        ref = str(uuid4())
        evidence.append(
            {
                "evidence_id": ref,
                "kind": "time_range",
                "media_ref_id": media_ref_id,
                "start_ms": rows[0]["t_ms"],
                "end_ms": rows[-1]["t_ms"],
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
        ratios.append(
            sum(row["points"][j] is not None for row in track for j in indices)
            / max(1, 6 * len(track))
        )
        peaks, gaps = cycle_data(track, 5 + k)
        cycles.append({"peaks": peaks, "intervals": gaps})
        for joint, index in (("elbow", 5 + k), ("knee", 11 + k)):
            key = side + "_" + joint + "_mean"
            values = []
            contributing = []
            considered = []
            zeros[key] = 0
            for row in track:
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

    near = None if ratios[0] == ratios[1] else int(ratios[1] > ratios[0])
    chosen = max(
        range(2),
        key=lambda k: (len(cycles[k]["intervals"]), ratios[k]),
    )
    gaps = cycles[chosen]["intervals"]
    cycle_refs = []
    by_run = {}
    for peak in cycles[chosen]["peaks"]:
        by_run.setdefault((peak["segment"], peak["run"]), []).append(peak)
    for group in by_run.values():
        if len(group) >= 2:
            cycle_refs.append(
                add_range(
                    [
                        {"t_ms": group[0]["t_ms"], "segment": group[0]["segment"]},
                        {"t_ms": group[-1]["t_ms"], "segment": group[-1]["segment"]},
                    ]
                )
            )
    if not cycle_refs:
        cycle_refs = refs_for(selected_rows)
    cycle_value = (
        60000 / median(gaps) if len(gaps) >= RULES["min_intervals"] else None
    )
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
    cycle_median = median(gaps) if gaps else None
    q1, q3 = np.percentile(gaps, [25, 75]) if len(gaps) > 1 else (0.0, 0.0)
    iqr_ratio = float((q3 - q1) / cycle_median) if cycle_median else 1.0
    support_confidence = min(
        1.0, len(gaps) / RULES["cycle_support_full_intervals"]
    ) * max(
        0.0,
        1.0 - iqr_ratio / RULES["cycle_support_iqr_ratio_limit"],
    )
    cycle_support = {
        "interval_count": len(gaps),
        "iqr_over_median": iqr_ratio,
        "confidence": support_confidence,
    }

    core = (
        [metrics[near * 2], metrics[near * 2 + 1], metrics[4]]
        if near is not None
        else [*metrics[:4], metrics[4]]
    )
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
    visibility_ratio = ratios[near] if near is not None else min(ratios)
    if visibility_ratio < 0.8:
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
    if support_confidence < 0.8:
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
            "near": SIDES[near] if near is not None else None,
            "ratios": ratios,
            "zero_lengths": zeros,
            "intervals_ms": [cycle["intervals"] for cycle in cycles],
            "cycle_side": SIDES[chosen],
            "cycle_support": cycle_support,
        },
        evidence,
    )
