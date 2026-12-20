# AnalysisGateway v1 Mock 与占位登记说明

[placeholders.json](placeholders.json) 是状态唯一权威，由 [JSON Schema](placeholders.schema.json) 和根 pytest 校验。 `example_files` 使用仓库根目录相对路径，记录无法注释的 JSON 配置和样例。同一 JSON 文件涉及多个条目时，可登记在每个对应条目下。

新增内容须先分配未使用的 `AG-Mnn` 并记录原因、替换目标、退出条件、归属和跟进任务。代码按语言添加注释，例如 `# MOCK(AG-M01): 使用合成 Profile 进行契约测试`。

条目标为 `replaced` 时，移除活动文件中的标记和过期样例路径。需要继续使用的测试夹具可以保留标记，前提是文件位于该条目 `retained_test_paths` 登记的目录内。目录前缀以仓库根目录为起点，含独立的 `tests/` 路径段，并以 `/` 结尾。未登记的目录，包括相邻的源码与测试目录，仍会触发残留检查。OpenSpec Change 及归档和本说明可以保留历史标记，其中出现的 ID 仍须登记。

[契约中的 Mock 与占位规则](../../analysis-gateway-v1.md#mock-与占位) · [Notion 跟进卡](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde)

`MOCK(AG-M10)` 跟踪媒体同步请求的采集事实存在性检查。Cloud Inbox 接纳 `capture.recorded` 后接入同域、同来源校验。 [权威登记](placeholders.json)

- MOCK(AG-M01) 仅保留测试用途，待正式 Profile 和样例合入后核销。
- MOCK(AG-M11) 正式模型交付前由官方 Body7 临时接替，PR 2 实装。
- MOCK(AG-M12) CPU 无权重替身与协议夹具，仅限验证。
- MOCK(AG-M13) JSONL 文件回放仅供适配验证。
