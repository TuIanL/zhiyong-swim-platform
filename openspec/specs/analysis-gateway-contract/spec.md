# analysis-gateway-contract Specification

## Purpose

为 Venue Capture 与 Personal Upload 两种入口定义同一套版本化分析契约（AnalysisGateway v1），约束任何分析提供者（真实引擎或 Mock）与消费者的输入、任务生命周期、版本追溯、结果信封、错误与扩展方式，而不预设首版业务范围。

## Requirements

### Requirement: 契约具有唯一权威 Schema 与显式版本

AnalysisGateway v1 SHALL 以 `docs/contracts/analysis-gateway/v1/` 下的 JSON Schema（2020-12）为唯一权威定义。每个顶层文档 MUST 携带 `contract: "analysis-gateway"` 与整数 `contract_version: 1`。核心对象 MUST 拒绝未登记字段；扩展只能出现在 `extensions`（命名空间键）或 Profile 参数中。

#### Scenario: 未知字段被拒绝
- **WHEN** 任一顶层文档在核心对象中携带 Schema 未定义的字段
- **THEN** 校验 MUST 失败并返回 `validation_failed`，提供者 MUST NOT 产生任何任务或副作用

#### Scenario: 不支持的契约版本
- **WHEN** 文档的 `contract_version` 不是 1 或缺失 `contract`
- **THEN** 提供者 MUST 返回 `unsupported_contract_version`，消费者 MUST NOT 降级猜测

#### Scenario: 命名空间扩展被保留
- **WHEN** 文档在 `extensions` 中携带 `zhiyong.venue` 等命名空间键
- **THEN** 校验 MUST 通过，提供者 MAY 忽略不认识的扩展但 MUST NOT 依据未登记扩展改变核心语义

### Requirement: 分析输入是不可变且来源真实的快照

`AnalysisInputSnapshot` SHALL 由 `(input_id, input_revision)` 唯一标识，内容一经创建 MUST NOT 改变；任何修改 MUST 产生新 revision。来源 SHALL 使用判别字段 `source.kind`，v1 登记 `venue_capture` 与 `personal_upload`。媒体 MUST 仅以引用 ID、SHA-256 与媒体元数据表示，MUST NOT 包含路径、URL、对象键、凭据或个人标识。

#### Scenario: 场馆来源要求完整归属
- **WHEN** `source.kind = venue_capture` 的快照缺少 Tenant、Site、Session、EdgeNode、Device 或 Capture 任一 ID
- **THEN** 校验 MUST 失败并返回 `validation_failed`

#### Scenario: 个人来源不得伪造场馆事实
- **WHEN** `source.kind = personal_upload` 的快照携带 `site_id`、`session_id`、`edge_node_id` 或 `device_id`
- **THEN** 校验 MUST 失败；个人来源 SHALL 只使用不透明 `owner_ref`、`upload_ref` 与可选 `workspace_ref`

#### Scenario: 未登记来源类型
- **WHEN** 快照的 `source.kind` 不在 v1 登记表中
- **THEN** 提供者 MUST 返回 `unknown_source_kind` 且不创建任务

#### Scenario: 同一 revision 内容不同
- **WHEN** 提供者收到与已知 `(input_id, input_revision)` 内容不一致的快照
- **THEN** 提供者 MUST 拒绝并保留原快照，MUST NOT 覆盖

#### Scenario: 多段媒体必须显式声明对齐
- **WHEN** 快照包含多于一段媒体
- **THEN** `media_alignment.status` MUST 为 `unaligned`、`declared` 或 `verified` 之一；`declared`/`verified` MUST 为每段媒体提供 `role`、`view_label` 与对齐证据引用；`unaligned` 时提供者 MUST NOT 产出依赖跨媒体同步的 `available` 指标

### Requirement: 分析提交幂等并绑定登记的 Analysis Profile

`AnalysisSubmitRequest` SHALL 携带 `idempotency_key`、输入引用 `(input_id, input_revision)` 与 `analysis_profile (profile_id, profile_version)`。Profile SHALL 来自 v1 登记表，并决定 `parameters` 的 Schema 与可产出的指标键。业务参数（如泳姿、机位）MUST 仅作为 Profile 参数出现。

