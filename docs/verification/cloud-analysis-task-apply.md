# 云端分析任务 PR 1 第一批验证

[Draft PR #28](https://github.com/TuIanL/zhiyong-swim-platform/pull/28) 沿用方案 6dcbe1a，普通合入 86b21ef，祖先检查包含 9ac7231。Q6 等 Tr-Div 对本 PR 第 1 条确认，PR #25 的 Q6 不适用。

## 来源和迁移

核实合并后的 0007 SHA-256 为 `01a6131fc411814df661045da1ebb2eecaeb03254df631302758b5f6554b2983`，已登记到 PUBLISHED_DIGESTS。20261223_0008 直接接在 20261220_0007 后，只新增 analysis_media_descriptors。event_id 主键引用 sync_inbox，唯一约束覆盖 tenant_id、site_id、edge_node_id、session_id、capture_id。登记内容包含声明的设备。已有数据时拒绝降级。

登记使用无锁预鉴权，锁定 Session 后按 Node、Credential 顺序重验，按上述五项和 device_id 查询 applied 的 capture.recorded。只读不可变收据，不改变采集或同步流。所有采集均由 User 分配与 Edge HTTP 构造。

## 已执行的检查

- test_runtime_contract 逐字节对照 10 份 Schema 与 profiles.json，校验有效样例、版本清单、格式和未登记的远端引用。临时目录构建 wheel，以 pip --target 独立安装并从安装目录加载 10 份 Schema、验证 Profile 和 UTC 时间。
- test_auth_and_envelope、test_projection 覆盖非法请求先鉴权、错误脱敏、未接纳、冲突、其他节点、跨场馆、错误声明、原样重放及异内容冲突。test_sqlite_descriptor_downgrade 覆盖分块超限、恰好 65536 字节及非空降级。
- test_pg_descriptor[False] 和 [True] 由 controlled / SyncRace 在两条业务连接交换先后顺序，独立监控连接确认 Lock 等待，要求先写 201、后写 409，非空拒绝降级且仅存一条。无应用重试。
- test_analysis_outside_sync 固定同步 v1 三种事件、登记认证与响应码。原结果路由守卫仅放行封闭的媒体描述接口，继续检查挂载子应用。
- Node.js v24.15.0 使用 JSON.parse、递归 Object.keys().sort()、JSON.stringify 和 node:crypto 生成独立参照。test_jcs_vectors 对 5 条有效输入逐条比对字节与 SHA-256，全部一致，9 条非法输入全部拒绝。test_mock_result_submission_and_receipt 使用正式 JCS 重算既有样例。

## 验收范围

任务 1.1、1.3 已勾选。1.2、2.1 剩余部分及 2.2–2.5 待 Q6 确认后继续。2.5 的①目前只有 Schema 检查，②–⑦及⑩等待提交与接纳，⑧⑨只覆盖登记，⑪已由 test_jcs_vectors 覆盖，⑫待 Edge 回贴。2.6、2.7 保留未勾。AG-M05、06、08、09 均为 open。报告和查询留给 PR 2。

## 命令和结果

首轮只设置 PYTHONPATH，隔离子进程 python -I 无法导入项目，test_installed_package 失败。默认套件 1 failed, 467 passed, 185 skipped，PG 1 failed, 453 passed, 199 skipped。随后在临时虚拟环境执行可编辑安装、补齐已锁定的 rfc3339-validator，增加 SQLite 降级和同步白名单测试后重新完整运行。

| 命令 | 最终输出 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate add-cloud-analysis-task-and-report --strict` | Change 'add-cloud-analysis-task-and-report' is valid |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | Totals: 9 passed, 0 failed (9 items) |
| `python -m pytest` | 470 passed, 185 skipped, 202 warnings in 76.21s |
| `python scripts/test-postgresql.py` | 455 passed, 200 skipped in 181.65s，shared=289，postgresql=166，必需跳过 0 |
| `git diff --check`、`git diff --cached --check` | 无输出 |

PG 重跑仅指定独立产物和临时目录参数 `--junit var/pr28.xml --summary var/pr28.json --run-file var/pr28-run.json --basetemp var/pr28-pg --instance-log var/pr28-instance.log`，未筛选用例。PG 17.11，运行 6d0d7c719ede0b09，passed，removed。JUnit 记录的持锁、等待、监控 PID 分别为 105/106/107 和 114/115/116，两次均为 Lock/transactionid。默认套件跳过 PG 与隔离存储，PG 跳过 SQLite 专属和隔离存储。RustFS 以 [PR 检查](https://github.com/TuIanL/zhiyong-swim-platform/pull/28/checks) 中的 Isolated media transfer 为准。
