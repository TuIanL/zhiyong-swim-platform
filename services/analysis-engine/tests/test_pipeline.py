# MOCK(AG-M12): 合成媒体与可预测轨迹，仅在测试中使用。
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
from copy import deepcopy
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import pytest
from analysis_engine import cli
from analysis_engine.adapters.rtmo import geometry, inverse
from analysis_engine.cli import digest, read, write
from analysis_engine.metrics import RULES, associate, measure
from analysis_engine.pipeline import decode, resolve, verify
from example import CONTRACT, build
from test_pose import DESCRIPTION


def person(i, x=30, index=0, *, vertical=False):
    pts = [
        {"x": None, "y": None, "missing": True, "confidence": None} for _ in range(17)
    ]
    if vertical:
        joints = [
            (5, x, 8),
            (7, x + 5, 8),
            (9, x + 5, 18 + [0, 5, 0, -5][i % 4]),
            (11, x, 30),
            (13, x + 6, 35),
            (15, x + 6, 45),
        ]
    else:
        joints = [
            (5, x, 20),
            (7, x + 5, 20),
            (9, x + 5, 30 + [0, 5, 0, -5][i % 4]),
            (11, x + 20, 20),
            (13, x + 26, 20),
            (15, x + 26, 30),
        ]
    for k, u, v in [
        *joints,
    ]:
        pts[k] = {"x": u, "y": v, "missing": False, "confidence": 0.9}
    return {"person_index": index, "points": pts}


class Motion:
    verification_only = True

    def __init__(self, *, weights_path):
        self.reset()

    def reset(self):
        self.n = 0

    def describe(self):
        return DESCRIPTION

    def infer(self, frames):
        out = []
        for f in frames:
            out.append(
                {
                    "frame_index": f["frame_index"],
                    "t_ms": f["t_ms"],
                    "keypoint_schema": "COCO-17",
                    "persons": [person(self.n)],
                }
            )
            self.n += 1
        return out


class Empty(Motion):
    def infer(self, frames):
        return [dict(r, persons=[]) for r in super().infer(frames)]


class Slow(Motion):
    def infer(self, frames):
        time.sleep(0.2)
        return super().infer(frames)


def video(path, times, rotation=0):
    with av.open(str(path), "w", format="mp4") as c:
        s = c.add_stream("mpeg4", rate=100)
        s.width, s.height = 96, 64
        s.pix_fmt = "yuv420p"
        s.time_base = Fraction(1, 100)
        s.codec_context.time_base = s.time_base
        s.set_display_rotation(rotation)
        for t in times:
            img = np.zeros((64, 96, 3), np.uint8)
            img[:, :20, 0] = 255
            f = av.VideoFrame.from_ndarray(img, format="rgb24")
            f.pts = t
            f.time_base = Fraction(1, 100)
            c.mux(s.encode(f))
        c.mux(s.encode())


@pytest.mark.parametrize("w,h", [(321, 179), (179, 321), (641, 639)])
def test_inverse(w, h):
    a, b, l, t = geometry(w, h)
    assert (l == 0 and t > 0) if w > h else (t == 0 and l > 0)
    assert inverse(12 * a / w + l, 17 * b / h + t, w, h) == pytest.approx((12, 17))


def test_rotation_vfr(tmp_path):
    p = tmp_path / "clip"
    video(p, [0, 4, 11, 19, 25, 35], 90)
    frames = list(decode(p, 10))
    assert [(f["frame_index"], f["t_ms"]) for f in frames] == [
        (0, 0),
        (2, 110),
        (4, 250),
        (5, 350),
    ]
    assert frames[0]["rgb"].shape == (96, 64, 3)
    assert frames[0]["rgb"][-5, 5, 0] > 200


def sequence(length=16):
    return [
        {
            "frame_index": i,
            "t_ms": i * 100,
            "width": 96,
            "height": 64,
            "persons": [person(i)],
        }
        for i in range(length)
    ]


def analyze(rows):
    return measure(associate(rows, DESCRIPTION, 10), "00000000-0000-0000-0000-000000000099")


