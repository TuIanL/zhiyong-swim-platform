# Spec Delta

## Purpose

为同一训练课内的不同学员建立彼此隔离的只读视图，按请求核对当前绑定、参与、采集归属与真实报告发布状态，限定本人在线播放范围。

## ADDED Requirements

### Requirement: A1 本人摘要隔离

Cloud SHALL 仅通过 /api/v1/me 提供本人视图，每请求核对有效账号、当前机构 athlete、绑定本人且未停用的档案和本人参与记录，不要求 SiteMembership。

#### Scenario: 同课两人

- **WHEN** 学员甲和学员乙各有录像和已发布报告
- **THEN** 甲的列表和摘要只含本人参与摘要及本人可读报告，不含乙的姓名、人数统计、采集、任务 ID 或其他可推断信息。甲读乙的记录详情 404，反向相同

#### Scenario: 摘要时间与场馆

- **WHEN** 本人打开记录列表或详情
- **THEN** 摘要包含 athlete_id、session_id、本人泳道、site_name、site_timezone、status、created_at、可空 started_at 和本人可见 reports。排除课程自由标题，按场馆时区显示「训练课」加 started_at，缺失时用 created_at

#### Scenario: 旧路由不扩权

- **WHEN** athlete 即使有场馆权限、旧 grant 或已发布报告，调用原 Session、Asset、分析任务、报告读取路由
- **THEN** list_sessions 有场馆授权时 200 且 items 为空、next_cursor 为空、不返回任何计数，无场馆授权时 404。Session 与 Asset 详情、子资源、任务、报告及原媒体签发一律 404，三个资源谓词不变

#### Scenario: 权限失效

- **WHEN** 解绑、换绑、停用、移出机构或失去角色后复用旧地址或游标
- **THEN** 下次请求即拒绝，已认证但业务条件不符统一 404，失效登录凭证仍按身份规则 401。非参与者不可读详情且列表不含该课

### Requirement: A2 本人报告

Cloud SHALL 在 A1 之上按任务联查同域唯一采集的当前归属、真实来源和当前发布状态，禁止以任务成功或历史快照代替授权。已发布报告首次指定后立即按当前归属可读，发布状态从任务组 3 查询，不使用 v1 固定的 unpublished 常量推断。

#### Scenario: 不可区分

- **WHEN** 请求他人、未发布、已撤回、Mock 或不存在的报告
- **THEN** 相同 404，无存在提示，列表不含任何相关条目或计数。撤回或改派后旧报告地址下一次请求即失效，仍参与者可读不含该报告的摘要

#### Scenario: 姓名外置

- **WHEN** 授权读取报告
- **THEN** 仅在外层 subject 提供当前 athlete_id 和显示名。ReportData 不写入这两项，投影不含备注、同课自由标题及其他学员信息

### Requirement: A3 本人播放

Cloud SHALL 在 A2 全部条件成立时仅对唯一匹配的 ready 已验证云对象签发短期播放地址，不提供下载。

#### Scenario: 试点按需同步

- **WHEN** 教练复核发布时录像尚未上云
- **THEN** 前端提示未上云，仅具 S-manage 的教练或管理员能经现有按需同步接口发起。学员不得触发同步，独立播放不授予 S-read、S-manage 或 A-read

#### Scenario: 云端无片

- **WHEN** 已授权报告没有 ready 云录像
- **THEN** 200 no_video，不触发上传。ready 精确对象失验返回 503，不替换对象

#### Scenario: 短时签发

- **WHEN** 本人申请播放后报告撤回或归属改变
- **THEN** 仅允许精确对象，private/no-store，默认 60 秒，正时限不超过 300 秒及身份和授权剩余期限。下一次签发 404，已发 URL 不保证立即失效。其他学员始终 404

### Requirement: A4 Cloud 不下发学员归属且 AG-M09 保持 open

Cloud SHALL 仅在 Cloud 保存归属，创建快照时省略 subject_refs，读取授权不得依据快照。v1 不透明语义、契约版本、Schema 和样例保持原样。

#### Scenario: 创建、重跑与改派

- **WHEN** 创建场馆分析快照、复用不可变输入重跑或改派采集
- **THEN** 不向 Edge 下发学员归属，按 Cloud 当前绑定、归属和发布状态鉴权。AG-M09 仍为 open，仅更新退出条件为下一个契约主版本明确主体引用语义并完成兼容迁移和消费者验证
