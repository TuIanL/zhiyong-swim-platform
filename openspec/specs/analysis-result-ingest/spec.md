# analysis-result-ingest Specification

## Purpose

规范场馆执行方通过 `submit_result` 向 Cloud 提交候选分析结果的身份、分派绑定、拒绝顺序、幂等接纳与复核边界。

## Requirements

### Requirement: 结果只能经执行方上行入口进入 Cloud

Cloud SHALL 只通过逻辑操作 `submit_result` 接纳分析结果，调用方 MUST 是该任务分派时固定的执行方。Cloud MUST NOT 提供通用回调、Webhook 或匿名结果写入接口；在实现 `submit_result` 之前，Cloud MUST NOT 暴露任何分析结果写入路由。

#### Scenario: 匿名提交
- **WHEN** 请求不带凭据提交结果
- **THEN** Cloud MUST 返回 401 `edge_unauthorized`，无任何写入

#### Scenario: 用户会话提交
- **WHEN** 请求携带有效的 User Bearer 会话提交结果
- **THEN** Cloud MUST 返回 401 `edge_unauthorized`，User 角色 MUST NOT 获得结果写入能力

#### Scenario: 实现前无写入路由
- **WHEN** Cloud 尚未实施 `submit_result`
- **THEN** Cloud 路由表 MUST NOT 含任何接受 POST、PUT 或 PATCH 的分析结果路径，守卫测试 MUST 检查这一点

### Requirement: 场馆执行方以分派节点身份提交

场馆执行方 SHALL 使用现有 `EdgeCredential` 节点身份。Cloud MUST 校验凭据有效（未过期、未撤销、代次为当前、节点为 active），并 MUST 以凭据绑定的 Tenant、Site、EdgeNode 与分派记录比对。请求中的归属字段只作声明。

#### Scenario: 凭据失效
- **WHEN** 凭据过期、被撤销、代次落后或节点已停用
- **THEN** Cloud MUST 返回 401 `edge_unauthorized`，无副作用

#### Scenario: 越域任务
- **WHEN** 任务不存在，或任务不属于凭据绑定的 Tenant/Site
- **THEN** Cloud MUST 返回 404，不暴露任务是否存在

#### Scenario: 同场馆其他节点
- **WHEN** 任务属于同一 Site，但分派给另一节点
- **THEN** Cloud MUST 返回 403 `executor_mismatch`，不写入结果

### Requirement: 提交绑定运行、输入版本与 Profile

每次提交 SHALL 携带 `analysis_task_id`、`analysis_run_id`、`attempt`、`input_id`、`input_revision`、`analysis_profile`、`result_digest` 与完整 `AnalysisResult`。Cloud MUST 以分派记录为准校验这些值。

#### Scenario: 过期运行
- **WHEN** 该运行尚无已接纳结果，且它不是该任务的最新运行或已不在 `running`
- **THEN** Cloud MUST 返回 409 `stale_run`，原结果与任务状态不变

#### Scenario: 输入版本不符
- **WHEN** `input_revision` 与分派时固定的 revision 不同
- **THEN** Cloud MUST 返回 409 `input_revision_mismatch`

#### Scenario: Profile 不符
- **WHEN** `analysis_profile` 与分派时固定的 Profile 不同
- **THEN** Cloud MUST 返回 409 `profile_mismatch`

#### Scenario: 结果不合法
- **WHEN** 结果不符合 AnalysisGateway v1 Schema 或缺少 `VersionManifest`
- **THEN** Cloud MUST 返回 422 `validation_failed`，不接纳

### Requirement: 结果提交幂等且接纳后不可覆盖

同一运行的结果 SHALL 以 `result_digest`（规范化 `AnalysisResult` 的 SHA-256）判定是否为重放。接纳后的结果 MUST NOT 被修改或替换；重新分析 MUST 创建新任务。

#### Scenario: 相同内容重放
- **WHEN** 该运行已有已接纳结果，执行方以相同身份、相同绑定和相同 `result_digest` 再次提交
- **THEN** Cloud MUST 返回 200 与原收据，不产生新写入，即使运行与任务此时已为 `succeeded`

