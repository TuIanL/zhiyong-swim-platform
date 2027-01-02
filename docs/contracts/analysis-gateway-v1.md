# AnalysisGateway v1 统一分析契约

Venue Capture 与 Personal Upload 经各自的来源适配器提交同一种分析任务，读取同一套事件和结果。唯一数据形状定义是 [JSON Schema 2020-12](analysis-gateway/v1/)。消费者可据此生成模型，或校验手写模型与 [有效样例](analysis-gateway/v1/examples/valid/) 和 [无效样例](analysis-gateway/v1/examples/invalid/)。加载 Schema 时按各文件的 `$id` 在本地注册并解析 `$ref`，启用 UUID 与 date-time 格式校验。Schema ID 用于标识资源。

## 逻辑操作

| 操作 | 输入 | 输出与规则 |
| --- | --- | --- |
| `submit` | [AnalysisSubmitRequest](analysis-gateway/v1/submit-request.schema.json) | [AnalysisTask](analysis-gateway/v1/task.schema.json)。同一调用方同键同参重放返回原任务，同键异参返回 `idempotency_conflict`。输入引用不存在或媒体未就绪时分别返回 `input_not_found`、`input_unavailable` |
| `get_task` | `analysis_task_id` | 当前任务及可用的 `latest_run` 摘要 |
| `list_events` | `analysis_task_id`、`after_sequence` | [AnalysisEvent](analysis-gateway/v1/event.schema.json) 列表；从序号 1 开始，传 0 从头读取，只返回游标之后的事件 |
| `cancel` | `analysis_task_id`、脱敏的 `reason` | 当前任务。运行中提交取消请求，执行方确认停止后进入 `cancelled`。确认前若已成功则保留 `succeeded`，对终态重复取消幂等返回原状态 |
| `get_result` | `analysis_task_id` | 返回成功任务的 `latest_run` 对应的 [AnalysisResult](analysis-gateway/v1/result.schema.json)。其余状态返回 `result_not_available` |

`rerun_of_task_id` 可选。重跑使用新幂等键、新任务 ID；旧任务、运行与结果保留且可继续查询。新任务与旧任务各自保留运行及结果的版本清单。

## 输入与 Profile

[AnalysisInputSnapshot](analysis-gateway/v1/input-snapshot.schema.json) 由 `(input_id, input_revision)` 唯一标识。修改任何内容须生成新 revision。同键收到不同内容时提供者拒绝写入并保留原快照。

- `venue_capture` 必须有 Tenant、Site、Session、EdgeNode、Device、Capture ID。提供者验证资源的实际归属。
- `personal_upload` 必须有不透明 `owner_ref`、`upload_ref`，可含 `workspace_ref`。媒体禁止使用 `edge_local_file`。个人来源的 `extensions` 禁止在任意层级携带 `site_id`、`session_id`、`edge_node_id`、`device_id` 键，包括数组中的对象。个人归属与授权待 PU-5 审批。 `MOCK(AG-M02)`
- 媒体按引用 ID、SHA-256、类型与媒体元数据交付。单媒体用 `single_media`；多段媒体用 `unaligned`、`declared` 或 `verified`。后两者需要每段的 `role`、非空 `view_label` 与快照的 `alignment_evidence_ref`。多视频本身无同步保证；`unaligned` 只能按单路分析，依赖跨媒体同步的指标标为 `blocked`。
- `subject_refs` 为可选的不透明对象引用。 `MOCK(AG-M09)`

快照中每项媒体的 `media.width`、`media.height` 是应用显示矩阵（rotation 元数据）后的显示宽高。无旋转时等于编码宽高，旋转 ±90° 时宽高互换。本段补充 v1 原先未定义的口径，JSON Schema 和样例不变。Mike 已于评审中认可，Edge 侧实现与兼容待 ES-05 / 1.4b 确认。快照与显示尺寸不一致时，即使恰好宽高对调，引擎也在推理前返回 `validation_failed`，不报 `engine_error`，不猜测或自动纠正。若需过渡期兼容，由 Mike 决定后另开任务。

Edge 可用以下命令探测首路视频。不同 FFmpeg 版本的旋转信息位置可能不同，优先读 `side_data_list[].rotation`，再查 `tags.rotate`，均缺省时按 0° 处理。旋转 ±90° 或 ±270° 时交换流的 width 和 height，0° 或 180° 时保持原值。

```sh
ffprobe -v error -select_streams v:0 -show_entries stream=width,height:stream_side_data=rotation:stream_tags=rotate -of json "$VIDEO"
```

提交引用 [Profile 登记表](analysis-gateway/v1/profiles.json) 的 `(profile_id, profile_version)`，由登记项决定 Pipeline 选择、`parameters_schema`、指标键、来源及诊断复核阈值。结构校验后须查登记表，未知 Profile 返回 `unknown_profile`，参数不符返回 `validation_failed`。v1 登记合成测试 Profile `mock.synthetic@1`，参数对象为空，只允许登记的 `mock.*` 指标键及 `mock` 来源。 `MOCK(AG-M01)`

