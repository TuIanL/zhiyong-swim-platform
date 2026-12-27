# Proposal

## Why

单场馆试点的“从云端创建任务到生成报告”链路仍缺少 Cloud AnalysisTask 的持久化、授权和结果接纳入口，也没有可校验的 ReportData 与最小发布流程。该 Change 把这条云端链路拆成约一周可实施的两个 PR，为 1 月初交付留出评审和验收时间。

## What Changes

- 为已由 Cloud Inbox 正常接纳的 `venue_capture` 创建不可变 `AnalysisInputSnapshot` 和绑定固定 Profile、执行 EdgeNode 的分析任务；定义 EdgeCredential HTTP 下发、媒体描述登记、取消请求、运行事实与 `submit_result` 绑定。
- 按 `analysis-result-ingest` 主规格持久化任务、运行、事件、结果、收据和审计记录，建立用户查询与发布接口，并在 OpenAPI 中登记稳定 `operationId` 和完整响应 Schema。
- 登记结构化 ReportData Schema 与有效/无效样例；由 Cloud 从已接纳的 `AnalysisResult` 确定性派生报告，并交付最小的整份报告发布/撤回流程。
- 将实施前“不得出现分析结果写入路由”的主规格场景改为实施后只允许 `submit_result` 的约束；保持 M4 v1 同步白名单不变。
- ReportData JSON 是权威内容；试点时的 PDF 导出由后续教练/学员 Web Change 使用浏览器打印生成，不由 Cloud 保存 PDF 文件，也不新增读取权限。

## Capabilities

### New Capabilities

- `cloud-analysis-task`: Cloud 分析任务创建、节点分派、运行事件、取消请求、结果接纳及按现有 Session/Asset 授权读取。
- `analysis-report`: Cloud 从已接纳结果派生 ReportData，并支持最小人工复核发布与撤回。

### Modified Capabilities

- `analysis-result-ingest`: 将“实施前无写入路由”约束改为实现后只经分派 EdgeCredential 的 `submit_result` 写入，并将首次接纳的原子性覆盖到结果、收据与审计记录。

## Impact

- Apply 将影响 Cloud 模型、路由、授权、迁移、测试、`docs/contracts/openapi.json`、AnalysisGateway HTTP 绑定和 ReportData Schema；本次 Propose 只新增本 Change 的 proposal、design、Delta 与 tasks 文件。
- Apply 必须等待 PR #24 合并；迁移基于合并后主线并排在 `20261220_0007_sync_inbox` 之后。PR #25 没有代码依赖，本 Change 只读取其 `AnalysisResult` 形状和 `freestyle.basic@1` 登记。
- 独立 Edge HTTP 绑定不扩展 M4 v1 分析事件白名单；教练—学员关系、学员读取、Web 前端和 PDF 打印由后续 Change 承接。ReportData Schema 会提供无损渲染所需字段；PDF 不是独立存档，也不会带来额外读取权限。
