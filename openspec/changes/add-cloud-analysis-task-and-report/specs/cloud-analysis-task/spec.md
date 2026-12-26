# Spec Delta

## Purpose

为 Cloud 与场馆 Edge 建立可授权、可恢复的分析任务事实链，使已接纳采集能形成不可变输入快照，并能追踪运行、取消与结果读取。

## ADDED Requirements

### Requirement: 仅已接纳的场馆采集可创建分析任务（依赖已决定 Q3a、待 Mike 确认 Q6、已决定 Q8=C）
Cloud SHALL 只为 Inbox 中正常接纳且归属一致的 `capture.recorded` 创建 `venue_capture` AnalysisInputSnapshot 和 AnalysisTask；客户端不得提交或覆盖快照归属及执行方。任务快照的媒体描述 SHALL 来自当前凭据 EdgeNode 对应的不可变媒体描述登记，媒体引用使用 `media_ref_kind=edge_local_file`。

#### Scenario: 创建任务并固定来源
- **WHEN** 有权限的用户为同机构、场馆、Session、Node、Device 与 `capture_id` 均匹配的 `applied` 采集事实提交合法 Profile 请求，且该采集已有有效媒体描述登记
- **THEN** Cloud MUST 创建新 `input_id`/`input_revision`、固定该采集的 EdgeNode 与登记的 Profile，并持久化 AnalysisGateway v1 `accepted` AnalysisTask；快照与分派来源此后不可改写

#### Scenario: 缺少媒体描述
- **WHEN** 创建任务时对应 `capture.recorded` 已接纳，但尚无对应的不可变媒体描述登记
- **THEN** Cloud MUST 返回现有错误 `input_unavailable`，且不得新增快照、任务或幂等记录

#### Scenario: 拒绝冲突或越域采集
- **WHEN** 对应 Inbox 事实缺失、为 `conflict_recorded`、或其 Tenant/Site/Session/Node/Device/`capture_id` 任一与请求、媒体描述或凭据 Node 不符
- **THEN** Cloud MUST 返回不泄露越域资源存在性的错误，且不得写入快照、任务或幂等记录

#### Scenario: 客户端不能自报绑定字段
- **WHEN** 请求体试图指定 `input_id`、`input_revision`、Tenant、Site、Session、Node、Device、执行方或 AnalysisInputSnapshot
- **THEN** Cloud MUST 拒绝该请求且不创建任务

### Requirement: 创建者权限与 submit 幂等语义一致（依赖已决定 Q3a、Q3b）
AnalysisTask 创建 SHALL 使用当前 User 会话与 Session 资源授权；创建幂等键 SHALL 按 AnalysisGateway v1 `submit` 语义绑定当前主体、作用域与请求内容。Inbox 接纳采集 SHALL NOT 自动创建任务；创建由教练手动触发。

#### Scenario: Owner/Admin 与 S-manage Coach 创建
- **WHEN** 本机构 Owner/Admin，或对该 Session 具当前 S-manage 的 Coach，为合法已接纳采集请求创建任务
- **THEN** Cloud MUST 允许创建并由服务端确定主体和来源；Coach 权限 MUST 按当前 Session 及现有 S-manage 谓词实时校验

#### Scenario: Athlete 或无 S-manage 的 Coach 创建
- **WHEN** Athlete 或只具 S-read、无 S-manage 的 Coach 请求创建任务
- **THEN** Cloud MUST 拒绝创建且不留下任何持久化记录

#### Scenario: 不因采集接纳自动建任务
- **WHEN** Inbox 正常接纳新的 `capture.recorded` 事实但没有收到创建任务请求
- **THEN** Cloud MUST 不自动创建 AnalysisTask 或 AnalysisInputSnapshot

#### Scenario: 创建请求幂等重放
- **WHEN** 同一主体和作用域使用相同幂等键及相同请求重放，或以相同键提交不同请求
- **THEN** 前者 MUST 返回原 AnalysisTask 且不新增记录，后者 MUST 返回 `idempotency_conflict` 且原任务不变

