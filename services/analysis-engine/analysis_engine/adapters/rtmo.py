# MOCK(AG-M11): 正式模型交付前使用官方 Body7。
import hashlib
import platform
from pathlib import Path

import av
import numpy as np
import onnxruntime as ort

from ..pose import COCO, require

CHECKPOINT = "rtmo-l_16xb16-600e_body7-640x640-b37118ce_20231211"
SHA = "090096ca90f29163cc4f67137dcc0cd4b2ee95ea0af11764fbfda88dd2ae1140"


def geometry(w, h):
    scale = 640 / max(w, h)
    a, b = max(1, round(w * scale)), max(1, round(h * scale))
    return a, b, (640 - a) // 2, (640 - b) // 2


def inverse(x, y, w, h):
    a, b, left, top = geometry(w, h)
    return (float(x) - left) * w / a, (float(y) - top) * h / b


class RtmoBody7Adapter:
    def __init__(self, *, weights_path: Path):
        with weights_path.open("rb") as f:
            self.sha = hashlib.file_digest(f, "sha256").hexdigest()
        require(self.sha == SHA, "Body7 摘要错误")
        self.session = ort.InferenceSession(
            str(weights_path), providers=["CPUExecutionProvider"]
        )

    def reset(self):
        pass

    def describe(self):
        return {
            "pose_adapter_version": 1,
            "model_name": "RTMO-l",
            "model_version": CHECKPOINT,
            "weights_sha256": self.sha,
            "preprocess_version": "bgr-letterbox-114-v1",
            "keypoint_schema": "COCO-17",
            "keypoint_names": COCO,
            "runtime": {
                "name": "onnxruntime",
                "version": ort.__version__,
                "provider": "CPUExecutionProvider",
                "device": "cpu",
                "precision": "fp32",
                "os": platform.system(),
                "dependencies": {"numpy": np.__version__, "av": av.__version__},
                "min_memory_mb": 1024,
            },
        }

    def infer(self, frames):
        return [self.one(f) for f in frames]

    def one(self, f):
        w, h = f["width"], f["height"]
        a, b, left, top = geometry(w, h)
        image = av.VideoFrame.from_ndarray(f["rgb"], format="rgb24")
        tensor = np.full((640, 640, 3), 114, np.float32)
        tensor[top : top + b, left : left + a] = image.reformat(
            width=a, height=b, format="bgr24"
        ).to_ndarray()
        boxes, poses = self.session.run(
            ["dets", "keypoints"],
            {"input": np.ascontiguousarray(tensor.transpose(2, 0, 1)[None])},
        )
        people = []
        for box, pose in zip(boxes[0], poses[0], strict=True):
            x, y, r, s, score = box
            if not score and not box.any():
                continue
            points = []
            for u, v, c in pose:
                px, py = inverse(u, v, w, h)
                points.append(
                    {"x": px, "y": py, "confidence": float(c), "missing": False}
                )
            x, y = inverse(x, y, w, h)
            r, s = inverse(r, s, w, h)
            person = {
                "person_index": len(people),
                "points": points,
                "person_score": float(score),
                "track_id": None,
            }
            if r > x and s > y:
                person["bbox"] = [x, y, r - x, s - y]
            people.append(person)
        return {
            "frame_index": f["frame_index"],
            "t_ms": f["t_ms"],
            "keypoint_schema": "COCO-17",
            "persons": people,
        }