#### Scenario: 同键同参重放
- **WHEN** 调用方以相同 `idempotency_key` 与相同请求内容再次提交
- **THEN** 提供者 MUST 返回原 `AnalysisTask`，MUST NOT 创建第二个任务

#### Scenario: 同键异参
- **WHEN** 调用方以相同 `idempotency_key` 提交不同内容
- **THEN** 提供者 MUST 返回 `idempotency_conflict`，原任务不变

#### Scenario: 未登记 Profile
- **WHEN** 请求引用不在登记表中的 `profile_id` 或 `profile_version`
- **THEN** 提供者 MUST 返回 `unknown_profile`

#### Scenario: Profile 参数不符合登记 Schema
- **WHEN** `parameters` 不满足该 Profile 登记的 `parameters_schema`
- **THEN** 提供者 MUST 返回 `validation_failed`

#### Scenario: 引用不存在或不可用的输入
- **WHEN** 输入引用不存在，或其媒体尚未就绪
- **THEN** 提供者 MUST 分别返回 `input_not_found` 或 `input_unavailable`，且 `retryable` 对后者 MAY 为 true

### Requirement: 任务生命周期单向且终态不可逆

`AnalysisTask` SHALL 只按 `accepted → queued → running → succeeded | failed | cancelled` 推进，非终态 MAY 直接进入 `cancelled` 或 `failed`。终态 MUST NOT 再变化。每个任务 SHALL 记录一次或多次 `AnalysisRun`，`attempt` 递增且历史保留。

#### Scenario: 非法状态迁移
- **WHEN** 任何参与方尝试把终态任务改为其他状态，或跳回更早的非终态
- **THEN** 该迁移 MUST 被拒绝并返回 `invalid_state_transition`

#### Scenario: 运行中取消
- **WHEN** 调用方对 `running` 任务发出 `cancel`
- **THEN** 任务 MUST 在执行方确认停止后才进入 `cancelled`；若执行方确认前已成功，任务 MUST 保持 `succeeded`

#### Scenario: 重复取消终态任务
- **WHEN** 调用方对已处于终态的任务再次 `cancel`
- **THEN** 提供者 MUST 幂等返回当前任务，状态不变

#### Scenario: 失败必须带错误
- **WHEN** 任务进入 `failed`
- **THEN** 任务 MUST 携带登记错误码的 `error`，`message` MUST NOT 含路径、凭据或个人信息

### Requirement: 任务事件可重放且按任务连续编号

`AnalysisEvent` SHALL 在每个任务内从 1 开始连续编号 `sequence`。`list_events(after_sequence)` MUST 返回严格递增、无缺口的事件；同一 `sequence` 的重放内容 MUST 一致。

#### Scenario: 断点续取
- **WHEN** 消费者以上次处理的最大 `sequence` 调用 `list_events`
- **THEN** 提供者 MUST 只返回其后的事件，顺序与内容和首次一致

#### Scenario: 事件序列存在缺口
- **WHEN** 消费者收到的事件序号不连续
- **THEN** 消费者 MUST 视为契约违例并重新拉取，MUST NOT 跳过缺失事件推进本地状态

### Requirement: 每次运行与结果携带完整版本清单与来源标记

每个 `AnalysisRun` 与 `AnalysisResult` SHALL 携带 `VersionManifest`：pipeline id/version、模型列表（名称、版本、SHA-256）、pose schema、metrics schema、diagnostics rule 与 report schema 版本、`engine_build` 与 `provenance.kind ∈ {engine, mock}`。

#### Scenario: Mock 结果可识别
- **WHEN** MockAnalysisGateway 产生结果
- **THEN** `provenance.kind` MUST 为 `mock`，消费者 MUST 在展示中显式标记，MUST NOT 当作真实分析结果

#### Scenario: 缺少版本清单
- **WHEN** 结果缺少 `VersionManifest` 或其中必填项
- **THEN** 校验 MUST 失败，消费者 MUST NOT 接纳该结果

### Requirement: 重新分析创建新任务且不覆盖历史

重新分析 SHALL 通过新的 `submit`（可带 `rerun_of_task_id`）创建新 `analysis_task_id`。原任务、运行与结果 MUST 保持不变并可继续查询。

#### Scenario: 基于同一输入重跑
- **WHEN** 调用方对已成功任务的同一输入 revision 以新 Profile 版本重新提交
- **THEN** 提供者 MUST 创建新任务，新旧结果各自携带自己的 Version Manifest，旧结果 MUST 仍可通过原任务 ID 读取