### Requirement: 输入、Profile 与执行 Node 形成不可变分派（依赖已决定 Q8=C）
Cloud SHALL 为每个任务持久化不可变的 AnalysisInputSnapshot 引用、固定 Profile、分派 EdgeNode 与请求幂等身份。媒体必填元数据 SHALL 取自不可变 Edge 登记，不得推测缺失字段。重新分析 MUST 创建新任务并记录 `rerun_of_task_id`；新任务 MAY 复用同一不可变输入快照，或创建并记录新 revision。

#### Scenario: 一条采集一项任务
- **WHEN** 为一条已接纳采集创建任务
- **THEN** 任务 MUST 绑定唯一输入快照、唯一 Profile 版本与该采集事实的 EdgeNode；不得根据请求方声明重新指派 Node

#### Scenario: 重跑仅限同 Session 与同采集
- **WHEN** `createAnalysisTask` 带可选 `rerun_of_task_id`
- **THEN** Cloud MUST 验证原任务与请求属于同一 Session 和同一 `capture_id`，创建新 Task/新幂等键并记录原任务；MUST 记录复用的同一不可变快照，或明确记录新建 revision，且不得覆盖原任务、运行、结果或收据

#### Scenario: 不同 Session 或采集的重跑请求
- **WHEN** `rerun_of_task_id` 指向不同 Session 或不同 `capture_id` 的任务
- **THEN** Cloud MUST 拒绝请求且不新增任务、快照或幂等记录

### Requirement: EdgeCredential 可登记不可变的本地媒体描述（依赖已决定 Q1=A、Q8=C）
Cloud SHALL 通过独立 Edge HTTP 操作接收由 EdgeCredential 绑定节点探测的本地不可变文件描述，不得把分析事件加入云边同步 v1 白名单。描述至少包含 SHA-256、`size_bytes`、`container`、`video_codec`、`duration_ms`、`frame_rate`、`width` 与 `height`。

#### Scenario: 当前 Node 登记已接纳采集描述
- **WHEN** 有效 EdgeCredential 对应的 Node 为其归属一致且 `capture.recorded` 已 `applied` 的采集登记完整媒体描述
- **THEN** Cloud MUST 接受登记并将它与该 capture、Device 和 Node 绑定；同内容重放 MUST 返回原登记

#### Scenario: 未接纳采集、越节点或失效凭据
- **WHEN** 媒体描述关联的 capture 未 `applied`、不属于凭据 Node、或凭据已失效/撤销/代次过旧
- **THEN** Cloud MUST 拒绝且不写入描述；不得泄露其他 Node 或越域采集存在性

#### Scenario: 媒体描述冲突重放
- **WHEN** 对同一 capture 首次登记后再次提交不同媒体描述内容
- **THEN** Cloud MUST 返回 409 `idempotency_conflict`，保留首次登记且不覆盖

### Requirement: Edge 只可操作分派给当前凭据节点的任务（依赖已决定 Q1=A）
Edge 分析 HTTP 绑定 SHALL 使用有效 EdgeCredential，并以凭据绑定的 Tenant、Site、EdgeNode 限定媒体描述登记、拉取、事件上报、运行前失败上报、取消确认与结果提交；分析操作不得通过云边同步 v1 白名单传输。

#### Scenario: 当前节点轮询分派与取消请求
- **WHEN** 有效 EdgeCredential 请求待执行任务或取消请求
- **THEN** Cloud MUST 仅返回分派给该凭据 Node 的 AnalysisTask、不可变输入快照引用、Profile 与尚未确认的取消请求

#### Scenario: 失效凭据或其他节点操作
- **WHEN** 凭据已过期、撤销、代次过旧或节点停用，或凭据 Node 与任务分派 Node 不同
- **THEN** Cloud MUST 按 Edge 身份规则拒绝请求，不得返回或改写该任务

#### Scenario: 运行前发现输入不可用
- **WHEN** 分派 Edge 在任何 Run 开始前发现本地文件缺失或文件校验不符
- **THEN** Edge MUST 通过运行前失败操作报告现有错误 `input_unavailable`；Cloud MUST 只对尚无 Run 的任务记录脱敏错误并进入 `failed`，同事务追加 `state_changed(failed)`，不得伪造 Run 或 `run_finished`