def test_metrics():
    rows = sequence()
    original = deepcopy(rows)
    gate, metrics, diags, stats, _evidence = analyze(rows)
    assert rows == original and gate["status"] == "passed" and stats["near"] == "left"
    assert [metrics[i]["value"] for i in [0, 1, 4]] == pytest.approx(
        [90, 90, 150], abs=1e-6
    )
    assert all(
        "value" not in metrics[i] and metrics[i]["reason_code"] for i in (2, 3, 5, 6)
    )
    assert not any(d["diagnostic_key"] == "freestyle.visibility" for d in diags)
    for r in rows:
        r["persons"][0]["points"][15] = r["persons"][0]["points"][13]
    gate, _, _, stats, _evidence = analyze(rows)
    assert (
        gate["status"] == "degraded" and stats["zero_lengths"]["left_knee_mean"] == 16
    )


def test_crossing_gap():
    rows = sequence()
    rows[7]["persons"].append(person(7, 31, 1))
    rows[8]["persons"] = []
    track = associate(rows, DESCRIPTION, 10)
    assert track[7]["selected"] is None and track[8]["selected"] is None
    assert track[6]["segment"] != track[9]["segment"]
    assert analyze(rows)[3]["intervals_ms"][0] == [400]
    assert analyze(rows)[0]["status"] == "degraded"
    for r in rows:
        for p in r["persons"]:
            for i in (7, 9, 13, 15):
                p["points"][i]["confidence"] = 0.01
    assert analyze(rows)[0]["status"] == "blocked"


def test_metric_evidence_splits_at_selection_gap():
    rows = sequence()
    rows[7]["persons"].append(person(7, 31, 1))
    rows[8]["persons"] = []
    track = associate(rows, DESCRIPTION, 10)
    _gate, metrics, _diagnostics, _stats, evidence = measure(
        track, "00000000-0000-0000-0000-000000000099"
    )
    lookup = {item["evidence_id"]: item for item in evidence}
    ranges = [lookup[ref] for ref in metrics[0]["evidence_refs"]]
    assert [(item["start_ms"], item["end_ms"]) for item in ranges] == [
        (0, 600),
        (900, 1500),
    ]
    assert all(not (item["start_ms"] <= 800 < item["end_ms"]) for item in evidence if item["kind"] == "time_range")


def test_tie():
    rows = sequence()
    for row in rows:
        p = row["persons"][0]["points"]
        for i in range(5, 17, 2):
            p[i + 1] = p[i]
    _, _, d, stats, _evidence = analyze(rows)
    assert stats["near"] is None and d[0]["review_state"] == "needs_review"


def test_torso_v2_ignores_static_vertical_observer():
    rows = sequence()
    baseline = analyze(rows)
    for row in rows:
        row["persons"].append(person(0, 70, 1, vertical=True))
    track = associate(rows, DESCRIPTION, 10)
    result = measure(track, "00000000-0000-0000-0000-000000000099")
    assert [row["selected"] for row in track] == [0] * len(rows)
    assert result[0]["status"] == "passed"
    assert [
        (m["metric_key"], m.get("value"), m["availability"])
        for m in result[1]
    ] == [
        (m["metric_key"], m.get("value"), m["availability"])
        for m in baseline[1]
    ]


def test_torso_v2_abstains_on_similar_horizontal_people():
    rows = sequence()
    for row in rows:
        row["persons"].append(person(row["frame_index"], 56, 1))
    track = associate(rows, DESCRIPTION, 10)
    gate, _metrics, diagnostics, stats, _evidence = measure(
        track, "00000000-0000-0000-0000-000000000099"
    )
    assert all(row["selected"] is None for row in track)
    assert gate["status"] == "blocked"
    assert not stats["intervals_ms"][0]
    target = next(d for d in diagnostics if d["diagnostic_key"] == "freestyle.target_ambiguous")
    assert target["review_state"] == "needs_review"
    assert "freestyle.cycle_rate" in target["metric_refs"]


