# MOCK(AG-M12): 合成媒体与可预测轨迹，仅在测试中使用。
import hashlib
import json
import os
import shutil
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
from example import CONTRACT, build
from test_pose import DESCRIPTION

from analysis_engine import cli
from analysis_engine.adapters.rtmo import geometry, inverse
from analysis_engine.cli import digest, read, write
from analysis_engine.metrics import RULES, associate, measure
from analysis_engine.pipeline import decode, resolve, verify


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
            (9, x + 5, 30 + 5 * float(np.sin(2 * np.pi * i / 12))),
            (11, x + 20, 20),
            (13, x + 26, 20),
            (15, x + 26, 30),
        ]
    for k, u, v in [
        *joints,
    ]:
        pts[k] = {"x": u, "y": v, "missing": False, "confidence": 0.9}
    if not vertical:
        pts[6] = pts[5].copy()
        pts[10] = dict(pts[9], y=60 - pts[9]["y"])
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


def video(path, times, rotation=0, size=(96, 64)):
    with av.open(str(path), "w", format="mp4") as c:
        s = c.add_stream("mpeg4", rate=100)
        s.width, s.height = size
        s.pix_fmt = "yuv420p"
        s.time_base = Fraction(1, 100)
        s.codec_context.time_base = s.time_base
        s.set_display_rotation(rotation)
        for t in times:
            img = np.zeros((s.height, s.width, 3), np.uint8)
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
    rows = sequence(80)
    original = deepcopy(rows)
    gate, metrics, diags, stats, _evidence = analyze(rows)
    assert rows == original and gate["status"] == "passed" and stats["near"] == "left"
    assert [metrics[i]["value"] for i in [0, 1, 4]] == pytest.approx(
        [90, 90, 50], abs=1e-6
    )
    assert all(
        "value" not in metrics[i] and metrics[i]["reason_code"] for i in (2, 3, 5, 6)
    )
    assert not any(d["diagnostic_key"] == "freestyle.visibility" for d in diags)
    for r in rows:
        r["persons"][0]["points"][15] = r["persons"][0]["points"][13]
    gate, _, _, stats, _evidence = analyze(rows)
    assert (
        gate["status"] == "degraded" and stats["zero_lengths"]["left_knee_mean"] == 80
    )


def test_crossing_gap():
    rows = sequence()
    rows[7]["persons"].append(person(7, 39, 1))
    rows[8]["persons"] = []
    track = associate(rows, DESCRIPTION, 10)
    assert track[7]["selected"] is None and track[8]["selected"] is None
    assert track[6]["segment"] != track[9]["segment"]
    assert analyze(rows)[3]["cycle_support"]["samples"] == 14
    assert analyze(rows)[0]["status"] == "degraded"
    for r in rows:
        for p in r["persons"]:
            for i in (7, 9, 13, 15):
                p["points"][i]["confidence"] = 0.01
    assert analyze(rows)[0]["status"] == "blocked"


def test_metric_evidence_splits_at_selection_gap():
    rows = sequence()
    rows[7]["persons"].append(person(7, 39, 1))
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
    for row in rows[:8]:
        for point in row["persons"][0]["points"]:
            if not point["missing"]:
                point["x"] = 90 - point["x"]
    _, _, d, stats, _evidence = analyze(rows)
    assert stats["near"] is None and d[0]["review_state"] == "needs_review"


def test_torso_v2_ignores_static_vertical_observer():
    rows = sequence(80)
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
    assert stats["cycle_support"]["samples"] == 0
    target = next(d for d in diagnostics if d["diagnostic_key"] == "freestyle.target_ambiguous")
    assert target["review_state"] == "needs_review"
    assert "freestyle.cycle_rate" in target["metric_refs"]


@pytest.mark.parametrize("seed", [7, 11, 23, 47])
def test_wrist_v3_recovers_noisy_1200ms_cycle(seed):
    rows = sequence(121)
    rng = np.random.default_rng(seed)
    for i, row in enumerate(rows):
        signal = 5 * np.sin(2 * np.pi * i / 12) + rng.normal(0, 1)
        row["persons"][0]["points"][9]["y"] = 30 + signal
        row["persons"][0]["points"][10]["y"] = 30 - signal
    _gate, metrics, _diagnostics, _stats, _evidence = analyze(rows)
    rate = metrics[4]["value"]
    assert abs(rate - 50) / 50 <= 0.05


