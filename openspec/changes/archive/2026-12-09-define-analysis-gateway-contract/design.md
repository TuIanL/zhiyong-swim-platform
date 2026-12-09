# Design

## Context

见 [Proposal](proposal.md) 与 [Explore](explore.md)。行为边界以 [Spec Delta](specs/analysis-gateway-contract/spec.md) 为准。

约束：

- 已批准边界（继承，不重新决定）：Cloud 为分析任务分派与结果发布的权威，执行方持有运行事实（[云边同步 v1 权威表](../../../../docs/architecture/cloud-edge-sync-v1.md#authority)）；个人来源不得伪造 Site/Camera/EdgeNode，Mock 结果必须标记，多视频不自动视为多机位（Notion「Personal Upload & Analysis Workbench」，已批准）；跨模块只通过版本化 DTO/JSON Schema 交互（[Monorepo](../../../../docs/engineering/monorepo.md)）。
- 未决（本 Change 不决定）：首版泳姿/机位/指标/诊断、个人资源归属与隐私政策、执行位置（Edge/Cloud）、结果接纳服务身份、HTTP 绑定、Cloud 持久化。

## Goals / Non-Goals

**Goals**

- 给 ES-05、PU-2、PU-3 一份可直接做契约测试的单一权威 Schema。
- 固定与业务范围无关的语义：输入不可变、任务幂等与终态、重跑不覆盖、版本可追溯、Mock 可识别、指标可用性显式。
- 让业务范围冻结后只需“登记新 Profile / 新指标键”，不改核心 Schema 的主版本。

**Non-Goals**

- Cloud 表、迁移、路由与权限；云边同步协议扩展；真实引擎；Edge/Workbench 实现；任何业务范围决定。

## Decisions

### D1 交付形态：文档 + JSON Schema + 样例 + 一致性测试

| 产物 | 路径（Apply 时创建） |
| --- | --- |
| 契约说明 | `docs/contracts/analysis-gateway-v1.md` |
| 架构决策草案 | `docs/decisions/0005-analysis-gateway-contract.md` |
| Schema（唯一源） | `docs/contracts/analysis-gateway/v1/*.schema.json`（JSON Schema 2020-12） |
| Profile 登记表 | `docs/contracts/analysis-gateway/v1/profiles.json` |
| 样例 | `docs/contracts/analysis-gateway/v1/examples/{valid,invalid}/*.json` |
| 一致性测试 | `services/cloud/tests/test_analysis_gateway_contract.py` |

Schema 文件是唯一权威；Markdown 只解释语义。任何语言的模型（Pydantic、TypeScript）由消费者从 Schema 生成或手写并以样例校验，契约仓库不发布代码包。

### D2 逻辑操作（传输无关）

| 操作 | 输入 | 输出 | 语义要点 |
| --- | --- | --- | --- |
| `submit` | `AnalysisSubmitRequest` | `AnalysisTask` | `idempotency_key` 同参重放返回原任务；同键异参返回 `idempotency_conflict` |
| `get_task` | `analysis_task_id` | `AnalysisTask` | 含当前状态、`latest_run` 摘要 |
| `list_events` | `analysis_task_id`, `after_sequence` | `AnalysisEvent[]` | 每任务严格递增 `sequence`，可重放，可安全轮询 |
| `cancel` | `analysis_task_id`, `reason` | `AnalysisTask` | 终态任务重复取消幂等返回当前状态；不能把终态改为 `cancelled` |
| `get_result` | `analysis_task_id` | `AnalysisResult` | 仅 `succeeded` 有结果；其他状态返回 `result_not_available` |

HTTP 路由、鉴权头、分页和 Edge 下发通道均不在 v1 Schema 内。鉴权来自调用方身份，不出现在 DTO 中。

### D3 版本与兼容

- 每个顶层文档携带 `contract: "analysis-gateway"` 与 `contract_version: 1`（整数）。
- 核心对象 `additionalProperties: false`；未知字段一律拒绝。可扩展处只有 `extensions`（键为反向域名式命名空间，如 `zhiyong.venue`）与 Profile 参数。
- 同一主版本内只允许：新增可选字段、新增枚举值登记到开放登记表（`source.kind`、Profile、指标键、错误码）。删除/改名/改语义须 `contract_version: 2` 并在 Change 中列出兼容窗口与迁移。
- 消费者遇到未知 `source.kind`、未登记 Profile 必须按错误处理，不得猜测。

### D4 AnalysisInputSnapshot（不可变输入）

```json
{
  "contract": "analysis-gateway",
  "contract_version": 1,
  "input_id": "6f0c…uuid",
  "input_revision": 1,
  "created_at": "2026-12-08T10:00:00Z",
  "source": {
    "kind": "venue_capture",
    "tenant_id": "uuid", "site_id": "uuid", "session_id": "uuid",
    "edge_node_id": "uuid", "device_id": "uuid", "capture_id": "uuid"
  },
  "media": [
    {
      "media_ref_id": "uuid", "media_ref_kind": "cloud_video_asset",
      "role": "primary", "view_label": null,
      "sha256": "64 hex", "size_bytes": 12345678,
      "container": "mp4", "video_codec": "h264",
      "duration_ms": 30000, "frame_rate": {"num": 30, "den": 1},
      "width": 1920, "height": 1080
    }
  ],
  "media_alignment": {"status": "single_media"},
  "subject_refs": [],
  "extensions": {}
}
```

- `source.kind = venue_capture`：Tenant/Site/Session/Node/Device/Capture 全部必填，与 Cloud 现有复合归属一致。
- `source.kind = personal_upload`：只允许 `owner_ref`（不透明字符串，归属模型待批准）、`upload_ref`、可选 `workspace_ref`；**禁止**出现 `site_id`、`device_id`、`edge_node_id`、`session_id`。
- `media_ref_kind` 开放登记：v1 登记 `cloud_video_asset`、`edge_local_file`、`personal_upload_file`。不含路径、URL、对象键。
- 多媒体：`media` 长度 > 1 时 `media_alignment.status ∈ {unaligned, declared, verified}` 必填；`declared/verified` 需要每个媒体的 `role` 与 `view_label` 以及 `alignment_evidence_ref`。`unaligned` 时提供者只能按单路分析或对需要同步的指标给出 `blocked`。
- `subject_refs`：可选、不透明的被分析对象引用；athlete/coach 业务模型未定，v1 不设必填。
- 同一 `(input_id, input_revision)` 内容固定；修改任何字段都必须产生新 revision。

### D5 AnalysisSubmitRequest 与 Analysis Profile

```json
{
  "contract": "analysis-gateway", "contract_version": 1,
  "idempotency_key": "client-generated-uuid",
  "input": {"input_id": "uuid", "input_revision": 1},
  "analysis_profile": {"profile_id": "mock.synthetic", "profile_version": 1},
  "parameters": {},
  "requested_outputs": ["metrics", "diagnostics", "evidence", "report_data"],
  "rerun_of_task_id": null,
  "extensions": {}
}
```

- `analysis_profile` 决定 Pipeline 选择、`parameters` 的 Schema（登记表中的 `parameters_schema`）以及可能产出的指标键集合。泳姿、机位等业务参数只作为 Profile 参数出现，不进核心字段。
- v1 登记表只含 `mock.synthetic@1`（无参数，产出 `mock.*` 指标，`provenance.kind` 只能为 `mock`）。真实 Profile 等负责人冻结首版范围后登记。
- `rerun_of_task_id` 非空时创建新任务，旧任务及结果不变。

### D6 AnalysisTask / AnalysisRun 生命周期

```text
accepted ──> queued ──> running ──> succeeded
    │          │          ├──────> failed
    └──────────┴──────────┴──────> cancelled
```

- 终态 `succeeded | failed | cancelled` 不可逆；`failed` 必带 `error`。
- 一个任务可有多次 `AnalysisRun`（执行方内部重试），每次 `attempt` 递增；任务最终状态由最后一次 run 决定，历史 run 保留。
- `cancel` 在 `running` 时为“请求取消”，执行方确认停止后才进入 `cancelled`；若停止前已成功，保持 `succeeded`。
- 事件 `AnalysisEvent`：`{analysis_task_id, sequence, occurred_at, type ∈ {state_changed, progress, run_started, run_finished}, state?, progress?{stage, fraction}}`；`sequence` 每任务从 1 连续递增，重放同 sequence 内容一致。

### D7 VersionManifest 与 provenance

```json
{
  "pipeline": {"id": "mock.synthetic", "version": "1.0.0"},
  "models": [],
  "pose_schema": null,
  "metrics_schema_version": "mock-1",
  "diagnostics_rule_version": null,
  "report_schema_version": null,
  "engine_build": "mock-gateway/0.1.0",
  "provenance": {"kind": "mock"}
}
```

- 每个 `AnalysisRun` 和 `AnalysisResult` 必须带完整 Manifest；`provenance.kind ∈ {engine, mock}`，`mock` 结果的指标/诊断不得被任何消费者当作真实分析展示（须显式标注）。
- `models[]` 每项含 `name`、`version`、`sha256`、可选 `license_ref`；对应 Notion 06 的模型交付要求。

### D8 AnalysisResult 信封

- `quality_gate`：`{status ∈ passed|degraded|blocked, checks[]: {check_key, status, detail_code}}`；`blocked` 时任务应为 `failed`（`error.code = quality_gate_blocked`），`degraded` 允许成功但相关指标必须为 `unavailable/blocked`。
- `metrics[]`：`{metric_key, availability ∈ available|unavailable|blocked, value?, unit?, confidence?, reason_code?, evidence_refs[]}`；`available` 时 `value` 必填，其余状态必须给 `reason_code` 且不得有 `value`。`metric_key` 为命名空间点分字符串（`mock.frames_analyzed`），具体键由 Profile 登记。
- `diagnostics[]`：`{diagnostic_key, rule_version, severity ∈ info|minor|major|critical, confidence ∈ [0,1], review_state ∈ auto_confirmed|needs_review, metric_refs[], evidence_refs[]}`；低于 Profile 声明阈值的必须 `needs_review`，不得被丢弃。
- `evidence[]`：`{evidence_id, kind ∈ frame|time_range|artifact, media_ref_id, start_ms?, end_ms?, artifact_ref?{artifact_id, sha256, media_type}}`，不含 URL。
- `report_data_ref`：可选 `{artifact_id, sha256, report_schema_version}`。报告渲染与发布不在 v1。

### D9 错误结构

`{code, message, retryable, details?}`。v1 登记码：`validation_failed`、`unsupported_contract_version`、`unknown_source_kind`、`unknown_profile`、`input_not_found`、`input_unavailable`、`idempotency_conflict`、`invalid_state_transition`、`result_not_available`、`quality_gate_blocked`、`engine_error`、`timeout`、`cancelled`。`message` 不得包含路径、凭据或个人信息。

### D10 安全与隐私边界

- DTO 不含本地路径、URL、对象键、凭据、姓名、人脸图像或原始帧数据；只用 ID + 摘要引用。
- 授权由调用方身份在传输层决定；个人来源的访问隔离由 Workbench 适配层负责，正式规则待 PU-5 审批。
- Mock 与真实结果不得共用同一 `engine_build` 前缀。

## 一致性测试设计

- 用 `jsonschema`（如不在锁文件中，Apply 时作为 dev 依赖加入并更新 `requirements-dev.lock`，需在 Apply 报告中说明）校验全部 `examples/valid` 通过、`examples/invalid` 每个都失败且失败原因与文件名声明一致。
- 额外的语义检查（Schema 难以表达）：个人来源禁止场馆字段、`available` 指标必有值、多媒体对齐要求、事件序号连续、终态不可逆的样例序列。
- 只在根 pytest（Cloud `test` Job）运行，不依赖数据库或网络。

## Risks / Trade-offs

| 风险 | 缓解 |
| --- | --- |
| 骨架过于抽象，真实 Profile 登记时发现缺字段 | 允许在 v1 内新增可选字段；重大变化走 v2 并列兼容窗口 |
| 两个消费者对 Schema 理解不一致 | 唯一 Schema + 共享样例 + 一致性测试；变更时邀请 Mike 评审 |
| JSON Schema 放在 `docs/` 不够“工程化” | 符合 monorepo 方案“出现多个机器消费者再考虑 packages/contracts”；Q4 待负责人确认 |
| 结果信封提前假设了报告结构 | 只保留 `report_data_ref`，不定义报告内容 |

## Migration Plan

纯新增文档、Schema、样例与测试；无数据库迁移、无 API 变化、无回滚风险。回退即删除新增文件。

## 负责人决策（2026-12-08）

<a name="open-questions"></a>
<a name="decision-signoff"></a>

记录日期 **2026-12-08（Asia/Shanghai）**。批准来源：负责人在项目对话中回复“接受你的建议”，即全部采纳下表“建议”列，并追加 Mock 追踪要求（见 D11）。

| 编号 | 问题 | 选项 | 已批准选择 |
| --- | --- | --- | --- |
| Q1 | 交付形态 | A 纯文档（`skip_specs`）；B 文档 + Schema + 样例 + 测试 + 主规格 | **B** |
| Q2 | 个人来源归属字段 | A 不透明 `owner_ref`（待 PU-5 再定）；B 现在就绑定 Cloud User ID | **A**（登记为 AG-M02） |
| Q3 | v1 Profile 登记内容 | A 只登记 `mock.synthetic`；B 同时登记一个占位真实 Profile | **A**（登记为 AG-M01） |
| Q4 | Schema 存放位置 | A `docs/contracts/analysis-gateway/v1/`；B 新建 `packages/contracts/` | **A** |
| Q5 | 一致性测试运行位置 | A 现有 Cloud `test` Job；B 新增独立 Job（需改 Ruleset 必需检查） | **A** |
| Q6 | 任务状态是否需要 `partially_succeeded` | A 不需要，用指标 `availability` 表达；B 增加状态 | **A** |

2026-12-09（Asia/Shanghai）追加：负责人在项目对话的决策卡中选择以下两项。

| 编号 | 问题 | 选项 | 已批准选择 |
| --- | --- | --- | --- |
| Q7 | 指标 `unit` 写法（第二轮 Verify N2） | A UCUM 风格 token（`m.s-1`、`{stroke}.min-1`、`%`）；B 放宽允许 `m/s`；C 暂不定并登记占位 | **A** |
| Q8 | 对接方评审（Mike）两处意见 | A 改 Schema 与 CI：成功任务必带运行摘要、运行事件带 `analysis_run_id` 与 `attempt`、登记表增加 `retained_test_paths`；B 只写约定；C 先商量 | **A** |

### D11 Mock 与占位项必须登记、标记并可追踪（负责人追加要求）

<a name="d11"></a>

负责人要求：所有采用 Mock 或占位的内容都必须注明，并提醒后续哪些需要回来替换，避免长期停留在 Mock。

- **登记表**：[mock-register.md](mock-register.md) 为本 Change 的人读版本；Apply 时生成机器可读的 `docs/contracts/analysis-gateway/v1/placeholders.json`（唯一权威）与同名说明。每条记录含：ID（`AG-Mnn`）、内容、为什么是 Mock/占位、替换为什么、退出条件、负责模块与 Notion 任务、状态（`open` / `replaced` / `dropped`）。
- **代码与文档标记**：任何 Mock 或占位实现、样例、配置、UI 文案都 MUST 带 `MOCK(AG-Mnn)` 标记，按文件类型写作 `# MOCK(AG-M01): …`、`// MOCK(AG-M03): …` 或 Markdown 中的 `` `MOCK(AG-M02)` ``。JSON 样例无法注释时，在登记表的 `example_files` 中列出文件路径。
- **自动检查**：一致性测试扫描仓库文本文件，凡出现 `MOCK(AG-…)` 的 ID 都 MUST 存在于登记表；`open` 状态条目 MUST 有替换计划与 Notion 任务；`replaced` 条目的标记只能保留在 `retained_test_paths` 登记的测试目录、OpenSpec Change 历史和登记说明中。新增 Mock 而不登记会让 CI 失败。
- **运行时可见**：`provenance.kind = mock` 的结果在任何界面或报告中 MUST 显示“Mock / 非真实分析”标识，并附登记 ID。
- **Notion 跟进**：建立「替换 AnalysisGateway Mock 与占位项」任务卡，正文镜像登记表；每次 Archive 或里程碑评审时核对 `open` 条目数量与负责人。
