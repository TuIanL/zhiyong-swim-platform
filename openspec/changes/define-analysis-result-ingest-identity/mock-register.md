# Mock 与占位登记（本 Change）

权威登记表为 `docs/contracts/analysis-gateway/v1/placeholders.json`。本 Change 不新增 AG-M 条目，只调整以下两项（Apply 时落地）：

| ID | 现状 | 本 Change 后 | 说明 |
| --- | --- | --- | --- |
| AG-M07 | `open`：结果接纳的服务身份未定义 | `replaced` | 由 `analysis-result-ingest` 规格替换；`follow_up.notion_url` 改指 P0 卡 |
| AG-M05 | `open`：无 HTTP 绑定与 Cloud 持久化 | 仍 `open`，退出条件追加本规格 | 新增守卫测试带 `MOCK(AG-M05)` 标记，Cloud 实施时替换为鉴权矩阵测试 |

Notion 跟进：[替换 AnalysisGateway Mock 与占位项（AG-M 登记表）](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde) 将同步上述变化。