def test_wrist_v3_pure_noise_has_no_rate_and_requests_review():
    rows = sequence(121)
    rng = np.random.default_rng(101)
    for row in rows:
        row["persons"][0]["points"][9]["y"] = 30 + rng.normal(0, 1)
        row["persons"][0]["points"][10]["y"] = 30 + rng.normal(0, 1)
    _gate, metrics, diagnostics, _stats, _evidence = analyze(rows)
    assert metrics[4]["availability"] == "unavailable"
    support = next(d for d in diagnostics if d["diagnostic_key"] == "freestyle.cycle_support")
    assert support["rule_version"] == RULES["peak"] == "wrist-v3"
    assert support["confidence"] < 0.8 and support["review_state"] == "needs_review"


def test_visibility_uses_near_side_only():
    rows = sequence()
    for row in rows:
        for j in (6, 10):
            row["persons"][0]["points"][j]["missing"] = True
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
    video(path, range(0, 800, 10))
    ctx["snapshot"]["media"][0].update(
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        size_bytes=path.stat().st_size,
        width=96,
        height=64,
        duration_ms=8000,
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
    assert result["metrics"][4]["value"] == pytest.approx(50)
    manifest = json.loads(resolve(folder, out["manifest_ref"]))
    assert len(manifest["samples"]) == 80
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
    assert elbow["kind"] == "time_range" and (elbow["start_ms"], elbow["end_ms"]) == (0, 7900)
    assert cycle["kind"] == "time_range" and cycle["start_ms"] == 0
    assert cycle["end_ms"] == 7900
    assert any(item["kind"] == "artifact" for item in result["evidence"])
    cp = read(folder / "checkpoint.json")
    (folder / "result.json").unlink()
    write(folder / "checkpoint.json", dict(cp, position=2, batches=cp["batches"][:2]))
    code, again = launch(job)
    assert code == 0 and again["position"] == 10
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


TEST_DIR = Path(__file__).resolve().parent
TEST_PATH = os.pathsep.join((str(TEST_DIR.parent), str(TEST_DIR)))


@pytest.fixture
def completed(job, monkeypatch):
    # 仅在本测试进程模拟正式分支，不改变生产加载器和验证专用类的默认限制。
    cfg, folder = job
    monkeypatch.setattr(Motion, "verification_only", False)
    cfg["verification_only"] = False
    ctx = read(folder.parent / "context")
    grant = read(folder.parent / "grant")
    ctx["task"]["latest_run"]["version_manifest"].update(
        provenance={"kind": "engine"}, engine_build="freestyle-test"
    )
    grant["binding"]["context_sha256"] = digest(ctx)
    write(folder.parent / "context", ctx)
    write(folder.parent / "grant", grant)
    code, out = launch(job)
    assert code == 0 and out["state"] == "succeeded"
    return (folder / "result.json").read_bytes()


def resume(stop):
    execute = cli.execute
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cli, "execute", lambda args, _: execute(args, stop))
        return cli.main()


@pytest.mark.parametrize("case", ["stop", "missing", "digest", "timeout", "weights"])
def test_resume_success(job, completed, case):
    cfg, folder = job
    media = Path(read(folder.parent / "grant")["local_file"])
    if case == "missing":
        media.unlink()
    elif case == "digest":
        media.write_bytes(bytes(media.stat().st_size))
    elif case == "timeout":
        write(folder.parent / "config", dict(cfg, timeout_seconds=0))
    elif case == "weights":
        Path(cfg["weights_path"]).unlink()
    assert resume(lambda: case == "stop") == 0
    assert (folder / "result.json").read_bytes() == completed


def test_resume_verification_only(job):
    _, folder = job
    assert launch(job)[0] == 0
    before = (folder / "result.json").read_bytes()
    assert resume(lambda: True) == 0
    assert (folder / "result.json").read_bytes() == before


