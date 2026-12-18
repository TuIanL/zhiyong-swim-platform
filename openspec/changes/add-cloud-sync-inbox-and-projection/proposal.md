# Proposal

## Why

单场馆试点计划在 2027 年 1 月初交付、1 月中旬验收。试点第 3 条需要从云端发起训练，第 6 条需要联网恢复后可核对每条事实。M4.2 已有本地账本，Cloud 仍缺正式分配、连续下发、可重放的接收证据和终态裁决。M4.3 为 M4.4 双端联调提供这些入口，单独完成本项仍不能证明报告链路通过。

## What Changes

- 按 [M4 v1 契约](../../../docs/contracts/cloud-edge-sync-v1.md) D2–D4 提议实现 capture_demo 单次分配、取消、命令分页与 ACK、按分配消费、采集和任务投影及对账。
- 在现有 Session 取消事务内联动未终结任务，覆盖按需媒体请求、上传终结及凭据竞态。以协议客户端、SQLite、PG17 和隔离 RustFS 验证。
- **BREAKING** 依赖 Q1 批准后，新媒体同步请求才收紧为必须匹配正常接纳事实。仅声明采集标识的调用将失败，既有请求不回填。
- 依赖 Q2–Q4 的推荐范围及验收拆分见 [设计](design.md)。不实现真实 Edge 适配器、分析调度、结果接纳或报告发布。

## Capabilities

### New Capabilities

- `cloud-sync-inbox-and-projection`：限定 Cloud 任务控制、节点线路、持久收据和投影的权限与原子性。

### Modified Capabilities

- `cloud-training-session`：增加父取消与任务联动义务，沿用媒体收口要求。
- `cloud-media-sync-request`：按 Q1 推荐方案，以尚未归档的按需同步 Delta 为预期基线，保留四个场景并调整声明采集的准入断言。

## Impact

Apply 涉及 Cloud 路由、增量迁移、Registry 鉴权、Session 与媒体服务、客户端契约测试及 OpenAPI 快照。消费者为云端管理调用方、Mike 负责的 Edge Runtime 和媒体请求调用方。实施前由项目负责人与受影响模块负责人评审兼容窗口。沿用 ADR 0004、0006 和既定 P01–P10，不增加基础设施。本次仅提交提案，不更改契约、主规格、代码或登记表。

「不可变信封和原子收据」按 Q4 推荐范围保留 v1 白名单。「按会话读取任务与正常采集」依赖 Q7 选项 A 获批，拟供试点操作者查看任务进度及选择 capture_id。两项均不改变 D4 的控制权限。Q1 的创建准入和新增错误码、Q7 的只读接口均须获负责人批准后在 Apply 同步相应契约及 OpenAPI。Q5 只约束本 Change 的 Archive，前置按需请求规格须先归档。
