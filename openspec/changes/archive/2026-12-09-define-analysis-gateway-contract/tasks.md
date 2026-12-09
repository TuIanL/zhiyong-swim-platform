# Tasks

负责人已于 2026-12-08 批准 Q1=B、Q2–Q6=A，并追加 Mock 追踪要求（D11）。本清单是 Apply 的实施与验收计划，未勾选项均未实施。实施只允许修改下列路径：`docs/contracts/analysis-gateway-v1.md`、`docs/contracts/analysis-gateway/v1/**`、`docs/decisions/0005-analysis-gateway-contract.md`、`docs/engineering/monorepo.md`（仅契约与消费者映射段落）、`services/cloud/tests/test_analysis_gateway_contract.py`、本 Change 的 `tasks.md` 与 `mock-register.md`（同步状态），以及在确需新增 dev 依赖时的根 `pyproject.toml` 与 `requirements-dev.lock`。禁止修改 `services/cloud/src/**`、迁移、OpenAPI 快照、`services/edge-runtime/**`、`apps/**`、`deploy/**` 与 `.github/**`。

## 1. 负责人决策记录

- [x] 1.1 在 [design.md 负责人决策](design.md#decision-signoff) 记录 Q1=B、Q2–Q6=A 与 D11 Mock 追踪要求（2026-12-08），并据此修订 Proposal、Spec、Tasks，新增 [mock-register.md](mock-register.md)。

## 2. Schema 与登记表

- [x] 2.1 建立 `docs/contracts/analysis-gateway/v1/`，用 JSON Schema 2020-12 编写 `common.schema.json`（ID、UTC 时间、SHA-256、错误、extensions、VersionManifest、provenance）。
- [x] 2.2 编写 `input-snapshot.schema.json`：`source.kind` 判别联合（`venue_capture`、`personal_upload`）、个人来源禁止场馆字段、`media[]`、`media_ref_kind` 登记、`media_alignment` 条件约束。
- [x] 2.3 编写 `submit-request.schema.json`、`task.schema.json`（含 `AnalysisRun`）、`event.schema.json`、`result.schema.json`（质量门禁、指标可用性条件、诊断、证据、`report_data_ref`）。
- [x] 2.4 编写 `profiles.json` 登记表与其 Schema：仅登记 `mock.synthetic@1`（空参数 Schema、`mock.*` 指标键、`provenance` 只能为 `mock`、诊断复核阈值）；同时登记 v1 错误码、`source.kind`、`media_ref_kind` 的允许值。
- [x] 2.5 依据 [mock-register.md](mock-register.md) 编写 `placeholders.json` 与 `placeholders.schema.json`（字段：`id`、`summary`、`reason`、`replacement`、`exit_criteria`、`owner`、`follow_up`、`status`、`example_files`），初始 AG-M01–AG-M09 全部 `open`；无法加注释的 JSON 样例登记在 `example_files`。

## 3. 样例

- [x] 3.1 `examples/valid/`：场馆单媒体快照、个人上传快照、多媒体 `declared` 快照、提交请求、各状态任务、完整事件序列、Mock 成功结果（含 `available`/`unavailable`/`blocked` 指标与 `needs_review` 诊断）、`failed`（`quality_gate_blocked`）任务。
- [x] 3.2 `examples/invalid/`：每个文件名以预期失败原因命名，至少覆盖——未知字段、错误 `contract_version`、场馆来源缺 ID、个人来源带 `site_id`、未登记 `source.kind`、多媒体缺对齐状态、未登记 Profile、`unavailable` 指标带值、`available` 指标缺值、缺 VersionManifest、结果中出现 URL/路径字段、`failed` 任务缺 `error`。

## 4. 一致性测试

- [x] 4.1 新增 `services/cloud/tests/test_analysis_gateway_contract.py`：加载全部 Schema（含 `$ref` 解析），断言所有 valid 样例通过、所有 invalid 样例失败；不访问数据库或网络。
- [x] 4.2 增加 Schema 难以表达的语义检查：事件序列连续且从 1 开始、终态后无状态迁移、`rerun_of_task_id` 指向不同任务、Mock Profile 结果 `provenance.kind = mock`。
- [x] 4.3 若 `jsonschema` 不在 `requirements-dev.lock`，以固定版本加入 dev 依赖并更新锁文件，在 Apply 报告中注明；确认 Cloud 现有三项 CI 不受影响。
- [x] 4.4 Mock 追踪检查：扫描仓库文本文件（排除 `.git`、`node_modules`、虚拟环境与二进制）中的 `MOCK\(AG-M\d{2}\)`；断言每个 ID 均已登记、`open` 条目有 `replacement`/`exit_criteria`/`follow_up`、`replaced` 条目无残留标记、`example_files` 路径存在；测试代码与 Mock 样例自身也须带标记。残留检查排除 `openspec/changes/**`（含归档）与登记表说明文档，这些位置保留历史记录。

## 5. 文档

- [x] 5.1 编写 `docs/contracts/analysis-gateway-v1.md`：逻辑操作表、对象说明、状态图、错误码、版本与兼容规则、安全边界、消费者（ES-05、PU-2、PU-3）映射、与 [云边同步 v1 权威表](../../../../docs/architecture/cloud-edge-sync-v1.md#authority) 的关系（v1 不扩展同步事件白名单）。
- [x] 5.2 编写 ADR 0005 草案（状态：待批准），记录 D1–D11 与 Q1–Q6 的实际选择，明确未决事项。
- [x] 5.3 在 `docs/engineering/monorepo.md` 的 CI 扩展表补充“契约一致性测试在 Cloud `test` Job 中运行”，并列出本契约的提供者/消费者；不改动其他段落。
- [x] 5.4 在契约文档中加入“Mock 与占位”章节：标记约定、登记表位置、新增/替换流程、Notion 跟进卡链接，并提醒 Edge/Workbench 的 Mock 使用同一标记。

## 6. 校验与交接

- [x] 6.1 运行 `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-gateway-contract --strict` 与 `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict`。
- [x] 6.2 运行 `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py -q` 与全量 `python -m pytest`，记录实际命令、通过/跳过数。
- [x] 6.3 检查新增 Markdown 相对链接与锚点、`git diff --check`。
- [x] 6.4 编写 `docs/verification/analysis-gateway-contract-apply.md`（修改文件清单、命令与结果、未验证项、需负责人决策项），在 PR 中通知 Mike 评审消费者影响。

## 7. Verify 修复

- [x] W1 拦截指标值、单位、错误消息及扩展字符串中的 URL 和本地路径，补结构反例。
- [x] W2 个人来源禁止 Edge 媒体引用和任意深度的场馆扩展键，补结构反例。
- [x] W3 为任务事件、重跑、Profile 来源、诊断复核及指标登记补常驻语义反例。
- [x] W4 强制证据时间范围顺序及 Mock 构建前缀，补语义反例。
- [x] W5 强制任务状态与错误及最近运行一致，补结构反例。

## 8. 第二轮 Verify 修复

- [x] N1 对任意深度的扩展对象键名应用 URL 与本地路径规则，补结构反例。
- [x] N2 使用 UCUM 风格单位代码，更新契约、合法样例与语法回归测试。

## 9. 对接方评审修复

- [x] M1 强制成功运行摘要，补齐运行事件、重试关联与反例。
- [x] M2 登记替换后可保留的测试目录，统一 AG-M03 的退出条件及 CI 校验。

## Requirement / Scenario 验收矩阵

| Requirement | Scenario | 任务 | 证据 |
| --- | --- | --- | --- |
| 唯一权威 Schema 与版本 | 未知字段被拒绝 / 不支持的契约版本 / 命名空间扩展被保留 | 2.1、3.1、3.2、4.1 | invalid: unknown-field、bad-contract-version；valid 带 extensions |
| 不可变且来源真实的输入快照 | 场馆来源完整归属 / 个人来源不得伪造 / 未登记来源 / 同 revision 内容不同 / 多媒体对齐 | 2.2、3.1、3.2、4.1、5.1 | invalid: venue-missing-id、personal-with-site-id、unknown-source-kind、multi-media-no-alignment；revision 冲突为提供者语义，写入契约文档并由未来实现 Change 测试 |
| 提交幂等与 Profile | 同键同参 / 同键异参 / 未登记 Profile / 参数不符 / 输入不可用 | 2.3、2.4、3.2、5.1 | invalid: unknown-profile、bad-parameters；幂等与输入可用性为提供者语义，写入契约文档并由 Mock/实现测试 |
| 生命周期单向 | 非法迁移 / 运行中取消 / 重复取消 / 失败带错误 | 2.3、3.1、3.2、4.2 | 语义检查：终态后无迁移；invalid: failed-without-error |
| 事件连续 | 断点续取 / 缺口 | 2.3、3.1、4.2 | 语义检查：序号连续 |
| 版本清单与来源标记 | Mock 可识别 / 缺清单 | 2.1、2.4、3.2、4.2 | invalid: missing-manifest；语义检查：mock provenance |
| 重跑不覆盖 | 同输入重跑 | 2.3、3.1、4.2 | valid: rerun 任务样例；语义检查 |
| 结果质量与可用性 | 不可用不带值 / 门禁阻断 / 低置信度复核 / 未成功读取结果 | 2.3、3.1、3.2 | invalid: unavailable-with-value、available-without-value、result-with-url；valid: quality-gate-blocked 任务 |
| 契约变更受控 | 一致性测试防回归 / 登记新 Profile | 4.1、5.1、5.2 | pytest 结果；契约文档的兼容规则 |
| Mock 与占位登记 | 未登记标记 / 开放条目缺跟进 / 已替换残留 / Mock 结果展示 | 2.5、4.4、5.4 | pytest 负向用例（临时目录注入未登记标记与残留标记）；契约文档展示要求，由 PU-3/ES-05 消费者测试覆盖 |
