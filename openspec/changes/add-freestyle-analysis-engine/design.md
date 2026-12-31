# Design

## Context

[提案](proposal.md) 对应试点验收第 6 节第 3 条中的本地分析和报告生成部分。基线 8097170 的 [v1 契约](../../../docs/contracts/analysis-gateway-v1.md) 已有结果信封，尚无业务 Profile 和报告正文。按 ADR 0005、0006，场馆持有运行事实，Cloud 持有分派、接纳、发布与读权限。本文的接口细节为评审草案。

## Goals / Non-Goals

TuIan 维护统一分析引擎，断网可执行。杆式水上、水下同步采集，按现有分工由 Mike 的 Edge 提供拼接侧视画面。首版只分析单泳者自由泳，交付 AI 预标注、节奏、关节角度和待确认报告。接口备选见 Q3。

不训练模型，不引入旧 swim 或 SwimXYZ 的代码、结果、权重缓存或数据。遵循 [历史资产取舍](../../../docs/reference/legacy-assets.md)。不访问其他模块数据库，不改 Runtime、Cloud 业务、同步协议或 Web。

## Decisions

### 给模型提供方的接入说明

第一份交付为独立的 `docs/contracts/pose-adapter-v1.md` 和离线一致性夹具。RTMO-l 仅用于先跑通管线。后续整体换成同学用标注数据训练的专门模型时，只需新写一个适配器并修改配置。点位方案不同时随适配器提供版本化映射，Profile、指标、报告和 Worker 调用均保持不变。

#### Python 接口与加载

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

推荐由部署方在可信本机配置指定 `pose_adapter = "module:Class"`、`weights_path` 和预期 `weights_sha256`。引擎导入已安装模块，按类名取类，核验文件摘要后以关键字参数构造实例，再比对 describe 声明。权重身份只认 SHA-256，路径不进入任务、报告或日志。禁止从任务参数动态导入代码。

每次运行独占实例，允许同一运行跨批次保留时序或跟踪状态。引擎在每次运行开始和每次检查点恢复时调用 `reset()`，清空历史、跟踪及回放游标，无状态模型实现空操作。恢复时从头按原批次顺序重放到已提交位置以重建状态，丢弃重放输出，再继续推进，避免重复累计。

#### 输入与返回字段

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

COCO-17 依次为鼻、左右眼、左右耳、左右肩、左右肘、左右腕、左右髋、左右膝、左右踝，每对先人体左侧。原图左上为原点，向右、向下为正。适配器逆转缩放和补边。低分、越界另记质量标志，禁止补零、交换左右或原地平滑。版本不支持、摘要不符、漏帧、非有限值、映射非法或推理异常均返回脱敏 engine_error，不得伪装成无人。

#### 离线交换与回放

提供方可先交 UTF-8 `predictions.jsonl` 和配套 `describe.json`，后者与 describe 返回完全一致。每行是 infer 返回列表中的一个完整帧对象，无数组外壳，无人帧也占一行。双方用同一视频摘要和采样帧清单核对来源与顺序。验证工具中的文件回放适配器按请求批次逐行读取，核对帧号、时间戳、方案与字段，拒绝缺行、错序、重复和尾部多余行。回放仅验证接口和下游计算，不证明实际模型加载或推理。正式运行只允许代码推理适配器，禁止选择回放或提交回放结果。

临时实现采用 [冻结配置](../../../configs/public_pose_baseline.json) 的 RTMO-l Large，官方 Body7，`rtmo-l_16xb16-600e_body7-640x640-b37118ce_20231211`，ONNX Runtime，640×640。部署前离线准备 end2end.onnx，按配置中 onnx_file_sha256 校验，不在运行时下载。原始点、置信度与缺失按运行独立存为受控产物，派生平滑轨迹若启用须另记方法、版本与参数。

### 本地执行和 ES-05 对照（传输方式见 Q6）

