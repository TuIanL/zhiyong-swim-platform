# 自由泳 Profile 与报告契约增量

## ADDED Requirements

### Requirement: 正式自由泳 Profile 显式约束指标和来源

v1 SHALL 登记 freestyle.basic@1 的封闭参数 Schema、指标键、来源 engine 及诊断复核阈值，并提供逐键 UCUM 风格单位表和正反样例。参数限定自由泳和侧视。指标定义按批准口径版本化，至少覆盖节奏和关节角度。新增登记 MUST 保持核心必填字段兼容。

#### Scenario: 校验业务输入和输出
- **WHEN** 消费者校验自由泳任务和结果
- **THEN** 非自由泳、非侧视或额外参数 MUST 被拒绝，结果使用未登记键、错误单位、Mock 来源或冒用合成构建前缀 MUST 校验失败

#### Scenario: 无标定条件
- **WHEN** 生成免标定自由泳结果
- **THEN** 速度和划幅 MUST 各自为 unavailable，带 uncalibrated 原因且无 value，MUST NOT 用像素位移换算米制值

#### Scenario: 低置信度诊断可追溯
- **WHEN** 规则诊断的 confidence 低于登记阈值
- **THEN** MUST 保留 needs_review、severity、confidence、规则版本、关联指标与证据，禁止静默删除或直接发布

### Requirement: 自由泳成功结果引用可验证的报告草稿

freestyle.basic@1 成功结果 MUST 提供 report_data_ref。报告正文 SHALL 使用独立的 v1 JSON Schema，携带 contract、contract_version、report_schema_version、任务及运行 ID、attempt、输入引用与修订、Profile、版本清单、预标注引用及摘要、质量检查、指标、诊断、证据与确认、复核、发布状态。其他 Profile 的报告引用继续可选。

#### Scenario: 读取并验证报告
- **WHEN** 按 artifact_id 读取报告
- **THEN** MUST 校验实际字节 SHA-256、正文 Schema、报告版本、运行绑定、结果内容一致性及证据引用，缺失、错配或携带未登记字段时拒绝作为有效草稿

#### Scenario: 等待人工确认和教练复核
- **WHEN** 引擎生成报告草稿
- **THEN** confirmation_state MUST 为 pending_confirmation，review_state 为 pending_review，publication_state 为 unpublished，MUST NOT 直接发布、扩权或生成公开链接

#### Scenario: 纠正预标注
- **WHEN** 人工更正影响指标的输入并重新分析
- **THEN** MUST 使用新输入修订和新任务，保留原报告，后续发布仍须人工确认、教练复核及独立授权，Mock 永久不可发布
