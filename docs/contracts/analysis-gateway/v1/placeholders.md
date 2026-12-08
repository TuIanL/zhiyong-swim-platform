# AnalysisGateway v1 Mock 与占位登记说明

[placeholders.json](placeholders.json) 是状态唯一权威，由 [JSON Schema](placeholders.schema.json) 和根 pytest 校验。 `example_files` 使用仓库根目录相对路径，记录无法注释的 JSON 配置和样例。同一 JSON 文件涉及多个条目时，可登记在每个对应条目下。

新增内容须先分配未使用的 `AG-Mnn` 并记录原因、替换目标、退出条件、归属和跟进任务。代码按语言添加注释，例如 `# MOCK(AG-M01): 使用合成 Profile 进行契约测试`。已替换的登记项保留历史状态，清除活动文件中的对应标记和过期样例路径。OpenSpec Change 及归档和本说明保留历史标记，出现的 ID 仍须登记。

[契约中的 Mock 与占位规则](../../analysis-gateway-v1.md#mock-与占位) · [Notion 跟进卡](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde)
