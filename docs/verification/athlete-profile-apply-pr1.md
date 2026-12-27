# 学员档案 PR 1 验证记录

## 基线与合并条件

- 批准方案 `a4e86cc`，从 #28 `f4f6f95` 创建独立分支并合入方案。本轮代码提交为 `e74e9fb`、`3ce3db1`、`b8305e0`。本记录仅覆盖 Cloud PR 1。
- 开始时 main 为 `9daa850`，#28 未合并，任务组 3 的报告发布、撤回与当前状态查询尚未进入 main。#25 的 report-data.schema.json 将 publication_state 固定为 unpublished，不能据此判断任务组 3 已上线。AG-M09 仍 open，本次未改共享分析契约或占位。
- #28 的 head 为 `20261223_0008`。唯一增量 `20261226_0009` 直接承接该版本。main 批准表 26 张，#28 为 35 张，本分支为 41 张，与 ORM 元数据逐项一致。未改已有迁移或把 0008 加入发布摘要。归档前须先处理 define-on-demand-media-sync-boundary 的同名要求并累计上游增量。
- 合并前须等 #28 合入、改目标到 main，重查 head、模型、批准表、OpenAPI 和报告任务组 3。只要此时任务组 3 已进 main，必须先在本 PR 补任务 2.2 并验证，否则由 PR 2 实施。任何顺序均不在 PR 1 开放学员本人读取。

## 证据及复现

使用 Python 3.13.13 的临时虚拟环境，可编辑安装当前 worktree，沿用本机可用依赖和已安装的 rfc3339-validator 0.1.4 模块。环境未根据依赖锁全新安装，部分间接依赖版本与锁不同，未改锁文件。SQLite 使用 pytest 临时库，PostgreSQL 仅使用仓库脚本创建的隔离实例。

