# Design

## Context

[提案](proposal.md)说明 ES-01 的首批交付范围。[部署规格](specs/edge-runtime-deployment/spec.md)定义操作者可验收的行为。[M4.2 固定 Runtime 说明](https://github.com/TuIanL/zhiyong-swim-platform/blob/2ca9d274813ac3af497f9604747fbb76bc908b27/services/edge-runtime/README.md)已给出独立 Python 安装、测试绑定、显式 `init` 及回环诊断入口。现有部署目录只有说明，首轮设计需要补齐从干净 Debian 主机到 Compose 实例的路径。`2ca9d27` 可作为对照试验基线，正式实现基线由评审确认后固定。

## Goals / Non-Goals

**设计目标**

- 同一镜像提供显式初始化和常驻服务两个入口，部署可以重试，容器重建可以复用原卷。
- 把模块回归、容器生命周期验收和现场验收绑定到各自实际测试的环境与提交。

**后续设计**

- 场馆 LAN API、正式凭据、目标 GPU 驱动、生产数据库与缓存由对应阶段评审。升级证明、Schema 迁移和 W8 的行为由 M4.2 接续。

## Decisions

1. **环境与制品。** 应用沿用 Edge 自有依赖与测试入口。以 Debian 13 amd64 CPU 环境作为首轮建议基线，固定源提交、镜像基础版本及摘要，并记录实际 Python、SQLite、Docker Engine 与 Compose 版本。先在 Debian 下按模块锁文件独立安装和测试，再用 `services/edge-runtime/` 内的构建入口生成镜像。测试机从干净检出复现构建，场馆配置只引用该模块制品。
2. **部署与本地检查。** `deploy/venue/` 使用一个隔离 Runtime 服务与同镜像的一次性初始化入口。初始化在服务停止时执行，显式登记合成身份并调用 `edge-runtime init`。常驻入口调用 `edge-runtime serve`，按现有语义用容器内 `127.0.0.1` 查询 `/healthz`、`/readyz` 和 `/diagnostics`。健康探针以 `/readyz` 判定可用，文档同时说明 `/healthz` 的进程含义。保留回环监听，验证期间通过 Compose exec 执行探针。容器使用固定非特权运行身份，初始化入口与服务入口共享数据目录写权限。
3. **持久卷布局。** 为 `EDGE_DATA_DIR` 和数据根目录之外的隔离绑定登记库配置独立的持久挂载。数据根内的 `staging` 与 `objects` 随同一个卷挂载，满足既有文件发布的同卷要求。重建复用同一镜像、两处原卷和同一测试身份，记录容器 ID 变化和账本、绑定、对象的连续性。误挂载的负向验收使用单独的空测试卷，保留原卷。
4. **断网实测。** 在线准备镜像、依赖与合成夹具，正式断网验收前记录镜像标识并保留已初始化卷。测试用 Compose 隔离配置禁用容器外部网络，保留回环，并通过隔离 Debian 主机的外网阻断覆盖 Docker daemon 的访问路径。冷启动用 `docker compose up` 的 `--no-build` 与 `--pull never`，启动后从容器内核对就绪、账本记录和对象。断网证据同时记录网络隔离状态及本地探针结果。 [Docker None 网络](https://docs.docker.com/engine/network/drivers/none/) · [Compose 启动选项](https://docs.docker.com/reference/cli/docker/compose/up/)
5. **证据入口。** 用既有 M4.2 合成夹具和 Runtime 入口产生采集事实、Outbox 与对象，沿用进程独占锁，夹具写入在常驻实例停机时执行。使用只读证据检查比较安装标识、事实标识、Outbox 事件标识及文件 SHA-256。将 Debian 模块回归与安装、重建、断网三组 Compose 证据分别记录，避免容器 HTTP 进程存活掩盖账本就绪问题。

## Risks / Trade-offs

- **基线分叉。** 本地 `main` 的 Edge 目录当前为说明，实施分支应依赖评审确认的 Runtime 提交。将 M4.2 和部署变更的提交与证据分别记入 PR，保留后续合并路径。
- **容器能启动但运行条件不满足。** 在 Debian 验证绑定登记库与数据卷的权限和挂载路径，覆盖空卷、身份错配以及健康和就绪状态的差异。现场实际文件系统与 GPU 条件在 ES-01 后续验收。
- **把离线冷启动扩展成离线首次安装。** 首轮具备预置镜像后的离线运行能力，首次安装媒介与现场分发条件由后续评审决定。镜像准备与断网启动分别记录。

## Migration Plan

1. 用评审确认的源码构建版本化镜像，在新的隔离卷上显式登记和初始化，再执行启动、重建及断网验收。
2. 如初始化失败，保留两处卷及脱敏日志，停机核对配置、绑定和权限后复试。若需回退隔离制品，先停服务、保留原卷，再使用已证实与现有账本 Schema 兼容的镜像重新启动。
3. 原有账本的升级与恢复沿用 M4.2 的显式流程。将 W8 的关闭、现场 GPU/真实挂载以及正式 PostgreSQL/Redis 的裁决分别记录到对应任务和验收中。