@pytest.mark.parametrize("seed", [7, 11, 23, 47])
def test_wrist_v2_recovers_noisy_1200ms_cycle(seed):
    rows = sequence(121)
    rng = np.random.default_rng(seed)
    for i, row in enumerate(rows):
        signal = 5 * np.sin(2 * np.pi * i / 12) + rng.normal(0, 1)
        row["persons"][0]["points"][9]["y"] = 30 + signal
    _gate, metrics, _diagnostics, _stats, _evidence = analyze(rows)
    rate = metrics[4]["value"]
    assert abs(rate - 50) / 50 <= 0.05


def test_wrist_v2_pure_noise_has_no_rate_and_requests_review():
    rows = sequence(121)
    rng = np.random.default_rng(101)
    for row in rows:
        row["persons"][0]["points"][9]["y"] = 30 + rng.normal(0, 1)
    _gate, metrics, diagnostics, _stats, _evidence = analyze(rows)
    assert metrics[4]["availability"] == "unavailable"
    support = next(d for d in diagnostics if d["diagnostic_key"] == "freestyle.cycle_support")
    assert support["rule_version"] == RULES["peak"] == "wrist-v2"
    assert support["confidence"] < 0.8 and support["review_state"] == "needs_review"


def test_visibility_uses_near_side_only():
    rows = sequence()
    _gate, _metrics, diagnostics, stats, _evidence = analyze(rows)
    assert stats["ratios"] == [1.0, 0.0]
    assert not any(d["diagnostic_key"] == "freestyle.visibility" for d in diagnostics)


