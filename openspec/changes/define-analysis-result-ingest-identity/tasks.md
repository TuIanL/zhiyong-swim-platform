# Tasks

**状态：Propose，待负责人批准 Q1–Q4。** 以下按建议选项（Q1–Q4 均为 A）编写，批准前全部未实施；若负责人选择其他选项，先修订本清单。

实施方：Codex（模型 6.2 sol high），在负责人授权 Apply 后执行。Verify 由另一会话独立复审。

允许修改：`docs/contracts/analysis-gateway-v1.md`（仅新增“结果接纳”节及“安全、权威与消费者”节中 AG-M07 一句）、`docs/contracts/analysis-gateway/v1/**`、`docs/decisions/0006-analysis-result-ingest-identity.md`、`docs/architecture/cloud-edge-sync-v1.md`（仅权威表“分析执行”行追加链接）、`services/cloud/tests/test_analysis_gateway_contract.py`、新增 `services/cloud/tests/test_analysis_result_ingest_guard.py`、本 Change 的 `tasks.md` 与 `mock-register.md`。

禁止修改：`services/cloud/src/**`、迁移、OpenAPI 快照、`services/edge-runtime/**`、`apps/**`、`deploy/**`、`.github/**`、根依赖与锁文件。

## 1. 负责人决策记录

- [ ] 1.1 在 [design.md](design.md#decision-signoff) 记录负责人对 Q1–Q4 的实际选择与日期，按选择修订 Proposal、Spec 与本清单。

## 2. Schema 与登记

- [ ] 2.1 新增 `result-submission.schema.json`：`contract`、`contract_version: 1`、`analysis_task_id`、`analysis_run_id`、`attempt`、`input_id`、`input_revision`、`analysis_profile`、`result_digest`（SHA-256）、`result`（`$ref` 现有 `result.schema.json`）；拒绝未知字段；不含 Tenant/Site/Node 等可伪造归属字段以外的凭据或路径。
- [ ] 2.2 新增 `result-receipt.schema.json`：`analysis_task_id`、`analysis_run_id`、`attempt`、`result_digest`、`review_state`（v1 只允许 `pending_review`）、`accepted_at`、`provenance_kind`。
- [ ] 2.3 在 `profiles.json` 的 `error_codes` 追加：`edge_unauthorized`、`executor_mismatch`、`stale_run`、`input_revision_mismatch`、`profile_mismatch`、`result_conflict`、`mock_result_rejected`、`source_not_ingestible`。只追加，不改已有码。
- [ ] 2.4 `placeholders.json`：AG-M07 改为 `replaced`，`follow_up.notion_url` 改为 P0 卡 <https://app.notion.com/p/410f602574aa81c99de4d2415349917c>；AG-M05 的 `exit_criteria` 追加“Cloud 实施满足 `analysis-result-ingest` 规格并以鉴权矩阵测试替换守卫测试”。

## 3. 样例

- [ ] 3.1 `examples/valid/`：Mock 结果提交、对应收据。
- [ ] 3.2 `examples/invalid/`（文件名以原因命名）：缺 `analysis_run_id`、缺 `input_revision`、`result_digest` 非 64 位十六进制、携带未知字段、收据 `review_state = published`、嵌套结果缺 `VersionManifest`。

## 4. 测试

- [ ] 4.1 在 `test_analysis_gateway_contract.py` 中纳入新 Schema 与样例（沿用现有 valid / invalid 机制），并断言新增错误码已登记。
- [ ] 4.2 新增 `test_analysis_result_ingest_guard.py`：枚举 Cloud FastAPI 应用路由，断言不存在路径含 `analysis` 或 `result` 且方法为 POST / PUT / PATCH 的路由。文件头带 `# MOCK(AG-M05): Cloud 结果写入尚未实现；实施 Change 须以鉴权矩阵测试替换本守卫`。
- [ ] 4.3 确认 Mock 标记一致性测试通过：AG-M07 `replaced` 后活动文件中不再出现 `MOCK(AG-M07)`（`docs/contracts/analysis-gateway-v1.md` 中原标记一并移除并改为链接本规格）。

## 5. 文档

- [ ] 5.1 `analysis-gateway-v1.md` 新增“结果接纳”节：入口形态、身份与拒绝矩阵、绑定与重放矩阵、`pending_review`、Mock 与个人来源规则、与 AG-M05 / AG-M06 的关系。
- [ ] 5.2 ADR 0006 草案（状态：待批准），记录 D1–D8 与 Q1–Q4 实际选择、未决事项（mTLS / 签名、Cloud 侧执行方身份、个人来源上行）。
- [ ] 5.3 `cloud-edge-sync-v1.md` 权威表“分析执行”行追加指向本规格的链接，不改其他内容。

## 6. 校验与交接

- [ ] 6.1 `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-result-ingest-identity --strict` 与 `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict`。
- [ ] 6.2 `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py services/cloud/tests/test_analysis_result_ingest_guard.py -q` 与全量 `python -m pytest`，记录实际命令、通过与跳过数。
- [ ] 6.3 检查新增 Markdown 链接与锚点、`git diff --check`；在 PR 中邀请 Mike 评审（共享契约变更）。