|范围|验证入口与断言|
|---|---|
|迁移|test_athlete_migration.py、test_postgresql_schema.py、test_postgresql_identity.py。空库和含训练课的 0008 升级、空增量往返、最后添加版本列时注入异常并验证表和索引回滚、分类计数拒绝降级、部分唯一索引、反射、未批准表与 DDL 拒绝|
|档案、关系|test_athletes.py。账号换绑冲突保持原值，解绑和关系历史保留，失去角色、移除和重入不复活授权，停用和重新启用保持档案 ID。验证字段边界、422 脱敏、旧游标、显式场馆成员及管理员提示|
|名单、归属|test_participation.py。通过真实 HTTP 分配、接单、采集，覆盖未上云多片、冲突收据、错课、跨机构、跨场馆、外键、重复、改派、清空、不可移出、停用保留及版本幂等。现有 Session 不暴露 roster_version|
|权限|test_matrix 对 [权限矩阵](../contracts/cloud-rbac.md#接口权限矩阵) 的 13 个 operationId 分别执行匿名、非成员、其他机构、三种学员、四种教练、admin、owner 和场馆错配请求。机构级路由无场馆参数。test_grants 另测只读课授权、仅资产授权、无场馆权及解除关系后创建者仍读课和资产。test_media_authorization.py 原断言未改|
|并发|test_postgresql_athletes.py 使用两个业务 backend 和独立监控连接。两种先后顺序各测同对建关系、同版名单、同采集指给两人、移除与建关系、移除与绑定、停用与加名单。要求 pg_blocking_pids 与 Lock 等待证据，逐项验证实际胜者、版本、历史或无残余授权|
|契约|逐项对比 design 表的路径、方法、operationId、成功及错误码。test_pr1_contract 校验唯一性、Bearer、错误 Schema、204 空体及无本人路由。test_cloud_openapi_snapshot 核对完整快照。原操作和原组件 Schema 保持一致|

开发阶段修复了迁移测试夹具调用及回滚后读取属性触发提前刷新、学员建档应返回 404 而非 403、错场馆用例准备数据的路径问题。仅重跑对应失败项后通过。PG 专项运行 `b3c875bff559d10b` 为 45 passed（共享 20、PG 专属 25），实例已移除。以最终全量结果为准。

## 未完成范围

- 1.5 已验证当前无报告发布功能的组合。另一合并顺序需任务组 3 实现后验证，不以假报告替代。
- 1.7 已更新 RBAC、OpenAPI 与 Mock 接入说明，尚待 Claude 联调账号 ID 复制、档案恢复、姓名不可见提示、分页、首次指定提示、多人多片和场馆隐式权限。WEB-M06/M10 未移除，WEB-M07 等 PR 2。
- 学员本人读取、播放、AG-M09 后续处理不在本 PR。Edge 真实按需上传仍依赖 M4.4，未验证上传文件与分析拼接文件一致性。本次未运行独立 RustFS 测试。

## 最终全量结果

|命令|实际结果|
|---|---|
|`python -m pytest`|538 passed, 212 skipped, 202 warnings in 85.40s。跳过 PG 专属与隔离存储用例，警告为 SQLite 默认日期适配器弃用提示|
|`python scripts/test-postgresql.py`|542 passed, 208 skipped in 221.74s，shared=349、postgresql=193。跳过 SQLite 专属与隔离存储。PG 17.11 运行 `93ddf2cc3a9f5bc5`，result=passed、cleanup=removed、exit_code=0|
|`OPENSPEC_TELEMETRY=0 openspec validate add-athlete-profile-and-coach-relation --strict`|Change 'add-athlete-profile-and-coach-relation' is valid|
|`OPENSPEC_TELEMETRY=0 openspec validate --specs --strict`|10 passed, 0 failed (10 items)|
|`export GIT_CONFIG_COUNT=0; export GIT_CONFIG_COUNT=0; git diff --check`|无输出，退出码 0|

从本次 var/postgresql-junit.xml 复核 12 组竞态，全部记录三个不同的 backend PID 及第二连接的 Lock 等待。库与容器状态见本地 var/postgresql-validation-summary.json，运行产物不入库。推送前再次 fetch，main 仍为 `9daa850`、#28 仍为 `f4f6f95` 且未合并。main 无报告发布/撤回操作，任务 2.2 暂留 PR 2，合并前仍须再查。

## PR #32 独立复核修复（基线 1d3951a）

### 复现与修复

- F1 逐字段比对 WEB-M06、WEB-M07、WEB-M10，三条记录各五个字段与 MOCKS.md 一致，scope 和替换状态不变。
- F2 共享用例 `test_profile_insert_error_hides_parameters` 在执行 athlete_profiles INSERT 时抛出当前驱动的 OperationalError。原实现的异常文字和捕获日志均含虚构姓名和备注。SQLite 修复前为 `1 failed in 0.21s`，开启 hide_parameters 后为 `1 passed in 0.19s`。两库均确认参数实际存在，但异常字符串与日志不再输出这些值。
- F3 `test_media_identity_lock_before_coach_link` 使用两个业务连接及独立监控连接，先锁账号，再通过 pg_blocking_pids 确认建关系请求正在等待，最后由持锁方锁成员并提交。修复前触发 `psycopg.errors.DeadlockDetected`。修复后在成员锁之前按 users.id 升序取 FOR KEY SHARE，两个事务均完成，接口返回 204，关系恰好一条。SQLite 和媒体代码未变。
- PostgreSQL 上述两项修复前合跑 `2 failed in 2.29s`（061b94c183206b4e），仅复跑这两项得到 `2 passed in 1.07s`（1cc2d10480b08a33），两次实例均已移除。
- 补充停用断言，修改、非空绑定及建立关系均为 409，传 null 解绑为 204。未变更任务 1.5、1.7 状态。

### 本轮全量验证

|命令|实际结果|
|---|---|
|`python -m pytest`|539 passed, 213 skipped, 202 warnings in 88.15s (0:01:28)。警告为 SQLite 日期适配器弃用提示|
|`python scripts/test-postgresql.py`|544 passed, 208 skipped in 226.34s (0:03:46)。PostgreSQL 17.11，shared=350, postgresql=194，运行 d00b38dab942a778，result=passed，cleanup=removed。JUnit 确认原 12 组竞争和新增用例全部通过，新增用例两个业务 PID 分别为 1868、1870|
|apps/web 下 `npm ci`|added 55 packages in 14s。默认 Node 20.20.2 有 EBADENGINE 警告，退出码 0|
|apps/web 下 `npm run typecheck`|最终使用 Node 24.15.0，tsc --noEmit 退出码 0，无诊断|
|apps/web 下 `npm test`|Vitest 5.1.2，Test Files 4 passed (4)，Tests 18 passed (18)，Duration 253ms|
|`OPENSPEC_TELEMETRY=0 openspec validate add-athlete-profile-and-coach-relation --strict`|Change 'add-athlete-profile-and-coach-relation' is valid|
|`export GIT_CONFIG_COUNT=0; export GIT_CONFIG_COUNT=0; git diff --check`|无输出，退出码 0|
