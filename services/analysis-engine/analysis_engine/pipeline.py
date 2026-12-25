"""单运行、离线分析和批次恢复。"""

import hashlib
import json
import time
import uuid
from itertools import batched

import av
import numpy as np
from jsonschema import Draft202012Validator as Validator
from referencing import Registry, Resource

from .adapters.rtmo import SHA
from .metrics import RULES, associate, measure
from .pose import infer_checked, load_adapter, require, restore
from .replay import Replay


def decode(path, fps):
    with av.open(str(path)) as source:
        first = None
        target = 0
        previous = -1
        for i, frame in enumerate(source.decode(video=0)):
            require(frame.pts is not None and frame.rotation % 90 == 0)
            stamp = frame.pts * frame.time_base
            if first is None:
                first = stamp
            elapsed = stamp - first
            require(elapsed >= previous)
            previous = elapsed
            if elapsed * fps < target:
                continue
            target = int(elapsed * fps) + 1
            rgb = np.ascontiguousarray(
                np.rot90(frame.to_ndarray(format="rgb24"), frame.rotation // 90)
            )
            yield {
                "frame_index": i,
                "t_ms": round(elapsed * 1000),
                "width": rgb.shape[1],
                "height": rgb.shape[0],
                "rgb": rgb,
            }


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def artifact(folder, data):
    ref = str(uuid.uuid4())
    path = folder / ref
    with path.open("xb") as stream:
        path.chmod(0o600)
        stream.write(data)
    return {"artifact_id": ref, "sha256": sha(path)}


def resolve(folder, ref):
    path = folder / str(uuid.UUID(ref["artifact_id"]))
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == ref["sha256"])
    return data


def verify(folder, contracts, result, manifest):
    docs = {p.name: json.loads(p.read_bytes()) for p in contracts.glob("*.schema.json")}
    registry = Registry().with_resources(
        (s["$id"], Resource.from_contents(s)) for s in docs.values()
    )
    report = json.loads(resolve(folder, result["report_data_ref"]))
    for name, obj in (("result", result), ("report-data", report)):
        Validator(
            docs[name + ".schema.json"],
            registry=registry,
            format_checker=Validator.FORMAT_CHECKER,
        ).validate(obj)
    require(
        report["report_schema_version"]
        == result["report_data_ref"]["report_schema_version"]
        == manifest["version_manifest"]["report_schema_version"]
    )
    require(all(report[k] == v for k, v in result.items() if k != "report_data_ref"))
    require(
        all(
            report[k] == manifest[k]
            for k in (
                "analysis_task_id",
                "analysis_run_id",
                "attempt",
                "input",
                "analysis_profile",
                "version_manifest",
                "model_notice",
            )
        )
    )
    require(report["quality_gate"] == manifest["quality_gate"])
    version = report["version_manifest"]
    require(len(version["models"]) == 1)
    model = version["models"][0]
    require(model["sha256"] == manifest["adapter"]["weights_sha256"])
    if version["provenance"]["kind"] == "mock":
        require(
            report["model_notice"] == "Mock / 非真实分析（AG-M12）"
            and version["engine_build"] == "mock-AG-M12"
        )
    else:
        require(version["engine_build"].startswith("freestyle-"))
        require(
            report["model_notice"]
            == ("临时基线模型（AG-M11）" if model["sha256"] == SHA else "正式模型")
        )
    require(report["annotation_ref"] == manifest["raw"])
    for key in ("raw", "track"):
        resolve(folder, manifest[key])
    evidence = report["evidence"]
    ids = {e["evidence_id"] for e in evidence}
    sampled_times = {sample["t_ms"] for sample in manifest["samples"]}
    require(sampled_times)
    first_ms = min(sampled_times)
    last_ms = max(sampled_times)
    require(ids and len(ids) == len(evidence))
    for item in evidence:
        require(item["media_ref_id"] == manifest["media_ref_id"])
        if item["kind"] == "frame":
            require(item["start_ms"] in sampled_times)
            if "end_ms" in item:
                require(item["start_ms"] <= item["end_ms"] <= last_ms)
        elif item["kind"] == "time_range":
            require(
                first_ms
                <= item["start_ms"]
                <= item["end_ms"]
                <= last_ms
            )
        else:
            artifact_ref = item["artifact_ref"]
            require(artifact_ref["media_type"] == "application/json")
            json.loads(resolve(folder, artifact_ref))
    keys = {m["metric_key"] for m in report["metrics"]}
    expected = {
        "freestyle.cycle_rate": "{cycle}.min-1",
        "freestyle.speed": "m.s-1",
        "freestyle.stroke_length": "m",
    }
    expected.update(
        {
            f"freestyle.{side}_{joint}_mean": "deg"
            for side in ("left", "right")
            for joint in ("elbow", "knee")
        }
    )
    require(keys == set(expected) and len(report["metrics"]) == len(expected))
    for metric in report["metrics"]:
        require(metric["unit"] == expected[metric["metric_key"]])
        if metric["unit"] in ("m.s-1", "m"):
            require(
                metric["availability"] == "unavailable"
                and metric["reason_code"] == "uncalibrated"
            )
    for item in report["metrics"] + report["diagnostics"]:
        require(item["evidence_refs"] and set(item["evidence_refs"]) <= ids)
        require(set(item.get("metric_refs", [])) <= keys)
        require(
            item.get("confidence", 1) >= 0.8
            or item.get("review_state") == "needs_review"
        )