@pytest.fixture
def job(tmp_path, monkeypatch):
    def deny(*a, **kw):
        raise AssertionError("network")

    monkeypatch.setattr(socket, "socket", deny)
    ctx, grant = build(tmp_path)
    path = Path(grant["local_file"])
    video(path, range(0, 320, 10))
    ctx["snapshot"]["media"][0].update(
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        size_bytes=path.stat().st_size,
        width=96,
        height=64,
        duration_ms=3200,
    )
    m = ctx["task"]["latest_run"]["version_manifest"]
    m.update(
        models=[
            {
                "name": DESCRIPTION["model_name"],
                "version": DESCRIPTION["model_version"],
                "sha256": DESCRIPTION["weights_sha256"],
            }
        ],
        provenance={"kind": "mock"},
        engine_build="mock-AG-M12",
    )
    grant["binding"]["context_sha256"] = digest(ctx)
    write(tmp_path / "context", ctx)
    write(tmp_path / "grant", grant)
    weights = tmp_path / "weights"
    weights.write_bytes(b"abc")
    cfg = {
        "pose_adapter": "test_pipeline:Motion",
        "weights_path": str(weights),
        "weights_sha256": DESCRIPTION["weights_sha256"],
        "verification_only": True,
    }
    argv = [
        "swim-analysis",
        "--context",
        str(tmp_path / "context"),
        "--grant",
        str(tmp_path / "grant"),
        "--contracts",
        str(CONTRACT),
        "--config",
        str(tmp_path / "config"),
        "--run-dir",
        str(tmp_path / "run"),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    return cfg, tmp_path / "run"


def launch(job, **changes):
    cfg, folder = job
    write(folder.parent / "config", dict(cfg, **changes))
    code = cli.main()
    return code, read(folder / "result.json")


def rewrite_report(folder, result, change):
    report_ref = result["report_data_ref"]
    path = folder / report_ref["artifact_id"]
    report = json.loads(resolve(folder, report_ref))
    change(result, report)
    data = json.dumps(
        report, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    path.write_bytes(data)
    report_ref["sha256"] = hashlib.sha256(data).hexdigest()


def test_pipeline(job):
    _, folder = job
    code, out = launch(job)
    assert code == 0, out
    result = out["result"]
    assert (
        out["state"] == "verification_only"
        and result["version_manifest"]["provenance"]["kind"] == "mock"
    )
    assert result["metrics"][4]["value"] == pytest.approx(150)
    manifest = json.loads(resolve(folder, out["manifest_ref"]))
    assert len(manifest["samples"]) == 32
    raw = resolve(folder, manifest["raw"])
    assert json.loads(raw.splitlines()[0])["persons"] == [person(0)]
    assert manifest["track"] != manifest["raw"]
    assert (
        json.loads(resolve(folder, result["report_data_ref"]))["confirmation_state"]
        == "pending_confirmation"
    )
    evidence = {item["evidence_id"]: item for item in result["evidence"]}
    elbow = evidence[result["metrics"][0]["evidence_refs"][0]]
    cycle = evidence[result["metrics"][4]["evidence_refs"][0]]
    assert elbow["kind"] == "time_range" and (elbow["start_ms"], elbow["end_ms"]) == (0, 3100)
    assert cycle["kind"] == "time_range" and cycle["start_ms"] > 0
    assert cycle["end_ms"] < 3100
    assert any(item["kind"] == "artifact" for item in result["evidence"])
    cp = read(folder / "checkpoint.json")
    (folder / "result.json").unlink()
    write(folder / "checkpoint.json", dict(cp, position=2, batches=cp["batches"][:2]))
    code, again = launch(job)
    assert code == 0 and again["position"] == 4
    assert (
        json.loads(resolve(folder, again["manifest_ref"]))["raw"]["sha256"]
        == manifest["raw"]["sha256"]
    )
    bad = deepcopy(result)
    bad["report_data_ref"]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        verify(folder, CONTRACT, bad, manifest)
    bad = deepcopy(result)
    bad["version_manifest"]["engine_build"] = "wrong"
    with pytest.raises(ValueError):
        verify(folder, CONTRACT, bad, manifest)


def test_verify_supports_frame_evidence(job):
    _, folder = job
    code, out = launch(job)
    assert code == 0
    result = deepcopy(out["result"])
    manifest = json.loads(resolve(folder, out["manifest_ref"]))

    def as_frame(candidate, report):
        item = next(e for e in candidate["evidence"] if e["kind"] == "time_range")
        report_item = next(e for e in report["evidence"] if e["evidence_id"] == item["evidence_id"])
        item.update(kind="frame", start_ms=manifest["samples"][2]["t_ms"])
        item.pop("end_ms")
        report_item.clear()
        report_item.update(item)

    rewrite_report(folder, result, as_frame)
    verify(folder, CONTRACT, result, manifest)


def test_verify_rejects_evidence_outside_sample_range(job):
    _, folder = job
    code, out = launch(job)
    assert code == 0
    result = deepcopy(out["result"])
    manifest = json.loads(resolve(folder, out["manifest_ref"]))

    def outside(candidate, report):
        item = next(e for e in candidate["evidence"] if e["kind"] == "time_range")
        report_item = next(e for e in report["evidence"] if e["evidence_id"] == item["evidence_id"])
        item["end_ms"] = manifest["samples"][-1]["t_ms"] + 100
        report_item["end_ms"] = item["end_ms"]

    rewrite_report(folder, result, outside)
    with pytest.raises(ValueError):
        verify(folder, CONTRACT, result, manifest)


def test_verify_rejects_bad_derived_artifact_evidence_sha(job):
    _, folder = job
    code, out = launch(job)
    assert code == 0
    result = deepcopy(out["result"])
    manifest = json.loads(resolve(folder, out["manifest_ref"]))

    def tamper(candidate, report):
        item = next(e for e in candidate["evidence"] if e["kind"] == "artifact")
        report_item = next(e for e in report["evidence"] if e["evidence_id"] == item["evidence_id"])
        item["artifact_ref"]["sha256"] = "0" * 64
        report_item["artifact_ref"]["sha256"] = "0" * 64

    rewrite_report(folder, result, tamper)
    with pytest.raises(ValueError):
        verify(folder, CONTRACT, result, manifest)


def test_verify_rejects_non_json_artifact_evidence(job):
    _, folder = job
    code, out = launch(job)
    assert code == 0
    result = deepcopy(out["result"])
    manifest = json.loads(resolve(folder, out["manifest_ref"]))

    def non_json(candidate, report):
        item = next(e for e in candidate["evidence"] if e["kind"] == "artifact")
        report_item = next(e for e in report["evidence"] if e["evidence_id"] == item["evidence_id"])
        item["artifact_ref"] = {**manifest["raw"], "media_type": "application/json"}
        report_item["artifact_ref"] = item["artifact_ref"]

    rewrite_report(folder, result, non_json)
    with pytest.raises(ValueError):
        verify(folder, CONTRACT, result, manifest)


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"pose_adapter": "test_pipeline:Empty"}, "quality_gate_blocked"),
        ({"timeout_seconds": 0}, "timeout"),
        ({"weights_sha256": "0" * 64}, "engine_error"),
    ],
)
def test_failures(job, changes, error):
    code, out = launch(job, **changes)
    assert code == 2 and out["error"]["code"] == error and "result" not in out


