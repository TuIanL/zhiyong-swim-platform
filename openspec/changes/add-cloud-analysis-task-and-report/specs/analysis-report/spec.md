# Spec Delta

## Purpose

为已接纳的分析结果建立有版本、可校验且可审计的结构化报告视图，并让具备当前资源管理权限的教练完成最小整份报告发布与撤回。

## ADDED Requirements

### Requirement: ReportData 由已接纳结果确定性派生（依赖已决定 Q4/D4）
Cloud SHALL 只从已接纳的 AnalysisResult 确定性生成结构化 ReportData；同一结果摘要、输入快照和报告 Schema 版本 MUST 派生出相同报告内容。ReportData JSON SHALL 是唯一权威报告内容，且 MUST 包含后续 Web 无损渲染为可打印文档所需的完整字段。

#### Scenario: 派生完整且可打印的报告
- **WHEN** AnalysisTask 首次接纳有效 AnalysisResult
- **THEN** Cloud MUST 保存版本化 ReportData，含指标 key/显示名/单位/availability/value/reason、质量门禁状态/检查项/说明、诊断文本/severity/confidence/rule version/review_state、证据时间范围、完整 VersionManifest 与摘要、来源及结果/输入绑定、报告生成时间和发布状态快照；后续 Web MUST 能只用一次已授权的 ReportData 响应排版打印文档，不需要再查询其他接口

#### Scenario: 报告打印导出由 Web 承接
- **WHEN** 后续教练/学员 Web Change 为当前用户已获授权的报告提供 PDF 导出
- **THEN** Web MUST 仅用已读取的 ReportData 和用户有权看到的 Session 信息，通过浏览器打印/另存 PDF；PDF MUST NOT 成为独立存档或授予任何额外读取权限，Cloud MUST NOT 在本 Change 保存 PDF 文件

#### Scenario: Mock 或未发布 PDF 的打印标识
- **WHEN** Web 打印导出 Mock 报告或尚未发布的报告
- **THEN** Mock 报告 MUST 在每页标注“Mock / 非真实分析”与登记 ID，未发布报告 MUST 标注“未发布 / 待复核”；标识 MUST 来自 ReportData 来源与发布状态快照

#### Scenario: 不同结果或来源不混用
- **WHEN** 任务无已接纳结果、结果不是最新成功运行，或输入/运行/版本清单绑定不一致
- **THEN** Cloud MUST 不生成可读报告，且不得从 Edge 本地报告引用取代 Cloud 对已接纳 AnalysisResult 的派生

### Requirement: ReportData Schema 版本化并可验证
Cloud SHALL 为 ReportData 登记封闭的 JSON Schema 与报告版本；Schema MUST 保留 AnalysisResult 的质量、指标、诊断、证据、来源、版本和渲染信息，不得将缺失或被质量门禁阻断的指标改写为有效数值。

#### Scenario: Schema 样例一致
- **WHEN** 消费者校验登记的有效与无效 ReportData 样例
- **THEN** 有效样例 MUST 通过，缺字段、未登记字段、错绑定或错误版本的无效样例 MUST 被拒绝；有效样例 MUST 覆盖可打印渲染所需的显示名、单位、可用性与原因、质量门禁说明、诊断文本与复核状态、证据范围、版本清单摘要、生成时间和发布状态快照

#### Scenario: 指标与诊断忠实派生
- **WHEN** 结果含 unavailable/blocked 指标、质量降级/阻断或 `needs_review` 诊断
- **THEN** 报告 MUST 保留原值、原因、质量状态、诊断 severity/confidence/rule version 与复核状态，不得静默删除、提升质量或自动确认

### Requirement: Mock 报告明确标识且永久禁止发布（依赖既有 Mock 接纳约束）
测试配置下接纳的 `provenance.kind = mock` 结果 MAY 生成仅供测试读取的 ReportData，但 MUST 保留 Mock 来源和登记 ID，且该报告 MUST 永久不可发布。

#### Scenario: 读取 Mock 报告
- **WHEN** 测试配置下的 Mock 结果已被接纳并派生报告
- **THEN** 响应 MUST 显示“Mock / 非真实分析”与对应登记 ID，并保留 `provenance.kind = mock`

#### Scenario: Mock 发布被拒
- **WHEN** 用户尝试发布或撤回 Mock 报告
- **THEN** Cloud MUST 拒绝发布且不产生 published 状态、发布时间或学员可见授权；拒绝不得清除 Mock 标识

### Requirement: 教练对整份真实报告执行最小发布与撤回（依赖已决定 Q3a、Q5）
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

### Requirement: 报告读取遵守当前 Session 授权并按需叠加 Asset 授权（依赖已决定 Q3a）
ReportData 与发布状态 SHALL 通过 User 会话按当前 S-read（Session 级）谓词读取；仅当快照媒体引用 `cloud_video_asset` 时才叠加 A-read。发布状态 MUST NOT 自行授予 Athlete、公开链接或额外 Asset 权限。

#### Scenario: Coach 读取已发布或待复核报告
- **WHEN** Owner/Admin 或具当前 S-read 的 Coach 读取报告
- **THEN** Cloud MUST 返回授权范围内的 ReportData、来源标识和当前发布状态；`edge_local_file` 快照不额外要求 A-read

#### Scenario: Cloud Asset 媒体叠加 A-read
- **WHEN** 报告所绑定快照媒体类型为 `cloud_video_asset`
- **THEN** Cloud MUST 在当前 S-read 之外校验当前 A-read

#### Scenario: 撤权与 Athlete 隔离
- **WHEN** Coach 已失去当前 Session 读取权，或 Cloud Asset 所需的 A-read 已撤销，或 Athlete 通过本路由请求读取（无论是否有教练关系）
- **THEN** Cloud MUST 拒绝读取报告且不得泄露报告是否存在；学员本人读取另走独立入口
