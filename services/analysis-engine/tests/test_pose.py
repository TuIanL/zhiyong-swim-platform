# MOCK(AG-M12): 仅用合成像素检查接口。
# MOCK(AG-M13): 回放与代码路径对照。
import hashlib
import json
import re
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest
from analysis_engine.pose import (
    COCO,
    coco_points,
    infer_checked,
    load_adapter,
    restore,
    validate_description,
)
from analysis_engine.replay import Replay

DOC = Path(__file__).resolve().parents[3] / "docs/contracts/pose-adapter-v1.md"
DESCRIPTION, REQUEST, RESPONSE = map(
    json.loads, re.findall(r"```json\n(.*?)\n```", DOC.read_text(), re.DOTALL)
)


class Fake:
    verification_only = True

    def __init__(self, *, weights_path):
        self.description = deepcopy(DESCRIPTION)

    def describe(self):
        return self.description

    def reset(self):
        self.index = 0

    def infer(self, frames):
        start = self.index
        self.index += len(frames)
        return deepcopy(RESPONSE[start : self.index])


@pytest.fixture
def frames():
    return [
        dict(f, rgb=np.ascontiguousarray(f["rgb"], dtype=np.uint8)) for f in REQUEST
    ]


@pytest.fixture
def config(tmp_path):
    p = tmp_path / "fixture"
    p.write_bytes(b"abc")
    return {
        "pose_adapter": __name__ + ":Fake",
        "weights_path": p,
        "weights_sha256": hashlib.sha256(b"abc").hexdigest(),
    }


def test_document_and_reset(config, frames):
    a = load_adapter(config, verification=True)
    assert infer_checked(a, frames) == RESPONSE
    restore(a, [frames[:1]])
    assert infer_checked(a, frames[1:]) == RESPONSE[1:]
    restore(a, [])
    assert infer_checked(a, frames[:1]) == RESPONSE[:1]
    assert not frames[0]["rgb"].flags.writeable


def test_mapping():
    d = dict(
        DESCRIPTION,
        keypoint_schema="custom",
        keypoint_names=["wrist"],
        mapping_version="1",
        coco17_indices=[None] * 17,
    )
    d["coco17_indices"][9] = 0
    p = {"x": 0, "y": 0, "confidence": 0.1, "missing": False}
    out = coco_points(d, {"points": [p]})
    assert out[9] == p and all(v["missing"] for i, v in enumerate(out) if i != 9)
    d["coco17_indices"][9] = 1
    with pytest.raises(ValueError):
        validate_description(d)


@pytest.mark.parametrize(
    "change",
    [
        {"pose_adapter_version": 2},
        {"keypoint_names": COCO[::-1]},
        {"weights_sha256": "invalid"},
    ],
)
def test_description(change):
    with pytest.raises(ValueError):
        validate_description(dict(DESCRIPTION, **change))


@pytest.mark.parametrize("name", ["analysis_engine.replay:Replay", __name__ + ":Fake"])
def test_production_rejects(config, name):
    with pytest.raises(ValueError, match="verification_only"):
        load_adapter(dict(config, pose_adapter=name))
    with pytest.raises(ValueError, match="weights_digest"):
        load_adapter(dict(config, weights_sha256="0" * 64), verification=True)


@pytest.mark.parametrize(
    "bad", ["short", "extra", "reverse", "duplicate", "nan", "score", "shape", "ok"]
)
def test_replay(tmp_path, frames, config, bad):
    rows = deepcopy(RESPONSE)
    if bad == "short":
        rows.pop()
    if bad == "extra":
        rows.append(rows[-1])
    if bad == "reverse":
        rows.reverse()
    if bad == "duplicate":
        rows[1] = rows[0]
    if bad == "nan":
        rows[0]["persons"][0]["points"][0]["x"] = float("nan")
    if bad == "score":
        rows[0]["persons"][0]["person_score"] = 1.2
    if bad == "shape":
        frames[0]["rgb"] = frames[0]["rgb"][:, :, ::-1]
    path = tmp_path / "predictions.jsonl"
    path.write_text("\n".join(map(json.dumps, rows)))
    (tmp_path / "describe.json").write_text(json.dumps(DESCRIPTION))
    a = Replay(weights_path=path)

    def check():
        result = [infer_checked(a, [f])[0] for f in frames]
        a.finish()
        return result

    if bad == "ok":
        assert check() == infer_checked(load_adapter(config, verification=True), frames)
        a.reset()
        assert check() == RESPONSE
    else:
        with pytest.raises(ValueError):
            check()


def test_multiple_and_inverse_transform(config, frames):
    a = load_adapter(config, verification=True)
    row = deepcopy(RESPONSE[0])
    row["persons"].append(dict(row["persons"][0], person_index=1))
    # 2×1 原图等比放到 4×4，纵向补边 1 像素。
    row["persons"][0]["points"][0].update(x=2 / 2, y=(1 - 1) / 2)
    a.infer = lambda frames: [row]
    assert infer_checked(a, frames[:1])[0]["persons"] == [
        RESPONSE[0]["persons"][0],
        dict(RESPONSE[0]["persons"][0], person_index=1),
    ]


class SinglePoint(Fake):
    def __init__(self, *, weights_path):
        super().__init__(weights_path=weights_path)
        self.description.update(
            keypoint_schema="custom",
            keypoint_names=["nose"],
            mapping_version="1",
            coco17_indices=[0] + [None] * 16,
        )

    def infer(self, frames):
        rows = super().infer(frames)
        for row in rows:
            row["keypoint_schema"] = "custom"
            for person in row["persons"]:
                person["points"] = person["points"][:1]
        return rows


def test_swap_adapter_by_config(config, frames):
    for name in ("Fake", "SinglePoint"):
        adapter = load_adapter(
            dict(config, pose_adapter=__name__ + ":" + name), verification=True
        )
        rows = infer_checked(adapter, frames)
        assert (
            coco_points(adapter.describe(), rows[0]["persons"][0])
            == RESPONSE[0]["persons"][0]["points"]
        )


def test_descriptor_must_match_file_digest(config, monkeypatch):
    monkeypatch.setitem(DESCRIPTION, "weights_sha256", "a" * 64)
    with pytest.raises(ValueError, match="model_digest"):
        load_adapter(config, verification=True)