| 引擎侧建议操作 | 现有 Runtime 对照与责任 |
| --- | --- |
| prepare(context, resolver) | 在 step 之前绑定 analysis_task_id、analysis_run_id、attempt、不可变快照、Profile、参数和版本清单。由调用方提供授权媒体解析和产物写入能力。不能从 run_id 推测路径或授权。 |
| advance(run_id, position, stop) | 对应 adapters.py 的 Worker.step(run_id, position, *, stop)。按有界批次推进，返回同一 run_id、单调不减整数 position 和 stopped。检查点代表已持久化批次，同位置重放不重复计数。 |
| stop=true | 停止计算和写入后才返回 stopped=true，停止失败不出具证明。取消确认前已完成则沿用终态规则。 |
| collect(run_id) | 独立取回已完成的 AnalysisResult 或脱敏失败信息。WorkerCheckpoint 无结果字段，stopped 不能表示成功。运行完成通知、结果取回与本地句柄传递须和 Mike 约定。 |

当前实现名为 DeterministicWorker。AG-M04 所称 MockAnalysisWorker 由 Mike 后续替换。Runtime 负责检查点提交、任务事件连续编号与重试，接收阶段和 0–1 进度，run_started / run_finished 按运行 ID、attempt 配对。新尝试使用新 ID，旧产物隔离。本包只交付引擎侧操作和调用样例。

### 输入、计算和门禁

按本地注册的 Schema 2020-12 校验版本、venue_capture 归属声明、任务与快照 ID/revision、Profile 和参数，再通过授权引用核对媒体摘要、大小和解码元数据。未知 Profile 返回 unknown_profile，参数或绑定错误返回 validation_failed，引用不存在或未就绪分别返回 input_not_found、input_unavailable。摘要不符拒绝使用。DTO、日志及报告不得携带路径、URL、凭据、原帧或个人信息。

解码后按显示时间推理。按肩髋可见性、躯干位置和相邻帧连续性选单人，保留候选关联记录。遮挡或竞争目标无法区分时切断轨迹，不得跨目标计算。同一泳者的有效观测可跨缺口参与拟合，缺口内不插值。按 Q2 批准的定义计算，附帧或毫秒区间证据。规则按有效点比例和周期支持度生成质量诊断，记录规则版本、严重度、置信度及证据，禁止将模型分数解释为准确率。

可用核心指标齐全时 passed，局部遮挡导致部分缺失时 degraded，受影响项无值且有原因。全程无可靠目标或核心指标全不可用则 blocked，返回 quality_gate_blocked，无成功结果。超时返回 timeout。免标定固定缺项不单独触发降级。输出前校验结果 Schema、引用闭合及运行清单一致性。

### Profile 和报告数据草案

建议 profiles.json 新增 freestyle.basic@1，provenance_kind 为 engine，构建前缀 freestyle-。parameters_schema 为封闭对象，必填 stroke 常量 freestyle、view 常量 side。建议 diagnostic_review_threshold 为 0.80，低于阈值必须 needs_review，达到阈值仍允许人工复核。阈值仅用于诊断分流。登记表条目封闭，metric_keys 写入登记表，单位映射在配套契约与语义测试中逐键约束。

| 指标键（见 Q2） | 单位 | 含义 |
| --- | --- | --- |
| freestyle.cycle_rate | {cycle}.min-1 | 同侧完整周期频率 |
| freestyle.left_elbow_mean、freestyle.right_elbow_mean | deg | 分侧有效帧肘角均值，远侧可选 |
| freestyle.left_knee_mean、freestyle.right_knee_mean | deg | 分侧有效帧膝角均值，远侧可选 |
| freestyle.speed、freestyle.stroke_length | m.s-1、m | 均 unavailable，reason_code 为 uncalibrated，省略 value |

建议在 v1 下新增独立 report-data.schema.json，封闭对象，复用 v1 类型。仅新 Profile 成功时要求 report_data_ref。先写 UTF-8 JSON 产物，按实际字节取 SHA-256，再生成含 artifact_id、sha256、report_schema_version 的引用，避免循环摘要。