### Requirement: 运行事件连续、可重放并与 attempt 绑定（依赖已决定 Q1=A、已决定 Q9=B、已决定 Q11=A）
Cloud SHALL 持久化符合 AnalysisGateway v1 的任务事件；每任务 `sequence` 从 1 连续递增，Edge 运行事件 SHALL 以 `analysis_run_id` 和 `attempt` 绑定同一任务的运行。Cloud SHALL 在每次任务状态转移时于同一事务追加一个 `state_changed` 事件；Cloud 与 Edge 事件共用同一连续序列。

#### Scenario: 创建和启动事件顺序
- **WHEN** Cloud 创建任务并在后续接收该任务的 `run_started`
- **THEN** Cloud MUST 先追加 `state_changed(accepted)`、`state_changed(queued)`；首次 `run_started` 使 queued 转为 running 时 MUST 在同一事务先追加 `state_changed(running)`，再追加 `run_started`（样例 03、04），共用连续的任务级 sequence

#### Scenario: 进度、失败与取消运行结束
- **WHEN** 分派 Node 上报 `progress` 或 failed/cancelled 的 `run_finished`
- **THEN** Cloud MUST 校验状态迁移、运行 ID、唯一运行的 `attempt=1` 与事件顺序；对失败/取消 MUST 在同一事务中先追加 `run_finished`、再追加 `state_changed(failed|cancelled)`

#### Scenario: 试点失败后只能新建任务重跑
- **WHEN** Cloud 接受 `run_finished(failed)`
- **THEN** Cloud MUST 在同一事务追加该事件和 `state_changed(failed)`，任务进入 failed。之后任何 `run_started` MUST 返回 409 `invalid_state_transition` 且无写入，包括重发启动和样例 07 的第二次尝试。重跑 MUST 用 `rerun_of_task_id` 创建新任务，首次运行从 1 开始

#### Scenario: submit_result 成功完成运行
- **WHEN** 分派 Node 在 Run 仍为 `running` 时提交通过接纳的结果
- **THEN** Cloud MUST 在第 ⑨ 步同一事务写入结果、收据、审计，将 Run 与 Task 推进到 `succeeded`，并依次追加 `run_finished(state=succeeded)`、`state_changed(succeeded)`

#### Scenario: Edge 重报成功 run_finished
- **WHEN** Edge 在 Cloud 接纳成功结果后上报 `run_finished(state=succeeded)`
- **THEN** 与已接纳运行完全一致的事件 MUST 幂等返回 Cloud 已追加的原事件；运行绑定不一致 MUST 返回 409 `stale_run` 且不新增事件

#### Scenario: 事件断点与等义重放
- **WHEN** User 以 `after_sequence` 续取事件，或 Edge 重试已提交的等义事件
- **THEN** Cloud MUST 只返回游标之后的严格递增事件；除失败后的启动请求外，等义重放返回原事件而不重复写入，序号冲突或缺口不得推进任务；仅凭事件续取 MUST 能完整还原任务状态

#### Scenario: 非法运行关联或终态迁移
- **WHEN** Node 上报未启动的运行、attempt 不为 1 的启动或结束事件、跨任务 run ID、冲突的终态或终态回退
- **THEN** Cloud MUST 拒绝该事件且不得写入部分事件或状态变更

### Requirement: 启动被拒绝时提供可判定的原因
Cloud SHALL 仅为 `run_started` 的 409 `invalid_state_transition` 返回 `detail.details.extensions["zhiyong.transition_reason"]`，在任务锁内按以下优先级只选择第一个匹配项。拒绝不得写入或占用幂等键。

#### Scenario: 终态优先于尝试次数
- **WHEN** 任务在启动前或运行后失败，或未启动即确认取消，Edge 再次上报启动
- **THEN** Cloud MUST 对失败任务返回 `failed`，对已取消任务返回 `cancelled`，即使 attempt 为 2 也一样。Edge MUST 停止本地执行，移出重试队列并保留本地证据

#### Scenario: 排队待取消优先于尝试次数
- **WHEN** queued 任务已有取消请求，即使未列入本次取消列表或 attempt 为 2
- **THEN** Cloud MUST 返回 `cancel_pending`，Edge MUST 停止后发 `cancel-ack`。确认取消或先接纳运行前失败后，原启动键重发 MUST 分别得到 `cancelled` 或 `failed`

