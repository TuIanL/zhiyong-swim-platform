# MOCK(AG-M13): 仅验证离线预测，不在分析 CLI 注册。
import json
from pathlib import Path

from .pose import require, validate_description


class Replay:
    verification_only = True

    def __init__(self, *, weights_path: Path):
        # 验证工具以 JSONL 文件替代模型输入，模型摘要来自原始描述。
        self.rows = weights_path.read_text(encoding="utf-8").splitlines()
        self.description = json.loads(
            weights_path.with_name("describe.json").read_text(encoding="utf-8")
        )
        validate_description(self.description)
        self.reset()

    def describe(self):
        return self.description

    def reset(self):
        self.position = 0
        self.previous = (-1, -1)

    def infer(self, frames):
        out = []
        for frame in frames:
            require(self.position < len(self.rows), "missing_row")
            row = json.loads(self.rows[self.position])
            i, t = row["frame_index"], row["t_ms"]
            require(
                i > self.previous[0]
                and t >= self.previous[1]
                and (i, t) == (frame["frame_index"], frame["t_ms"])
            )
            self.previous = i, t
            self.position += 1
            out.append(row)
        return out

    def finish(self):
        require(self.position == len(self.rows), "extra_rows")
