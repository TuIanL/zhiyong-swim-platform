"""二维自由泳规则。所有阈值按版本随运行记录。"""

from math import atan2, degrees, dist
from statistics import fmean, median

from .pose import coco_points

RULES = {
    "association": "torso-v1",
    "confidence": 0.3,
    "margin": 0.12,
    "jump": 1.2,
    "side": "near-valid-v1",
    "peak": "wrist-v1",
    "min_interval_ms": 300,
    "min_intervals": 2,
    "max_gap_samples": 2.5,
}
SIDES = ("left", "right")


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
            pairs = [
                (points[i], points[i + 6])
                for i in (5, 6)
                if points[i] and points[i + 6]
            ]
            if not pairs:
                continue
            length = fmean(dist(a, b) for a, b in pairs)
            if length <= 0:
                continue
            center = tuple(
                fmean(p[j] for pair in pairs for p in pair) for j in range(2)
            )
            motion = dist(center, previous[1]) / previous[2] if previous else 0
            visibility = sum(points[i] is not None for i in (5, 6, 11, 12)) / 4
            candidates.append(
                (
                    visibility - motion,
                    person["person_index"],
                    center,
                    length,
                    motion,
                    points,
                )
            )
        candidates.sort(reverse=True)
        item = {
            "frame_index": row["frame_index"],
            "t_ms": t,
            "candidates": [
                {"person_index": c[1], "score": c[0], "center": c[2]}
                for c in candidates
            ],
            "selected": None,
            "segment": None,
            "points": [None] * 17,
        }
        if (
            candidates
            and candidates[0][4] <= RULES["jump"]
            and (
                len(candidates) == 1
                or candidates[0][0] - candidates[1][0] > RULES["margin"]
            )
        ):
            _, index, center, length, _, points = candidates[0]
            if previous is None:
                segment += 1
            item.update(selected=index, segment=segment, points=points)
            previous = t, center, length
        else:
            previous = None
        track.append(item)
    return track


def angle(a, b, c):
    u, v = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
    if not any(u) or not any(v):
        return None
    return degrees(atan2(abs(u[0] * v[1] - u[1] * v[0]), u[0] * v[0] + u[1] * v[1]))


def intervals(track, i):
    out = []
    window = []
    last = None
    segment = None
    for row in track:
        p = row["points"]
        if row["segment"] != segment or not p[i] or not p[i + 4]:
            window = []
            last = None
        segment = row["segment"]
        if not p[i] or not p[i + 4]:
            continue
        window.append((row["t_ms"], p[i + 4][1] - p[i][1]))
        window = window[-3:]
        if len(window) == 3 and window[0][1] < window[1][1] >= window[2][1]:
            t = window[1][0]
            if last is None:
                last = t
            elif t - last >= RULES["min_interval_ms"]:
                out.append(t - last)
                last = t
    return out


def measure(track, evidence):
    metrics = []
    diagnostics = []
    ratios = []
    periods = []
    zeros = {}

    def metric(key, value, unit, reason="insufficient_points"):
        m = {
            "metric_key": "freestyle." + key,
            "unit": unit,
            "evidence_refs": [evidence],
        }
        if value is None:
            m.update(availability="unavailable", reason_code=reason)
        else:
            m.update(availability="available", value=value)
        metrics.append(m)

    for k, side in enumerate(SIDES):
        ratios.append(
            sum(
                row["points"][j] is not None
                for row in track
                for j in range(5 + k, 17, 2)
            )
            / max(1, 6 * len(track))
        )
        periods.append(intervals(track, 5 + k))
        for joint, index in (("elbow", 5 + k), ("knee", 11 + k)):
            key = side + "_" + joint + "_mean"
            values = []
            zeros[key] = 0
            for row in track:
                trio = row["points"][index : index + 5 : 2]
                if all(trio):
                    value = angle(*trio)
                    if value is None:
                        zeros[key] += 1
                    else:
                        values.append(value)
            metric(
                key,
                fmean(values) if values else None,
                "deg",
                "zero_length" if zeros[key] else "insufficient_points",
            )
    near = None if ratios[0] == ratios[1] else int(ratios[1] > ratios[0])
    chosen = max(range(2), key=lambda k: (len(periods[k]), ratios[k]))
    gaps = periods[chosen]
    metric(
        "cycle_rate",
        60000 / median(gaps) if len(gaps) >= RULES["min_intervals"] else None,
        "{cycle}.min-1",
        "insufficient_cycles",
    )
    core = metrics[:4] if near is None else metrics[2 * near : 2 * near + 2]
    core = core + [metrics[-1]]
    available = sum("value" in m for m in core)
    gate = (
        "blocked"
        if not available
        else "passed"
        if available == len(core)
        else "degraded"
    )
    for key, unit in (("speed", "m.s-1"), ("stroke_length", "m")):
        metric(key, None, unit, "uncalibrated")
    for condition, name, version in [
        (near is None, "side_uncertain", RULES["side"]),
        (gate != "passed" or min(ratios) < 0.8, "visibility", "coverage-v1"),
    ]:
        if condition:
            diagnostics.append(
                {
                    "diagnostic_key": "freestyle." + name,
                    "rule_version": version,
                    "severity": "minor",
                    "confidence": 0 if name == "side_uncertain" else min(ratios),
                    "review_state": "needs_review",
                    "metric_refs": [m["metric_key"] for m in core],
                    "evidence_refs": [evidence],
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
            "intervals_ms": periods,
            "cycle_side": SIDES[chosen],
        },
    )
