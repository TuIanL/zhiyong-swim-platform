# ADR 0005｜AnalysisGateway v1 统一分析契约

状态 **已批准**（负责人 TuIan，2026-12-09，项目对话决策卡）

Venue Capture 与 Personal Upload 需要共享可校验的任务与结果信封。首版业务范围仍待冻结。负责人已记录本次交付方案，详见 [Q1–Q6 签批](../../openspec/changes/archive/2026-12-09-define-analysis-gateway-contract/design.md#decision-signoff)。

| 决策 | 选择 |
| --- | --- |
| D1 / Q1=B、Q4=A、Q5=A | 交付文档、JSON Schema 2020-12、样例及一致性测试。权威 Schema 位于 `docs/contracts/analysis-gateway/v1/`，沿用 Cloud `test` Job。OpenSpec 主规格在 Archive 时同步 |
| D2 | `submit`、`get_task`、`list_events`、`cancel`、`get_result` 为传输无关的操作。HTTP 绑定及 Cloud 表、路由与权限由实施 Change 定义。 `MOCK(AG-M05)` |
| D3 | 固定 v1 版本标识及封闭核心对象，扩展点为命名空间 `extensions` 和 Profile 参数。v1 只兼容增加可选字段与登记项 |
| D4 / Q2=A | 以不可变输入 revision 和判别来源保留真实归属。个人以不透明引用表达，待 PU-5 决定正式模型。 `MOCK(AG-M02)` |
| D5 / Q3=A | 按 Profile 登记参数、指标键和诊断阈值，v1 仅登记 `mock.synthetic@1`。重跑创建新任务。 `MOCK(AG-M01)` |
| D6 / Q6=A | 任务终态不可逆；重试属于运行历史。部分可用性由指标 `availability` 表达 |
| D7 | 运行与结果携带独立版本清单和来源标记 |
| D8 | 质量门禁、可用性、诊断复核与证据是结果信封的一部分；报告保留 `report_data_ref`。 `MOCK(AG-M08)` |
| D9 | 约定可登记的错误码、脱敏消息和重试提示 |
| D10 | DTO 只载必要元数据和引用；授权由传输层负责。沿用 Cloud 与执行方权威边界。同步扩展与结果接纳服务身份分别评审。 `MOCK(AG-M06)` AG-M07（已由 ADR 0006 替换） |
| D11 | 登记、标记、清理可追踪的 Mock 与占位，根 pytest 约束登记一致性，消费者展示 Mock 来源与登记 ID |
| D12 / Q7=A（2026-12-09） | 指标 `unit` 采用 UCUM 风格 token（如 `m.s-1`、`{stroke}.min-1`、`%`），禁止 `/`、`:` 与空白。只规定写法，首版单位清单仍待冻结 |
| D13 / Q8=A（2026-12-09） | 成功任务必须带 `latest_run`；运行事件携带 `analysis_run_id` 与 `attempt`，每次重试生成新运行 ID 且 `attempt` 加 1，消费者以 `get_task` 的 `latest_run` 为准。已替换 Mock 的标记只可保留在登记的 `retained_test_paths` 测试目录 |

待定项包括首版泳姿、机位、指标、诊断和报告结构，个人资源归属与隐私政策，业务档案模型，分析执行位置，分析下发及结果上行协议版本，服务身份、HTTP 绑定和 Cloud 持久化授权。 `MOCK(AG-M01)` `MOCK(AG-M02)` `MOCK(AG-M05)` `MOCK(AG-M06)` AG-M07（已由 ADR 0006 替换） `MOCK(AG-M08)` `MOCK(AG-M09)`

[契约与消费者映射](../contracts/analysis-gateway-v1.md) · [设计依据](../../openspec/changes/archive/2026-12-09-define-analysis-gateway-contract/design.md)