@pytest.mark.parametrize("damage", ["digest", "missing", "schema"])
def test_resume_invalid_report(job, completed, damage):
    _, folder = job
    saved = json.loads(completed)
    result = saved["result"]
    report = folder / result["report_data_ref"]["artifact_id"]
    if damage == "missing":
        report.unlink()
    elif damage == "schema":
        rewrite_report(folder, result, lambda _, body: body.pop("review_state"))
        write(folder / "result.json", saved)
    else:
        report.write_bytes(report.read_bytes() + b" ")
    artifacts = {p: p.read_bytes() for p in folder.iterdir() if p.name != "result.json"}
    assert resume(lambda: True) == 2
    out = read(folder / "result.json")
    assert out["state"] == "failed" and out["error"]["code"] == "engine_error"
    assert all(p.read_bytes() == data for p, data in artifacts.items())


@pytest.mark.parametrize("cancel", [True, False])
def test_end_preserves_success(job, completed, cancel):
    _, folder = job
    output = folder / "result.json"
    output.unlink()

    def stop():
        output.write_bytes(completed)
        return cancel

    if not cancel:
        Path(job[0]["weights_path"]).unlink()
    assert resume(stop) == 0
    assert output.read_bytes() == completed


def test_term_after_success(job, completed):
    _, folder = job
    with subprocess.Popen(
        [sys.executable, "-m", "analysis_engine.cli", *sys.argv[1:]],
        env=dict(os.environ, PYTHONPATH=TEST_PATH),
    ) as proc:
        proc.send_signal(signal.SIGTERM)
        # 处理器安装前到达的信号由系统直接终止进程。
        assert proc.wait(timeout=10) in (0, -signal.SIGTERM)
    assert (folder / "result.json").read_bytes() == completed


def test_term(job):
    cfg, folder = job
    write(folder.parent / "config", dict(cfg, pose_adapter="test_pipeline:Slow"))
    proc = subprocess.Popen(
        [sys.executable, "-m", "analysis_engine.cli", *sys.argv[1:]],
        env=dict(os.environ, PYTHONPATH=TEST_PATH),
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
    assert len(json.loads(resolve(folder, first["manifest_ref"]))["samples"]) == 40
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


def configure_video(folder, rotation, size):
    ctx = read(folder.parent / "context")
    grant = read(folder.parent / "grant")
    path = Path(grant["local_file"])
    video(path, range(0, 800, 10), rotation, (320, 180))
    ctx["snapshot"]["media"][0].update(
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        size_bytes=path.stat().st_size,
        width=size[0],
        height=size[1],
    )
    grant["binding"]["context_sha256"] = digest(ctx)
    write(folder.parent / "context", ctx)
    write(folder.parent / "grant", grant)
    return path


@pytest.mark.parametrize("rotation", [0, 90, -90])
def test_display_dimensions(job, rotation):
    _, folder = job
    size = (180, 320) if rotation else (320, 180)
    path = configure_video(folder, rotation, size)
    frame = next(decode(path, 10))
    assert (frame["width"], frame["height"]) == size
    assert launch(job)[0] == 0


@pytest.mark.parametrize("rotation", [90, -90])
def test_reject_encoded_dimensions(job, rotation, monkeypatch):
    _, folder = job
    configure_video(folder, rotation, (320, 180))
    monkeypatch.setattr(Motion, "infer", lambda *_: pytest.fail("不应开始推理"))
    code, out = launch(job)
    assert code == 2 and out["error"]["code"] == "validation_failed"
    assert out["position"] == 0 and not (folder / "checkpoint.json").exists()


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="未安装 ffprobe")
@pytest.mark.parametrize("rotation", [0, 90, -90])
def test_ffprobe_display_dimensions(tmp_path, rotation):
    path = tmp_path / "clip.mp4"
    video(path, [0, 10], rotation, (320, 180))
    data = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height:stream_side_data=rotation:stream_tags=rotate",
        "-of", "json", str(path),
    ])
    stream = json.loads(data)["streams"][0]
    angle = next(
        (d["rotation"] for d in stream.get("side_data_list", []) if "rotation" in d),
        stream.get("tags", {}).get("rotate", 0),
    )
    size = (stream["width"], stream["height"])
    if int(angle) % 180 == 90:
        size = size[::-1]
    frame = next(decode(path, 10))
    assert size == (frame["width"], frame["height"])