#### Scenario: 同一运行不同内容
- **WHEN** 该运行已有已接纳结果，提交的 `result_digest` 与之不同
- **THEN** Cloud MUST 返回 409 `result_conflict`，原结果保持不变

#### Scenario: 终态任务
- **WHEN** 该运行尚无已接纳结果，且任务已为 `cancelled` 或 `failed`
- **THEN** Cloud MUST 返回 409 `invalid_state_transition`，不写入结果

#### Scenario: 原子接纳
- **WHEN** 结果首次通过全部校验
- **THEN** Cloud MUST 在同一事务内写入结果、把运行与任务推进到 `succeeded` 并保存收据

### Requirement: 拒绝条件按固定顺序判定

Cloud SHALL 按以下顺序判定，命中第一条即返回，后续条件不再评估：① 凭据有效性（401 `edge_unauthorized`）；② 任务在凭据 Tenant/Site 范围内（404）；③ 分派节点一致（403 `executor_mismatch`）；④ 提交与结果 Schema、Mock 配置与来源限制（422）；⑤ 输入 revision 与 Profile 绑定（409 `input_revision_mismatch` / `profile_mismatch`）；⑥ 该运行是否已有已接纳结果：同摘要返回 200 原收据，异摘要返回 409 `result_conflict`；⑦ 任务终态（409 `invalid_state_transition`）；⑧ 运行是否为最新且 `running`（409 `stale_run`）；⑨ 原子接纳。

#### Scenario: 成功后重放优先于运行状态
- **WHEN** 运行已因首次接纳进入 `succeeded`，执行方以相同摘要重投
- **THEN** Cloud MUST 按第 ⑥ 步返回 200 与原收据，MUST NOT 返回 `stale_run`

#### Scenario: 成功后异摘要
- **WHEN** 运行已因首次接纳进入 `succeeded`，执行方以不同摘要提交
- **THEN** Cloud MUST 返回 409 `result_conflict`，MUST NOT 返回 `stale_run`

#### Scenario: 终态与过期同时成立
- **WHEN** 运行尚无已接纳结果，任务已 `cancelled` 且该运行也不是最新运行
- **THEN** Cloud MUST 返回 409 `invalid_state_transition`

### Requirement: 接纳的结果只是待复核候选

被接纳的结果 SHALL 处于 `pending_review`。结果收据 SHALL 是 AnalysisGateway v1 顶层文档，携带 `contract: "analysis-gateway"` 与 `contract_version: 1`。`submit_result` MUST NOT 发布结果、授予读权限、生成公开链接或创建派生媒体；发布须经独立授权的复核操作。

#### Scenario: 收据携带契约版本
- **WHEN** Cloud 返回结果收据
- **THEN** 收据 MUST 携带 `contract` 与 `contract_version: 1`，缺失时校验 MUST 失败

#### Scenario: 接纳后读取权限不变
- **WHEN** 结果被接纳
- **THEN** 结果状态 MUST 为 `pending_review`，任何既有读授权 MUST NOT 因接纳而扩大

### Requirement: Mock 结果与个人来源受限

`provenance.kind = mock` 或 Profile 为 `mock.synthetic` 的结果 SHALL 仅在 Cloud 显式测试配置下被接纳，并 MUST 带 Mock 标识保存且永远不能发布。`source.kind = personal_upload` 的结果在 v1 MUST NOT 经此入口上行。

#### Scenario: 生产配置拒绝 Mock
- **WHEN** 未开启测试配置时提交 Mock 结果
- **THEN** Cloud MUST 返回 422 `mock_result_rejected`

#### Scenario: 测试配置下的 Mock 不可发布
- **WHEN** 测试配置下接纳了 Mock 结果，随后有人尝试发布
- **THEN** 发布 MUST 被拒绝，结果保持 Mock 标识

#### Scenario: 个人来源上行
- **WHEN** 提交的结果对应 `source.kind = personal_upload` 的输入
- **THEN** Cloud MUST 返回 422 `source_not_ingestible`
