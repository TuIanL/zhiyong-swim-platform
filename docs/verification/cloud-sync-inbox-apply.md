# M4.3 Cloud 下行任务控制与交付 · PR 1 Apply 报告

[Draft PR #20](https://github.com/TuIanL/zhiyong-swim-platform/pull/20) 基于提案提交 `5a9f6b7`，主线 `8097170`。本次范围为 [任务组 1](../../openspec/changes/add-cloud-sync-inbox-and-projection/tasks.md)。Q1–Q6 和 Q7=A 的签认见同目录 design.md。PR 保持草稿，未执行 Archive。

## 交付与兼容性

| 任务 | 实际实现 | 证据 |
| --- | --- | --- |
| 1.1 | 在 0005 后追加 0006。training_tasks 用一行保存任务和不可空、唯一的固定分配 ID。Session 的复合唯一键不按状态释放。复合外键约束父会话、节点、命令、控制收据。另建 command_streams、task_commands、control_receipts | 双库历史迁移保留原 Session 和媒体数据，零任务回填。非法跨域、重复分配和重复会话写入回滚。任一新表非空时拒绝降级 |
| 1.2 | 正式 User POST 分配与取消。实时检查会话和成员角色，按机构、场馆、操作者、操作与键摘要区分请求，锁后比较含目标的参数摘要再判断新写状态 | T1–T6，测试不同角色、撤权、异场馆、停用、规范化回放、改参和终态占位。测试通过 API 建立分配，直接写非法数据仅用于数据库约束拒绝实验 |
| 1.3 | 父 Session、任务、Node 依序串行化。事务内分配序号，业务、命令与收据同提交。父取消先收口未完成媒体再联动任务。单任务取消不改变父会话与媒体 | T7–T9、L2，验证时间、原因、序号和版本不重写。分别在命令、控制收据写入前中断，另在父取消中断言任务、媒体和流共同回滚 |
| 1.4 | 节点凭据绑定命令、ACK、对账。固定 through，每页至多 50，低 ACK 不回退，越头与游标丢失明确报错。连接池饱和返回 429 和 Retry-After，数据库锁错误继续抛出 | A1–A2、R4–R5、S4.3，跨页追加、丢 ACK 重发、无接单副作用、三次间隔 15 秒对账、凭据过期及跨节点拒绝。限流提示由真实单连接池占满触发 |
| 1.5 | 请求重放和过期收口均先锁媒体链，Edge 查询与中止复用 M3 锁路径。Session 取消先锁同步请求，再按媒体层级收口 | L1、L3 的同资源双向屏障、重放锁 SQL 顺序与媒体回归 |

从当前 Cloud 的 `create_app().openapi()` 生成 JSON 快照，51 条路径、65 项操作。新增两个 User POST 与节点 GET commands、POST command-acks、GET reconcile。未实现事件 Inbox、上行 /events、采集投影、AG-M10 替换、Q7 读取入口或 AnalysisTask 下发。未新增 Mock。没有向业务数据库执行迁移。

## PostgreSQL 17 竞争证据

使用仓库专用实例和每例独立库。测试入口为 `services/cloud/tests/test_postgresql_task_control.py`。先经正式 API 构造任务和媒体请求。沿用既有媒体完成夹具及最终提交函数，真实存储另跑 RustFS。每个屏障用两条独立业务连接，第三条监控连接核对阻塞 PID 和 Lock 等待。锁等待上限 12 秒，语句上限 18 秒，测试线程另有有界等待。40P01、超时和未观察到实际阻塞均直接失败，无应用重试。

| 用例 | 交换先提交方的组合 | 核对结果 |
| --- | --- | --- |
| test_l2_assignment | 同键分配、异键分配、父取消分别与分配竞争，3 × 2 | 同键收据相等，异键只成功一次。父先取消则无任务，分配先提交则命令为连续 1、2 |
| test_concurrent_cancellations（S1） | 单任务取消与同键取消、异键取消、父 Session 取消分别竞争，3 × 2 | 仅有序号 1、2，取消命令唯一，修订号为 2。两个单任务响应完全相同。父取消竞争时以先提交方确定原因，收据时间和原因与命令一致 |
| test_l1_l3_same_session | 父取消、单任务取消分别与请求创建、请求撤回、首次意图、意图重放、查询、中止、worker 终结竞争，2 × 7 × 2 | 唯一取消命令。父取消阻止新请求和意图并终结活动上传，已提交 ready 不回退。单任务取消保留请求及上传原语义 |
| test_l1_edge_and_worker | Edge 重放、查询、中止分别与 worker 最终发布竞争，3 × 2 | 中止先提交保留 aborted/failed，其余合法完成保留 completed/ready 与 fulfilled |

另有 test_pg_history_guard 和 test_pg_replay_lock_order。后者记录首次取锁顺序为 Session → media_sync_requests → UploadSession → Asset → MediaObject → Node → Credential → Device。

## 待负责人决定

- **F1 已在 PR 1 修复。** 对账读取 training_tasks.projection_revision，分配初始值为 1。单任务取消及父 Session 取消均通过 change_task_status 在原事务中将状态派生的命令版本和投影修订号推进到 2。幂等重放、换键重试、重复父取消、拉取及 ACK 不推进。test_reconcile_projection_revision 覆盖两条路径，test_parent_cancel_failure_rolls_back_task_and_media 验证回滚。next_edge_seq 仍为 1，PR 2 的 Inbox 接管后按消费位置推进，后续任务状态变化复用同一函数。
- accepted、completed、failed 需上行事实才能从正式入口产生。PR 1 对这些状态验证取消判定函数，数据库全生命周期唯一约束不按状态过滤。通过真实上行验证 T6–T8 全部状态、R6 执行完成与取消竞争留在 PR 2。本轮 worker 完成指媒体发布。
- Q5 对 Archive 的限制仍在。前置按需同步 Change 归档前不能归档本 Change。

## 实际执行的检查

使用独立 Python 3.13 环境，按 requirements-dev.lock 安装依赖及本 worktree 的可编辑包。下列输出摘录保留最终汇总。默认 pytest 的跳过项包含 PG 专属与隔离存储用例，PG 的跳过项包含 SQLite 专属与隔离存储用例。各环境数字有重叠，不相加。

```text
OPENSPEC_TELEMETRY=0 openspec validate add-cloud-sync-inbox-and-projection --strict
Change 'add-cloud-sync-inbox-and-projection' is valid
ℹ [INFO] cloud-media-sync-request/spec.md: Archive would refuse this delta: cloud-media-sync-request: target spec does not exist; only ADDED requirements are allowed for new specs. MODIFIED and RENAMED operations require an existing spec.

OPENSPEC_TELEMETRY=0 openspec validate --specs --strict
✓ spec/analysis-gateway-contract
✓ spec/analysis-result-ingest
✓ spec/cloud-edge-registry
✓ spec/cloud-identity
✓ spec/cloud-media-asset
✓ spec/cloud-media-authorization
✓ spec/cloud-media-transfer
✓ spec/cloud-training-session
✓ spec/edge-runtime-persistence
Totals: 9 passed, 0 failed (9 items)

python -m pytest
417 passed, 148 skipped, 203 warnings in 157.35s (0:02:37)

export GIT_CONFIG_COUNT=0; git diff --check
```

以上命令退出码均为 0，差异检查无输出。默认测试的警告来自 Starlette 与 SQLite 日期适配器弃用提示。首次运行曾把 SQLite 降级到 0005 后被旧守卫拒绝的预期错写成 0006，已恢复旧断言。首次 PG 全量测试时重新生成了细化命令信封的 OpenAPI，旧测试进程与新快照不一致，已重新运行。

### 附加隔离媒体验证

本机 `python scripts/test-rustfs.py` 的 JUnit 为 19 项，8 通过、11 失败、0 跳过。系统 ffprobe 8.1.2 不符合固定版本，使用临时构建的官方 6.1.1 通过 SWIM_MEDIA_FFPROBE_PATH 再跑仍为 8 通过、11 失败。独立调用现有 _probe_limits 复现 macOS 对 RLIMIT_AS 设置 512 MiB 抛出 ValueError，子进程在执行探测前报 SubprocessError。依赖验证发布的用例留在 completing 或 pending_upload。未绕开版本或资源限制。Linux 结果应查看 PR 的 Isolated media transfer (RustFS) 作业，不据本机 PG 终态测试推断存储验收通过。

### 独立复核前的完整 PostgreSQL 17 验证（ea392a2）

```text
python scripts/test-postgresql.py --junit var/m43-junit.xml --run-file var/m43-run.json --summary var/m43-summary.json --basetemp var/m43-temp --instance-log var/m43-instance.log
379 passed, 186 skipped, 1 warning in 496.85s (0:08:16)
{"run_id": "3152ddc49d1b63d1", "result": "passed", "cleanup": "removed"}
```

PostgreSQL 17.11，退出码 0。仅自定义证据输出路径，没有使用 --dev-select。JUnit 中当时的 40 个竞争用例全部通过，各例均有两个不同业务 PID、独立监控 PID 和 Lock 等待证据，未见死锁或超时。临时实例已移除。


## 独立复核修订 F1、S1、S2

- F1 在本分支未合并的 0006 和 ORM 增加非空 BIGINT 修订号，数据库默认 1，范围为 1 至 9007199254740991。test_sqlite_sync_upgrade_preserves_verified_history、test_postgresql_sync_upgrade_preserves_verified_history 反射检查列、类型、默认值和可空性，test_projection_revision_constraints 拒绝 0、越界及空值。沿用原降级守卫。已运行旧版 0006 的临时库不会因同编号迁移自动补列，本轮使用全新隔离库。
- Cloud 独立环境直接导入 edge_runtime 报 ModuleNotFoundError。共享测试按 apply_projection 的规则核对修订号及命令版本不回退，同修订号必须同状态、同版本。另以临时 PYTHONPATH 只读加载仓库 Edge 源码，使用已有测试绑定和独立临时账本，将 Cloud TestClient 返回的真实命令页及对账视图交给 Runtime.receive_page、Runtime.apply_projection。操作者和父会话两条路径的首次对账、取消后对账、原视图重放均依次返回 applied、applied、duplicate。此检查没有真实网络传输。
- S1 复用原 PG 屏障和超时设置，新增 6 例，见上表。S2 在 test_published_migrations_are_unchanged 登记 0005，工作树与 origin/main 的 SHA-256 均为 `b2ed445a6d6f5bf83bb432505419d9a47cdb66f0ecb065aae0d776729a9ac2bb`。0006 未登记。接口结构未变，OpenAPI 保持原样。

### 修订后全量检查

以下命令退出码均为 0。OpenSpec 两项输出与上文一致，Q5 的 INFO 仍只约束归档。差异检查无输出。

```text
OPENSPEC_TELEMETRY=0 openspec validate add-cloud-sync-inbox-and-projection --strict
Change 'add-cloud-sync-inbox-and-projection' is valid
ℹ [INFO] cloud-media-sync-request/spec.md: Archive would refuse this delta: cloud-media-sync-request: target spec does not exist; only ADDED requirements are allowed for new specs. MODIFIED and RENAMED operations require an existing spec.

OPENSPEC_TELEMETRY=0 openspec validate --specs --strict
Totals: 9 passed, 0 failed (9 items)

python -m pytest
420 passed, 154 skipped, 203 warnings in 73.74s (0:01:13)

python scripts/test-postgresql.py
388 passed, 186 skipped, 1 warning in 158.96s (0:02:38)
{"run_id": "fa0102efe2e9e3c7", "result": "passed", "cleanup": "removed"}

export GIT_CONFIG_COUNT=0; git diff --check
```

PG 17.11 的 test_postgresql_task_control.py 现有 46 个竞争用例（6 + 28 + 6 + 6）。逐例检查 var/postgresql-junit.xml，全部通过且均记录两个独立业务 PID、独立监控 PID 和实际 Lock 等待。新增 test_concurrent_cancellations 的 same、different、parent 三组都交换先提交方，6/6 通过，无重试、死锁或超时。另有降级守卫与锁顺序检查，不计入竞争用例。
