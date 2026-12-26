# Cloud 测试环境（阿里云小服务器）

2026-12-26 部署。只用于验证云端功能：不跑画面识别，不放真实学员影像或真名。

## 怎么访问

数据库、对象存储和 Cloud 接口都只监听服务器本机，没有新开公网端口。通过 SSH 隧道访问，在已配好服务器密钥的电脑上运行：

```
ssh -N -L 18200:127.0.0.1:18200 -L 19000:127.0.0.1:19000 root@<服务器地址>
```

保持窗口开着，然后打开 http://127.0.0.1:18200/docs 。两个端口都要转发，而且本机端口号不能改：视频上传和播放地址里写死了 19000，改了就打不开。

没有默认账号，在接口页用 `POST /api/v1/auth/register` 注册即可，请用 `@example.test` 这类虚构邮箱。

## 日常操作（在服务器上以 root 运行）

| 要做什么 | 命令 |
| --- | --- |
| 更新到新版本 | `zhiyong-cloud deploy <提交号或分支名>` |
| 回退到上一版 | `zhiyong-cloud rollback` |
| 停掉，开机也不启动，数据保留 | `zhiyong-cloud stop` |
| 重新启动 | `zhiyong-cloud start` |
| 看状态和内存 | `zhiyong-cloud status` |
| 用虚构数据走一遍全流程 | `zhiyong-cloud smoke` |
| 手动备份数据库 | `zhiyong-cloud backup` |
| 看日志 | `zhiyong-cloud logs 200` |

- 更新时会先备份数据库，再迁移、切换、检查；检查不过会自动退回原版本。
- 回退时，如果两个版本的数据库结构不同，会恢复到更新前的数据，更新之后写入的数据只留在一份备份里。
- 不能用 SSH 时，可以在阿里云控制台「ECS 云助手」里执行同样的命令。

## 组成

| 部分 | 说明 |
| --- | --- |
| Cloud 接口 | `zhiyong-cloud-api`，127.0.0.1:18200 |
| 媒体后台任务 | `zhiyong-cloud-worker` |
| PostgreSQL 17 | Debian 官方包，127.0.0.1:5432，库名 `swim_cloud_test`，迁移和应用用不同账号 |
| RustFS 1.0.5 | `zhiyong-rustfs`，127.0.0.1:19000 |
| ffprobe 6.1.1 | 代码锁定此版本，在服务器上从源码编译，放在 `/opt/zhiyong-cloud/bin` |

没有用 Docker，省内存。四个服务合计最多用 1100 MB 内存，超出时先限制它们，保住原型网站。另加了 2 GB 交换空间。

- 代码：`/opt/zhiyong-cloud/releases/<提交号>`，`current` 指向在用版本
- 数据和备份：`/var/lib/zhiyong-cloud`、`/var/lib/postgresql/17/main`
- 配置和随机生成的密码：`/etc/zhiyong-cloud`，只有 root 能读，不要复制出来

## 几点限制

- `SWIM_MEDIA_ENVIRONMENT=development` 已显式设置。代码目前只允许开发或隔离测试环境开启媒体功能。
- 模拟分析开关 `SWIM_ANALYSIS_MOCK_ENABLED` 是关的。全流程检查提交的分析结果取自契约示例文件，数值是编造的，不代表识别能力。
- 全流程检查每次会留下一组虚构的俱乐部、场馆和训练，不会自动删除。
- 备份只在本机，没有异地备份。`before-*` 备份不会自动清理。

## 重装

把本目录的四个脚本放到服务器同一目录，运行 `bash install.sh`，再运行 `zhiyong-cloud deploy <提交号>`。可以重复执行，已有密码和数据不会被覆盖。
