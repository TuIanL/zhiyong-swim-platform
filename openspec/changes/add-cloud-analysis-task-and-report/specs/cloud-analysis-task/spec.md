# Spec Delta

## Purpose

为 Cloud 与场馆 Edge 建立可授权、可恢复的分析任务事实链，使已接纳采集能形成不可变输入快照，并能追踪运行、取消与结果读取。

## ADDED Requirements

### Requirement: 仅已接纳的场馆采集可创建分析任务（依赖 Q3=A、Q6、Q8=A）
Cloud SHALL 只为 Inbox 中正常接纳且归属一致的 `capture.recorded` 创建 `venue_capture` AnalysisInputSnapshot 和 AnalysisTask；客户端不得提交或覆盖快照归属及执行方。

#### Scenario: 创建任务并固定来源
- **WHEN** 有权限的用户为同机构、场馆、Session、Node、Device 与 `capture_id` 均匹配的 `applied` 采集事实提交合法 Profile 请求
- **THEN** Cloud MUST 创建新 `input_id`/`input_revision`、固定该采集的 EdgeNode 与登记的 Profile，并持久化 AnalysisGateway v1 `accepted` AnalysisTask；快照与分派来源此后不可改写

#### Scenario: 拒绝冲突或越域采集
- **WHEN** 对应 Inbox 事实缺失、为 `conflict_recorded`、或其 Tenant/Site/Session/Node/Device/`capture_id` 任一与请求或媒体来源不符
- **THEN** Cloud MUST 返回不泄露越域资源存在性的错误，且不得写入快照、任务或幂等记录

#### Scenario: 客户端不能自报绑定字段
- **WHEN** 请求体试图指定 `input_id`、`input_revision`、Tenant、Site、Session、Node、Device、执行方或 AnalysisInputSnapshot
- **THEN** Cloud MUST 拒绝该请求且不创建任务

### Requirement: 创建者权限与 submit 幂等语义一致（依赖 Q3=A）
AnalysisTask 创建 SHALL 使用当前 User 会话与 Session 资源授权；创建幂等键 SHALL 按 AnalysisGateway v1 `submit` 语义绑定当前主体、作用域与请求内容。

#### Scenario: Owner/Admin 与 S-manage Coach 创建
- **WHEN** 本机构 Owner/Admin，或对该 Session 具当前 S-manage 的 Coach，为合法已接纳采集请求创建任务
- **THEN** Cloud MUST 允许创建并由服务端确定主体和来源；Coach 权限 MUST 按当前 Session 及现有 S-manage 谓词实时校验

#### Scenario: Athlete 或无 S-manage 的 Coach 创建
- **WHEN** Athlete 或只具 S-read、无 S-manage 的 Coach 请求创建任务
- **THEN** Cloud MUST 拒绝创建且不留下任何持久化记录

#### Scenario: 创建请求幂等重放
- **WHEN** 同一主体和作用域使用相同幂等键及相同请求重放，或以相同键提交不同请求
- **THEN** 前者 MUST 返回原 AnalysisTask 且不新增记录，后者 MUST 返回 `idempotency_conflict` 且原任务不变

### Requirement: 输入、Profile 与执行 Node 形成不可变分派（依赖 Q8=A）
Cloud SHALL 为每个任务持久化不可变的 AnalysisInputSnapshot 引用、固定 Profile、分派 EdgeNode 与请求幂等身份；修改输入或重跑 MUST 使用新任务及新输入 revision。

#### Scenario: 一条采集一项任务
- **WHEN** 为一条已接纳采集创建任务
- **THEN** 任务 MUST 绑定唯一输入快照、唯一 Profile 版本与该采集事实的 EdgeNode；不得根据请求方声明重新指派 Node

#### Scenario: 重跑保留历史
- **WHEN** 用户请求重新分析既有任务
- **THEN** Cloud MUST 建立新的 AnalysisTask、新幂等键和新输入引用，记录 `rerun_of_task_id`，且原任务、运行、结果及收据保持可读且不可覆盖

### Requirement: Edge 只可操作分派给当前凭据节点的任务（依赖 Q1=A）
Edge 分析 HTTP 绑定 SHALL 使用有效 EdgeCredential，并以凭据绑定的 Tenant、Site、EdgeNode 限定拉取、事件上报与结果提交；分析操作不得通过云边同步 v1 白名单传输。

