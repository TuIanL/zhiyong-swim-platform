# MOCK(AG-M12): 仅在测试目录提供协议自检的合规与失败样例。
# MOCK(AG-M13): 文件回放对照。
import copy
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from analysis_engine.conformance import check_adapter, frames_from, main
from analysis_engine.pose import validate_person
from tests.test_pose import DESCRIPTION, REQUEST, RESPONSE, Fake, SinglePoint


class Compliant:
    """模拟可安装提供方的协议，用任意帧序列验证命令加载路径。"""

    def __init__(self, *, weights_path):
        self.description = copy.deepcopy(DESCRIPTION)
        self.description["weights_sha256"] = hashlib.sha256(
            weights_path.read_bytes()
        ).hexdigest()
        self.position = 0

    def describe(self):
        return self.description

    def reset(self):
        self.position = 0

    def infer(self, frames):
        rows = []
        for f in frames:
            row = copy.deepcopy(RESPONSE[0])
            row.update(frame_index=f["frame_index"], t_ms=f["t_ms"])
            row["persons"][0]["track_id"] = str(self.position)
            self.position += 1
            rows.append(row)
        return rows


class Nan(Compliant):
    def infer(self, frames):
        rows = super().infer(frames)
        rows[0]["persons"][0]["points"][0]["x"] = float("nan")
        return rows


class NoReset(Compliant):
    def reset(self):
        pass


class Shift(Compliant):
    def infer(self, frames):
        rows = super().infer(frames)
        rows[0]["frame_index"] += 1
        return rows


class Split(Compliant):
    def infer(self, frames):
        rows = super().infer(frames)
        rows[0]["persons"][0]["track_id"] = str(len(frames))
        return rows


class Broken(Compliant):
    def infer(self, frames):
        print("secret debug text")
        raise RuntimeError("推理失败 /private/user/input.npz token=abc")


@pytest.fixture
def args(tmp_path):
    path = tmp_path / "fixture"
    path.write_bytes(b"abc")
    return [
        "--adapter",
        __name__ + ":Compliant",
        "--weights",
        str(path),
        "--weights-sha256",
        DESCRIPTION["weights_sha256"],
        "--report",
        str(tmp_path / "check.json"),
    ]


def report(tmp_path):
    return json.loads((tmp_path / "check.json").read_text())


@pytest.mark.parametrize("cls", [Fake, SinglePoint])
def test_reference(cls, tmp_path):
    adapter = cls(weights_path=tmp_path)
    checks = {}
    frames = [dict(f, rgb=np.array(f["rgb"], dtype=np.uint8)) for f in REQUEST]
    check_adapter(adapter, frames, checks)
    assert len(checks) == 7 and all(x["status"] == "pass" for x in checks.values())


def test_defaults(args, tmp_path):
    frames = frames_from(None)
    assert {(f["width"], f["height"]) for f in frames} == {
        (64, 48),
        (65, 49),
        (320, 180),
    }
    assert len(frames) == 6
    assert main(args) == 0
    checks = report(tmp_path)["checks"]
    assert len(checks) == 9 and all(
        x["status"] == "pass" and x["reason"] for x in checks.values()
    )


@pytest.mark.parametrize(
    ("cls", "stage"),
    [
        ("Nan", "多帧批"),
        ("NoReset", "重置确定性"),
        ("Shift", "单帧批"),
        ("Split", "批次切分"),
        ("Broken", "多帧批"),
    ],
)
def test_failure(args, tmp_path, cls, stage, capsys):
    args[1] = __name__ + ":" + cls
    assert main(args) == 1
    item = report(tmp_path)["checks"][stage]
    assert item["status"] == "fail" and "Error" in item["reason"]
    if cls == "Broken":
        output = capsys.readouterr().out + item["reason"]
        assert "RuntimeError: 推理失败" in output
        assert (
            "/private" not in output
            and "abc" not in output
            and "secret debug" not in output
        )


