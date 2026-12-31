"""模型提供方离线一致性自检。"""

import argparse
import json
import re
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from os import devnull
from pathlib import Path

import numpy as np

from .pose import (
    coco_points,
    infer_checked,
    load_adapter,
    require,
    restore,
    validate_description,
)


def frames_from(path):
    if path is None:
        sizes = [(64, 48), (65, 49), (320, 180)] * 2
        rng = np.random.default_rng(0)
        images = [rng.integers(0, 256, (h, w, 3), dtype=np.uint8) for w, h in sizes]
        indices = range(len(images))
        times = range(0, len(images) * 40, 40)
    else:
        with np.load(path, allow_pickle=False) as data:
            images, indices, times = (data[k] for k in ("rgb", "frame_index", "t_ms"))
        require(
            images.ndim == 4
            and images.dtype == np.uint8
            and images.shape[-1] == 3
            and min(images.shape) > 0
            and len(images) >= 2,
            "需要至少两帧 uint8 RGB 图像",
        )
        for values in (indices, times):
            require(
                values.shape == (len(images),)
                and values.dtype.kind in "iu"
                and values.min() >= 0,
                "帧号和时间戳应为等长非负整数向量",
            )
        require(
            np.all(indices[1:] > indices[:-1]) and np.all(times[1:] >= times[:-1]),
            "帧号须递增，时间戳不能回退",
        )
    return [
        {
            "frame_index": int(i),
            "t_ms": int(t),
            "rgb": np.ascontiguousarray(rgb),
            "width": rgb.shape[1],
            "height": rgb.shape[0],
        }
        for i, t, rgb in zip(indices, times, images, strict=True)
    ]


def reason(exc):
    message = " ".join(str(exc).split())
    message = re.sub(
        r"(?i)(bearer\s+|(?:password|token|secret|api[_-]?key)\s*[:=]\s*)\S+",
        r"\1[已隐藏]",
        message,
    )
    message = re.sub(r"(?:https?://|[A-Za-z]:\\|/|\\\\|~/)\S+", "[路径已隐藏]", message)
    return f"{type(exc).__name__}: {message[:240] or '未提供错误信息'}"


def predict(adapter, batches):
    rows = []
    for batch in batches:
        rows.extend(deepcopy(infer_checked(adapter, batch)))
    return rows


PIXEL_TOL = 1e-3
SCORE_TOL = 1e-4


