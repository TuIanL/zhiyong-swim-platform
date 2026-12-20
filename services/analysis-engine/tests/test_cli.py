# MOCK(AG-M12): 使用合成协议样例和临时字节流，不加载模型。
import hashlib
import json
import signal
import subprocess
import sys
import time

import pytest
from analysis_engine.cli import CHUNK, digest, read, write
from example import CONTRACT, build


@pytest.fixture
def fixture(tmp_path):
    return build(tmp_path)


def launch(root, fixture, directory="first"):
    ctx, grant = fixture
    write(root / "context.json", ctx)
    write(root / "grant.json", grant)
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "analysis_engine.cli",
            "--context",
            root / "context.json",
            "--grant",
            root / "grant.json",
            "--contracts",
            CONTRACT,
            "--run-dir",
            root / directory,
        ],
        stderr=subprocess.PIPE,
    )


def run(root, fixture, expected=0, directory="first"):
    process = launch(root, fixture, directory)
    _, err = process.communicate(timeout=30)
    assert process.returncode == expected and not err, err
    return read(root / directory / "result.json")


@pytest.mark.parametrize(
    "case",
    [
        "sha",
        "size",
        "source",
        "role",
        "revision",
        "attempt",
        "grant",
        "params",
        "profile",
        "build",
        "unknown",
        "missing",
        "version",
        "unknown_profile",
        "unknown_source_kind",
        "run_id",
    ],
)
def test_reject(tmp_path, fixture, case):
    ctx, grant = fixture
    media = ctx["snapshot"]["media"][0]
    if case == "sha":
        media["sha256"] = "f" * 64
    if case == "size":
        media["size_bytes"] += 1
    if case == "source":
        del ctx["snapshot"]["source"]["site_id"]
    if case == "role":
        media["role"] = "underwater"
    if case == "revision":
        ctx["snapshot"]["input_revision"] += 1
    if case == "attempt":
        grant["binding"]["attempt"] += 1
    if case == "grant":
        grant["binding"]["media_ref_id"] = "not-authorized"
    if case == "params":
        ctx["parameters"]["extra"] = 1
    if case == "profile":
        ctx["task"]["analysis_profile"]["profile_id"] = "mock.synthetic"
    if case == "build":
        ctx["task"]["latest_run"]["version_manifest"]["engine_build"] = "mock-test"
    if case == "unknown":
        ctx["snapshot"]["invented"] = 1
    if case == "missing":
        grant["local_file"] += "missing"
    if case == "unknown_profile":
        ctx["task"]["analysis_profile"]["profile_id"] = "freestyle.other"
    if case == "unknown_source_kind":
        ctx["snapshot"]["source"]["kind"] = "unknown"
    if case == "version":
        ctx["snapshot"]["contract_version"] = 2
    if case == "run_id":
        grant["binding"]["analysis_run_id"] = "different"
    grant["binding"]["context_sha256"] = digest(ctx)
    result = run(tmp_path, fixture, 2)
    assert result["state"] == "failed" and str(tmp_path) not in json.dumps(result)
    expected = {
        "missing": "input_unavailable",
        "version": "unsupported_contract_version",
        "unknown_profile": "unknown_profile",
        "unknown_source_kind": "unknown_source_kind",
    }
    assert result["error"]["code"] == expected.get(case, "validation_failed")


def test_checkpoint_replay_and_retry(tmp_path, fixture):
    ctx, grant = fixture
    first = run(tmp_path, fixture)
    assert first["state"] == "input_verified" and first["position"] == CHUNK + 1
    cp = tmp_path / "first/checkpoint.json"
    partial = dict(
        read(cp), position=CHUNK, prefix_sha256=hashlib.sha256(b"a" * CHUNK).hexdigest()
    )
    write(cp, partial)
    assert run(tmp_path, fixture) == first
    assert read(tmp_path / "first/progress.json")["fraction"] == 1
    attempt = ctx["task"]["latest_run"]
    attempt.update(attempt=2, analysis_run_id="10000000-0000-4000-8000-000000000099")
    grant["binding"].update(
        attempt=2,
        analysis_run_id=attempt["analysis_run_id"],
        context_sha256=digest(ctx),
    )
    assert run(tmp_path, fixture, 2) == first
    assert run(tmp_path, fixture, directory="retry")["binding"] == grant["binding"]
    assert read(cp)["binding"] == first["binding"]


def test_tampered_checkpoint(tmp_path, fixture):
    run(tmp_path, fixture)
    cp = tmp_path / "first/checkpoint.json"
    write(cp, dict(read(cp), prefix_sha256="0" * 64))
    assert run(tmp_path, fixture, 2)["state"] == "failed"


def test_stop(tmp_path, fixture):
    ctx, grant = fixture
    # 稀疏文件使测试能在首个持久化检查点后发信号。
    with open(grant["local_file"], "wb") as stream:
        stream.truncate(512 * CHUNK)
    ctx["snapshot"]["media"][0]["size_bytes"] = 512 * CHUNK
    grant["binding"]["context_sha256"] = digest(ctx)
    process = launch(tmp_path, fixture)
    folder = tmp_path / "first"
    limit = time.monotonic() + 20
    while not (folder / "checkpoint.json").exists() and time.monotonic() < limit:
        assert process.poll() is None
        time.sleep(0.001)
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=10) == 20
    result = read(folder / "result.json")
    assert result["state"] == "stopped"
    assert result["position"] == read(folder / "checkpoint.json")["position"]
    assert run(tmp_path, fixture, 20) == result


def test_explicit_stitch_authorization(tmp_path, fixture):
    ctx, grant = fixture
    ctx["snapshot"]["media"][0]["role"] = "primary"
    grant["binding"]["context_sha256"] = digest(ctx)
    assert run(tmp_path, fixture, 2)["state"] == "failed"
    grant["stitched_side"] = True
    assert run(tmp_path, fixture, directory="authorized")["state"] == "input_verified"


def test_context_digest(tmp_path, fixture):
    ctx, _grant = fixture
    ctx["snapshot"]["source"]["tenant_id"] = "20000000-0000-4000-8000-000000000011"
    assert run(tmp_path, fixture, 2)["state"] == "failed"


def test_smoke():
    import av
    import onnxruntime

    assert av.__version__
    assert "CPUExecutionProvider" in onnxruntime.get_available_providers()
