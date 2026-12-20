# MOCK(AG-M12): 合成 ES-05 协议夹具，禁止用作授权实现。
import hashlib
import sys
from pathlib import Path

from analysis_engine.cli import CHUNK, digest, read, write

CONTRACT = Path(__file__).resolve().parents[3] / "docs/contracts/analysis-gateway/v1"


def build(tmp_path):
    source = CONTRACT / "examples/valid"
    task = read(source / "task--freestyle.json")
    run = task["latest_run"]
    task["state"] = run["state"] = "running"
    run.pop("finished_at")
    snap = read(source / "input-snapshot--venue-single-media.json")
    media = snap["media"][0]
    path = tmp_path / "private-input"
    path.write_bytes(b"a" * (CHUNK + 1))
    media.update(
        role="stitched_side",
        media_ref_kind="edge_local_file",
        size_bytes=path.stat().st_size,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    ctx = {
        "task": task,
        "snapshot": snap,
        "parameters": {"stroke": "freestyle", "view": "side"},
    }
    grant = {
        "local_file": str(path),
        "binding": {
            "analysis_task_id": task["analysis_task_id"],
            "analysis_run_id": run["analysis_run_id"],
            "attempt": run["attempt"],
            "media_ref_id": media["media_ref_id"],
            "context_sha256": digest(ctx),
        },
    }
    return ctx, grant


if __name__ == "__main__":
    root = Path(sys.argv[1])
    context, grant = build(root)
    write(root / "context.json", context)
    write(root / "grant.json", grant)