#### Scenario: 不允许的尝试次数
- **WHEN** 普通排队、运行中或已成功任务收到通过 Schema 校验但 attempt 不为 1 的启动
- **THEN** Cloud MUST 返回 `attempt_not_allowed`，Edge MUST 挂起并报警，不重试、不发 `cancel-ack`

#### Scenario: 原因缺失或未知
- **WHEN** Edge 收到启动的 409 `invalid_state_transition` 但原因缺失或无法识别
- **THEN** Edge MUST 停止本地执行并发一次 `cancel-ack`。200 表示已取消，409 表示没有可由它确认的取消，Edge MUST 移出启动重试队列并挂起核实

#### Scenario: 已启动任务重放原启动事件
- **WHEN** 原启动请求在运行中待取消、已取消或已成功时重放
- **THEN** Cloud MUST 返回 200、原事件和当前任务状态，不新增事件。Edge MUST 检查 `task.state` 与 `cancel_requested_at`，运行中待取消时停止后发 `run_finished(cancelled)` 而不发 `cancel-ack`，已取消或已成功时停止并移出重试队列

### Requirement: 取消在 Edge 确认停止后才终结
Cloud 侧 `cancel` SHALL 只记录待处理取消请求；只有分派 Edge 确认未开始或已停止后任务才可进入 `cancelled`，成功结果先于停止确认接纳时任务 SHALL 保持 `succeeded`。

#### Scenario: 运行中取消
- **WHEN** 有权限的用户对运行中任务发起取消，Edge 尚未确认停止
- **THEN** Cloud MUST 保留当前非终态、记录取消请求并让分派 Edge 可读取；不得提前标记 `cancelled`

#### Scenario: Edge 确认运行已停止
- **WHEN** Edge 在取消请求后确认该运行以 `cancelled` 结束
- **THEN** Cloud MUST 先验证 Node、run ID 与 attempt 绑定，再原子记录结束事件、`state_changed(cancelled)` 和取消状态

#### Scenario: 排队任务取消及成功竞态
- **WHEN** 尚无运行的排队任务收到 Edge 未开工确认，或运行结果先于停止确认成功接纳
- **THEN** 前者 MUST 仅在 Edge 确认后进入 `cancelled` 并追加 `state_changed(cancelled)`；后者 MUST 保持 `succeeded`，重复取消 MUST 幂等返回当前状态

### Requirement: User 读取沿用当前 Session 授权并按需叠加 Asset 授权
任务、事件、结果与报告 SHALL 使用 User 会话的当前 S-read（Session 级）谓词；仅当快照媒体引用 `cloud_video_asset` 时才叠加 A-read。Athlete 读取不在本 Change。

#### Scenario: 有 S-read 的用户读取任务链
- **WHEN** Owner/Admin 或具当前 S-read 的 Coach 按 Session、采集或任务读取任务、事件、结果与报告
- **THEN** Cloud MUST 仅返回授权范围内的数据，列表使用现有游标分页，事件以 `after_sequence` 续取；`edge_local_file` 快照不得要求 Cloud Asset 权限

#### Scenario: Cloud Asset 媒体叠加 A-read
- **WHEN** 快照媒体类型为 `cloud_video_asset` 且用户请求读取对应任务链
- **THEN** Cloud MUST 在当前 S-read 之外再校验当前 A-read

#### Scenario: 越域或失去权限
- **WHEN** 调用方未登录、资源不属于请求 Tenant/Site、Coach 已失去 S-read，或需要 A-read 的媒体资产授权已失效，或 Athlete 尚无关系授权
- **THEN** Cloud MUST 按既有授权与可见性规则返回 401/404，不得泄露任务、结果、报告或 Node 的存在性

#### Scenario: User 详情资源路径
- **WHEN** User 读取任务、事件、结果、报告，或取消、发布、撤回任务报告
- **THEN** 每个详情路由 MUST 位于 `/api/v1/tenants/{tenant_id}/sites/{site_id}/analysis-tasks/{analysis_task_id}/...`；越域 MUST 返回 404；operationId 稳定且每条路由有完整请求/响应 Schema

#### Scenario: 读取不扩大权限
- **WHEN** 用户成功读取任务、事件、结果或报告
- **THEN** 该读取 MUST NOT 创建 Session/Asset grant、赋予 S-manage、公开链接或 Athlete 读取权