def alternating(rate, length=240, harmonic=0.0, noise=0.0):
    rows = sequence(length)
    rng = np.random.default_rng(1226)
    for row in rows:
        phase = 2 * np.pi * rate * row["t_ms"] / 60000
        points = row["persons"][0]["points"]
        for index, sign in ((9, 1), (10, -1)):
            signal = sign * np.sin(phase) + harmonic * np.sin(2 * phase)
            points[index]["y"] = float(32 + 6 * signal + rng.normal(0, noise))
    return rows


@pytest.mark.parametrize("rate", [18, 25, 35, 45, 55, 65, 70])
def test_cycle_with_missing_frames(rate):
    rows = alternating(rate, harmonic=0.6, noise=1.2)
    dropped = np.random.default_rng(42).choice(len(rows), 96, replace=False)
    for index in dropped:
        rows[index]["persons"] = []
    gate, metrics, _, stats, _ = analyze(rows)
    assert gate["status"] == "passed"
    assert stats["cycle_support"]["samples"] == 144
    assert metrics[4]["value"] == pytest.approx(rate, rel=0.05)


def test_double_ripple_and_gap():
    rows = alternating(30, harmonic=1.4)
    del rows[60:90]
    track = associate(rows, DESCRIPTION, 10)
    assert track[59]["segment"] != track[60]["segment"]
    _, metrics, _, stats, evidence = measure(track, "00000000-0000-0000-0000-000000000099")
    assert metrics[4]["value"] == pytest.approx(30)
    support = stats["cycle_support"]
    assert support["samples"] == len(track) == 210
    times = {row["t_ms"] for row in rows}
    assert times == {row["t_ms"] for row in track}
    lookup = {e["evidence_id"]: e for e in evidence}
    for ref, window in zip(metrics[4]["evidence_refs"], support["windows"], strict=True):
        for key in ("start_ms", "end_ms"):
            assert lookup[ref][key] == window[key] in times


@pytest.mark.parametrize("case", ["short", "one_arm", "noise", "low", "high", "rival"])
def test_cycle_rejected(case):
    rows = alternating({"low": 15, "high": 75}.get(case, 30), 39 if case == "short" else 240)
    rng = np.random.default_rng(43)
    for row in rows:
        points = row["persons"][0]["points"]
        if case == "one_arm":
            points[10]["missing"] = True
        elif case == "noise":
            points[9]["y"], points[10]["y"] = rng.normal(30, 2, 2).tolist()
        elif case == "rival":
            points[9]["y"] += 12 * np.sin(2 * np.pi * row["t_ms"] / 1000)
    gate, metrics, _, stats, _ = analyze(rows)
    assert gate["status"] == "degraded"
    assert metrics[4]["reason_code"] == "insufficient_cycles"
    assert metrics[4]["availability"] == "unavailable" and "value" not in metrics[4]
    support = stats["cycle_support"]
    if case == "rival":
        assert support["rival"] * 2 > support["r2"] > 0.3
    if case in ("low", "high"):
        assert support["r2"] == pytest.approx(1)


def directed_rows(left, right):
    rows = sequence(left + right)
    for i, row in enumerate(rows):
        points = row["persons"][0]["points"]
        for j in (8, 12, 14, 16):
            points[j] = points[j - 1].copy()
        if i >= left:
            for point in points:
                if not point["missing"]:
                    point["x"] = 90 - point["x"]
        # 远侧肘膝伸直，混入均值会偏离 90 度。
        offset = int(i < left)
        for j in (7, 13):
            a, b, c = points[j - 2 + offset : j + 3 + offset : 2]
            b.update(x=(a["x"] + c["x"]) / 2, y=(a["y"] + c["y"]) / 2)
    return rows