## 任务、运行与事件

```text
accepted ──> queued ──> running ──> succeeded
    │           │          │
    └───────────┴──────────┴───────> failed | cancelled
```

禁止回退或改变终态；非法迁移返回 `invalid_state_transition`。任务和运行只有在 `failed` 时才须附 `error`。其他状态（含 `cancelled`）禁止带 `error`。取消原因通过 `cancel` 的 `reason` 提交。每次运行携带完整 `VersionManifest`。

`accepted` 或 `queued` 的 `latest_run` 缺省或为 `null`。`succeeded` 必须带 `latest_run` 对象，且其状态为 `succeeded`。`failed` 仅在任何运行开始前失败时可省略 `latest_run` 或设为 `null`，例如任务因输入未就绪而被拒。开始运行后失败须返回状态为 `failed` 的最近运行。取消任务携带最近运行对象时，其状态须为 `cancelled`。

`state_changed` 的 `state` 记录任务状态，`progress` 记录阶段和 0–1 进度。每任务的 `sequence` 连续递增，重放同序号的内容一致。消费者发现缺口须重新拉取，等待缺失事件后才推进本地状态。

Q6 恢复约定待 Mike 确认（1.4b）。已有通过复验的成功结果时，取消请求不会覆盖它，进程退出码为 0，Edge 恢复时应先校验并导入该成功结果。

### 重试与运行关联

同一任务的第一次执行使用 `attempt = 1`。上一次运行结束后如需重试，执行方分配新的 `analysis_run_id`，并把 `attempt` 加 1。旧尝试的事件保留在原任务的序列中。

`run_started` 与 `run_finished` 的 `payload` 均含 `analysis_run_id` 与 `attempt`。`run_finished.payload.state` 为该运行的终态 `succeeded`、`failed` 或 `cancelled`。该结束事件须与同任务中先前开始的同一运行配对，运行 ID 和尝试号一致。

消费者用事件中的 `analysis_run_id` 关联运行记录，收到运行事件后用 `get_task` 返回的 `latest_run` 刷新任务。摘要须匹配最近一次结束的运行，或较晚开始且仍在执行的运行。`get_result` 只返回成功任务的 `latest_run` 对应结果。结果通过 `analysis_task_id` 关联任务，其 `VersionManifest` 应与该运行一致。

## 结果信封与版本清单

| 字段 | 约束 |
| --- | --- |
| `quality_gate` | `passed`、`degraded` 或 `blocked`，附检查项。阻断时任务失败并返回 `quality_gate_blocked`，不得返回成功结果。降级允许成功，受影响指标标为 `unavailable` 或 `blocked` |
| `metrics` | `metric_key` 由 Profile 登记，使用命名空间。 `available` 必须带 `value`。 `unavailable` 或 `blocked` 必须带 `reason_code`，禁止带值。 `unit` 采用下述 UCUM 风格写法 |
| `diagnostics` | 分开记录 `severity`、`confidence`、规则版本和 `review_state`。低于 Profile 阈值的诊断须以 `needs_review` 保留 |
| `evidence` | 使用媒体 ID、帧时间、时间范围或带 SHA-256 的产物 ID。时间范围使用毫秒；结束时间不得早于开始时间 |
| `report_data_ref` | 可选，含产物 ID、SHA-256 和报告 Schema 版本。自由泳正文见下文。Web 渲染，Cloud 管理发布。 |

### 指标单位

`metrics[].unit` 使用区分大小写的 UCUM 风格代码，最多 64 个字符。单位符号使用字母，因子用 `.` 连乘，可以带整数指数。除法用负指数表示，例如 `m.s-1`。支持形如 `{stroke}` 或 `{frame}` 的花括号注释，也支持单独的百分号 `%` 和无量纲 `1`。禁止斜杠、冒号和空白。

| 指标类型 | 单位写法 |
| --- | --- |
| 速度 | `m.s-1` |
| 划频 | `{stroke}.min-1` |
| 时间 | `s` 或 `ms` |
| 百分比 | `%` |
| 角度 | `deg` |
| 计数 | `1` 或 `{stroke}` |

自由泳指标与单位见下文「自由泳登记补充」。

[VersionManifest](analysis-gateway/v1/common.schema.json) 是每个运行和结果的必填项，包括 Pipeline ID 和版本、模型列表及 SHA-256、姿态和指标 Schema 版本、诊断规则版本、报告 Schema 版本、`engine_build` 和 `provenance.kind`。Schema 允许未启用的姿态、诊断、报告版本使用 `null`；字段仍须保留。Mock Profile 必须登记 `engine_build_prefix`，`provenance.kind = mock` 的运行和结果必须采用相应前缀。合成 Profile 的前缀为 `mock-`，与真实引擎的前缀区分。 `MOCK(AG-M01)`

