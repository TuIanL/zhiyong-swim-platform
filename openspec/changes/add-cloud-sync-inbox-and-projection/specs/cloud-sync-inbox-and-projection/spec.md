# Cloud 同步接收与投影

## Purpose

为单场馆训练提供可授权的云端分配、连续下发和可恢复的事实接收，使节点离线补投时能够核对当前任务、原始收据和冲突原因，并保持媒体与分析授权独立。

## ADDED Requirements

### Requirement: 受权分配与幂等控制

Cloud MUST 按 D4 实时校验 User、作用域、角色和幂等键，原子建立全生命周期唯一任务与唯一分配。命令和请求收据 MUST 与状态一同提交。

#### Scenario: 正式指派与回放 T1–T6

- **WHEN** 当前 Owner/Admin 以新键对同域 planned 或 recording Session 和 active Node 指派 capture_demo
- **THEN** 返回 201、assigned v1、任务与分配 ID 和命令序号，心跳离线不阻止分配。同域同用户同操作同键同参在权限仍有效时重放原 201，即使父已取消或节点停用。同键异参 409 idempotency_conflict，新键重复创建任一状态均 409 task_exists

#### Scenario: 拒绝与回滚 T2、T3、T9

- **WHEN** 无有效用户会话、可见但无控制权、越域、输入非法、无任务但父或节点状态不允许，或提交前异常
- **THEN** 前五类分别为 401、403、404、422、409 state_conflict，所有失败均不留下分配、命令、收据或序号空洞

#### Scenario: 操作者取消 T7、T8、L3

- **WHEN** 有权用户以匹配版本取消 assigned 或 accepted，即使节点已停用
- **THEN** 返回 200，写 cancelled v2 与唯一 operator_cancelled 命令。新键按 v1/v2 重试保留原时间、原因和序号。同键异参、其他不符版本、已完成或失败的新取消分别返回 409 idempotency_conflict、version_conflict、state_conflict。不得改变父会话或媒体请求与上传

### Requirement: 节点交付与对账

Cloud MUST 按 D3 只为当前有效节点提供连续命令、单调 ACK 和一致的分配视图。交付水位、业务接单、执行与上行收据相互独立。

#### Scenario: 分页与重连 R4、A1、A2

- **WHEN** 节点从持久 after 拉取，在首轮固定 through 后有新命令，并重复提交较低 ACK
- **THEN** 每页最多 50 条连续命令及 next_after，新命令下一轮可见，acked_through 不回退。未消费接单时保持 assigned。越头 ACK 返回 409 sequence_gap，历史不可恢复返回 409 recovery_required

#### Scenario: 分配隔离和凭据恢复 R1、R7、C1–C4、L4

- **WHEN** 旧钥过期、撤销或节点停用后请求任一线路，再以激活的同节点新钥对账
- **THEN** 旧身份 401 无写入或旧收据，跨节点分配 404。同节点可继续原流，返回 command_head、acked_through 和指定分配的 ID、next_edge_seq、task_version、projection_revision、status，未指定时只返回节点水位

### Requirement: 不可变信封和原子收据

Cloud MUST 按 D2 的完整规范化 SHA-256 和分配连续序号消费上行，仅在 Inbox、位置、原处置和投影或冲突审计提交后返回收据。v1 MUST 只接收 training_task.accepted、capture.recorded、training_task.finished。

#### Scenario: 严格输入 R1、R2

- **WHEN** 上行超过 8192 字节，或限额内包含重复键、未知字段、反向事件、非 v1、非法数值、空值、分析结果或媒体授权
- **THEN** 超限 413，其余 422，均无成功收据或业务写入

#### Scenario: 重投与位置 R3、R4、S1-R1–R4

- **WHEN** 提交前失败、提交后丢响应并发重投、同 ID 异信封、同号异 ID 或先投 3 而期望 2
- **THEN** 失败全回滚，等义重投只返回原 200 的 event_id、assignment_id、sequence、disposition 及可选 code，效果一次。身份碰撞 409 event_conflict，缺口 409 sequence_gap 附 expected_sequence=2，补齐后可重投 3。不得用水位替代具体收据

#### Scenario: 正常接纳与窄投影 R2、R8

- **WHEN** 同分配依次提交 v1 空载荷接单、有效来源采集及 completed 或 failed 终态
- **THEN** 均返回 applied，任务由 assigned 经 accepted 到对应终态，命令版本不变，实际投影变化增加 revision。按域、节点、分配和 capture_id 仅存一份采集，未知时间留空。Session、授权、上传、资产、分析和报告均无写入

### Requirement: 取消补投与设备冲突

Cloud MUST 按提交顺序裁决终态，保留同分配已消费接单因果，包括冲突接单。冲突 MUST 只消费位置并持久化收据和审计，不覆盖正常投影。

#### Scenario: 离线补投 W1.1–W1.7

- **WHEN** 取消先提交，依次补投 accepted@1、capture.recorded@2、实际完成或失败的 finished@3，或在独立分支补投对应取消命令 v2 的 stopped_by_cancel
- **THEN** 各返回 200 conflict_recorded/task_cancelled，期望序号依次为 2、3、4。保留实际结果及停止关联，不要求收到命令 ACK。连续号缺自身接单、未来版本、无对应取消的停止或第二终态均 422 且不消费

#### Scenario: 同源设备停用 W3.1

- **WHEN** 合法连续采集来自已停用的同归属设备，分别测试任务正常、已取消及随后设备恢复重投
- **THEN** 单冲突返回 conflict_recorded/device_disabled，双冲突只返回 conflict_recorded/task_cancelled 且内部 conflict_reasons 严格为 ["task_cancelled","device_disabled"]。均无正常采集，重放不重写审计

### Requirement: 按会话读取任务与正常采集

Cloud MUST 以当前 Session 的 S-read 校验用户读取权限，仅返回该 Session 所属任务和分配的最小视图及正常接纳的采集。读取 MUST NOT 授予 S-manage、任务控制或媒体传输权限。

#### Scenario: 操作者查看任务进度与来源

- **WHEN** 同机构 Owner/Admin、有当前场馆访问权的创建者 Coach 或持有效 Session read grant 且仍有场馆访问权的 Coach 在任务投影变化前后读取同一 Session
- **THEN** 返回当前 status、task_version、projection_revision、分配和节点标识、可用的终态时间与冲突摘要。实际投影变化后可见递增的 projection_revision。采集仅列该分配已 applied 的 capture_id、device_id 及可选时间，排除 conflict_recorded，不返回其他节点数据、Inbox 原文、指纹或冲突证据细节

#### Scenario: 读取授权边界

- **WHEN** 用户越域、仅具场馆访问权而无 S-read、仅有 Asset read grant 或已失去 Session 读取权限
- **THEN** Cloud MUST 返回 404，不暴露任务、采集或节点是否存在。仅有 Session read grant 的用户不得凭此创建同步请求
