# Proposal

**分析结果入口的服务身份约束 · Propose · 负责人已于 2026-12-10 批准 Q1–Q4 均为 A（见 [design.md](design.md#decision-signoff)）**

## Why

旧原型审计 F-02 发现 `POST result` 结果回写接口不校验调用者，任何人都能覆盖分析结果。新版 AnalysisGateway v1（main `1f909dd`）已定义结果信封，但把“结果接纳的服务身份”留作占位 `MOCK(AG-M07)`。Cloud 目前还没有任何分析任务或结果写入路由（AG-M05），所以现在是先立规矩、再开口子的时机。

首版业务范围已定“原件留场馆、云端按需同步”“AI 预标注 + 人工确认、教练复核后发布”（Notion P0｜确认首版业务范围，2026-12-10）。分析大概率在场馆 Edge 执行，结果必须上行到 Cloud，因此需要明确：谁能交结果、交给哪个任务、重复或过期的提交怎么处理、Mock 结果能不能进 Cloud。

## What Changes

- 新增能力 `analysis-result-ingest`：结果接纳的逻辑操作 `submit_result`（传输无关）与 Cloud 侧必须执行的身份、归属、版本、幂等和发布前置检查。
- 明确入口形态（Q1）：只保留“执行方上行候选结果”这一种入口，不设通用回调或 Webhook，不接受匿名或 User 会话提交。
- 明确调用身份（Q2）：场馆执行方使用现有 `EdgeCredential` 节点身份，并且必须与 Cloud 分派时固定的执行节点一致。
- 绑定规则：每次提交必须携带并通过校验的 `analysis_task_id`、`analysis_run_id` + `attempt`、`(input_id, input_revision)`、`analysis_profile` 与 `VersionManifest`；对应无效身份、越域、过期运行、旧 revision、终态任务和同键异内容的拒绝方式。
- 接纳不等于发布：接纳后的结果是候选结果，状态 `pending_review`，发布由教练复核等独立授权完成，入口本身不授予任何读权限或公开权限。
- Mock 结果（Q4）：仅在显式测试配置下可被接纳，并且永远不能发布。
- 个人上传来源在 v1 不经此入口上行，待 AG-M02 / PU-5 定稿。
- Apply 交付（Q3）：契约文档章节、ADR 0006、`result-submission` 与 `result-receipt` JSON Schema 和样例、新增错误码登记、一致性测试，以及“Cloud 目前不暴露任何结果写入路由”的守卫测试；登记表把 AG-M07 改为 `replaced`，把本约束写进 AG-M05 的退出条件。

**不包含**：Cloud 表、迁移、路由与持久化（AG-M05）；任务下发与结果上行的同步通道（AG-M06）；Cloud 侧分析执行方的身份；mTLS 或请求签名；Edge / Workbench 代码；个人来源归属（AG-M02）。

## Capabilities

### New Capabilities

- `analysis-result-ingest`：分析结果进入 Cloud 的唯一入口及其服务身份、归属、版本和重放约束。

### Modified Capabilities

无。`analysis-gateway-contract` 只按其“同一主版本内只增登记项”规则新增错误码，不改核心 Schema。

## Impact

| 范围 | 本 Change | 后续 |
| --- | --- | --- |
| `docs/contracts/` | `analysis-gateway-v1.md` 新增“结果接纳”章节；`analysis-gateway/v1/` 新增两份 Schema、样例与错误码登记 | Cloud 实施 Change（AG-M05）实现 HTTP 绑定时以此为准 |
| `docs/decisions/` | ADR 0006 草案（待批准） | 生产前复审 mTLS / 请求签名 |
| `services/cloud/tests/` | 结果提交 Schema 一致性测试；无结果写入路由的守卫测试 | AG-M05 把守卫测试替换为鉴权矩阵测试 |
| Mock 登记 | AG-M07 → `replaced`；AG-M05 退出条件追加本规格 | 不新增 AG-M 条目 |
| Edge（Mike） | 无代码变更。ES-05 上行结果时须使用节点凭据并携带运行标识 | 共享契约变更，PR 邀请 Mike 评审 |
| CI / Ruleset | 沿用 Cloud `test` Job，不改工作流 | — |

依据：[AnalysisGateway v1 契约](../../../docs/contracts/analysis-gateway-v1.md) · [云边同步 v1 权威表](../../../docs/architecture/cloud-edge-sync-v1.md#authority) · [Cloud RBAC](../../../docs/contracts/cloud-rbac.md) · Notion「P0｜建立新版分析结果入口的服务身份约束」「P0｜现状审计报告（2026-11-06）F-02」。
