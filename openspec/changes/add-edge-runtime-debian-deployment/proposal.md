# Proposal

## Why

ES-01 要求 Edge Runtime 可重复安装，并在重启或无公网时继续提供本地 API 和存储。本地 `main` 的部署入口目前只有说明，M4.2 已有隔离 Runtime 和 macOS 回归证据，需要把该实现带到已确认的 Debian 开发环境，取得可复现的部署证据。

## What Changes

- 交付 ES-01 的首个可运行切片，提供 Debian CPU 环境的隔离 Edge Runtime 镜像、场馆 Compose 入口及安装、启动和恢复说明。建议首轮验证环境为 Debian 13 amd64。
- 复用 M4.2 的隔离 CLI、SQLite 账本、测试身份绑定和 MockCloudAdapter。首次安装显式登记并初始化，正常启动从原持久卷恢复。健康与就绪检查沿用现有回环接口。
- 在干净环境取证，覆盖安装及健康检查、重建容器后复用原账本与本地文件、预置镜像并断开公网后的冷启动。代码、测试、部署配置和说明一起评审。
- 首轮交付覆盖 ES-01 的隔离验证。目标 GPU 工作站、驱动、真实挂载、正式 PostgreSQL/Redis 选型和场馆上线保留为后续验收。W8 的升级证明及 M4.2 归档继续由原 Change 处理。

## Capabilities

### New Capabilities

- `edge-runtime-deployment`：场馆 Edge Runtime 的独立安装、部署生命周期、持久卷复用和无公网启动。

### Modified Capabilities

无。

## Impact

- 镜像构建与模块测试入口在 `services/edge-runtime/`。Compose、隔离配置样例与部署说明在 `deploy/venue/`。首轮 Compose 运行 Edge Runtime，Venue Console 随其自己的切片接入。
- 运行时基线来自 [M4.2 PR #9](https://github.com/TuIanL/zhiyong-swim-platform/pull/9)。[实现 `2ca9d27`](https://github.com/TuIanL/zhiyong-swim-platform/commit/2ca9d274813ac3af497f9604747fbb76bc908b27) 可用于隔离对照，正式 Apply 使用评审确认的 Runtime 基线。此前的 [136 项 macOS 回归](https://github.com/TuIanL/zhiyong-swim-platform/blob/6c3d7af5e484eb2cc63757ff59d3fdf5ba59cd13/docs/verification/edge-runtime-persistence-remediation-round-2.md) 作为对照证据，Debian 实测由本 Change 交付。
- 操作者通过本地入口初始化和观察隔离 Runtime。Cloud API、OpenAPI、M4.1 云边契约和仓库级 CI 不在本切片范围。真实 Cloud 同步实施和双端集成仍按 [M4.3/M4.4 交接](../../../docs/architecture/cloud-edge-sync-v1.md) 推进。
- [Notion ES-01](https://app.notion.com/p/P1-Edge-Runtime-410f602574aa81608463d9de3e26368a) 记录项目任务状态。实施和复验各自把 PR、固定提交和证据回链至该任务。