class Halt(Exception):
    pass


def analyze(args, ctx, binding, path, media, stop, write, read):
    folder = args.run_dir
    cp = folder / "checkpoint.json"
    output = folder / "result.json"
    position = 0

    config = args.local_config
    token = config.get("verification_only", False)
    run = ctx["task"]["latest_run"]
    versions = run["version_manifest"]

    def recover():
        if not output.exists():
            return None
        try:
            old = read(output)
        except (ValueError, OSError):
            return 2
        if not isinstance(old, dict) or old.get("binding") != binding:
            return 2
        if old.get("state") == "stopped":
            return 20
        if old.get("state") not in ("succeeded", "verification_only"):
            return None

        # 完成后无需重新打开媒体或加载模型，执行超时也不再适用。
        try:
            prior = read(cp)
            if prior["binding"] != binding:
                return 2
            require(
                type(old["position"]) is int
                and old["position"] == prior["position"] == len(prior["batches"]) > 0
            )
            require(type(token) is bool)
            manifest = json.loads(resolve(folder, old["manifest_ref"]))
            require(old["state"] == ("verification_only" if token else "succeeded"))
            require(
                manifest["version_manifest"] == versions
                and manifest["media_ref_id"] == media["media_ref_id"]
            )
            require(
                all(
                    manifest[k] == binding[k]
                    for k in ("analysis_task_id", "analysis_run_id", "attempt")
                )
            )
            require(
                manifest["input"] == ctx["task"]["input"]
                and manifest["analysis_profile"] == ctx["task"]["analysis_profile"]
            )
            verify(folder, args.contracts, old["result"], manifest)
            if manifest["sample_fps"] != config.get("sample_fps", 10):
                return 2
            return 0
        except Exception:  # noqa: BLE001 - 复验失败只输出脱敏错误。
            saved = old.get("position")
            write(
                output,
                {
                    "binding": binding,
                    "state": "failed",
                    "position": saved if type(saved) is int and saved >= 0 else 0,
                    "error": failure("engine_error"),
                },
            )
            return 2

    def failure(code):
        return {
            "code": code,
            "message": "本地分析失败",
            "retryable": code in ("timeout", "input_unavailable"),
        }

    def end(state, code, **payload):
        if code and (status := recover()) is not None:
            return status
        write(output, dict(binding=binding, state=state, position=position, **payload))
        return code

    def guard():
        if stop():
            raise Halt("cancelled")
        if time.monotonic() >= deadline:
            raise Halt("timeout")

    def progress(stage, fraction):
        guard()
        write(
            folder / "progress.json",
            {"binding": binding, "stage": stage, "fraction": fraction},
        )

    try:
        if (status := recover()) is not None:
            return status
        deadline = time.monotonic() + config.get("timeout_seconds", 600)
        fps = config.get("sample_fps", 10)
        require(type(fps) is int and 0 < fps <= 1000)
        key = hashlib.sha256(encode(config)).hexdigest()
        committed = []
        if cp.exists():
            prior = read(cp)
            if prior["binding"] != binding or prior.get("config") != key:
                return 2
            position = prior["position"]
            committed = prior["batches"]
            require(type(position) is int and position == len(committed))
        if not path.is_file():
            raise Halt("input_unavailable")
        if not output.exists():
            progress("verify_media", 0)
        if path.stat().st_size != media["size_bytes"] or sha(path) != media["sha256"]:
            raise Halt("validation_failed")
        require(type(token) is bool)
        require("replay_path" not in config)
        adapter = load_adapter(config, verification=token)
        require(not isinstance(adapter, Replay))
        desc = adapter.describe()
        require(bool(getattr(adapter, "verification_only", False)) == token)
        require(versions["pipeline"] == {"id": "freestyle.basic", "version": "1"})
        require(
            versions["metrics_schema_version"]
            == versions["diagnostics_rule_version"]
            == "1"
        )
        require(
            versions["models"]
            == [
                {
                    "name": desc["model_name"],
                    "version": desc["model_version"],
                    "sha256": desc["weights_sha256"],
                }
            ]
        )
        require(
            versions["pose_schema"] == desc["keypoint_schema"]
            and versions["report_schema_version"] == "1"
        )
        if token:
            # MOCK(AG-M12): 仅输出本机不可提交的测试结果。
            require(
                versions["provenance"]["kind"] == "mock"
                and versions["engine_build"] == "mock-AG-M12"
            )
            notice = "Mock / 非真实分析（AG-M12）"
        else:
            require(versions["provenance"]["kind"] == "engine")

            notice = (
                "临时基线模型（AG-M11）"
                if desc["weights_sha256"] == SHA
                else "正式模型"
            )
        guard()
        progress("decode", 0.05)

        def checked_frames():
            # 首帧即核对显示尺寸，后续采样帧和检查点重放也使用同一检查。
            for frame in decode(path, fps):
                if (frame["width"], frame["height"]) != (media["width"], media["height"]):
                    raise Halt("validation_failed")
                yield frame

        stream = batched(checked_frames(), 8)
        rows = []

        def replay():
            for ref in committed:
                guard()
                batch = list(next(stream))
                saved = json.loads(resolve(folder, ref))
                require(
                    [(r["frame_index"], r["t_ms"]) for r in saved]
                    == [(f["frame_index"], f["t_ms"]) for f in batch]
                )
                rows.extend(saved)
                yield batch

        restore(adapter, replay())
        for frames in stream:
            progress(
                "infer", 0.1 + 0.65 * min(1, frames[-1]["t_ms"] / media["duration_ms"])
            )
            predictions = infer_checked(adapter, list(frames))
            require(adapter.describe() == desc)
            items = [
                dict(r, width=f["width"], height=f["height"])
                for r, f in zip(predictions, frames, strict=True)
            ]
            committed.append(artifact(folder, encode(items)))
            rows.extend(items)
            position += 1
            write(
                cp,
                {
                    "binding": binding,
                    "position": position,
                    "batches": committed,
                    "config": key,
                },
            )
        progress("metrics", 0.8)
        raw = artifact(folder, b"".join(encode(r) + b"\n" for r in rows))
        track = associate(rows, desc, fps)
        derived = artifact(
            folder, encode({"binding": binding, "rules": RULES, "trajectory": track})
        )
        gate, metrics, diagnostics, stats, evidence = measure(
            track, media["media_ref_id"]
        )
        evidence.append(
            {
                "evidence_id": str(uuid.uuid4()),
                "kind": "artifact",
                "media_ref_id": media["media_ref_id"],
                "artifact_ref": {**derived, "media_type": "application/json"},
            }
        )
        task = ctx["task"]
        shared = {
            "contract": "analysis-gateway",
            "contract_version": 1,
            "analysis_task_id": task["analysis_task_id"],
            "input": task["input"],
            "analysis_profile": task["analysis_profile"],
            "version_manifest": versions,
        }
        identity = {
            "analysis_run_id": run["analysis_run_id"],
            "attempt": run["attempt"],
            "model_notice": notice,
        }
        manifest = dict(
            **shared,
            **identity,
            media_ref_id=media["media_ref_id"],
            sample_fps=fps,
            adapter=desc,
            rules=RULES,
            statistics=stats,
            quality_gate=gate,
            raw=raw,
            track=derived,
            samples=[
                {k: r[k] for k in ("frame_index", "t_ms", "width", "height")}
                for r in rows
            ],
        )
        manifest_ref = artifact(folder, encode(manifest))
        guard()
        if gate["status"] == "blocked":
            return end(
                "failed",
                2,
                manifest_ref=manifest_ref,
                error={
                    "code": "quality_gate_blocked",
                    "message": "核心指标不可用",
                    "retryable": False,
                },
            )
        progress("report", 0.9)
        result = dict(
            **shared,
            quality_gate=gate,
            metrics=metrics,
            diagnostics=diagnostics,
            evidence=evidence,
        )
        report = dict(
            **result,
            **identity,
            annotation_ref=raw,
            report_schema_version="1",
            confirmation_state="pending_confirmation",
            review_state="pending_review",
            publication_state="unpublished",
        )
        result["report_data_ref"] = dict(
            artifact(folder, encode(report)), report_schema_version="1"
        )
        verify(folder, args.contracts, result, manifest)
        progress("report", 1)
        return end(
            "verification_only" if token else "succeeded",
            0,
            result=result,
            manifest_ref=manifest_ref,
        )
    except Halt as exc:
        code = str(exc)
        if code == "cancelled":
            return end("stopped", 20)
    except Exception:  # noqa: BLE001 - 禁止将提供方异常或媒体路径传出。
        code = "engine_error"
    return end("failed", 2, error=failure(code))