结构校验之后还须核对事件连续性与状态迁移、重跑引用、Profile 来源与构建前缀、已登记指标键、诊断复核阈值，以及 `time_range` 的 `end_ms >= start_ms`。根 pytest 用有效夹具及内存反例验证这些语义。

## 结果接纳

`submit_result` 是场馆执行方上行候选结果的唯一逻辑操作。它与传输绑定无关。Cloud 仅接纳分派记录中固定的执行节点提交的结果，禁止通用回调、Webhook、匿名和 User 会话写入。Cloud 在实施该操作前禁止暴露分析结果写入路由。规则见 [结果接纳规格](../../openspec/specs/analysis-result-ingest/spec.md)。

### 执行身份与提交绑定

场馆执行方经 TLS 使用现有 `EdgeCredential` Bearer 凭据。Cloud 检查到期时间、撤销状态、当前凭据代次和节点启用状态，以凭据绑定的 Tenant、Site、EdgeNode 核对 Cloud 分派记录。

[提交 Schema](analysis-gateway/v1/result-submission.schema.json) 要求 `analysis_task_id`、`analysis_run_id`、`attempt`、`input_id`、`input_revision`、`analysis_profile`、`result_digest` 和完整 `AnalysisResult`。Cloud 以自己的分派记录为准，逐项校验声明、结果中的绑定信息及必填的 `VersionManifest`。摘要为规范化 `AnalysisResult` 的 SHA-256，表示为 64 位小写十六进制字符。

### 判定顺序与接纳结果

Cloud 按编号依次判定。命中返回条件时立即返回，后续步骤不再评估。同一编号下的规则属于同一步。

| 步骤 | 返回条件 | 响应 | 持久化影响 |
| --- | --- | --- | --- |
| 1 | 缺少有效 Edge 凭据，包括 User 会话、凭据过期、撤销、代次过旧或节点停用 | 401 `edge_unauthorized` | 无 |
| 2 | 任务不存在，或超出凭据绑定的 Tenant / Site | 404，隐藏任务存在性 | 无 |
| 3 | 任务在凭据范围内，分派给其他节点 | 403 `executor_mismatch` | 无 |
| 4 | 提交或结果不符合 Schema，包括缺少 `VersionManifest` | 422 `validation_failed` | 无 |
| 4 | 提交 Mock 结果且 Cloud 未显式开启测试配置 | 422 `mock_result_rejected` | 无 |
| 4 | 输入来源为 `personal_upload` | 422 `source_not_ingestible` | 无 |
| 5 | 输入 revision 与分派固定值不同 | 409 `input_revision_mismatch` | 无 |
| 5 | Profile 与分派固定值不同 | 409 `profile_mismatch` | 无 |
| 6 | 该运行已有已接纳结果，执行方、绑定和摘要一致 | 200，返回原收据，包括运行与任务已为 `succeeded` 的情况 | 无新写入 |
| 6 | 该运行已有已接纳结果，提交摘要与原摘要不同 | 409 `result_conflict` | 保留原结果 |
| 7 | 该运行尚无已接纳结果，且任务已 `cancelled` 或 `failed` | 409 `invalid_state_transition`，包括同时满足过期运行条件的情况 | 无 |
| 8 | 该运行尚无已接纳结果，且它并非本任务的最新运行或已不处于 `running` | 409 `stale_run` | 原结果和任务状态保持原状 |
| 9 | 首次接纳，前八步均未返回 | 保存结果与收据 | 原子写入结果、收据与审计记录，运行和任务推进到 `succeeded` |

已接纳结果不可改写，重新分析须创建新任务。[收据](analysis-gateway/v1/result-receipt.schema.json) 是独立的 AnalysisGateway v1 顶层文档，必须携带 `contract: "analysis-gateway"` 与整数 `contract_version: 1`。

[登记表](analysis-gateway/v1/profiles.json) 为结果接纳新增的八个错误码表示逻辑拒绝结果。AG-M05 定义对应的传输错误信封及兼容策略。[通用错误 Schema](analysis-gateway/v1/common.schema.json) 继续使用既有错误枚举。

### 复核、Mock 与来源

- v1 收据的 `review_state` 固定为 `pending_review`。发布由独立授权的教练复核等操作完成。结果接纳保留既有读取权限，禁止生成公开链接或派生媒体。
- `provenance.kind = mock` 或使用 `mock.synthetic` Profile 的结果只在 Cloud 显式开启测试配置时接纳，须保留 Mock 标识且永久禁止发布。
- 个人工作台保留本地结果，上行边界由 AG-M02 / PU-5 定稿。

AG-M05 负责 HTTP 绑定、Cloud 持久化与授权实现，并以鉴权矩阵测试替换路由守卫。AG-M06 负责分析任务下发与结果上行的同步扩展。两者均须满足结果接纳规格。