@pytest.mark.parametrize("issue", ["digest", "verification", "directory", "frames"])
def test_loading_error(args, tmp_path, issue):
    if issue == "digest":
        args[5] = "0" * 64
    if issue == "verification":
        args[1] = "tests.test_pose:Fake"
    if issue == "directory":
        args[3] = str(tmp_path)
    if issue == "frames":
        np.savez(
            tmp_path / "bad.npz",
            rgb=np.zeros((2, 4, 4, 3)),
            frame_index=[1, 0],
            t_ms=[0, 40],
        )
        args.extend(["--frames", str(tmp_path / "bad.npz")])
    assert main(args) == 2
    assert report(tmp_path)["exit_code"] == 2


@pytest.mark.parametrize("case", ["ok", "trailing", "changed", "digest"])
def test_npz_replay(args, tmp_path, case):
    path = tmp_path / "frames.npz"
    np.savez(
        path,
        rgb=np.zeros((3, 9, 11, 3), dtype=np.uint8),
        frame_index=[3, 5, 9],
        t_ms=[20, 50, 90],
    )
    frames = frames_from(path)
    assert [f["frame_index"] for f in frames] == [3, 5, 9]
    provider = Compliant(weights_path=Path(args[3]))
    rows = provider.infer(frames)
    if case == "trailing":
        rows.append(rows[-1])
    if case == "changed":
        rows[-1]["persons"] = []
    if case == "digest":
        provider.description["weights_sha256"] = "0" * 64
    (tmp_path / "predictions.jsonl").write_text("\n".join(map(json.dumps, rows)))
    (tmp_path / "describe.json").write_text(json.dumps(provider.describe()))
    assert main(args + ["--frames", str(path), "--replay", str(tmp_path)]) == {
        "ok": 0,
        "digest": 2,
    }.get(case, 1)
    if case != "digest":
        assert report(tmp_path)["checks"]["JSONL 回放"]["status"] == (
            "pass" if case == "ok" else "fail"
        )


@pytest.mark.parametrize(
    ("x", "y", "c", "missing", "valid"),
    [
        (0, 1, 0, False, True),
        (None, None, None, True, True),
        (0, 1, None, True, True),
        (None, None, 0.1, True, True),
        (None, 1, 0.1, True, False),
        (0, 1, None, False, False),
        (0, 1, 1.1, True, False),
        (0, 1, 0.1, True, True),
    ],
)
def test_points(x, y, c, missing, valid):
    person = {
        "person_index": 0,
        "points": [{"x": x, "y": y, "confidence": c, "missing": missing}],
    }
    if valid:
        validate_person(person, 1)
        person["points"][0]["quality_flags"] = []
    with pytest.raises(ValueError):
        validate_person(person, 1)


def test_report_cannot_replace_input(args):
    args[-1] = args[3]
    assert main(args) == 2
    assert Path(args[3]).read_bytes() == b"abc"


def test_tolerance():
    from analysis_engine.conformance import equivalent

    for key, limit in zip(
        ["x", "y", "confidence", "person_score"], [0.001, 0.001, 0.0001, 0.0001]
    ):
        assert equivalent({key: 0}, {key: 1e-6})
        assert not equivalent({key: 0}, {key: limit * 2})
    assert not equivalent({"missing": True}, {"missing": False})
    assert not equivalent({"bbox": None}, {"bbox": [0, 0, 1, 1]})


def test_empty_warning(args, tmp_path, monkeypatch):
    monkeypatch.setattr(
        Compliant,
        "infer",
        lambda self, frames: [
            {
                "frame_index": f["frame_index"],
                "t_ms": f["t_ms"],
                "persons": [],
                "keypoint_schema": "COCO-17",
            }
            for f in frames
        ],
    )
    assert main(args) == 0
    assert report(tmp_path)["checks"]["检测覆盖"]["status"] == "warn"
