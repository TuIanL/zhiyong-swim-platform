# Tasks

## 1. 前置核对与边界登记

- [ ] 1.1 确认 PR #24 已合并，重新核对迁移链与采集投影。（PR 1；验收：合并后 main 的 migration head、`models.py` 和正常 `capture.recorded` 投影字段已核对；新迁移 `down_revision` 指向合并后的实际 head；仅 `applied` 且 Tenant/Site/Session/Node/Device/`capture_id` 全匹配的记录可作为任务来源。）
- [ ] 1.2 按负责人结论复核 Q1、Q2、Q3、Q6、Q8、Q9，并更新 PR 1 设计口径。（PR 1；依赖 Q1=A、Q2=A、Q3=A、Q6 经 Mike 确认、Q8=A、Q9=A；验收：无未确认的传输、权限、媒体绑定或 run/submit 状态歧义进入实现。）
- [ ] 1.3 对照合并后 main 与 PR #24 的最新 `placeholders.json` 复核登记状态。（PR 1；验收：确认 AG-M05/AG-M06/AG-M08/AG-M09 当前状态；本 Change 不新增生产占位或 Mock 实现，现有测试 Mock 继续保留 Mock 来源与登记 ID；若 Apply 新增任何占位/Mock，先用届时下一个未用 AG-Mnn 登记原因、替换方案、退出条件和负责任务，再添加引用。）

## 2. PR 1：AnalysisTask、Edge 绑定与结果接纳（AG-M05）

- [ ] 2.1 实现 User 任务创建、不可变快照和固定分派。（PR 1；规格：`cloud-analysis-task`；依赖 Q3=A、Q6、Q8=A；验收：仅当前 Owner/Admin 或 S-manage Coach 可对匹配 `applied` capture 建任务；同键同参重放返回原任务、同键异参冲突；Cloud 生成 `input_id`/revision，固定登记 Profile 与 capture 所属 EdgeNode；快照或媒体元数据不匹配时无新增写入。）
- [ ] 2.2 实现 EdgeCredential 任务/取消轮询、事件上报与运行绑定。（PR 1；规格：`cloud-analysis-task`；依赖 Q1=A、Q9=A；验收：仅当前凭据 Node 看到分派任务和取消请求；`run_started` 外层固定 VersionManifest；Cloud 产生连续 AnalysisEvent sequence，等义重放不重复写，缺口、跨任务 run ID、错误 attempt 与非法状态迁移均拒绝且无部分写入。）
- [ ] 2.3 实现 Cloud 取消请求与 Edge 停止确认。（PR 1；规格：`cloud-analysis-task`；验收：User cancel 只登记请求；运行中须收到同 run/attempt 的 `run_finished(cancelled)` 后才写 `cancelled`；无 run 的 queued task 须经 Edge 确认后终结；成功接纳先于停止确认时保持 `succeeded`。）
- [ ] 2.4 实现 `submit_result` 严格 ①–⑨ 判定、错误信封与绑定拒绝。（PR 1；规格：`analysis-result-ingest`；依赖 Q1=A、Q2=A、Q9=A；验收：只有有效 EdgeCredential 分派 Node 可提交；Cloud 重算摘要；input_id/revision 错误映射 `input_revision_mismatch`，Profile 错误映射 `profile_mismatch`，attempt/VersionManifest 绑定错映射 `stale_run`；有效结构下摘要重算不符返回 422 `validation_failed`；首接纳原子写结果、收据、审计和状态。）
- [ ] 2.5 建立完整契约一致性测试和 AG-M05 鉴权矩阵，替换路由守卫测试。（PR 1；规格：`analysis-result-ingest`，AG-M05 退出条件；验收逐项断言：①契约一致性；②成功后同摘要重放返回原收据且无写入；③成功后异摘要返回 `result_conflict`；④终态与过期同时成立时唯一返回 `invalid_state_transition`；⑤第 ④ 步 Schema/VersionManifest、Mock、personal_upload 多拒绝只按 `validation_failed` → `mock_result_rejected` → `source_not_ingestible` 返回第一项；⑥第 ⑤ 步 input_id/revision 与 Profile 同时不符只返回 `input_revision_mismatch`；⑦匿名/User/失效凭据 401、越域隐藏任务 404、同域错 Node 403；⑧传输错误信封及兼容策略有契约断言；⑨已接纳运行携原摘要但 input_id/revision、attempt 或 VersionManifest 不符时拒绝且无新增写入；⑩Cloud 摘要不符响应有断言。）
- [ ] 2.6 为摘要生成跨端测试向量并复核协议范围。（PR 1；规格：`analysis-result-ingest`；依赖 Q2=A；验收：在 `docs/contracts/analysis-gateway/v1/` 放置至少含浮点、整数、中文、嵌套 `extensions` 的原 JSON、规范化 UTF-8 字节和 SHA-256 向量；Cloud/Edge 对所有向量得到相同字节与摘要；`/api/v1/edge/sync` v1 白名单不含分析事件且 AG-M06 仍为 open。）
- [ ] 2.7 满足 AG-M05 退出条件后移除其活动标记并登记为 replaced。（PR 1；规格：`analysis-result-ingest`；验收：2.4–2.6 全部通过，路由已由鉴权矩阵覆盖且错误/摘要/绑定向量齐全后，才从活动引用中移除 AG-M05 并在 `placeholders.json` 标为 `replaced`；未满足任一退出条件不得关闭。）

