# Proposal

**统一分析引擎契约 AnalysisGateway v1 · Propose · 负责人已于 2026-12-08 批准 Q1=B、Q2–Q6=A（见 [design.md](design.md#decision-signoff)）**

## Why

Venue Capture 与 Personal Upload 两个入口都必须进入同一条分析链路，但仓库里还没有任何版本化的分析任务、输入、结果或报告契约（见 [Explore](explore.md)）。Mike 的 ES-05（Edge 本地任务运行时与 Worker）和 ES-09 的 PU-2/PU-3（个人工作台统一分析接入、结果与迭代）已按计划依赖 MockAnalysisGateway 独立开发；没有统一 Schema，两边的 Mock 会各自演化，后续接入真实引擎时必然返工。

首版泳姿、机位、指标和诊断规则尚未冻结，因此本 Change 只冻结**与业务范围无关的骨架**，并为业务内容预留可登记、可版本化的扩展点。

## What Changes

- 新增 AnalysisGateway v1 逻辑契约：`submit`、`get_task`、`list_events`、`cancel`、`get_result` 五个传输无关的逻辑操作，以及统一错误结构。HTTP/同步通道绑定另行设计。
- 定义 `AnalysisInputSnapshot`：不可变的输入快照，`input_id + input_revision` 唯一标识；来源用判别联合 `source.kind`，v1 登记 `venue_capture` 与 `personal_upload`，个人来源不得携带 Site/Camera/EdgeNode。媒体只以 ID + SHA-256 + 媒体元数据引用，不含路径、URL 或个人标识。多段媒体必须显式声明角色与同步状态。
- 定义 `AnalysisTask` 与 `AnalysisRun` 生命周期：`accepted → queued → running → succeeded | failed | cancelled`；提交幂等键、终态不可逆、取消语义、重新分析总是创建新任务且不覆盖历史。
- 定义 `VersionManifest`（pipeline、模型、pose/metrics/diagnostics/report schema、规则版本、引擎构建）和 `provenance`（`engine` / `mock`），Mock 结果必须可被识别。
- 定义 `AnalysisResult` 信封：质量门禁、指标（命名空间键、值、单位、`available/unavailable/blocked`、置信度、证据引用）、诊断（severity 与 confidence 分离、复核状态）、证据与 ReportData 引用。
- 定义扩展机制：`analysis_profile`（`profile_id` + `profile_version`）与 Profile 登记表决定参数和预期输出；v1 只登记一个 `mock.synthetic` 测试 Profile，真实泳姿/指标 Profile 待负责人冻结业务范围后以新登记项加入，不改核心 Schema。
- Apply 阶段交付：契约文档、ADR 草案、JSON Schema（2020-12）、合法/非法样例和在现有 Cloud `test` Job 中运行的一致性测试。
- 按负责人追加要求建立 Mock 与占位登记表（[mock-register.md](mock-register.md)，Apply 后为 `placeholders.json`）：所有 Mock/占位必须带 `MOCK(AG-Mnn)` 标记并登记替换计划与归属，一致性测试校验标记与登记表一致，Notion 设跟进任务卡。

**不包含**：Cloud 表/迁移/路由、AnalysisTask 下发的云边同步扩展、结果接纳的服务身份、真实分析引擎或模型接入、Edge/Workbench 代码、首版业务范围决定、个人资源归属模型与隐私政策。

## Capabilities

### New Capabilities

- `analysis-gateway-contract`：统一分析入口的版本化数据契约与语义，约束任何分析提供者（真实或 Mock）和消费者（Venue Source Adapter、Personal Source Adapter）。

### Modified Capabilities

无。现有 Cloud 主规格与 `edge-runtime-persistence` 行为不变；M4 v1 事件白名单不扩展。

## Impact

| 范围 | 本 Change | 后续 |
| --- | --- | --- |
| `docs/contracts/` | 新增 `analysis-gateway-v1.md` 与 `analysis-gateway/v1/` Schema、样例 | 实际出现第三个机器消费者时再评估迁至 `packages/contracts/` |
| Mock 追踪 | `placeholders.json` + 全仓 `MOCK(AG-Mnn)` 标记检查 | Edge/Workbench 的 Mock 也须使用同一标记，由同一测试检查 |
| `docs/decisions/` | ADR 0005 草案（契约骨架与扩展机制） | 业务 Profile 冻结时补充 ADR |
| `services/cloud/tests/` | 新增与业务代码无关的契约一致性测试 | Cloud 实现 Change 复用同一 Schema |
| CI | 沿用现有 `test` Job（根 pytest），不改工作流或 Ruleset | Edge/Workbench Job 由 Mike 按 monorepo 方案增设 |
| 消费者 | ES-05、PU-2、PU-3 可据此实现 Mock 和 Adapter | 共享契约变更须通知并邀请 Mike 评审 |

依据：[Explore](explore.md) · [Monorepo 工程组织](../../../../docs/engineering/monorepo.md) · [云边同步 v1 权威表](../../../../docs/architecture/cloud-edge-sync-v1.md#authority) · Notion「06｜AI 分析引擎与报告流水线设计」·「Personal Upload & Analysis Workbench」。