#### Scenario: 当前节点轮询分派与取消请求
- **WHEN** 有效 EdgeCredential 请求待执行任务或取消请求
- **THEN** Cloud MUST 仅返回分派给该凭据 Node 的 AnalysisTask、不可变输入快照引用、Profile 与尚未确认的取消请求

#### Scenario: 失效凭据或其他节点操作
- **WHEN** 凭据已过期、撤销、代次过旧或节点停用，或凭据 Node 与任务分派 Node 不同
- **THEN** Cloud MUST 按 Edge 身份规则拒绝请求，不得返回或改写该任务

### Requirement: 运行事件连续、可重放并与 attempt 绑定（依赖 Q1=A、Q9=A）
Cloud SHALL 持久化符合 AnalysisGateway v1 的任务事件；每任务 `sequence` 从 1 连续递增，运行事件 SHALL 以 `analysis_run_id` 和 `attempt` 绑定同一任务的运行。

#### Scenario: 运行启动、进度与结束
- **WHEN** 分派 Node 上报 `run_started`、`progress` 或 `run_finished`
- **THEN** Cloud MUST 校验状态迁移、运行 ID、递增的 `attempt` 与事件顺序，并按契约返回可续取的 AnalysisEvent

#### Scenario: 事件断点与等义重放
- **WHEN** User 以 `after_sequence` 续取事件，或 Edge 重试已提交的等义事件
- **THEN** Cloud MUST 只返回游标之后的严格递增事件；等义重放返回原事件而不重复写入，序号冲突或缺口不得推进任务

#### Scenario: 非法运行关联或终态迁移
- **WHEN** Node 上报未启动的运行、错误的 attempt、跨任务 run ID、非递增 attempt、重复终态或终态回退
- **THEN** Cloud MUST 拒绝该事件且不得写入部分事件或状态变更

### Requirement: 取消在 Edge 确认停止后才终结
Cloud 侧 `cancel` SHALL 只记录待处理取消请求；只有分派 Edge 确认未开始或已停止后任务才可进入 `cancelled`，成功结果先于停止确认接纳时任务 SHALL 保持 `succeeded`。

#### Scenario: 运行中取消
- **WHEN** 有权限的用户对运行中任务发起取消，Edge 尚未确认停止
- **THEN** Cloud MUST 保留当前非终态、记录取消请求并让分派 Edge 可读取；不得提前标记 `cancelled`

#### Scenario: Edge 确认运行已停止
- **WHEN** Edge 在取消请求后确认该运行以 `cancelled` 结束
- **THEN** Cloud MUST 先验证 Node、run ID 与 attempt 绑定，再原子记录结束事件和 `cancelled` 状态

#### Scenario: 排队任务取消及成功竞态
- **WHEN** 尚无运行的排队任务收到 Edge 未开工确认，或运行结果先于停止确认成功接纳
- **THEN** 前者 MUST 仅在 Edge 确认后进入 `cancelled`；后者 MUST 保持 `succeeded`，重复取消 MUST 幂等返回当前状态

### Requirement: User 读取沿用现有 Session 与 Asset 授权
Cloud SHALL 对任务、事件、结果与报告读取使用当前 User 会话及现有 S-read/A-read 谓词；分页和事件游标不得绕过当前撤权状态。

#### Scenario: 有权用户读取任务链
- **WHEN** Owner/Admin 或具当前 S-read 与对应 A-read 的 Coach 按 Session、采集或任务读取任务、事件、结果与报告
- **THEN** Cloud MUST 仅返回授权范围内的数据，列表使用现有游标分页，事件以 `after_sequence` 续取

#### Scenario: 越域或失去权限
- **WHEN** 调用方未登录、资源不属于请求 Tenant/Site、Coach 已失去 S-read/A-read，或 Athlete 尚无关系授权
- **THEN** Cloud MUST 按既有授权与可见性规则返回 401/404，不得泄露任务、结果、报告或 Node 的存在性

#### Scenario: 读取不扩大权限
- **WHEN** 用户成功读取任务、事件、结果或报告
- **THEN** 该读取 MUST NOT 创建 Session/Asset grant、赋予 S-manage、公开链接或 Athlete 读取权
