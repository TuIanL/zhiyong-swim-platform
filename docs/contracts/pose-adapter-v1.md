# pose-adapter v1 · 给模型提供方的接入说明

RTMO-l 仅用于先跑通管线。后续整体换成同学用标注数据训练的专门模型时，只需新写一个适配器并修改配置。点位方案不同时随适配器提供版本化映射，Profile、指标、报告和 Worker 调用均保持不变。

## Python 接口与加载

```python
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
```

由部署方在可信本机配置指定 `pose_adapter = "module:Class"`、`weights_path` 和预期 `weights_sha256`。引擎导入已安装模块，按类名取类，核验文件摘要后以关键字参数构造实例，再比对 describe 声明。权重身份只认 SHA-256，路径不进入任务、报告或日志。禁止从任务参数动态导入代码。

每次运行独占实例，允许同一运行跨批次保留时序或跟踪状态。引擎在每次运行开始和每次检查点恢复时调用 `reset()`，清空历史、跟踪及回放游标，无状态模型实现空操作。恢复时从头按原批次顺序重放到已提交位置以重建状态，丢弃重放输出，再继续推进，避免重复累计。

## 输入与返回字段

`infer` 接收非空、按显示顺序排列的帧列表，单帧也装入列表。`frame_index` 为零基源帧号，`t_ms` 为相对视频起点的非负整数毫秒显示时间戳，跨批次沿用原时间轴。`rgb` 为已按显示方向解码的 C 连续 `numpy.ndarray`，形状 H×W×3 与 height、width 一致，dtype 为 uint8，通道顺序 RGB。输入只读，原帧仅供本地调用。

两个数据返回方法均使用可直接 JSON 序列化的 Python 字典（infer 返回字典列表），不得返回 NumPy 标量、数组、NaN 或无穷值。除注明可选外，字段必填。

| 对象 | 字段与约束 |
| --- | --- |
| describe 版本与身份 | `pose_adapter_version: 1`（整数）、`model_name`、`model_version`、`weights_sha256`（64 位小写十六进制）、`preprocess_version`，后四项为字符串 |
| describe 点位 | `keypoint_schema` 为方案字符串，`keypoint_names` 为按输出顺序排列的名称字符串数组。非 COCO-17 另交 `mapping_version` 字符串和 `coco17_indices`，后者按 COCO-17 顺序列 17 个零基源索引，无法对应填 null |
| describe 环境 | `runtime` 对象含字符串 `name`、`version`、`provider`、`device`、`precision`、`os`，`dependencies` 为依赖名到版本字符串的字典，`min_memory_mb` 为正整数 |
| infer 每帧 | `frame_index`、`t_ms` 原样返回，`keypoint_schema` 与 describe 一致，`persons` 为全部人员数组，无人用空数组。结果与输入等长同序 |
| persons 每人 | `person_index` 为帧内唯一非负整数，`points` 按 keypoint_names 顺序等长排列，保留原方案数据，另映射为 COCO-17 |
| persons 可选项 | `bbox` 为原图像素 [x,y,w,h]，左上角加正宽高，`person_score` 为 [0,1] 数值，`track_id` 为运行内跟踪标识字符串。无跟踪返回 null，省略的可选项按 null 处理。引擎留档，选人和计算不依赖这三项 |
| points 每点 | `x`、`y` 为原图像素数值，`confidence` 为 [0,1] 数值，`missing` 为布尔值。无预测时 missing 为 true，坐标均为 null，无分数可填 null。有预测则保留原值和缺失标记 |

COCO-17 依次为鼻、左右眼、左右耳、左右肩、左右肘、左右腕、左右髋、左右膝、左右踝，每对先人体左侧。COCO-17 的 keypoint_names 必须与下方示例逐项相同。原图左上为原点，向右、向下为正。适配器逆转缩放和补边。低分、越界另记质量标志，禁止补零、交换左右或原地平滑。版本不支持、摘要不符、漏帧、非有限值、映射非法或推理异常均返回脱敏 engine_error，不得伪装成无人。