| report_data 必填组 | 约束 |
| --- | --- |
| contract、contract_version、report_schema_version | analysis-gateway、整数 1、与引用和清单一致的版本 |
| analysis_task_id、analysis_run_id、attempt、input、analysis_profile、version_manifest | 对齐执行上下文和结果，并保留模型及各阶段版本 |
| annotation_ref、confirmation_state | 预标注产物 ID 和 SHA-256，初始 pending_confirmation |
| quality_gate、metrics、diagnostics、evidence | 与结果一致，保留缺项原因、诊断复核状态和可解析证据 |
| review_state、publication_state | 固定初始 pending_review、unpublished |

后续 Web 依次记录人工确认的标注版本、教练复核结论与授权发布版本。改点影响计算时创建新 revision 和新任务，不改原结果或收据。诊断自动确认不代替教练复核。Mock 结果永久禁发。AG-M08 本次只补正文结构，按登记退出条件另核销。

### 占位登记草案与迁移

基线登记到 AG-M10。拟用 AG-M11（open，TuIan）跟踪正式模型尚未交付期间使用的 Body7 适配器。跟进任务为「按 pose-adapter v1 接入同学模型并验证替换」，沿用契约已有[跟进卡](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde)。新模型通过一致性夹具、授权样例回归和版本核验并切换后，清理活动标记及过期样例，登记保留测试路径并改 replaced。公开默认选型记录保持不变。

Apply 先复核编号和登记再写活动标记。占位的是供应实现，真实权重推理记录 engine 及实际摘要，报告须标明临时基线和 AG-M11。合成替身仅用于隔离测试，禁止作为正式结果。先升级消费者登记表和样例，再启用新 Profile。回退时停止新分派，保留已有版本和报告读取能力。

## Risks / Trade-offs

引擎不能确认缺口两侧是同一人，画面中先后出现不同泳者时需人工复核。

拼接画面的识别效果由后续专门模型解决，本次 RTMO 仅跑通管线，不做真实样例识别效果探针，也不增加水下单路兜底任务。没有授权真值时只报告可用率、样本量及未评估原因。CI 不下载权重，仓库不提交权重，使用按任务 1.3 登记的假适配器跑全链路，真实 RTMO 推理仅在本机或目标机运行并留档，不作为 CI 必过项。授权样例、模型文件与目标机可用性影响验收，缺项不得记为通过。

## 决定签认（2026-12-18）

TuIan 批准以下方案，下节保留备选讨论，执行以本节为准。

- Q1=A。独立 Python 包 services/analysis-engine、虚拟环境、锁文件和 CPU CI，不引入 Cloud 依赖变更。
- Q2 沿用左右肘膝二维内角与同侧完整周期的含义。计算方法由下文 2026-12-26 修订取代。
- Q3=A。Edge 拼接后交单路视频，media_alignment.status 为 single_media，role 可为 stitched_side，不加水下单路兜底。
- Q4=A。mock.synthetic@1 仅供测试，与 freestyle.basic@1 并存。
- Q5=B。纯 CPU 离线运行，本次不做 GPU。
- Q6=B。每次运行一个 CLI 子进程，读取上下文 JSON 文件，在调用方指定的运行目录写检查点、进度和结果或脱敏错误文件。收到 SIGTERM 后停止计算与写入，以约定退出码证明停止。Q6 待 Mike 确认运行映射、检查点恢复、停止证明与结果取回。

## Q2 修订（2026-12-26）

**选人**。TuIan 于 12-26 决定以 torso-v3 取代 12-21「歧义不加去重」决定。保留既有打分、跳变与切段规则。仅当前两名分差不超过 0.12 时，以第一名为基准，剔除中心距离严格小于其躯干长 0.3 倍的候选，再判分差。trajectory 保留原候选和 merged_person_indices。只用第一名的点，不融合。空间邻近无法证明身份，近距离交叉仍有误合并风险。