### Requirement: 结果信封显式表达质量与可用性

`AnalysisResult` SHALL 包含质量门禁、指标、诊断、证据与可选 ReportData 引用。指标 `availability` MUST 为 `available`、`unavailable` 或 `blocked`；诊断 MUST 分开记录 `severity` 与 `confidence`，并带 `review_state`。证据 MUST 只以媒体引用、时间范围或带 SHA-256 的产物 ID 表示。

#### Scenario: 不可用指标不得带值
- **WHEN** 指标 `availability` 为 `unavailable` 或 `blocked`
- **THEN** 该指标 MUST 携带 `reason_code` 且 MUST NOT 携带 `value`；`available` 指标 MUST 携带 `value`

#### Scenario: 质量门禁阻断
- **WHEN** 输入未通过质量门禁 `blocked`
- **THEN** 任务 MUST 以 `failed` 结束且 `error.code = quality_gate_blocked`，MUST NOT 产生含 `available` 指标的结果

#### Scenario: 低置信度诊断保留待复核
- **WHEN** 诊断置信度低于 Profile 声明的阈值
- **THEN** 诊断 MUST 以 `review_state = needs_review` 保留，MUST NOT 被静默删除或标为自动确认

#### Scenario: 未成功任务读取结果
- **WHEN** 调用方对非 `succeeded` 任务调用 `get_result`
- **THEN** 提供者 MUST 返回 `result_not_available`

### Requirement: 契约变更受控并经一致性测试

契约的任何修改 SHALL 经根级 OpenSpec Change，并 MUST 让全部 `examples/valid` 样例通过、`examples/invalid` 样例按声明原因失败。同一主版本内只允许新增可选字段与登记表条目；删除、改名或改变语义 MUST 升级 `contract_version` 并声明兼容窗口。

#### Scenario: 一致性测试防止回归
- **WHEN** Schema 修改导致任一合法样例失败或任一非法样例意外通过
- **THEN** 根级 pytest 的契约一致性测试 MUST 失败，阻止合并

#### Scenario: 登记新的业务 Profile
- **WHEN** 负责人冻结首版泳姿或指标后登记新 Profile
- **THEN** 该变更 MUST 只新增登记表条目与对应样例，MUST NOT 修改核心 Schema 的必填字段

### Requirement: Mock 与占位项必须登记、标记并可追踪

所有与本契约相关的 Mock 或占位实现、样例、配置、文档与界面文案 SHALL 在 `docs/contracts/analysis-gateway/v1/placeholders.json` 登记，条目含 ID（`AG-Mnn`）、内容、原因、替换目标、退出条件、归属与跟进任务、状态（`open`/`replaced`/`dropped`）。仓库中对应位置 MUST 带 `MOCK(AG-Mnn)` 标记，Mock 结果 MUST 在展示时显式标识。

#### Scenario: 未登记的 Mock 标记
- **WHEN** 仓库任一文本文件出现 `MOCK(AG-Mnn)`，而该 ID 不在登记表中
- **THEN** 契约一致性测试 MUST 失败

#### Scenario: 开放条目缺少跟进信息
- **WHEN** 登记表中 `open` 条目缺少替换目标、退出条件或跟进任务
- **THEN** 契约一致性测试 MUST 失败

#### Scenario: 已替换条目仍残留标记
- **WHEN** 条目状态为 `replaced`，但该 ID 的 `MOCK(...)` 标记出现在该条目 `retained_test_paths` 登记的测试目录、OpenSpec Change 历史和登记说明之外
- **THEN** 契约一致性测试 MUST 失败

#### Scenario: 已替换条目的测试夹具保留
- **WHEN** 条目状态为 `replaced`，且该 ID 的标记只出现在其 `retained_test_paths` 登记的、含 `tests/` 路径段的目录中
- **THEN** 契约一致性测试 MUST 通过，且登记表 MUST 保留该条目的历史状态

#### Scenario: Mock 结果展示
- **WHEN** 任一消费者展示 `provenance.kind = mock` 的结果
- **THEN** 界面或报告 MUST 显示“Mock / 非真实分析”标识并附登记 ID，MUST NOT 与真实结果混同