@pytest.mark.parametrize(("left", "right", "near"), [
    (100, 0, "left"), (0, 100, "right"), (100, 20, "left"), (19, 61, "right"),
])
def test_direction_majority(left, right, near):
    gate, metrics, diagnostics, stats, _ = analyze(directed_rows(left, right))
    assert gate["status"] == "passed" and stats["near"] == near
    assert metrics[0]["value"] == pytest.approx((90 * left + 180 * right) / (left + right))
    assert not any(d["diagnostic_key"] == "freestyle.direction_changed" for d in diagnostics)


def test_round_trip_direction_evidence_visibility_and_gate():
    rows = directed_rows(80, 20)
    gate, metrics, diagnostics, stats, evidence = analyze(rows)
    assert stats["near"] == "both" and gate["status"] == "passed"
    assert [m["value"] for m in metrics[:4]] == pytest.approx([90] * 4)
    change = next(d for d in diagnostics if d["diagnostic_key"] == "freestyle.direction_changed")
    assert change["severity"] == "minor" and change["review_state"] == "needs_review"
    assert change["metric_refs"] == [m["metric_key"] for m in metrics[:4]]
    assert [(e["start_ms"], e["end_ms"]) for e in evidence
            if e["evidence_id"] in change["evidence_refs"]] == [(0, 7900), (8000, 9900)]
    for row in rows[80:]:
        for j in (14, 16):
            row["persons"][0]["points"][j]["missing"] = True
    gate, metrics, diagnostics, stats, _ = analyze(rows)
    assert gate["status"] == "degraded" and metrics[3]["availability"] == "unavailable"
    vis = next(d for d in diagnostics if d["diagnostic_key"] == "freestyle.visibility")
    assert vis["confidence"] == pytest.approx(4 / 6)


def test_duplicate_only_when_ambiguous_and_within_radius():
    rows = sequence(3)
    for i, row in enumerate(rows):
        row["persons"].append(person(i, 36 if i == 2 else 31, 1))
    rows[0]["persons"][0]["points"][9]["missing"] = True
    rows[1]["persons"].append(person(1, 42, 2))
    first, third_person, boundary = associate(rows, DESCRIPTION, 10)
    assert first["selected"] == 0 and first["merged_person_indices"] == [1]
    assert first["points"][9] is None
    assert third_person["merged_person_indices"] == [1]
    assert boundary["merged_person_indices"] == []
    assert third_person["association_reason"] == boundary["association_reason"] == "ambiguous"


def test_ambiguous_only_deduplication():
    row = sequence(1)[0]
    # 同一中心的竖直候选得分明显较低，不触发歧义处理。
    row["persons"].append(person(0, 40, 1, vertical=True))
    item = associate([row], DESCRIPTION, 10)[0]
    assert item["selected"] == 0 and item["merged_person_indices"] == []


def test_cycle_support_uses_real_times_and_requires_both_shoulders():
    rows = alternating(35)
    for i, row in enumerate(rows):
        row["t_ms"] += (i % 5) * 9
        points = row["persons"][0]["points"]
        signal = 5 * np.sin(2 * np.pi * 35 * row["t_ms"] / 60000)
        points[9]["y"], points[10]["y"] = 30 + signal, 30 - signal
        if i % 4 == 1:
            points[6]["missing"] = True
    _, metrics, _, stats, _ = analyze(rows)
    assert stats["cycle_support"]["samples"] == 180
    assert metrics[4]["value"] == pytest.approx(35)
    assert stats["cycle_support"]["confidence"] == pytest.approx(1)


@pytest.mark.parametrize("amplitude", [1.4, 2.0])
def test_one_wrist_second_harmonic(amplitude):
    rows = alternating(30)
    for row in rows:
        phase = 2 * np.pi * 30 * row["t_ms"] / 60000
        # alternating 的单腕基波振幅为 6，仅左腕叠加二次谐波。
        row["persons"][0]["points"][9]["y"] += float(6 * amplitude * np.sin(2 * phase))
    cycle = analyze(rows)[1][4]
    if amplitude == 1.4:
        assert cycle["value"] == pytest.approx(30, rel=0.05)
    else:
        assert cycle["availability"] == "unavailable"
        assert cycle["reason_code"] == "insufficient_cycles"
        assert "value" not in cycle
