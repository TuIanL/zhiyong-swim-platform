# 智泳云枢 · 新版平台

独立重建的游泳智能视频分析平台。仓库采用 Monorepo，各模块独立管理依赖、测试、构建和部署。main 已合入 Cloud Media Transfer（[PR #6](https://github.com/TuIanL/zhiyong-swim-platform/pull/6)）和 M4.1 云边同步契约文档（[PR #7](https://github.com/TuIanL/zhiyong-swim-platform/pull/7)）。

仓库：[TuIanL/zhiyong-swim-platform](https://github.com/TuIanL/zhiyong-swim-platform)。产品需求与任务：[Notion 项目](https://app.notion.com/p/410f602574aa816ea4a6f2b06985d412)。

## 当前已实现

- 账号注册、登录、可撤销/过期会话、当前账号、退出登录。
- 机构创建与当前用户所属机构查询；创建者成为该机构所有者。
- 机构成员管理及 owner/admin/coach/athlete 角色边界。
- 场馆创建、列表、详情和修改；教练/学员通过明确场馆授权访问。
- 服务器端机构/场馆归属检查、跨机构负向测试、专用测试库和独立初始迁移。
- EdgeNode、Camera Device、EdgeCredential与持久幂等登记；提供管理员节点/设备管理、凭据签发/撤销和Edge heartbeat。
- M2 Session/Asset/UploadIntent 与资源读取 grant；M3 支持单对象分片续传、整对象 SHA-256/受限 MP4 探测、ready 事务、播放/下载短期 URL 与隔离 S3 Adapter。
- PostgreSQL 17 专用可销毁实例上的迁移、schema、最小权限、角色矩阵与并发事务验证（见下方“验证”）。

这是本地开发基线，尚未完成商业化平台。RustFS 用于隔离 CI 测试。生产存储选型待评审，生产媒体存储保持关闭。视频隐私与监护人同意、保留/备份/删除政策未冻结。网页应用、邮件验证/找回密码、所有权转移、平台管理员、RLS 实测、外部身份系统、通用审计日志、Edge Runtime、云边同步和 AI 分析/模型接入仍待后续建设；没有复制旧演示数据或接入真实学员资料。

## Cloud 开发与启动

使用 Python3.13，创建新版自己的环境：

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.lock
python -m pip install -e . --no-deps
sh scripts/dev-cloud.sh init-db
sh scripts/dev-cloud.sh serve
```

交互接口：[http://127.0.0.1:8200/docs](http://127.0.0.1:8200/docs)。先注册、登录，再把返回的 access_token 填入 Authorize，即可创建机构和场馆。

开发数据库默认为本项目 `var/cloud.sqlite3`，不读取旧 `.env`。`init-db` 只允许新版 `var/` 内的 SQLite 文件；应用启动不会自动迁移数据库。没有默认账号、密码或超级管理员。

## 验证

本地默认只跑 SQLite（不改变日常语义，也不需要 Docker 或数据库）：

```bash
python -m pytest
OPENSPEC_TELEMETRY=0 openspec validate --specs --strict
```

PostgreSQL 需要显式启用，由专用入口创建可销毁实例并自动清理：

```bash
python scripts/test-postgresql.py            # 共享 API 用例 + PostgreSQL 专属用例
```

- 入口不接受任何数据库地址参数；`SWIM_CLOUD_DATABASE_URL` 与全部 `PG*` 变量会被忽略并剔除，不会连到业务库或旧库。
- 镜像在 [`configs/postgresql-test-image.json`](configs/postgresql-test-image.json) 锁定到 PostgreSQL 17 具体补丁与多架构 manifest list digest，本机 arm64 与 CI amd64 使用同一发布物。
- 每次运行新建唯一容器（`swim-pg-test-<run id>`）、回环随机端口、`tmpfs` 数据卷；结束按 run id 精确删除，**不要**执行 `docker system prune`。
- 产物写到 `var/`：`postgresql-junit.xml`、`postgresql-validation-summary.json`、失败时的 `postgresql-instance.log`（已脱敏）。

用例分三层：无标记为共享 API 用例（两后端都跑），`sqlite` 为 SQLite 专属，`postgresql` 为 PostgreSQL 专属。PostgreSQL 入口会同时运行共享与专属用例；若必需场景零收集、被跳过或共享用例未执行，入口非零退出，不会回退 SQLite 冒充通过。

若进程被 `SIGKILL`、宿主崩溃或断电，无法保证即时清理。恢复时先按 label 列出容器，逐条核对名称后再删除：

```bash
docker ps -a --filter label=com.zhiyong.swim-pg-test.run --format '{{.Names}}'
docker rm --force swim-pg-test-<run id>
```

每项集成测试在新版的隔离临时库内执行迁移。

历史 Cloud Edge Registry 验证使用迁移 `20261110_0002`，在 `20261106_0001` 的六表基础上新增四张 Registry 表。该切片的 API 快照包含 21 paths / 31 operations，其中 19 项基础操作、12 项 Registry 操作。SQLite覆盖原身份/机构/场馆回归及Registry模型、API、凭据和心跳；专用PostgreSQL套件扩展迁移往返、十表最小权限、拒绝未批准表及独立连接并发证据。该切片的实际测试结果见[Cloud Edge Registry Apply报告](docs/verification/cloud-edge-device-foundation-apply.md)，六表基线结果仍见[历史PostgreSQL报告](docs/verification/cloud-foundation-postgresql.md)；RLS 与生产部署仍未验证。

媒体存储验收使用专用 RustFS 容器与合成夹具。CI 固定 ffprobe 6.1.1。准备对应环境后在仓库根目录执行：

    python scripts/test-rustfs.py

## 结构与开发入口

```text
apps/venue-console/       场馆 LAN 管理前端
apps/personal-workbench/  独立个人视频分析工作台
services/cloud/          云端 API、迁移和测试
services/edge-runtime/    场馆本地计算服务
deploy/{cloud,venue,personal,dev}/
docs/{architecture,contracts,decisions,verification,engineering,reference}/
openspec/                 主规格、Change 与历史归档
configs/                  非敏感配置
scripts/                  现有 Cloud 开发及验证入口
var/                      本地开发数据（不提交）
```

| 模块 | 职责 | 开发入口 |
| --- | --- | --- |
| Cloud | 账号、Tenant、Site、设备登记、媒体与其他云端服务 | 仓库根目录的 [Cloud 开发与启动](#cloud-开发与启动) |
| Edge Runtime | 设备接入、视频采集、本地媒体、任务及现场运维 | [services/edge-runtime](services/edge-runtime/README.md) |
| Venue Console | 场馆 LAN 内的 Edge 管理 | [apps/venue-console](apps/venue-console/README.md) |
| Personal Workbench | 独立个人上传、分析提交、指标、报告和历史 | [apps/personal-workbench](apps/personal-workbench/README.md) |

Cloud 已有可运行入口。其余三个模块目前提供目录说明，运行入口随各自首个可运行切片交付。

| 部署 Profile | 范围 |
| --- | --- |
| [cloud](deploy/cloud/README.md) | 云端服务 |
| [venue](deploy/venue/README.md) | Edge Runtime 和 Venue Console |
| [personal](deploy/personal/README.md) | 独立 Personal Workbench |
| [dev](deploy/dev/README.md) | 本地组合开发、Mock 和集成测试 |

模块所有权、契约评审和 CI 演进见[工程组织说明](docs/engineering/monorepo.md)。

已创建新版专属 `.venv`，独立安装依赖并构建/安装项目 wheel，没有复用旧 `.conda` 或 `.env`、也没有向全局安装依赖。依赖锁记录本轮验证组合；依赖漏洞审计与其他操作系统仍需验证；PostgreSQL 历史证据见对应交付的 CI 报告，RLS、生产部署与生产数据操作仍未验证。开发脚本显式使用新版源码与环境；源码改动后无需重新安装 wheel。

本机曾出现隐藏 `.pth` 被 Python3.13 忽略的可编辑安装问题，已通过正常 wheel 安装及显式源码开发入口验证；打包回归用例防止 pytest 的源码路径掩盖安装问题。


公开注册只创建账号。机构角色来自服务端成员关系，不能由登录请求或注册字段指定。会话采用随机 bearer token，数据库仅存摘要；开发示例不将 token 写入文件。面向公网前仍需完成 TLS、注册/登录入口限流、邮箱验证、运维与安全评审。

历史代码、界面、视频、PPT 和研究资料位于本仓库外的历史归档。只按模块评估后引入，并保留来源、许可证、契约与回归证据。