def equivalent(a, b, key=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(
            equivalent(v, b[k], k) for k, v in a.items()
        )
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(equivalent(x, y, key) for x, y in zip(a, b))
    if type(a) in (int, float) and type(b) in (int, float):
        if key in ("x", "y", "bbox"):
            return abs(a - b) <= PIXEL_TOL
        if key in ("confidence", "person_score"):
            return abs(a - b) <= SCORE_TOL
    return type(a) is type(b) and a == b


def compare(actual, expected):
    for n, (row, ref) in enumerate(zip(actual, expected, strict=True)):
        require(
            equivalent(row, ref),
            f"第 {n + 1} 个输出帧不一致，源帧号 {ref['frame_index']}",
        )


def check_adapter(adapter, frames, checks, replay=None):
    """每个检查独立记录，前置输出不可用时明确说明。"""

    def check(name, fn, success):
        try:
            result = fn()
            checks[name] = {"status": "pass", "reason": success}
            return result
        except Exception as exc:  # noqa: BLE001 - 第三方可抛自定义异常，保留类型和脱敏消息。
            checks[name] = {"status": "fail", "reason": reason(exc)}
            return None

    def run(batches):
        adapter.reset()
        return predict(adapter, batches)

    batches = [frames[i : i + 2] for i in range(0, len(frames), 2)]
    singles = check("单帧批", lambda: run([[f] for f in frames]), "逐帧校验通过")
    baseline = check("多帧批", lambda: run(batches), "批量校验通过")

    if baseline and not any(row["persons"] for row in baseline):
        checks["检测覆盖"] = {
            "status": "warn",
            "reason": "全部帧无人，请用 --frames 提供含人的真实帧",
        }

    def reference():
        require(baseline is not None, "多帧批未通过")
        return baseline

    def split():
        require(singles is not None, "单帧批未通过")
        compare(singles, reference())

    def resume():
        # 仅两帧时以两个单帧批建立独立的连续执行基准。
        chunks = batches if len(batches) > 1 else [[f] for f in frames]
        expected = reference() if len(batches) > 1 else singles
        require(expected is not None, "连续运行未通过")
        restore(adapter, chunks[:1])
        compare(predict(adapter, chunks[1:]), expected[len(chunks[0]) :])

    def mapping():
        rows = reference()
        desc = adapter.describe()
        validate_description(desc)
        for row in rows:
            for person in row["persons"]:
                require(len(coco_points(desc, person)) == 17, "映射长度错误")
        if not any(row["persons"] for row in rows):
            # 无人时也执行索引映射，不能将空帧当作已检测到人。
            points = [
                {"x": None, "y": None, "missing": True, "confidence": None}
                for _ in desc["keypoint_names"]
            ]
            require(len(coco_points(desc, {"points": points})) == 17, "映射长度错误")

    check("批次切分", split, "单帧与多帧结果一致")
    check("重置确定性", lambda: compare(run(batches), reference()), "重跑结果一致")
    check("检查点恢复", resume, "恢复后续帧一致")
    check("JSON 序列化", lambda: json.dumps(reference(), allow_nan=False), "无非有限数")
    check("COCO-17 映射", mapping, "点位映射可执行")
    if replay is not None:

        def playback():
            replay.reset()
            actual = predict(replay, batches)
            replay.finish()
            compare(actual, reference())

        check("JSONL 回放", playback, "逐帧一致且无多余行")


def evaluate(args, checks):
    stage = "输入帧"
    try:
        frames = frames_from(args.frames)
        checks[stage] = {"status": "pass", "reason": f"{len(frames)} 帧"}
        stage = "描述与权重"
        config = {
            "pose_adapter": args.adapter,
            "weights_path": args.weights,
            "weights_sha256": args.weights_sha256,
        }
        adapter = load_adapter(config, verification=False)
        checks[stage] = {"status": "pass", "reason": "describe 与文件摘要一致"}
        replay = None
        if args.replay is not None:
            stage = "回放加载"
            replay = load_adapter(
                dict(
                    config,
                    pose_adapter="analysis_engine.replay:Replay",
                    replay_path=args.replay / "predictions.jsonl",
                ),
                verification=True,
            )
            checks[stage] = {"status": "pass", "reason": "回放描述与权重摘要一致"}
    except Exception as exc:  # noqa: BLE001 - 第三方可抛自定义异常，保留类型和脱敏消息。
        checks[stage] = {"status": "fail", "reason": reason(exc)}
        return 2
    check_adapter(adapter, frames, checks, replay)
    return int(any(item["status"] == "fail" for item in checks.values()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--weights-sha256", required=True)
    parser.add_argument("--frames", type=Path)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    inputs = [args.weights, args.frames]
    if args.replay:
        inputs.extend(
            [args.replay / "predictions.jsonl", args.replay / "describe.json"]
        )
    if args.report and args.report.exists():
        try:
            if any(
                path and path.exists() and args.report.samefile(path) for path in inputs
            ):
                print("报告写入失败 · 报告路径与输入文件重复")
                return 2
        except OSError as exc:
            print("报告写入失败", reason(exc))
            return 2
    checks = {}
    # 只输出自检结果，避免将第三方适配器的调试日志写到终端。
    with open(devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        code = evaluate(args, checks)
    for key, item in checks.items():
        label = {"pass": "通过", "fail": "失败", "warn": "警告"}[item["status"]]
        print(f"{label} {key} · {item['reason']}")
    if args.report:
        try:
            args.report.write_text(
                json.dumps(
                    {"exit_code": code, "checks": checks}, ensure_ascii=False, indent=2
                )
                + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            print("报告写入失败", reason(exc))
            return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())