**朝向**。direction-v1 要求俯卧、未水平镜像。肩中点在髋中点左边为朝左，在右边为朝右，等横坐标不投票。两向各至少 20 帧且各占全部选中帧至少 20% 时 near 为 both。左肘膝只算朝左帧，右肘膝只算朝右帧，四项与频率均为核心。visibility 取两向对应侧肩肘腕髋膝踝有效比例的较小值。direction_changed 为 minor、needs_review，关联四角度和分方向连续时段，confidence 取少数方向占选中帧比例。其余按多数方向定近侧，两侧角度均取全程有效帧均值，仅近侧肘膝与频率为核心。零选中或未达往返条件的平票记 null，沿用 side_uncertain 与双侧保守门禁。肘用肩肘腕、膝用髋膝踝，剔除缺点及零向量。

**完整周期**。旧版在单腕轨迹上把周期内二次起伏当作新峰，短片段可留下近两倍的假频率并通过门禁。wrist-v3 以左右腕各相对同侧肩的纵向位移除以肩髋中点间距，再左减右。任一腕肩缺失或躯干无效则跳过。按实际 t_ms 从首个有效点起，8 秒半开窗、4 秒步长，每窗至少 20 点且首尾跨度至少为 8 秒与总跨度较小者的 60%。逐窗用常数、正弦、余弦最小二乘拟合 15–75 次/分（步长 0.5），将各窗解释平方和之和除以各窗离均差平方和之和。

总有效帧 N 至少 40，主峰不得在边界，解释方差须达到 max(0.3, 20/N)，且至少为最强远端次峰的两倍。远端指与主峰相差超过 max(0.1 Hz, 主峰频率 × 15%)。通过后在主峰的 [80%, 120%) 按 0.25 次/分逐窗细搜，引用各窗实际首尾观测。频率取各窗的中位数，泳者明显减速或加速时，会与全程平均频率（总周期数除以总时间）有差别。失败返回 insufficient_cycles，证据回退选中段或全采样范围，不用单腕兜底。cycle_support 置信度为限制在 [0,1] 内的主峰解释方差，低于 0.8 待复核。阈值依据同一批 13 条样例确定，没有独立验证集，不能据此推断新场馆精度。

## 待负责人决定

以下全部未批准。选项改变时先修订受影响的 Delta、样例和估时。

- **Q1 包位置与隔离**。A 独立 Python 包 services/analysis-engine，独立虚拟环境、锁文件、CPU CI job，依赖 PyAV、NumPy、ONNX Runtime、jsonschema。B 独立发行的内部库由 Edge 环境安装。推荐 A，减少视频及推理依赖冲突，两者均不改变 Cloud 依赖。
- **Q3 拼接边界与声明**。A Edge 拼接后交一路视频，single_media，role 可标 stitched_side，原双机证据由 Edge 留存。B 两路由引擎拼接，按证据用 declared 或 verified，每路带 role、view_label，快照带 alignment_evidence_ref。推荐 A，符合现有分工。单文件不能声明多媒体对齐，unaligned 不推导同步。B 需重新评估工作量。
- **Q4 AG-M01**。A 保留 mock.synthetic@1 仅供测试，与业务 Profile 并存。B 分阶段下线，迁移消费者和历史夹具，删除须升主版本。推荐 A，保留回归覆盖和禁止发布约束。
- **Q5 主机与耗时**。A 有可用 GPU 时验证加速提供程序。B 纯 CPU 离线批处理。硬件待核实，推荐先保证 B。估时约为启动及解码汇总时间加视频秒数 × 每秒采样数 × 单帧推理时间。假设每帧 200 ms，60 秒视频每秒采 10 帧，仅推理约 120 秒，非实测。先在目标机预热计时，再决定是否降低采样率或排队；记录实际采样，周期证据不足则降级，禁止静默换模型。
- **Q6 调用方式（需 Mike 确认）**。A 进程内库，开销低但共享依赖。B 子进程 CLI，每运行启动一个进程，读取上下文 JSON，在指定运行目录写检查点、进度和结果或脱敏错误，收到 SIGTERM 并停止计算和写入后以约定退出码退出。C 本地服务，需额外运维和授权。推荐 B，隔离依赖且可监督停止。请 Mike 确认上表的运行映射、句柄交付、检查点恢复、停止证明和完成取回机制。
