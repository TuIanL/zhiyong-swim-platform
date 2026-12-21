# Spec Delta

## MODIFIED Requirements

### Requirement: 结果只能经执行方上行入口进入 Cloud

Cloud SHALL 只通过逻辑操作 `submit_result` 接纳分析结果，调用方 MUST 是该任务分派时固定的执行方。Cloud MUST NOT 提供通用回调、Webhook 或匿名结果写入接口；实施 `submit_result` 后，Cloud MUST 只暴露由有效 EdgeCredential 保护的 `submit_result` 分析结果写入路由，其他分析路由 MUST NOT 接受结果写入。

#### Scenario: 匿名提交
- **WHEN** 请求不带凭据提交结果
- **THEN** Cloud MUST 返回 401 `edge_unauthorized`，无任何写入

#### Scenario: 用户会话提交
- **WHEN** 请求携带有效的 User Bearer 会话提交结果
- **THEN** Cloud MUST 返回 401 `edge_unauthorized`，User 角色 MUST NOT 获得结果写入能力

#### Scenario: 实现前无写入路由
- **WHEN** Cloud 已实施 `submit_result`
- **THEN** Cloud 路由表 MUST 只有该逻辑操作可接受 AnalysisResult 写入，且该路由 MUST 要求有效 EdgeCredential；守卫测试 MUST 检查不存在通用回调、Webhook、匿名写入或其他接受 POST、PUT、PATCH 的分析结果路径

## ADDED Requirements

### Requirement: Cloud 按选定规范化字节校验结果摘要（依赖 Q2=A）
Cloud SHALL 按待负责人决定的 Q2 选定规则重算规范化 `AnalysisResult` 的 SHA-256，并在任何结果或收据写入前比较提交摘要。

#### Scenario: 摘要与重算不符
- **WHEN** 提交的 `result_digest` 与 Cloud 重算摘要不一致
- **THEN** Cloud MUST 返回 422 `validation_failed`，不写入结果、收据、审计、事件或状态变更

#### Scenario: 跨端规范化向量一致
- **WHEN** Cloud 与 Edge 对登记的有效向量（含浮点、整数、中文及嵌套 `extensions`）计算摘要
- **THEN** 双方 MUST 得到相同规范化 UTF-8 字节与 SHA-256；非法数字、不能按选定规则序列化的输入 MUST 被拒绝

### Requirement: 同一步拒绝条件返回唯一错误
Cloud SHALL 保留主规格的步骤 ① 至 ⑨；同一步存在多个拒绝条件时 MUST 按登记优先级返回唯一响应，且不得继续到后续步骤。

#### Scenario: 第 ④ 步多项拒绝同时成立
- **WHEN** Schema/VersionManifest 无效、Mock 生产配置被禁或个人来源等第 ④ 步条件同时成立
- **THEN** Cloud MUST 按 `validation_failed`、`mock_result_rejected`、`source_not_ingestible` 的登记顺序只返回第一项，且无任何写入

#### Scenario: 第 ⑤ 步 revision 与 Profile 同时不符
- **WHEN** 提交的 `input_id`/`input_revision` 与分派绑定不符且 Profile 也不符
- **THEN** Cloud MUST 返回 409 `input_revision_mismatch`，MUST NOT 返回 `profile_mismatch`，且不写入

### Requirement: 已接纳运行的重放先校验完整绑定
Cloud 在返回已接纳结果的幂等收据前 SHALL 校验分派执行方、任务、运行、attempt、输入引用、Profile 与 VersionManifest；任何绑定不符 MUST 被拒绝且不得新增写入。

#### Scenario: 已接纳结果等义重放
- **WHEN** 同一执行方对同一已接纳运行提交相同完整绑定与相同摘要
- **THEN** Cloud MUST 按步骤 ⑥ 返回原 200 收据且不新增结果、收据或审计写入

#### Scenario: 已接纳运行携带原摘要但绑定错误
- **WHEN** 已接纳运行的重投携带原 `result_digest`，但 `input_id`/`input_revision`、`attempt` 或完整 VersionManifest 与分派/运行记录不符
- **THEN** Cloud MUST 在幂等收据返回前拒绝；输入引用错误返回 409 `input_revision_mismatch`，attempt 或运行清单错误返回 409 `stale_run`，且不新增写入

### Requirement: 首次结果接纳与审计原子提交
Cloud 对首次有效结果的接纳 SHALL 在一个事务中保存完整 AnalysisResult、原始收据和审计记录，并按现有判定顺序推进运行与任务。

#### Scenario: 完整接纳
- **WHEN** 首次提交通过 `analysis-result-ingest` 判定顺序第 ① 至 ⑧ 步并进入第 ⑨ 步
- **THEN** Cloud MUST 原子写入结果、`pending_review` 收据及审计记录，并推进运行与任务到 `succeeded`

#### Scenario: 接纳任一写入失败
- **WHEN** 第 ⑨ 步写入结果、收据、审计或状态期间发生事务失败
- **THEN** Cloud MUST 回滚本次全部写入，保留既有任务、运行和结果状态，且不得产生可重放为成功的部分收据