## 离线交换与回放

提供方可先交 UTF-8 `predictions.jsonl` 和配套 `describe.json`，后者与 describe 返回完全一致。每行是 infer 返回列表中的一个完整帧对象，无数组外壳，无人帧也占一行。双方用同一视频摘要和采样帧清单核对来源与顺序。验证工具中的文件回放适配器按请求批次逐行读取，核对帧号、时间戳、方案与字段，拒绝缺行、错序、重复和尾部多余行。回放仅验证接口和下游计算，不证明实际模型加载或推理。正式运行只允许代码推理适配器，禁止选择回放或提交回放结果。

## 最小往返示例

MOCK(AG-M12) 仅用于接口测试。样例摘要对应三个 ASCII 字节 abc。请求中的数组用 `np.ascontiguousarray(f["rgb"], dtype=np.uint8)` 还原，替换 f 的 rgb 后再调用。第一帧只检测到鼻，第二帧无人。

### describe 返回

```json
{
  "pose_adapter_version": 1,
  "model_name": "fixture",
  "model_version": "1",
  "weights_sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
  "preprocess_version": "1",
  "keypoint_schema": "COCO-17",
  "keypoint_names": [
    "nose",
    "left_eye",
    "right_eye",
    "left_ear",
    "right_ear",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle"
  ],
  "runtime": {
    "name": "fixture",
    "version": "1",
    "provider": "cpu",
    "device": "cpu",
    "precision": "fp32",
    "os": "Linux",
    "dependencies": {},
    "min_memory_mb": 1
  }
}
```

### infer 请求

```json
[
  {
    "frame_index": 0,
    "t_ms": 0,
    "width": 2,
    "height": 1,
    "rgb": [
      [
        [
          255,
          0,
          0
        ],
        [
          0,
          0,
          255
        ]
      ]
    ]
  },
  {
    "frame_index": 1,
    "t_ms": 40,
    "width": 2,
    "height": 1,
    "rgb": [
      [
        [
          255,
          0,
          0
        ],
        [
          0,
          0,
          255
        ]
      ]
    ]
  }
]
```

### infer 返回

```json
[
  {
    "frame_index": 0,
    "t_ms": 0,
    "keypoint_schema": "COCO-17",
    "persons": [
      {
        "person_index": 0,
        "bbox": [
          0,
          0,
          2,
          1
        ],
        "person_score": 0.9,
        "track_id": null,
        "points": [
          {
            "x": 1,
            "y": 0,
            "confidence": 0.9,
            "missing": false
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          },
          {
            "x": null,
            "y": null,
            "confidence": null,
            "missing": true
          }
        ]
      }
    ]
  },
  {
    "frame_index": 1,
    "t_ms": 40,
    "keypoint_schema": "COCO-17",
    "persons": []
  }
]
```

## 交付自检

在 services/analysis-engine 按 README 安装后运行 `.venv/bin/python -m pytest tests/test_pose.py -q`。正式包安装到引擎虚拟环境后，用可信本机配置替换下例中的模块名和本地权重信息。不得从任务接收加载配置。

```python
from analysis_engine.pose import load_adapter, infer_checked
def verify(config, frames):
    adapter = load_adapter(config)
    return infer_checked(adapter, frames)
```

配置示例为 `dict(pose_adapter="provider.pose:Adapter", weights_path=local_file, weights_sha256=expected_digest)`。缺失映射索引用 null，禁止重复或越界。模型坐标若由等比缩放加补边获得，分别减去水平、垂直补边再除以缩放因子。每批保持同一方案和原始帧号。

MOCK(AG-M13) 离线验证直接构造 `Replay(weights_path=Path("predictions.jsonl"))`（从 analysis_engine.replay 导入），同目录放 describe.json。对每批调用 infer_checked，最后调用 finish() 查多余行。请先核对源片 SHA-256、采样帧号和时间戳。回放不得用于正式推理。
