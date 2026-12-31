"""ES-05 离线协议入口。提供 --config 执行完整分析。"""

import argparse
import fcntl
import hashlib
import json
import os
import signal
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator as Validator
from referencing import Registry, Resource

CHUNK = 1024 * 1024
STOPPED = 20


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(json.dumps(data, allow_nan=False).encode())
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def check(ok):
    if not ok:
        raise ValueError("validation_failed")


class ContractError(ValueError):
    """仅使用本地固定的 v1 错误码。"""


def validate(ctx, grant, contracts, verification=False):
    check(set(ctx) == {"snapshot", "task", "parameters"})
    schemas = {p.name.split(".")[0]: read(p) for p in contracts.glob("*.schema.json")}
    registry = Registry().with_resources(
        (s["$id"], Resource.from_contents(s)) for s in schemas.values()
    )
    profiles = read(contracts / "profiles.json")
    snap, task = ctx["snapshot"], ctx["task"]
    for doc in (snap, task):
        if (
            doc.get("contract") != "analysis-gateway"
            or doc.get("contract_version") != 1
        ):
            raise ContractError("unsupported_contract_version")
    if snap.get("source", {}).get("kind") not in profiles["source_kinds"]:
        raise ContractError("unknown_source_kind")
    for name, obj in (("profiles", profiles), ("input-snapshot", snap), ("task", task)):
        Validator(
            schemas[name], registry=registry, format_checker=Validator.FORMAT_CHECKER
        ).validate(obj)
    if task["analysis_profile"] not in [
        {k: p[k] for k in ("profile_id", "profile_version")}
        for p in profiles["profiles"]
    ]:
        raise ContractError("unknown_profile")
    profile = next(
        p
        for p in profiles["profiles"]
        if (p["profile_id"], p["profile_version"]) == ("freestyle.basic", 1)
    )
    check(
        task["analysis_profile"]
        == {k: profile[k] for k in ("profile_id", "profile_version")}
    )
    Validator(profile["parameters_schema"]).validate(ctx["parameters"])
    check(task["input"] == {k: snap[k] for k in ("input_id", "input_revision")})
    check(snap["source"]["kind"] == "venue_capture" and len(snap["media"]) == 1)
    check(snap["media_alignment"]["status"] == "single_media")
    media = snap["media"][0]
    check(
        media["media_ref_kind"] == "edge_local_file"
        and (
            media["role"] == "stitched_side"
            or (media["role"] == "primary" and grant.get("stitched_side") is True)
        )
    )
    run = task["latest_run"]
    check(task["state"] == run["state"] == "running")
    m = run["version_manifest"]
    check(
        (
            verification
            and m["provenance"]["kind"] == "mock"
            and m["engine_build"] == "mock-AG-M12"
        )
        or m["provenance"]["kind"] == profile["provenance_kind"]
        and m["engine_build"].startswith(profile["engine_build_prefix"])
    )
    binding = {
        "analysis_task_id": task["analysis_task_id"],
        "analysis_run_id": run["analysis_run_id"],
        "attempt": run["attempt"],
        "context_sha256": digest(ctx),
        "media_ref_id": media["media_ref_id"],
    }
    check(grant["binding"] == binding)
    return binding, media


def execute(args, stop):
    from jsonschema import ValidationError

    output = args.run_dir
    checkpoint = output / "checkpoint.json"
    result = output / "result.json"
    progress = output / "progress.json"
    binding = None
    try:
        ctx = read(args.context)
        grant = read(args.grant)
        config = read(args.config) if args.config else {}
        binding, media = validate(
            ctx, grant, args.contracts, config.get("verification_only") is True
        )
        if args.config:
            args.local_config = config
            from .pipeline import analyze

            return analyze(
                args, ctx, binding, Path(grant["local_file"]), media, stop, write, read
            )
        # 运行目录由可信调用方独占。不同运行不能改写既有产物。
        prior = read(checkpoint) if checkpoint.exists() else None
        if prior is not None and prior["binding"] != binding:
            return 2
        if result.exists():
            old = read(result)
            if old["binding"] != binding:
                return 2
            if old["state"] == "stopped":
                return STOPPED
        size = media["size_bytes"]
        offset = prior["position"] if prior else 0
        check(
            type(offset) is int
            and 0 <= offset <= size
            and (offset == size or offset % CHUNK == 0)
        )
        h = hashlib.sha256()
        position = 0

        def save():
            write(
                checkpoint,
                {
                    "binding": binding,
                    "position": position,
                    "prefix_sha256": h.hexdigest(),
                },
            )
            write(
                progress,
                {
                    "binding": binding,
                    "stage": "verify_media",
                    "fraction": position / size,
                },
            )

        def finish():
            if stop():
                write(
                    result,
                    {
                        "binding": binding,
                        "state": "stopped",
                        "position": max(position, offset),
                    },
                )
                return STOPPED
            return None

        path = Path(grant["local_file"])
        if not path.is_file():
            raise FileNotFoundError
        with path.open("rb") as stream:
            check(os.fstat(stream.fileno()).st_size == size and size > 0)
            # 重算已提交前缀以恢复哈希，不再次累计进度。
            while position < offset:
                if (code := finish()) is not None:
                    return code
                block = stream.read(min(CHUNK, offset - position))
                check(bool(block))
                h.update(block)
                position += len(block)
            if prior:
                check(prior["prefix_sha256"] == h.hexdigest())
            save()
            while position < size:
                if (code := finish()) is not None:
                    return code
                block = stream.read(min(CHUNK, size - position))
                check(bool(block))
                h.update(block)
                position += len(block)
                save()
            check(not stream.read(1) and h.hexdigest() == media["sha256"])
        if (code := finish()) is not None:
            return code
        write(
            result,
            {
                "binding": binding,
                "state": "input_verified",
                "position": position,
                "sha256": h.hexdigest(),
            },
        )
        return 0
    except (
        ValidationError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        StopIteration,
        IndexError,
        OSError,
    ) as exc:
        if not result.exists() or (
            binding is not None and read(result).get("binding") == binding
        ):
            code = (
                "input_unavailable" if isinstance(exc, OSError) else "validation_failed"
            )
            if isinstance(exc, ContractError):
                code = str(exc)
            write(
                result,
                {
                    "binding": binding,
                    "state": "failed",
                    "error": {
                        "code": code,
                        "message": "输入不可用或校验失败",
                        "retryable": code == "input_unavailable",
                    },
                },
            )
        return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("context", "grant", "contracts", "run-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    stopped = False

    def request_stop(*_):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, request_stop)
    try:
        args.run_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (args.run_dir / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return execute(args, lambda: stopped)
    except (OSError, ValueError, KeyError, TypeError):
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