@pytest.mark.parametrize("exc", [KeyError, TypeError, RuntimeError])
def test_redaction(job, monkeypatch, exc):
    def broken(*args):
        raise exc("/private/secret")

    monkeypatch.setattr(Motion, "infer", broken)
    code, out = launch(job)
    assert (
        code == 2
        and out["error"]["code"] == "engine_error"
        and "secret" not in str(out)
    )


def test_term(job):
    cfg, folder = job
    write(folder.parent / "config", dict(cfg, pose_adapter="test_pipeline:Slow"))
    proc = subprocess.Popen(
        [sys.executable, "-m", "analysis_engine.cli", *sys.argv[1:]],
        env=dict(os.environ, PYTHONPATH=str(Path(__file__).parent)),
    )
    limit = time.monotonic() + 25
    while not (folder / "checkpoint.json").exists():
        assert proc.poll() is None and time.monotonic() < limit
        time.sleep(0.01)
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=10) == 20
    proof = read(folder / "result.json")
    assert (
        proof["state"] == "stopped"
        and proof["position"] == read(folder / "checkpoint.json")["position"]
    )


def test_reject_fake_as_engine(job):
    _cfg, folder = job
    ctx = read(folder.parent / "context")
    grant = read(folder.parent / "grant")
    ctx["task"]["latest_run"]["version_manifest"].update(
        provenance={"kind": "engine"}, engine_build="freestyle-real"
    )
    grant["binding"]["context_sha256"] = digest(ctx)
    write(folder.parent / "context", ctx)
    write(folder.parent / "grant", grant)
    for flag in (True, False):
        code, out = launch(job, verification_only=flag)
        assert code == 2 and "result" not in out


def test_artifact_integrity(job):
    _, folder = job
    code, out = launch(job)
    assert code == 0
    manifest = json.loads(resolve(folder, out["manifest_ref"]))
    (folder / manifest["raw"]["artifact_id"]).write_bytes(b"tampered")
    with pytest.raises(ValueError):
        verify(folder, CONTRACT, out["result"], manifest)
    assert launch(job)[0] == 2


def test_configuration_and_replay(job):
    _, folder = job
    code, first = launch(job, sample_fps=5)
    assert code == 0
    assert launch(job, sample_fps=5) == (0, first)
    assert len(json.loads(resolve(folder, first["manifest_ref"]))["samples"]) == 16
    assert launch(job, sample_fps=10) == (2, first)


def test_bad_evidence(job):
    from analysis_engine.pipeline import artifact, encode

    _, folder = job
    _, out = launch(job)
    manifest = json.loads(resolve(folder, out["manifest_ref"]))
    result = out["result"]
    body = json.loads(resolve(folder, result["report_data_ref"]))
    body["evidence"][0]["end_ms"] = 99999
    result["evidence"] = body["evidence"]
    result["report_data_ref"].update(artifact(folder, encode(body)))
    with pytest.raises(ValueError):
        verify(folder, CONTRACT, result, manifest)


def test_reject_version(job):
    _, folder = job
    ctx = read(folder.parent / "context")
    grant = read(folder.parent / "grant")
    ctx["task"]["latest_run"]["version_manifest"]["metrics_schema_version"] = "9"
    grant["binding"]["context_sha256"] = digest(ctx)
    write(folder.parent / "context", ctx)
    write(folder.parent / "grant", grant)
    assert launch(job)[0] == 2
