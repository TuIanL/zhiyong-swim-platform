# ES-01 · Debian 隔离部署 Apply 记录

## 固定基线与环境

本轮使用 `codex/es-01-debian-deployment`，基线为 [PR #9 的 `6c3d7af`](https://github.com/TuIanL/zhiyong-swim-platform/commit/6c3d7af5e484eb2cc63757ff59d3fdf5ba59cd13)。在 Debian 来宾通过 Git bundle 独立检出，覆盖 ES-01 构建、配置、说明和测试夹具。检出后核对 SHA 和空工作区，再校验并应用部署文件。`git diff --exit-code 2ca9d274813ac3af497f9604747fbb76bc908b27 HEAD -- services/edge-runtime` 返回 0，说明基线包含此前实测的 [M4.2 Runtime](https://github.com/TuIanL/zhiyong-swim-platform/commit/2ca9d274813ac3af497f9604747fbb76bc908b27)。

| 项目 | 核对结果 |
| --- | --- |
| 来宾系统 | QEMU，Debian GNU/Linux 13.8（trixie），`x86_64`，内核 `6.12.118+deb13-cloud-amd64`，验证卷为 ext4 |
| 容器环境 | Docker Engine 29.10.1，Docker Compose v5.8.1 |
| Runtime 入口 | [`edge-runtime`](../../services/edge-runtime/pyproject.toml)，[模块锁文件](../../services/edge-runtime/requirements-dev.lock)，[M4.2 测试入口](../../services/edge-runtime/README.md) |
| 部署材料 | [Dockerfile](../../services/edge-runtime/Dockerfile)，[Compose](../../deploy/venue/compose.edge-runtime.yaml)，[隔离部署与验收说明](../../deploy/venue/README.md) |

验证目录使用独立的来宾本地磁盘与合成身份。现场设备、真实挂载、生产数据库及 M4.2 的 W8 独立复验属于各自的验收工作。

## Debian 模块回归

在来宾通过 `python3 -m venv` 创建独立环境，按 `requirements-dev.lock` 安装，再执行 `python -m pip install --no-build-isolation --no-deps .` 和 `python -m pip check`。加载路径落在该 venv 的 `site-packages`。原生解释器为 CPython 3.13.5，SQLite 为 3.46.1。

第一轮 `python -m pytest -q -o junit_family=xunit1 --junitxml=...` 用时 266.88 秒，134 项通过，2 项 W10 失败。来宾 SSH 默认 `umask 0002`，用例直接写入的模拟冲突对象实际为 `0664`。Runtime 会在哈希计算前拒绝打开群组可写文件，导致两个用例中的 `hashed` 为 1。保留原始失败证据，在隔离测试进程中设置 `umask 077` 后，原 W10 两项均通过。测试权限调整只作用于合成夹具，Runtime 的文件拒绝策略和断言按基线执行。

从同一安装后的 venv 执行 `(umask 077; python -m pytest -q -o junit_family=xunit1 --junitxml=...)`，全量 **136 通过、0 失败、0 跳过**，用时 272.60 秒。M4.2 的 macOS 对照也是 136 项通过。

独立 CLI 冒烟实测 `edge-runtime init` 两次和 `verify-files` 均返回 0。`serve --port 0` 在回环启动，`/healthz`、`/readyz`、`/diagnostics` 均返回 HTTP 200，停服退出码为 0。

## Debian Compose 实测

另建干净检出，加载相同基线和已校验的部署文件。`docker compose config --quiet`、启用 `setup` Profile 后的配置校验以及 `docker compose build edge-runtime` 均通过。基础镜像为 `python:3.13.13-slim-trixie`，固定索引摘要 `sha256:aa938a849bcb82dce8f49480f056ab82bf5c1c3ebc294f0430f37b6820e7f286`。实测镜像 ID 为 `sha256:656d54f31aead121b0aae762da88e6d090e55154baabcd8f2310d0ee49e101fb`，平台 `linux/amd64`。容器内 Edge CLI 可运行，13 项适用依赖均符合锁文件，Python 3.13.13，SQLite 3.46.1。

初始化和运行入口均以 UID/GID `1000:1000` 执行。`docker inspect` 确认来宾 `var/es-01/data` 和 `var/es-01/binding` 分别挂到 `/var/lib/zhiyong/edge` 与 `/var/lib/zhiyong/binding`，均可写。登记库权限为 `0600`，`staging` 和 `objects` 的文件系统设备号均为 `65025`。隔离配置使用样例测试身份，容器网络为 `none`。

| 部署规格场景 | 实测证据 |
| --- | --- |
| 干净 Debian 环境安装后就绪 | 显式登记测试身份和 `edge-init` 完成。Compose 标记健康，`/healthz`、`/readyz`、`/diagnostics` 均为 200。 |
| 未初始化的数据卷不会被启动过程接管 | 独立空目录启动后 `/healthz` 为 200，`/readyz` 为 503，诊断原因 `ledger_missing`。检查确认空目录中未生成账本。 |
| 容器重建后恢复原账本和文件 | 容器 ID 从 `cc32ec587dbf` 变为 `e55d6497b2c7`，`/readyz` 为 200。`cmp before.json after.json` 通过，安装标识、采集事实、Outbox 事件和文件 SHA-256 一致。 |
| 重建时误用空卷或其他身份 | 空卷与错误 Node 分别返回 503，错误 Node 报 `identity_mismatch`。两次健康探针均返回 200。恢复正确配置后重新就绪，`cmp before.json recovered.json` 验证原记录与文件摘要一致。 |
| 阻断外网后冷启动 | 已预置镜像并停止 Runtime。用来宾临时 nftables 规则拦截公网和转发流量，实测公网 TCP 连接超时且拦截计数增加。`docker compose up --no-build --pull never` 使用原镜像冷启动，健康和就绪均为 200，容器网络为 `none`，`cmp before.json offline.json` 通过。 |

断网验收保留本地回环与原有 SSH 会话，并设定超时回退。结束时删除测试规则、停止回退计时器，随后独立确认测试规则不存在。测试 Runtime 已停止，原隔离目录留存用于取证。

## 证据与交付状态

- 部署实测源码树为 `c5380d1f1e0805b3d58aa1215822cdf2ebb7d641`，由基线提交和六份部署文件生成。`provenance.log` 记录每份部署文件的 SHA-256。
- 实施提交的源码树为 `6d3d0fe60abd21b9dde762fd70d4db75dda779e4`。提交前用原始覆盖包重建并核对了实测树。两棵树的差异是 Git 将 `deploy/venue/README.md` 的 CRLF 行尾统一为 LF，其余五份部署文件逐字节一致。
- 仓库收录了 [Debian 验收证据](edge-runtime-debian-deployment-evidence/)，包括日志、三份 JUnit、[Compose 验收脚本](edge-runtime-debian-deployment-evidence/compose-suite.sh)、四份合成快照和输入摘要。`compose-run.log` 与 `debian-prerequisites.log` 的提交副本统一为 LF 并去除行尾空白，原文件保存在本地 `var/es01-debian-apply-1f_pwv9j/evidence/`。全量通过记录 [`edge-native-private-umask-junit.xml`](edge-runtime-debian-deployment-evidence/edge-native-private-umask-junit.xml) 的 SHA-256 为 `1da225d4da4d9ccbab3b140e867f241663d07c68bb49b1d2c16151e0dceb2067`，目录中同时保留首次失败的 JUnit。
- `before.json`、`after.json`、`recovered.json`、`offline.json` 的 SHA-256 均为 `0cc339abf1d8aa1b865ffbacb855f8dade61f809b232bf2759be3cd143f68cff`。
- `openspec validate --changes --strict` 通过 2 项，包括 ES-01 与 M4.2。`openspec validate --specs --strict` 通过 6 份主规格。来宾与本地的六份部署文件摘要一致，三份 JUnit 和四份合成快照核对通过。
- Debian 隔离部署实测已提交 [ES-01 草稿 PR #10](https://github.com/TuIanL/zhiyong-swim-platform/pull/10)，目标分支为 `main`。[实施提交 `63ce7781031c1b904798bed80df7a99f468556de`](https://github.com/TuIanL/zhiyong-swim-platform/commit/63ce7781031c1b904798bed80df7a99f468556de) 和 [创建 PR 时的证据提交 `46d28e3e046e5a0a979f95ac534c6fddad33d4f9`](https://github.com/TuIanL/zhiyong-swim-platform/commit/46d28e3e046e5a0a979f95ac534c6fddad33d4f9) 供独立 Verify 复查。
- `main` 尚未合入 [M4.2 PR #9](https://github.com/TuIanL/zhiyong-swim-platform/pull/9)。[ES-01 增量对比](https://github.com/TuIanL/zhiyong-swim-platform/compare/6c3d7af5e484eb2cc63757ff59d3fdf5ba59cd13...46d28e3e046e5a0a979f95ac534c6fddad33d4f9) 以实测基线为起点，M4.2 合入后需确认 PR #10 的合并范围。
