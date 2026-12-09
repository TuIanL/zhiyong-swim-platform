# Mock 与占位登记表（AG-M）

依据 [design.md D11](design.md#d11)。本表是 Propose 阶段的人读版本；Apply 后以 `docs/contracts/analysis-gateway/v1/placeholders.json` 为唯一权威，本表随 Change 归档保留初始快照。

Notion 跟进卡：[替换 AnalysisGateway Mock 与占位项（AG-M 登记表）](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde)。

## 标记约定

- 代码、配置、文档、UI 文案中凡属 Mock 或占位，必须带 `MOCK(AG-Mnn)`：Python/Shell/YAML 写 `# MOCK(AG-M01): 原因`；JS/TS 写 `// MOCK(AG-M03): 原因`；Markdown 写 `` `MOCK(AG-M02)` ``。
- JSON 无法注释时，把文件路径登记在该条目的 `example_files`。
- `provenance.kind = mock` 的结果在界面和报告中必须显示“Mock / 非真实分析”并附登记 ID。
- 新增 Mock 必须先在登记表加条目，否则一致性测试失败。条目替换完成后改为 `replaced`，标记仅可保留在机器登记表指定的测试目录、OpenSpec Change 历史和登记说明中。

## 条目（2026-12-08 初始，全部 `open`）

| ID | Mock / 占位内容 | 为什么暂用 | 替换为 | 退出条件 | 归属 / 跟进 |
| --- | --- | --- | --- | --- | --- |
| AG-M01 | Profile 登记表只有 `mock.synthetic@1`，指标键只有 `mock.*` | 首版泳姿、机位、指标、诊断规则未冻结（Q3=A） | 首版真实 Profile 及指标键登记 | 负责人冻结首版范围，新 Profile 与样例合入，`mock.synthetic` 仅保留为测试 Profile 并在登记表中标为测试专用 | 项目负责人（业务范围） |
| AG-M02 | 个人来源 `owner_ref` / `workspace_ref` 为不透明字符串 | 个人账户与工作区归属模型未批准（Q2=A） | 正式个人归属字段与授权规则 | PU-5 审批通过并以契约 v1 可选字段或 v2 落地 | ES-09 PU-5；项目负责人审批 |
| AG-M03 | Personal Workbench 使用 MockAnalysisGateway | 真实分析引擎与 Cloud 接口尚不存在 | 真实 AnalysisGateway 适配 | PU-4 接入真实提供者并移除活动 Mock 标记。仅 `apps/personal-workbench/tests/` 中已登记路径内的测试夹具可保留原标记。 | ES-09 PU-4（Mike） |
| AG-M04 | Edge Runtime 使用 MockAnalysisWorker | 真实 AI 引擎尚未接入 | 真实分析 Worker | ES-05 后续切片接入真实引擎并通过同一契约测试 | ES-05（Mike）；统一分析引擎 |
| AG-M05 | 契约无 HTTP 绑定，Cloud 无 AnalysisTask 表/路由 | 本 Change 只定数据契约 | Cloud AnalysisTask 实施 Change（路由、持久化、权限） | 实施 Change 合并并通过本契约一致性测试 | 项目负责人（Cloud） |
| AG-M06 | AnalysisTask 下发与结果上行未接入云边同步 | M4 v1 白名单不含分析事件 | 云边同步协议的分析扩展（新版本） | 同步协议扩展经 OpenSpec 批准并实现 | 项目负责人（云边同步） |
| AG-M07 | 结果接纳的服务身份未定义 | 信任边界待单独评审 | 服务身份约束方案 | 「P0｜建立新版分析结果入口的服务身份约束」完成 | 项目负责人（安全） |
| AG-M08 | 只有 `report_data_ref`，没有报告内容结构 | 报告结构依赖首版指标 | ReportData Schema 与发布流程 | 报告 Schema 登记并有样例 | 项目负责人（报告） |
| AG-M09 | `subject_refs` 为不透明引用 | Athlete/Coach 业务模型未实现 | 业务档案 ID 与授权关系 | 业务档案模型 Change 合并 | 项目负责人（业务模型） |