## 3. PR 2：ReportData、发布、查询和 OpenAPI（AG-M08）

- [ ] 3.1 登记 ReportData v1 Schema 与正反样例。（PR 2；规格：`analysis-report`；依赖 Q4=A；验收：在 `docs/contracts/analysis-gateway/v1/` 登记封闭 Schema、一个有效样例及覆盖缺字段/未知字段/错绑定/错误版本的无效样例；样例均被一致性校验器按预期接受或拒绝。）
- [ ] 3.2 从已接纳 AnalysisResult 确定性派生并持久化 ReportData。（PR 2；规格：`analysis-report`；验收：相同结果摘要、输入快照和 Schema 版本派生的内容字节一致；报告包含指标 availability/reason、质量门禁、诊断及原 review_state、证据范围、完整 VersionManifest、来源与任务/run/input 绑定；Cloud 不信任或拉取 Edge 本地 `report_data_ref` 正文。）
- [ ] 3.3 实现 Mock 报告标识与永久禁发。（PR 2；规格：`analysis-report`，既有 `analysis-result-ingest` Mock 规则；验收：测试配置下接纳的 Mock 结果生成的报告仍含 `provenance.kind=mock`、显示“Mock / 非真实分析”和登记 ID；发布尝试被拒且不存在 published 状态/时间或额外权限。）
- [ ] 3.4 实现整份报告发布与撤回。（PR 2；规格：`analysis-report`；依赖 Q3=A、Q5=A；验收：当前具 S-manage 的真实报告操作人可发布/撤回，服务端记录操作者和时间；报告内容不可改写；无权操作、Mock、无成功结果或不适用状态均拒绝且不改变状态。）
- [ ] 3.5 实现 Session/采集/任务/事件/结果/报告只读查询和 OpenAPI Schema。（PR 2；规格：`cloud-analysis-task`、`analysis-report`；验收：每条 route 在 `docs/contracts/openapi.json` 有唯一稳定 operationId、完整响应与错误 Schema、安全声明；Session 列表支持 capture_id 过滤和现有 cursor；事件按 `after_sequence` 严格续取；任务/结果/报告读取每次复核 S-read/A-read，Athlete 分支未提前开放。）
- [ ] 3.6 满足 AG-M08 退出条件后移除其活动标记并登记为 replaced。（PR 2；规格：`analysis-report`；验收：3.1 的 Schema 已登记且有效/无效样例均通过预期断言，3.2–3.5 的真实数据链和 Mock 禁发行为通过后，才移除活动 AG-M08 引用并在 `placeholders.json` 标为 `replaced`；未满足任一退出条件不得关闭。）
- [ ] 3.7 验证 AG-M06 与 AG-M09 仍保持 open。（PR 2；规格：`cloud-analysis-task`、`analysis-report`；验收：AG-M06 因独立 HTTP 方案未扩展同步 v1 而保持 open；AG-M09 因 Athlete/Coach 关系及本人读取不在本 Change 而保持 open；两项均无错误关闭或改写退出条件。）

## 4. 集成验收

- [ ] 4.1 在 PR 2 集成分支运行 OpenSpec strict 与差异空白检查。（PR 2；规格：本 Change 全部 Delta；验收：`OPENSPEC_TELEMETRY=0 openspec validate add-cloud-analysis-task-and-report --strict`、`OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` 和 `git diff --check` 全部成功，并记录实际输出。）
- [ ] 4.2 完成端到端联调断言。（PR 2；规格：`cloud-analysis-task`、`analysis-result-ingest`、`analysis-report`；验收：从已接纳 capture 建任务、Edge 拉取、run/event 续取、结果原子接纳、ReportData 查询、发布/撤回全链路通过；不同 Node、权限撤销、断网同键重试、Mock 禁发和结果重放负向场景均有断言。）
