# pose-adapter v1 · 给模型提供方的接入说明

RTMO-l 仅用于先跑通管线。后续整体换成同学用标注数据训练的专门模型时，只需新写一个适配器并修改配置。点位方案不同时随适配器提供版本化映射，Profile、指标、报告和 Worker 调用均保持不变。

## 运行环境与交付

使用 Python 3.13。numpy、onnxruntime、av 版本以 [引擎锁文件](../../services/analysis-engine/requirements-dev.lock) 为准，适配器不得要求其他版本。提供方交付独立可安装的 Python 包，在包内声明额外依赖（如 torch），由负责人评估后加入引擎锁文件。运行时禁止联网下载依赖或权重。

`weights_path` 必须指向单个普通文件，`weights_sha256` 是该文件完整字节的 SHA-256。适配器加载或推理失败须抛出异常，由引擎统一转为脱敏的 engine_error。禁止用空 persons 掩盖失败。仅当成功推理且无人时返回空数组。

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

`infer` 接收非空、按显示顺序排列的帧列表，单帧也装入列表。`frame_index` 为零基源帧号，`t_ms` 为相对视频起点的非负整数毫秒显示时间戳，跨批次沿用原时间轴。`rgb` 为已按显示方向解码的 C 连续 `numpy.ndarray`，形状 H×W×3 与 height、width 一致，dtype 为 uint8，通道顺序 RGB。输入只读，原帧仅供本地调用。批大小由引擎决定，适配器须接受任意长度的非空批。允许按时序保留跨批状态，但相同初态下同一帧序列的结果不得随批次切分而改变。

两个数据返回方法均使用可直接 JSON 序列化的 Python 字典（infer 返回字典列表），不得返回 NumPy 标量、数组、NaN 或无穷值。除注明可选外，字段必填。

| 对象 | 字段与约束 |
| --- | --- |
| describe 版本与身份 | `pose_adapter_version: 1`（整数）、`model_name`、`model_version`、`weights_sha256`（64 位小写十六进制）、`preprocess_version`，后四项为字符串 |
| describe 点位 | `keypoint_schema` 为方案字符串，`keypoint_names` 为按输出顺序排列的名称字符串数组。非 COCO-17 另交 `mapping_version` 字符串和 `coco17_indices`，后者按 COCO-17 顺序列 17 个零基源索引，无法对应填 null |
| describe 环境 | `runtime` 对象含字符串 `name`、`version`、`provider`、`device`、`precision`、`os`，`dependencies` 为依赖名到版本字符串的字典，`min_memory_mb` 为正整数 |
| infer 每帧 | `frame_index`、`t_ms` 原样返回，`keypoint_schema` 与 describe 一致，`persons` 为全部人员数组，无人用空数组。结果与输入等长同序 |
| persons 每人 | `person_index` 为帧内唯一非负整数，`points` 按 keypoint_names 顺序等长排列，保留原方案数据，另映射为 COCO-17 |
| persons 可选项 | `bbox` 为原图像素 [x,y,w,h]，左上角加正宽高，`person_score` 为 [0,1] 数值，`track_id` 为运行内跟踪标识字符串。无跟踪返回 null，省略的可选项按 null 处理。引擎留档，选人和计算不依赖这三项 |
| points 每点 | 仅含 x、y、confidence、missing 四个字段，组合见下表 |

| missing 布尔值 | x 和 y（原图像素） | confidence |
| --- | --- | --- |
| false | 均为有限数 | [0,1] 内的有限数 |
| true | 同为 null 或同为有限数 | null 或 [0,1] 内的有限数 |

适配器保留原始坐标、置信度和缺失标记，不输出质量标志字段，不得按分数过滤或删除点。低分与越界由引擎根据 confidence 和坐标记录。帧、人员及点对象仅使用表列字段。

COCO-17 依次为鼻、左右眼、左右耳、左右肩、左右肘、左右腕、左右髋、左右膝、左右踝，每对先人体左侧。COCO-17 的 keypoint_names 必须与下方示例逐项相同。原图左上为原点，向右、向下为正。适配器逆转缩放和补边。禁止补零、交换左右或原地平滑。版本不支持、摘要不符、漏帧、非有限值、映射非法或推理异常均返回脱敏 engine_error，不得伪装成无人。

## 离线交换与回放

负责人提供采样帧清单（JSON 数组），另附源视频 SHA-256。提供方核对源片后按清单顺序推理。以下两帧与最小示例对应。

```text
[{"frame_index":0,"t_ms":0},{"frame_index":1,"t_ms":40}]
```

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

在 services/analysis-engine 中按 [README](../../services/analysis-engine/README.md)安装引擎，再将提供方的独立包安装到同一虚拟环境。把模块名、权重路径和 SHA-256 换成本机实际值。

```sh
.venv/bin/swim-pose-check --adapter provider.pose:Adapter \
  --weights "$WEIGHTS" --weights-sha256 "$SHA256" --report check.json
```

默认生成六帧，覆盖 64×48、65×49 和 320×180。可追加 `--frames sample.npz` 或 `--replay DIR`，也可同时使用。NPZ 至少两帧，键为 uint8 的 rgb[N,H,W,3]、严格递增的整数 frame_index[N] 和非递减的整数 t_ms[N]，帧号与时间均非负。回放目录放置 describe.json 和 predictions.jsonl，须使用同一权重、同一采样序列。

工具按正式模式加载提供方代码，检查描述与摘要、单帧和多帧推理、批次切分、重置确定性、检查点恢复、严格 JSON 序列化和点位映射。仅指定 --replay 时加载验证专用回放类，逐帧比较并检查尾部。--report 可省略，指定时写入各项 pass/fail 与原因。退出码 0 表示全部通过，1 表示检查失败，2 表示参数、加载或报告写入失败。合成帧只验证接口行为，不评估识别效果。

非 COCO-17 至少映射一个源点，缺失索引用 null，非空索引禁止重复或越界。适配器负责逆变换，等比缩放加补边时，先减去水平和垂直补边，再除以缩放因子。

MOCK(AG-M13) 回放仅用于验证，不能用作正式推理提供方。

批次切分、重置确定性、检查点恢复和 JSONL 回放逐帧比较。结构、顺序、标识、缺失和 null 位置严格一致。x、y、bbox 允许绝对差 ≤ 1e-3 像素，confidence 和 person_score ≤ 1e-4。全部帧无人时「检测覆盖」为 warn，不改变退出码，请用 --frames 提供含人的真实帧再测。

## 临时官方适配器

MOCK(AG-M11) 使用 analysis_engine.adapters.rtmo:RtmoBody7Adapter，按 configs/public_pose_baseline.json 离线准备官方 Body7 的 end2end.onnx。CPUExecutionProvider 逐帧运行，输入为 BGR、FP32、640×640，等比缩放后居中补 114，不另作归一化。按实际整数缩放尺寸分别逆变换水平与垂直坐标。describe 的 model_version 为 checkpoint_id，min_memory_mb 为部署预算，不是实测峰值。切换提供方仅更换已安装的适配器、配置和相应运行清单。
