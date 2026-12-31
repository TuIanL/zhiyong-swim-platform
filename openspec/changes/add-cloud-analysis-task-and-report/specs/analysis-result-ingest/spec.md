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
- **WHEN** Cloud 尚未实施 `submit_result`
- **THEN** Cloud 路由表 MUST NOT 含任何接受 POST、PUT 或 PATCH 的分析结果路径，守卫测试 MUST 检查这一点

#### Scenario: 实施后只有 submit_result 写入路由
- **WHEN** Cloud 已实施 `submit_result`
- **THEN** Cloud 路由表 MUST 只有该逻辑操作可接受 AnalysisResult 写入，且该路由 MUST 要求有效 EdgeCredential；守卫测试 MUST 检查不存在通用回调、Webhook、匿名写入或其他接受 POST、PUT、PATCH 的分析结果路径

## ADDED Requirements

### Requirement: Cloud 按 RFC 8785 JCS 字节校验结果摘要（依赖已决定 Q2）
Cloud SHALL 对完整 `AnalysisResult` 使用 RFC 8785 JSON Canonicalization Scheme（JCS）规范化，编码为 UTF-8 并计算 SHA-256；不得把外层 submission envelope 纳入 `result_digest`。数值按 JCS 的 IEEE-754 binary64/ECMAScript 序列化规则处理，拒绝 NaN/Infinity 和不能无歧义表示的值；整数仍为 JSON number 且范围在 ±(2^53−1)，浮点使用 JCS 最短往返格式并将 -0 规范化为 0；Unicode 不作 NFC 等额外归一化，键按 UTF-16 code unit 排序，字符串按 JCS 规则转义后编码，拒绝孤立 surrogate。

#### Scenario: 摘要与重算不符
- **WHEN** 提交的 `result_digest` 与 Cloud 重算摘要不一致
- **THEN** Cloud MUST 在第 ④ 步返回 422 `validation_failed`，不写入结果、收据、审计、事件或状态变更

#### Scenario: 跨端规范化向量一致
- **WHEN** Cloud 与 Edge 对登记的有效向量（含浮点、整数、中文及嵌套 `extensions`）计算摘要
- **THEN** 双方 MUST 得到相同规范化 UTF-8 字节与 SHA-256；非法数字、不能按 JCS 序列化的输入 MUST 被拒绝

### Requirement: 同一步拒绝条件返回唯一错误
Cloud SHALL 保留主规格的步骤 ① 至 ⑨；第 ④ 步 SHALL 按 `Schema/VersionManifest → 摘要重算 → Mock → personal_upload` 的顺序检查；同一步存在多个拒绝条件时 MUST 按登记优先级返回唯一响应，且不得继续到后续步骤。

#### Scenario: 第 ④ 步多项拒绝同时成立
- **WHEN** Schema/VersionManifest 无效、摘要重算不符、Mock 生产配置被禁或个人来源等第 ④ 步条件同时成立
- **THEN** Cloud MUST 仅按 `validation_failed` → `mock_result_rejected` → `source_not_ingestible` 的优先级返回第一项（Schema/VersionManifest 与摘要重算均映射 `validation_failed`），且无任何写入

#### Scenario: 第 ⑤ 步 revision 与 Profile 同时不符
- **WHEN** 提交的 `input_id`/`input_revision` 与分派绑定不符且 Profile 也不符
- **THEN** Cloud MUST 返回 409 `input_revision_mismatch`，MUST NOT 返回 `profile_mismatch`，且不写入

### Requirement: 已接纳运行的重放先校验完整绑定（依赖已决定 Q10=A）
Cloud 在返回已接纳结果的幂等收据前 SHALL 校验分派执行方、任务、运行、attempt、输入引用、Profile 与 VersionManifest；任何绑定不符 MUST 被拒绝且不得新增写入。第 ⑥ 步前的 input 引用错误按 `input_revision_mismatch` 返回，运行归属、attempt 或 VersionManifest 与已接纳 Run 不符按 `stale_run` 返回。

#### Scenario: 已接纳结果等义重放
- **WHEN** 同一执行方对同一已接纳运行提交相同完整绑定与相同摘要
- **THEN** Cloud MUST 按步骤 ⑥ 返回原 200 收据且不新增结果、收据或审计写入

#### Scenario: 已接纳运行携带原摘要但绑定错误
- **WHEN** 已接纳运行的重投携带原 `result_digest`，但 `input_id`/`input_revision`、`analysis_run_id`、`attempt` 或完整 VersionManifest 与分派/运行记录不符
- **THEN** Cloud MUST 在幂等收据返回前拒绝；按已决定 Q10=A，输入引用错误返回 409 `input_revision_mismatch`，运行关联、attempt 或运行清单错误返回 409 `stale_run`，且不新增写入

#### Scenario: 绑定拒绝仅标出不符字段
- **WHEN** Cloud 因输入或运行绑定预检不符返回 409 `input_revision_mismatch` 或 409 `stale_run`
- **THEN** Cloud MUST 在 `details.extensions` 的 `zhiyong.binding_mismatch` 中仅给出首个不符项（`input_id`、`input_revision`、`analysis_run_id`、`attempt` 或 `version_manifest`），不得回显绑定值。忽略扩展 MUST 不改变错误语义

### Requirement: 首次结果接纳与审计原子提交（依赖已决定 Q9=B）
Cloud 对首次有效结果的接纳 SHALL 在一个事务中保存完整 AnalysisResult、原始收据和审计记录，并按现有判定顺序推进运行与任务。成功调用 `submit_result` 时已接纳 Run MUST 仍为 `running`；Cloud 在第 ⑨ 步推进 Run 与 Task 到 `succeeded` 并生成对应的成功结束事件。

#### Scenario: 完整接纳
- **WHEN** 首次提交通过 `analysis-result-ingest` 判定顺序第 ① 至 ⑧ 步并进入第 ⑨ 步，且 Run 仍为 `running`
- **THEN** Cloud MUST 原子写入结果、`pending_review` 收据及审计记录，推进运行与任务到 `succeeded`，并依次追加该 Run 的 `run_finished(state=succeeded)` 与任务 `state_changed(succeeded)` 事件

#### Scenario: 接纳任一写入失败
- **WHEN** 第 ⑨ 步写入结果、收据、审计、成功结束事件或状态期间发生事务失败
- **THEN** Cloud MUST 回滚本次全部写入，保留既有任务、运行和结果状态，且不得产生可重放为成功的部分收据
