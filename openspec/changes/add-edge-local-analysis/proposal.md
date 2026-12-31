# ES-05 场馆本地分析任务与 Mock Worker

## Why

M4.2 已交付独立 SQLite 账本和 Cloud Assignment。ES-05 需要在该账本内执行独立分析任务，保留可核验的运行身份、检查点、停止证明和本地终态。

## What Changes

- 在 Edge 账本中依 `capture_id` 登记独立 AnalysisTask 和运行记录。Runtime 同事务认领并裁决终态，录像使用原有认领和取消入口。
- 通过 `MOCK(AG-M04)` Worker 和合成输入验证检查点恢复、显式重试、取消竞态以及结果和脱敏错误收取。
- 使用现有 Debian 13.8 台架、已有 SQLite 升级入口和隔离测试目录验证。

## Capabilities

### New Capabilities

- `edge-local-analysis` — 场馆 Mock 分析任务的本地持久化与 Worker 生命周期。

### Modified Capabilities

## Impact

实现位于 `services/edge-runtime/`。消费者为显式启用 Mock 的内部 Runtime 调用方。Cloud 结果接纳、跨端取消冲突、真实引擎和公开接口维持原有边界。[ES-05 正式任务](https://app.notion.com/p/ES-05-Worker-41ef602574aa8172ae5efbdae0d80ec8) · [AnalysisGateway v1](../../../docs/contracts/analysis-gateway-v1.md)
