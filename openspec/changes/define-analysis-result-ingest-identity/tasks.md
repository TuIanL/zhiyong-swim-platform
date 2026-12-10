# Tasks

**状态：负责人已于 2026-12-10 批准 Q1–Q4 均为 A，并授权 Apply。**

实施方为 Codex。Verify 由另一会话独立复审。

允许修改：`docs/contracts/analysis-gateway-v1.md`（仅新增“结果接纳”节及“安全、权威与消费者”节中 AG-M07 一句）、`docs/contracts/analysis-gateway/v1/**`、`docs/decisions/0006-analysis-result-ingest-identity.md`、`docs/architecture/cloud-edge-sync-v1.md`（仅权威表“分析执行”行追加链接）、`services/cloud/tests/test_analysis_gateway_contract.py`、新增 `services/cloud/tests/test_analysis_result_ingest_guard.py`、本 Change 的 `tasks.md` 与 `mock-register.md`。

禁止修改：`services/cloud/src/**`、迁移、OpenAPI 快照、`services/edge-runtime/**`、`apps/**`、`deploy/**`、`.github/**`、根依赖与锁文件。

## 1. 负责人决策记录

- [x] 1.1 在 [design.md](design.md#decision-signoff) 记录负责人对 Q1–Q4 的实际选择（均为 A，2026-12-10）；所选即提案建议，Spec 无需修订。

## 2. Schema 与登记

- [x] 2.1 新增 `result-submission.schema.json`：`contract`、`contract_version: 1`、`analysis_task_id`、`analysis_run_id`、`attempt`、`input_id`、`input_revision`、`analysis_profile`、`result_digest`（SHA-256）、`result`（`$ref` 现有 `result.schema.json`）；拒绝未知字段；不含 Tenant/Site/Node 等可伪造归属字段以外的凭据或路径。
- [x] 2.2 新增 `result-receipt.schema.json`：`analysis_task_id`、`analysis_run_id`、`attempt`、`result_digest`、`review_state`（v1 只允许 `pending_review`）、`accepted_at`、`provenance_kind`。
- [x] 2.3 在 `profiles.json` 的 `error_codes` 追加：`edge_unauthorized`、`executor_mismatch`、`stale_run`、`input_revision_mismatch`、`profile_mismatch`、`result_conflict`、`mock_result_rejected`、`source_not_ingestible`。只追加，不改已有码。
- [x] 2.4 `placeholders.json`：AG-M07 改为 `replaced`，`follow_up.notion_url` 改为 P0 卡 <https://app.notion.com/p/410f602574aa81c99de4d2415349917c>；AG-M05 的 `exit_criteria` 追加“Cloud 实施满足 `analysis-result-ingest` 规格并以鉴权矩阵测试替换守卫测试”。

## 3. 样例

- [x] 3.1 `examples/valid/`：Mock 结果提交、对应收据。
- [x] 3.2 `examples/invalid/`（文件名以原因命名）：缺 `analysis_run_id`、缺 `input_revision`、`result_digest` 非 64 位十六进制、携带未知字段、收据 `review_state = published`、嵌套结果缺 `VersionManifest`。

## 4. 测试

- [x] 4.1 在 `test_analysis_gateway_contract.py` 中纳入新 Schema 与样例（沿用现有 valid / invalid 机制），并断言新增错误码已登记。
- [x] 4.2 新增 `test_analysis_result_ingest_guard.py`：枚举 Cloud FastAPI 应用路由，断言不存在路径含 `analysis` 或 `result` 且方法为 POST / PUT / PATCH 的路由。文件头带 `# MOCK(AG-M05): Cloud 结果写入尚未实现；实施 Change 须以鉴权矩阵测试替换本守卫`。
- [x] 4.3 确认 Mock 标记一致性测试通过：AG-M07 `replaced` 后活动文件中不再出现 `MOCK(AG-M07)`（`docs/contracts/analysis-gateway-v1.md` 中原标记一并移除并改为链接本规格）。

## 5. 文档

- [x] 5.1 `analysis-gateway-v1.md` 新增“结果接纳”节：入口形态、身份与拒绝矩阵、绑定与重放矩阵、`pending_review`、Mock 与个人来源规则、与 AG-M05 / AG-M06 的关系。
- [x] 5.2 ADR 0006 草案（状态：待批准），记录 D1–D8 与 Q1–Q4 实际选择、未决事项（mTLS / 签名、Cloud 侧执行方身份、个人来源上行）。
- [x] 5.3 `cloud-edge-sync-v1.md` 权威表“分析执行”行追加指向本规格的链接，不改其他内容。

## 6. 校验与交接

- [x] 6.1 `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-result-ingest-identity --strict` 与 `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict`。
- [x] 6.2 `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py services/cloud/tests/test_analysis_result_ingest_guard.py -q` 与全量 `python -m pytest`，记录实际命令、通过与跳过数。
- [x] 6.3 检查新增 Markdown 链接与锚点、`git diff --check`；在 PR 中邀请 Mike 评审（共享契约变更）。

## 7. 第一轮 Verify 修复（负责人 2026-12-10 选择 Q5–Q7 均为 A）

本节额外允许修改：`docs/decisions/0005-analysis-gateway-contract.md`（仅把两处 `MOCK(AG-M07)` 改为普通引用），以及 `docs/verification/analysis-result-ingest-identity-apply.md`（追加修复记录）。不得修改 `verification.md`。

- [x] 7.1 B01：按 Spec“拒绝条件按固定顺序判定”更新契约“结果接纳”节的拒绝矩阵与顺序说明；补样例或测试能表达的部分（顺序本身由 AG-M05 实施测试覆盖，在 AG-M05 退出条件中写明须覆盖成功后重放、成功后异摘要、终态与过期重叠三种场景）。
- [x] 7.2 B02：`result-receipt.schema.json` 增加必填 `contract: "analysis-gateway"` 与 `contract_version: 1`；更新有效样例；新增反例 `result-receipt--missing-contract-version.json`；登记到 AG-M01 `example_files`。
- [x] 7.3 W01：守卫测试递归遍历 `Mount`/子应用与 `APIRouter` 包含的路由，用拼接后的完整路径判断；补一个进程内挂载子应用的负向用例，断言守卫能抓到。
- [x] 7.4 W02：ADR 0005 两处 `MOCK(AG-M07)` 改为“AG-M07（已由 ADR 0006 替换）”，删除一致性测试中对 ADR 0005 的特例分支。
- [x] 7.5 W03：契约“结果接纳”节写明八个新错误码是逻辑拒绝结果，传输错误信封由 AG-M05 定义；`common.schema.json` 的错误枚举不在本 Change 扩展。AG-M05 `exit_criteria` 追加：错误信封与兼容策略、`input_id`/`attempt`/清单绑定失败的错误映射、404 隐藏行为。
- [x] 7.6 S01：AG-M05 `exit_criteria` 追加摘要规范化字节规则、Cloud 重算校验与摘要不符的响应及跨端测试向量；AG-M06 `exit_criteria` 追加引用同一规则与向量。
- [x] 7.7 重跑第 6 节全部命令，在 Apply 报告追加“第一轮 Verify 修复”一节（改动、命令与实际结果）。