## 错误与兼容

独立错误文档使用 [通用 Schema](analysis-gateway/v1/common.schema.json)；任务或运行内嵌同形错误字段 `code`、`message`、`retryable`，可附 `details.extensions`。全部错误码见 [v1 登记表](analysis-gateway/v1/profiles.json)。

| 场景 | 错误码 |
| --- | --- |
| 结构或参数错误 | `validation_failed` |
| 缺少 `contract` 或版本不支持 | `unsupported_contract_version` |
| 来源、Profile 未登记 | `unknown_source_kind`、`unknown_profile` |
| 输入引用不可用 | `input_not_found`、`input_unavailable`（后者可重试） |
| 重复提交冲突、状态迁移非法、结果尚不可读 | `idempotency_conflict`、`invalid_state_transition`、`result_not_available` |
| 质量阻断、引擎失败、超时、取消 | `quality_gate_blocked`、`engine_error`、`timeout`、`cancelled` |

所有顶层契约文档须携带 `contract: "analysis-gateway"` 及整数 `contract_version: 1`。核心对象拒绝未知字段，扩展仅通过命名空间 `extensions`（例如 `zhiyong.venue`）或登记的 Profile 参数。调用方可忽略无法识别的扩展，核心语义保持不变。

同一主版本允许新增可选字段及开放登记项。发送新字段或登记值前应确认消费者已更新到支持该字段的 Schema 或登记表。删除、改名或改变语义须升主版本并声明兼容窗口和迁移。遇到未知来源、Profile 或不支持的版本须返回对应错误。新增业务 Profile 通过登记与样例交付，沿用核心必填字段。所有变更走根级 OpenSpec 与当前契约测试。

## 安全、权威与消费者

DTO 仅传可授权的资源引用与必要元数据，禁止本地路径、URL、对象键、凭据、姓名、人脸图像、原始帧和其他个人信息。这一限制同样适用于错误消息、扩展和 Profile 参数。Schema 对指标字符串值、错误消息及任意深度的扩展对象键名与字符串值应用同一文本规则，拒绝含 `://` 的文本及常见的本地绝对路径，包括嵌在文本中的 POSIX 路径、Windows 盘符路径和 UNC 路径。提供者仍须校验授权与脱敏。鉴权由传输层身份决定。

