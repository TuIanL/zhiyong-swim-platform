"""pose-adapter v1 的提供方接口与本地一致性检查。"""

import hashlib
import importlib
import json
import math
import re
from pathlib import Path
from typing import Protocol, TypedDict

import numpy as np


class Frame(TypedDict):
    frame_index: int
    t_ms: int
    width: int
    height: int
    rgb: np.ndarray


class PoseAdapterV1(Protocol):
    def __init__(self, *, weights_path: Path) -> None: ...
    def describe(self) -> dict[str, object]: ...
    def reset(self) -> None: ...
    def infer(self, frames: list[Frame]) -> list[dict[str, object]]: ...


COCO = ["nose"] + [
    f"{side}_{part}"
    for part in ["eye", "ear", "shoulder", "elbow", "wrist", "hip", "knee", "ankle"]
    for side in ("left", "right")
]


def require(condition, message="pose_adapter_invalid"):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate_description(d):
    json.dumps(d, allow_nan=False)
    require(type(d["pose_adapter_version"]) is int and d["pose_adapter_version"] == 1)
    require(
        all(
            text(d[k])
            for k in (
                "model_name",
                "model_version",
                "preprocess_version",
                "keypoint_schema",
            )
        )
    )
    require(re.fullmatch("[0-9a-f]{64}", d["weights_sha256"]))
    env = d["runtime"]
    require(
        all(
            text(env[k])
            for k in ("name", "version", "provider", "device", "precision", "os")
        )
    )
    require(type(env["min_memory_mb"]) is int and env["min_memory_mb"] > 0)
    require(
        isinstance(env["dependencies"], dict)
        and all(text(k) and text(v) for k, v in env["dependencies"].items())
    )
    names = d["keypoint_names"]
    require(
        isinstance(names, list)
        and names
        and all(map(text, names))
        and len(set(names)) == len(names)
    )
    if d["keypoint_schema"] == "COCO-17":
        require(names == COCO)
        return list(range(17))
    indices = d["coco17_indices"]
    require(
        text(d["mapping_version"]) and isinstance(indices, list) and len(indices) == 17
    )
    mapped = [i for i in indices if i is not None]
    require(mapped and all(type(i) is int and 0 <= i < len(names) for i in mapped))
    require(len(set(mapped)) == len(mapped))
    return indices


def coco_points(description, person):
    return [
        dict(person["points"][i])
        if i is not None
        else {"x": None, "y": None, "confidence": None, "missing": True}
        for i in validate_description(description)
    ]


def load_adapter(config, *, verification=False):
    """配置仅来自本机部署方，禁止使用任务提供的模块名。"""
    path = Path(config["weights_path"])
    require(path.is_file(), "权重必须是单个普通文件")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    require(config["weights_sha256"] == digest, "weights_digest")
    module, name = config["pose_adapter"].split(":")
    cls = getattr(importlib.import_module(module), name)
    require(
        verification or not getattr(cls, "verification_only", False),
        "verification_only",
    )
    if "replay_path" in config:
        from .replay import Replay

        require(verification and cls is Replay, "verification_only")
        # 校验的是模型文件，回放文件仅提供预测和配套的原模型描述。
        path = Path(config["replay_path"])
    instance = cls(weights_path=path)
    d = instance.describe()
    validate_description(d)
    require(d["weights_sha256"] == digest, "model_digest")
    instance.reset()
    return instance


def validate_person(person, count):
    require(type(person["person_index"]) is int and person["person_index"] >= 0)
    box = person.get("bbox")
    if box is not None:
        require(
            isinstance(box, list)
            and len(box) == 4
            and all(map(number, box))
            and min(box[2:]) > 0
        )
    score = person.get("person_score")
    require(score is None or number(score) and 0 <= score <= 1)
    require(person.get("track_id") is None or text(person["track_id"]))
    require(isinstance(person["points"], list) and len(person["points"]) == count)
    require(
        set(person) <= {"person_index", "bbox", "person_score", "track_id", "points"},
        "人员字段未登记",
    )
    for point in person["points"]:
        require(set(point) == {"x", "y", "confidence", "missing"}, "关键点字段错误")
        x, y, c, missing = (point[k] for k in ("x", "y", "confidence", "missing"))
        require(type(missing) is bool)
        require((missing and x is None and y is None) or (number(x) and number(y)))
        require((missing and c is None) or (number(c) and 0 <= c <= 1))


def infer_checked(adapter, frames):
    require(isinstance(frames, list) and frames)
    d = adapter.describe()
    validate_description(d)
    ids = []
    for f in frames:
        require(
            all(
                type(f[k]) is int and f[k] >= 0
                for k in ("width", "height", "frame_index", "t_ms")
            )
        )
        identity = (f["frame_index"], f["t_ms"])
        require(not ids or identity[0] > ids[-1][0] and identity[1] >= ids[-1][1])
        ids.append(identity)
        rgb = f["rgb"]
        require(
            isinstance(rgb, np.ndarray)
            and rgb.dtype == np.uint8
            and rgb.flags.c_contiguous
        )
        require(rgb.size and rgb.shape == (f["height"], f["width"], 3))
        rgb.flags.writeable = False
    rows = adapter.infer(frames)
    require(isinstance(rows, list) and len(rows) == len(ids))
    json.dumps(rows, allow_nan=False)
    for row, identity in zip(rows, ids, strict=True):
        require(
            set(row) == {"frame_index", "t_ms", "keypoint_schema", "persons"},
            "帧字段错误",
        )
        require(type(row["frame_index"]) is int and type(row["t_ms"]) is int)
        require(
            (row["frame_index"], row["t_ms"]) == identity
            and row["keypoint_schema"] == d["keypoint_schema"],
            "输出帧号、时间戳或方案不匹配",
        )
        people = row["persons"]
        require(isinstance(people, list))
        for person in people:
            validate_person(person, len(d["keypoint_names"]))
        require(len({p["person_index"] for p in people}) == len(people))
    return rows


def restore(adapter, committed_batches):
    adapter.reset()
    for batch in committed_batches:
        infer_checked(adapter, batch)
