# Spec Delta

## Purpose

为已接纳的分析结果建立有版本、可校验且可审计的结构化报告视图，并让具备当前资源管理权限的教练完成最小整份报告发布与撤回。

## ADDED Requirements

### Requirement: ReportData 由已接纳结果确定性派生（依赖 Q4=A）
Cloud SHALL 只从已接纳的 AnalysisResult 确定性生成结构化 ReportData；同一结果摘要、输入快照和报告 Schema 版本 MUST 派生出相同报告内容。

#### Scenario: 派生完整报告
- **WHEN** AnalysisTask 首次接纳有效 AnalysisResult
- **THEN** Cloud MUST 保存版本化 ReportData，含指标与可用性、质量门禁、诊断及原复核状态、证据时间范围、完整 VersionManifest、来源与结果/输入绑定

#### Scenario: 不同结果或来源不混用
- **WHEN** 任务无已接纳结果、结果不是最新成功运行，或输入/运行/版本清单绑定不一致
- **THEN** Cloud MUST 不生成可读报告，且不得从 Edge 本地报告引用取代 Cloud 对已接纳 AnalysisResult 的派生

### Requirement: ReportData Schema 版本化并可验证
Cloud SHALL 为 ReportData 登记封闭的 JSON Schema 与报告版本；Schema MUST 保留 AnalysisResult 的质量、指标、诊断、证据、来源与版本信息，不得将缺失或被质量门禁阻断的指标改写为有效数值。

#### Scenario: Schema 样例一致
- **WHEN** 消费者校验登记的有效与无效 ReportData 样例
- **THEN** 有效样例 MUST 通过，缺字段、未登记字段、错绑定或错误版本的无效样例 MUST 被拒绝

#### Scenario: 指标与诊断忠实派生
- **WHEN** 结果含 unavailable/blocked 指标、质量降级/阻断或 `needs_review` 诊断
- **THEN** 报告 MUST 保留原值、原因、质量状态、诊断 severity/confidence/rule version 与复核状态，不得静默删除、提升质量或自动确认

### Requirement: Mock 报告明确标识且永久禁止发布（依赖 Q5=A）
测试配置下接纳的 `provenance.kind = mock` 结果 MAY 生成仅供测试读取的 ReportData，但 MUST 保留 Mock 来源和登记 ID，且该报告 MUST 永久不可发布。

#### Scenario: 读取 Mock 报告
- **WHEN** 测试配置下的 Mock 结果已被接纳并派生报告
- **THEN** 响应 MUST 显示“Mock / 非真实分析”与对应登记 ID，并保留 `provenance.kind = mock`

#### Scenario: Mock 发布被拒
- **WHEN** 用户尝试发布或撤回 Mock 报告
- **THEN** Cloud MUST 拒绝发布且不产生 published 状态、发布时间或学员可见授权；拒绝不得清除 Mock 标识

### Requirement: 教练对整份真实报告执行最小发布与撤回（依赖 Q3=A、Q5=A）
Cloud SHALL 将 ReportData 内容与其发布生命周期分开保存；只有当前具备该 Session 管理权限的用户可对完整真实报告执行发布或撤回，并记录复核人及服务端时间。

#### Scenario: 发布待复核报告
- **WHEN** Owner/Admin 或具当前 S-manage 的 Coach 发布已接纳的非 Mock `pending_review` 报告
- **THEN** Cloud MUST 原子记录发布状态、当前复核人和服务端复核时间；报告内容保持不变且无公开链接

#### Scenario: 撤回已发布报告
- **WHEN** 有发布权限的用户撤回一份已发布真实报告
- **THEN** Cloud MUST 记录撤回状态、操作者与服务端时间，后续读取不得再显示为已发布

#### Scenario: 未授权或不适用报告发布
- **WHEN** 无 S-manage 权限、Athlete、无成功结果、未发布草稿或 Mock 报告请求发布/撤回
- **THEN** Cloud MUST 按资源可见性与状态规则拒绝操作，不得变更报告状态或扩大读取权限

### Requirement: 报告读取遵守当前资源授权（依赖 Q3=A）
ReportData 与发布状态 SHALL 通过 User 会话按现有 S-read/A-read 谓词读取；发布状态 MUST NOT 自行授予 Athlete、公开链接或额外 Asset 权限。

#### Scenario: Coach 读取已发布或待复核报告
- **WHEN** Owner/Admin 或具当前 S-read 与 A-read 的 Coach 读取报告
- **THEN** Cloud MUST 返回授权范围内的 ReportData、来源标识和当前发布状态

#### Scenario: 撤权与 Athlete 隔离
- **WHEN** Coach 已失去当前 Session/Asset 读取权，或 Athlete 尚无教练—学员关系授权
- **THEN** Cloud MUST 拒绝读取报告且不得泄露报告是否存在
