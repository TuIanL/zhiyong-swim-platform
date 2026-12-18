# Design

## Context

[提案](proposal.md) 对应试点验收第 6 节第 3 条中的本地分析和报告生成部分。基线 8097170 的 [v1 契约](../../../docs/contracts/analysis-gateway-v1.md) 已有结果信封，尚无业务 Profile 和报告正文。按 ADR 0005、0006，场馆持有运行事实，Cloud 持有分派、接纳、发布与读权限。本文的接口细节为评审草案。

## Goals / Non-Goals

TuIan 维护统一分析引擎，断网可执行。杆式水上、水下同步采集，按现有分工由 Mike 的 Edge 提供拼接侧视画面。首版只分析单泳者自由泳，交付 AI 预标注、节奏、关节角度和待确认报告。接口备选见 Q3。

不训练模型，不引入旧 swim 或 SwimXYZ 的代码、结果、权重缓存或数据。遵循 [历史资产取舍](../../../docs/reference/legacy-assets.md)。不访问其他模块数据库，不改 Runtime、Cloud 业务、同步协议或 Web。

## Decisions

### 给模型提供方的接入说明

第一份交付为独立的 `docs/contracts/pose-adapter-v1.md` 和可离线运行的一致性夹具。提供方只实现两个操作，不需要了解 Worker、任务或报告。

1. `describe()` 返回接口版本、模型名与版本、实际加载权重文件 SHA-256（64 位小写十六进制）、关键点方案及顺序、预处理版本、运行库及版本、执行提供程序、设备与精度。声明所需系统、依赖和内存条件。装载前校验文件摘要，实际环境随运行留档。
2. `infer(frames)` 接收非空有序帧批次，单帧也可调用。每帧含零基源帧号、相对视频起点的显示时间戳 t_ms、width、height 和已按显示方向解码的 RGB uint8 H×W×3。片段按帧批次送入，批次间沿用原时间轴，不用采样序号推算时间。
3. 等长同序返回帧号、t_ms、方案 ID 和 persons 数组。无人返回空数组，多人全部返回，各人含帧内唯一序号和定长 points。COCO-17 依次为鼻、左右眼、左右耳、左右肩、左右肘、左右腕、左右髋、左右膝、左右踝，每对先人体左侧。其他方案须附版本化映射，无法对应的点显式缺失。
4. 点为 `{x,y,confidence,missing}`。坐标为原显示帧像素，左上原点，向右、向下为正，适配器逆转缩放和补边。非缺失坐标须有限，置信度在 [0,1]。无预测时坐标为 null，missing 为 true，置信度无输出可为 null。有预测即保留原值和缺失标志，低分与越界另作质量标志。禁止补零、交换左右、在原数组上平滑或只返回最佳人。
5. 用已知几何和时间戳夹具检查逆变换、空帧、多人、缺点、左右顺序和跨批次一致性。漏帧、非有限值、未知映射、摘要不符或推理异常终止执行并返回脱敏 engine_error，不能伪装成无人。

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

解码后按显示时间推理。按肩髋可见性、躯干位置和相邻帧连续性选单人，保留候选关联记录。遮挡或竞争目标无法区分时切断轨迹，禁止跨缺口拼周期。按 Q2 批准的定义计算，附帧或毫秒区间证据。规则按有效点比例和周期支持度生成质量诊断，记录规则版本、严重度、置信度及证据，禁止将模型分数解释为准确率。

可用核心指标齐全时 passed，局部遮挡导致部分缺失时 degraded，受影响项无值且有原因。全程无可靠目标或核心指标全不可用则 blocked，返回 quality_gate_blocked，无成功结果。超时返回 timeout。免标定固定缺项不单独触发降级。输出前校验结果 Schema、引用闭合及运行清单一致性。

### Profile 和报告数据草案

建议 profiles.json 新增 freestyle.basic@1，provenance_kind 为 engine，构建前缀 freestyle-。parameters_schema 为封闭对象，必填 stroke 常量 freestyle、view 常量 side。建议 diagnostic_review_threshold 为 0.80，低于阈值必须 needs_review，达到阈值仍允许人工复核。阈值仅用于诊断分流。登记表条目封闭，metric_keys 写入登记表，单位映射在配套契约与语义测试中逐键约束。

| 候选键（计算项待 Q2） | 单位 | 含义 |
| --- | --- | --- |
| freestyle.cycle_rate | {cycle}.min-1 | 同侧完整周期频率 |
| freestyle.left_elbow_mean、freestyle.right_elbow_mean | deg | 分侧有效帧肘角均值 |
| freestyle.left_knee_mean、freestyle.right_knee_mean | deg | 分侧有效帧膝角均值 |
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

拼接缝、反光和侧面遮挡可产生假峰与左右错配，需保留证据供复核。没有授权真值时只报告可用率、样本量及未评估原因。CI 验证逻辑及契约，现场硬件实测补充耗时。授权样例、模型文件与目标机可用性影响验收，缺项不得记为通过。

## 待负责人决定

以下全部未批准。选项改变时先修订受影响的 Delta、样例和估时。

- **Q1 包位置与隔离**。A 独立 Python 包 services/analysis-engine，独立虚拟环境、锁文件、CPU CI job，依赖 PyAV、NumPy、ONNX Runtime、jsonschema。B 独立发行的内部库由 Edge 环境安装。推荐 A，减少视频及推理依赖冲突，两者均不改变 Cloud 依赖。
- **Q2 指标口径**。A 分左右肘（肩肘腕）、膝（髋膝踝）取二维内角 0–180°，剔除缺点和零长度向量，全程有效帧均值。以同侧腕相对肩的纵向轨迹找重复峰，按显著度及最小峰距去噪，取有效周期最多的一侧，至少两个完整间隔，60000 除以间隔毫秒中位数。B 增肩、髋并按周期统计极值，用双臂交替入水事件计单次划手频率。推荐 A，易用几何夹具复核，避免单双臂倍数混淆。峰参数随规则版本登记。
- **Q3 拼接边界与声明**。A Edge 拼接后交一路视频，single_media，role 可标 stitched_side，原双机证据由 Edge 留存。B 两路由引擎拼接，按证据用 declared 或 verified，每路带 role、view_label，快照带 alignment_evidence_ref。推荐 A，符合现有分工。单文件不能声明多媒体对齐，unaligned 不推导同步。B 需重新评估工作量。
- **Q4 AG-M01**。A 保留 mock.synthetic@1 仅供测试，与业务 Profile 并存。B 分阶段下线，迁移消费者和历史夹具，删除须升主版本。推荐 A，保留回归覆盖和禁止发布约束。
- **Q5 主机与耗时**。A 有可用 GPU 时验证加速提供程序。B 纯 CPU 离线批处理。硬件待核实，推荐先保证 B。估时约为启动及解码汇总时间加视频秒数 × 每秒采样数 × 单帧推理时间。假设每帧 200 ms，60 秒视频每秒采 10 帧，仅推理约 120 秒，非实测。先在目标机预热计时，再决定是否降低采样率或排队；记录实际采样，周期证据不足则降级，禁止静默换模型。
- **Q6 调用方式（需 Mike 确认）**。A 进程内库，开销低但共享依赖。B 子进程 CLI，按运行复用进程，通过标准流传递有界命令和状态。C 本地服务，需额外运维和授权。推荐 B，隔离依赖且可监督停止。请 Mike 确认上表的运行映射、句柄交付、检查点恢复、停止证明和完成取回机制。