Cloud 持有分析任务分派和结果接纳、发布版本与读权限的权威，执行方持有运行事实。任务下发及结果上行使用独立 Edge HTTP 绑定，M4 v1 事件白名单保持不变。结果接纳服务身份遵循[结果接纳规格](../../openspec/specs/analysis-result-ingest/spec.md)。HTTP 绑定、持久化及路由由 Cloud 实施 Change 定义。 `MOCK(AG-M05)` `MOCK(AG-M06)` [云边同步 v1 权威表](../architecture/cloud-edge-sync-v1.md#authority)

| 消费者 | 契约接入点 |
| --- | --- |
| Edge Runtime ES-05 | 场馆来源快照、任务规格、运行与进度、错误和结果信封。MockAnalysisWorker 替换计划为 `MOCK(AG-M04)` |
| Personal Workbench PU-2 | 个人来源快照、提交、查询、事件与取消。MockAnalysisGateway 替换计划为 `MOCK(AG-M03)` |
| Personal Workbench PU-3 | 指标可用性、证据、诊断复核、结果来源标识和重跑历史 |
| Personal Workbench PU-4 | 接入真实提供者时复用同一契约 |

## Mock 与占位

以 [placeholders.json](analysis-gateway/v1/placeholders.json) 为唯一权威登记表，按 [登记说明](analysis-gateway/v1/placeholders.md) 管理。代码、配置、文档和界面文案中的 Mock、占位都使用同一登记 ID。Python 使用 `# MOCK(AG-Mnn): 原因`，Markdown 使用 `MOCK(AG-Mnn)`，JS/TS 使用 `// MOCK(AG-Mnn): 原因`。无法写注释的 JSON 配置和样例填写登记项的 `example_files`。

新增前先登记内容、原因、替换目标、退出条件、归属及跟进任务，再落地标记。达到退出条件时清理活动标记及过期样例路径，更新为 `replaced`。保留测试夹具时，须在相应条目的 `retained_test_paths` 中登记含 `tests/` 独立路径段的仓库相对目录前缀。只有登记的测试目录、OpenSpec Change 历史和登记说明可以保留已替换条目的标记。取消的条目更新为 `dropped`。根 pytest 检查未登记标记、开放条目跟进信息、已替换标记残留及样例路径。扫描覆盖仓库文本文件，排除 Git 元数据、依赖目录、虚拟环境、二进制及 Git 忽略的根 `var/` 本地运行数据。Edge 与 Workbench 使用同一标记与登记表。

界面或报告展示 `provenance.kind = mock` 的结果须标出“Mock / 非真实分析”及对应登记 ID。里程碑评审和归档时核对开放条目数量及负责人。 [Notion 跟进卡](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde)

## 自由泳登记补充

当前登记以 profiles.json 为准。mock.synthetic@1 仅供测试。freestyle.basic@1 要求封闭参数 `{"stroke":"freestyle","view":"side"}`，来源 engine，构建前缀 freestyle-，诊断置信度低于 0.80 须 needs_review。等于或超过阈值也不代替人工确认、教练复核和发布授权。

| 指标键 | 单位 | 口径 |
| --- | --- | --- |
| freestyle.cycle_rate | {cycle}.min-1 | 双腕相对肩的高度差拟合所得完整周期频率，取各窗中位数 |
| freestyle.left_elbow_mean、freestyle.right_elbow_mean | deg | 肩肘腕二维内角有效帧均值，往返时仅取对应侧为近侧的帧 |
| freestyle.left_knee_mean、freestyle.right_knee_mean | deg | 髋膝踝二维内角有效帧均值，往返时仅取对应侧为近侧的帧 |
| freestyle.speed、freestyle.stroke_length | m.s-1、m | 免标定 unavailable，原因 uncalibrated，不带值 |

七个键各出现一次。按 direction-v1 确定近侧及核心指标，详见下文。无法计算时保留键、单位及 unavailable 原因。Edge 提交单路拼接侧视视频，single_media，role 可为 stitched_side。

MOCK(AG-M12) examples 中带 freestyle 的文件均为结构测试数据，engine 用于校验正式来源约束，禁止提交或发布。不代表真实报告已生成。

## Edge HTTP 绑定与媒体描述

分析使用独立 HTTP 接口，认证为 `Authorization: Bearer <EdgeCredential>`，不扩展 `/api/v1/edge/sync` 的 v1 白名单。登记操作为 `registerEdgeCaptureMediaDescriptor`，请求和响应见 [OpenAPI](openapi.json)。

`PUT /api/v1/edge/analysis/captures/{capture_id}/media-descriptor` 在 Cloud 正常接纳采集后调用。Edge 从实际交给引擎的同一不可变文件取得属性。宽高按旋转后的显示尺寸填写，帧率为分数。下例仅说明字段形状。

```json
{
  "session_id": "11111111-1111-4111-8111-111111111111",
  "device_id": "22222222-2222-4222-8222-222222222222",
  "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "size_bytes": 123456,
  "container": "mp4",
  "video_codec": "h264",
  "duration_ms": 1000,
  "frame_rate": {"num": 30, "den": 1},
  "width": 1920,
  "height": 1080
}
```

仅接受上述字段。两个 ID 仅用于核对已接纳事实，八项文件属性沿用 [输入快照](analysis-gateway/v1/input-snapshot.schema.json) 中的 media 约束。首次登记返回 201，同内容重放返回 200。响应为原登记字段加同层 `capture_id`。同一机构、场馆、节点、会话及采集下的异内容重放返回 409 `idempotency_conflict`，保留原登记。采集未接纳、仅有冲突收据、归属不符或超出凭据范围均返回 404 `not_found`。

### 传输错误

先验证凭据，再读取请求体。匿名、User 会话或无效节点凭据返回 401 `edge_unauthorized`。按实际流入字节计数，包含空白，结果提交上限为 1 MiB，其余分析请求为 64 KiB。超限、非法 JSON 和字段校验失败均返回 422，例如

```json
{"detail":{"code":"validation_failed","message":"分析请求不符合契约","retryable":false}}
```

`detail.code` 是稳定机器码，`message` 供人阅读，禁止回显原始请求、凭据、路径或个人信息。`retryable` 必填，false 表示不能原样自动重试，true 表示待临时条件消除后可重试。网络故障和明确可重试的 5xx 使用原幂等键退避重试。4xx 先修正请求、身份或前置条件。未知码按失败处理。可选 `detail.details.extensions` 只提供补充信息，忽略未知扩展不影响核心语义。

### 结果摘要字节

只对完整 AnalysisResult 按 RFC 8785 JCS 生成 UTF-8 字节并计算 SHA-256，输出小写十六进制。外层提交信封不参与计算。规范化字节只用于计算摘要，请求体须提交原 JSON，因为较大浮点数（如 1e20）规范化后成为越界整数，会被严格解析拒绝。拒绝重复键、孤立 surrogate、NaN、Infinity、溢出到无穷的浮点数及超出 ±(2^53−1) 的整数。浮点使用 binary64 最短往返格式，遵循 ECMAScript 指数阈值，负零输出 0。对象键按 UTF-16 码元排序，数组保持顺序，字符串不做 NFC 归一化。摘要不符返回 422 `validation_failed`。

[跨端测试向量](analysis-gateway/v1/jcs-vectors.json) 的 valid 逐项给出原文 raw、规范化字节 utf8_hex 与 sha256，reject 中的每个原文均应被拒绝。[Tr-Div 已核对参考向量](https://github.com/TuIanL/zhiyong-swim-platform/pull/28#issuecomment-8040345940)。AG-M05 保持 open，待 Edge Runtime 实际摘要生成路径接入后复验。

### HTTP 操作与重试

媒体登记的 SHA-256 归一为小写，整数值（包括帧率分子分母）归一为整数后再比较、保存和返回。容器与编码名禁止尾换行。所有分析接口在数据库连接池耗尽时返回 429，响应头 `Retry-After: 1`，正文 `{"detail":{"code":"rate_limited","message":"请稍后重试","retryable":true}}`。等待至少一秒后按原键重试。锁超时和死锁不按限流处理。

User 使用登录凭据。以下路径以 `/api/v1/tenants/{tenant_id}/sites/{site_id}` 为前缀。没有 S-read 返回 404，只有 S-read 返回 403。成功均返回 200，响应包含封闭的 `task` 和同层 `session_id`、`capture_id`、可空的 `cancel_requested_at`。

- POST `/training-sessions/{session_id}/analysis-tasks` 要求 Idempotency-Key，必填 capture_id，可传 rerun_of_task_id、analysis_profile、parameters。默认为 freestyle.basic@1 和 `{"stroke":"freestyle","view":"side"}`。只引用单条已接纳的拼接成品，复用未变化的快照。媒体描述尚未登记时返回 422 input_unavailable，待登记后原键重试。
- POST `/analysis-tasks/{analysis_task_id}/cancel` 可传脱敏 reason。记录请求后等待节点停止确认，终态保持不变。

下列 Edge 接口以 `/api/v1/edge/analysis` 为前缀。任务越域返回 404，同域错节点返回 403 executor_mismatch。成功均返回 200。

| 方法与路径 | 内容 |
| --- | --- |
| GET /assignments | 无认领副作用。limit 默认 50，范围 1–100。assignments 返回待执行任务及 snapshot、analysis_profile、parameters，cancellations 返回待停止任务。两组分别限量 |
| POST /tasks/{analysis_task_id}/events | Idempotency-Key 必填。传 type、analysis_run_id、attempt。run_started 加 version_manifest，progress 加 progress，run_finished 加 state，failed 还须传 error。响应在任务包裹外层增加 event |
| POST /tasks/{analysis_task_id}/cancel-ack | 空对象，确认未启动的待取消任务。返回任务包裹和 event |
| POST /tasks/{analysis_task_id}/failures | 未启动时传 error，code 仅允许 input_unavailable。返回任务包裹和 event |
| POST /tasks/{analysis_task_id}/result | 运行中提交完整 AnalysisResultSubmission，返回 AnalysisResultReceipt。相同绑定与摘要重放返回原收据。report_data_ref 随结果原样保存 |

每任务仅允许 `attempt=1`。仅当 `run_started` 返回 409 `invalid_state_transition` 时，Cloud 才在 `detail.details.extensions["zhiyong.transition_reason"]` 给出原因。在任务锁内按下表从上到下判断，只返回首个命中项。被拒绝的启动不占用幂等键，原键重发按当时的任务状态重新判断。

| 原因 | 条件 | Edge 处置 |
| --- | --- | --- |
| `failed` | 任务已失败，包括启动前失败和运行后失败 | 停止本地执行，移出重试队列，保留本地证据。再次分析需用户新建任务 |
| `cancelled` | 任务已取消 | 停止本地执行，移出重试队列，保留本地证据，无需再确认取消 |
| `cancel_pending` | 任务为 `queued` 且已有取消请求 | 停止本地执行后发 `cancel-ack` |
| `attempt_not_allowed` | 未命中以上条件且 `attempt` 不为 1 | 不重试，不发 `cancel-ack`，挂起并报警 |

收到此类 409 但原因缺失或无法识别时，Edge 应停止本地执行，发一次 `cancel-ack`。200 表示已取消。409 表示没有可由它确认的取消，应移出启动重试队列并挂起核实。若待取消时 Cloud 已先接纳 `failures`，则按失败处理。

`cancellations` 有数量上限，未列出某任务不代表没有取消请求。`run_started` 返回 200 时，即使返回的是原事件，也必须检查当前 `task.state` 和外层 `cancel_requested_at`。若为 `running` 且已有取消请求，停止本地执行后发 `run_finished(cancelled)`，不发 `cancel-ack`。若为 `cancelled` 或 `succeeded`，停止本地执行并移出重试队列。成功由结果接纳事务写入，单独上报 `succeeded` 仅可重放已接纳结束事件。

输入和运行绑定错误按 input_id、input_revision、Profile、analysis_run_id、attempt、version_manifest 顺序核对。输入错误返回 409 input_revision_mismatch，运行错误返回 409 stale_run，`detail.details.extensions["zhiyong.binding_mismatch"]` 仅含首个不符字段名。Profile 单独返回 409 profile_mismatch。已接纳运行重放前校验绑定，未接纳运行先判断任务终态再判断运行是否过期。

## 自由泳报告数据 v1

[报告正文](analysis-gateway/v1/report-data.schema.json) 为封闭的独立文档。freestyle.basic@1 成功时先将正文写为 UTF-8 JSON，再按文件字节计算 SHA-256，最后向结果添加 report_data_ref。正文不反向引用结果摘要。

| 字段 | 校验约定 |
| --- | --- |
| contract、contract_version、report_schema_version | analysis-gateway、整数 1、字符串 1，报告版本与清单和引用相同 |
| analysis_task_id、analysis_run_id、attempt、input、analysis_profile、version_manifest | 与分派、运行和结果对应，保留模型摘要和版本 |
| annotation_ref、model_notice | 原始预标注的 artifact_id 和 sha256，临时基线模型（AG-M11）须明确展示 |
| quality_gate、metrics、diagnostics、evidence | 与结果同值。证据按媒体 ID 和毫秒区间定位，引用闭合，指标值仅允许数值 |
| confirmation_state、review_state、publication_state | 初始只允许 pending_confirmation、pending_review、unpublished |

先人工确认预标注，再由教练独立复核和授权发布。仅对下述 cloud-report，按 Q5=A 由教练整份复核后发布，无须先逐帧确认关键点。更正影响指标的点须新建输入修订和任务。报告不含媒体路径、URL、凭据、原帧或身份数据。MOCK(AG-M12) 合成报告仅验证结构，mock 来源禁止作为正式 Profile 结果上行。

### 目标关联（torso-v3）

只使用未缺失、在画内且置信度至少 0.3 的点。肩、髋分别取左右有效点的均值，任一中心缺失或两中心间距为零时排除该候选。两中心间距为躯干长，连线中点为候选中心。总分为 `0.35 × 肩髋有效比例 + 0.35 × 躯干方向分 + 0.15 × 相对长度分 + 0.15 × 连续性分`。

- 肩髋有效比例按四个点计算。方向分为 `max(0, 1 − 躯干与水平线的夹角（0°–90°） / 90°)`。相对长度分为本帧候选躯干长除以本帧最长躯干长。
- 相对位移为中心相对前一选中帧的移动距离除以前一躯干长。连续性分为 `max(0, 1 − 相对位移 / 1.2)`，无前一选中帧时为 1。时间缺口超过采样步长的 2.5 倍时切段。
- 按总分降序排列，同分时优先较小的 `person_index`。仅当前两名分差不超过 0.12 时合并重复候选。剔除中心到第一名中心的距离严格小于第一名躯干长 0.3 倍的其他候选，再检查分差。只保留第一名的关键点，不平均、不拼接。`trajectory` 保留原候选、各分项、总分与选择原因，`merged_person_indices` 记录被剔除的 `person_index`。
- 若剩余前两名分差仍不超过 0.12，记为 `ambiguous`。否则若第一名相对位移大于 1.2，记为 `jump`。两种情况及无候选帧均不选目标并切段。关联不依赖 bbox、person_score 或 track_id，原始坐标不平滑。

### 近侧、角度与门禁（direction-v1）

俯卧自由泳的拼接侧视画面不得水平镜像。每个选中帧按肩中点相对髋中点的水平位置投票，偏左为朝左，偏右为朝右，横坐标相同不投票。肘用肩肘腕、膝用髋膝踝计算二维内角，剔除缺点和零向量，记录零向量计数。

| 判定 | `statistics.near` | 角度均值取帧 | 核心指标 |
| --- | --- | --- | --- |
| 两方向各至少 20 帧且各占全部选中帧至少 20% | `both` | 左肘膝只取朝左帧，右肘膝只取朝右帧 | 两侧肘膝和频率 |
| 未达往返条件且有多数方向 | 朝左为 `left`，朝右为 `right` | 两侧各取全程有效帧，少数反向帧不改变近侧 | 近侧肘膝和频率 |
| 无选中帧或未达往返条件且票数相同 | `null`，触发 `freestyle.side_uncertain` | 两侧各取全程有效帧 | 两侧肘膝和频率 |

核心指标全部可用为 `passed`，部分可用为 `degraded`，全部不可用为 `blocked`。单方向的远侧角度缺失不单独降级。

`freestyle.visibility` 在有效比例低于 0.80 时触发。每侧以肩肘腕髋膝踝有效点数除以对应帧数的六倍。单方向按全程采样帧计算近侧比例，近侧不确定时取全程左右两侧比例的较小值。往返时分别计算朝左帧的左侧比例和朝右帧的右侧比例，取较小值。

往返时生成 `freestyle.direction_changed`，严重度为 `minor`，复核状态为 `needs_review`。置信度为较少方向的帧数除以选中帧数。诊断关联四个角度指标，证据分别引用两个方向的连续时段。

### 完整划水周期频率（wrist-v3）

1. 对选中帧计算 `dy = (左腕 y − 左肩 y) / 躯干长 − (右腕 y − 右肩 y) / 躯干长`。任一腕、肩缺失或躯干长无效时跳过。使用实际 `t_ms`，可用缺口两侧的有效帧，不在缺口内插值。引擎不能确认缺口两侧是同一人，画面中先后出现不同泳者时需人工复核。
2. 从首个有效点起开 8 秒左闭右开窗，步长 4 秒。总跨度不超过 8 秒时只开一窗。每窗至少 20 个有效帧，首尾观测跨度至少达到 `0.6 × min(8 秒, 总有效时间跨度)`。
3. 每窗以常数、正弦和余弦项做最小二乘单频拟合。按 0.5 次/分步长搜索 15–75 次/分。每个频率的合并解释方差为各窗解释平方和之和除以各窗离均差平方和之和，取最大者为主峰。
4. 仅当总有效帧数 N 至少 40、有合格窗且总离均差平方和大于零时才可采用。主峰不得在搜索边界，解释方差须至少为 `max(0.3, 20/N)`，且至少为最强远端次峰的两倍。远端指与主峰频差严格大于 `max(0.1 Hz, 主峰频率 × 15%)`。
5. 通过后在主峰频率的 `[80%, 120%)` 范围内按 0.25 次/分逐窗细搜。频率取各窗的中位数，泳者明显减速或加速时，会与全程平均频率（总周期数除以总时间）有差别。条件不足时返回 `unavailable` 和 `insufficient_cycles`，不做单腕兜底。

`freestyle.cycle_support` 的置信度为限制在 [0, 1] 内的主峰解释方差，无法估计时为 0。低于 0.80 时生成诊断并标记 `needs_review`。置信度只用于复核分流。角度证据引用参与计算的连续段，节奏证据逐窗引用实际首尾有效观测的毫秒时间。节奏无值时回退到选中段，无选中段时引用完整采样范围。可附一条 JSON 派生产物证据，其 artifact_id 与 SHA-256 必须能在运行目录校验。证据 ID 唯一且所有引用闭合。

## Cloud 教练报告 v1

[引擎正文](analysis-gateway/v1/report-data.schema.json) 只留在 Edge，publication_state 固定为 unpublished。Cloud 原样保存结果中的 report_data_ref，不读取、不信任它指向的内容。教练复核、发布和后续学员本人入口使用[云端报告](analysis-gateway/v1/cloud-report.schema.json)。只在接纳 AnalysisResult 的事务内派生，生成时间固定为收据 accepted_at。重放不覆盖报告。显示规则 v1 保留诊断复核状态、门禁、不可用原因和全部有序证据。未知键保留原代码。证据合并展示由 Web 负责。

以下路径相对于 `/api/v1/tenants/{tenant_id}/sites/{site_id}`，T 表示 `/analysis-tasks/{analysis_task_id}`。使用用户 Bearer 凭据，响应禁止缓存。

|方法与路径|参数与响应|
|---|---|
|GET /training-sessions/{session_id}/analysis-tasks|可选 capture_id、cursor、limit（默认 20，1–100）。按创建时间、任务 ID 倒序，返回 items、next_cursor。游标绑定课和筛选条件。|
|GET T|返回 task、session_id、capture_id、cancel_requested_at。列表项同形。|
|GET T/events|after_sequence 从 0 开始，limit 默认 200，1–500。items 为水位之后的原始事件，空页 next_after_sequence 不变。|
|GET T/result|已接纳的 AnalysisResult 原文。|
|GET T/report|返回 roster_version、subject、report。无归属时 subject 为空，否则含 athlete_id 和当前可见的 display_name，档案不可见时姓名为空。|
|POST T/report/publish|必填 JSON `{"expected_version":0}`，使用复核时读取的 roster_version。待复核或已撤回可发布，无须已指定学员。|
|POST T/report/withdraw|可省略请求体。已发布可撤回。|

两个写接口均返回当前报告响应。重复到达同一状态不更改时间、不追加动作。报告内 session_display、publication 在读取时生成，姓名和学员 ID 留在外层 subject。发布不改变关键点待确认标记，不产生链接或读取授权。重跑报告独立管理。

未登录返回 401。不可见返回 404 not_found。可读但不可管理时写入返回 403 forbidden。任务可见但缺少对应产物返回 404 result_not_available。Mock 永久禁发、禁撤，返回 422 mock_result_rejected。发布版本过期返回 409 state_conflict，待复核直接撤回返回 409 invalid_state_transition。任一已发布报告阻止录像改派、清空或清空后再指定，返回 409 report_published。首次指定和原值重复提交不受此限制。
