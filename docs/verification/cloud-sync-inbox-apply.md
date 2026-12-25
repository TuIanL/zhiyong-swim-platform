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

## PR 2 上行、对账与采集准入

[Draft PR #24](https://github.com/TuIanL/zhiyong-swim-platform/pull/24) 从 `fa42cf60f16ac8c58e458747e2782c9733b15403` 建立。已获取 origin/main，#20 的 head `367f7e375dc00309dadb4e8c99390f69e85d00e8` 和 #21 合并时第二父提交 `e850bc260173fa869ceb3c77f0da364a50ba835d` 的祖先检查均退出 0。仅实施任务组 2，未改主规格、前六份迁移或 Edge 源码。

### 实施与验收映射

| 任务 | 实施与证据 |
| --- | --- |
| 2.1 | `20261220_0007_sync_inbox.py` 接在 `20261218_0006` 后，增加任务归属联合唯一索引、assignment_streams 和 sync_inbox。已有分配无流记录时从 1 开始，首次消费建行。不回填任务、采集或媒体请求。任一新表非空即拒绝降级。0006 SHA-256 为 `87b2f89c51f51d942d69a7411b6147193d90e48bae4d3976dfc34c2f8ad71eab`。双库测试覆盖复合外键、事件位置、接单和终态唯一、采集唯一及降级保护。test_contract_digest 锁定契约采集样例指纹 `c9ea9ad0748029a9800042e55c008f615c4f06aa7d5fe79cf61851bfa01c1d9f`。test_strict_bytes_and_whitelist 覆盖实际 UTF-8 边界、解码后重键、类型、时区、原始时间和结果注入。 |
| 2.2 | `test_sync_inbox.py` 的 test_order_replay_scope_and_cause、test_abort_before_commit 及 PG 的 test_r3_r4 覆盖位置与身份碰撞、缺序补投、提交前回滚与提交后补取原收据。分配水位和 Inbox 同提交，任务状态实际变化由 change_task_status 推进 revision。采集只增加事实，冲突只记审计，均不增加任务修订号。 |
| 2.3 | test_t6_t8、test_w1、test_w3_audit_and_q1、test_r6_l3 从正式分配及节点 HTTP 建立状态。验证两种取消、完成与失败保留、无 ACK 的 v2 真实停止关联、拒绝第二终态、不可借其他分配接单、固定双原因及设备恢复重投。取消先于接单时，三条冲突推进到 4，任务保持 cancelled/v2/revision 2。 |
| 2.4 | test_c1_c4、test_l4 覆盖旧钥、同节点重新签发、再激活、不同节点、到期前一微秒和截止瞬间。结果接纳授权守卫保持原样。 |
| 2.5 | 以正常采集子查询接替 AG-M10。采集与原收据共用不可变行，按分配和 `kind=capture.recorded AND disposition=applied` 取投影。任务复合外键固定域、父会话和节点，设备复合外键固定来源。在父锁下匹配并检查当前来源，仍需 S-manage，首次意图仍锁定大小及 SHA-256。test_capture_six_bindings_and_operator_cancel 分别替换六个绑定值。原媒体夹具通过正式 API 准备采集，同一会话的两台相机属于同一节点。 |
| 2.6 | 保留 Registry、Session、读权、M3、媒体请求和真实存储套件。test_sync_request_reuses_ready_edge_asset 增加 worker 前 requested/completing/pending_upload 和播放、下载拒绝断言，worker 后同一读取事务核对 fulfilled/completed/ready。失败、撤权、取消及清理见原存储套件。PG 的 _finalize_ready 仅验证最终事务，真实对象校验由 Linux RustFS 作业执行。 |
| 2.7 | test_sync_edge_wire.py 只读加载仓库 Edge 源码，以独立临时卷和 Cloud TestClient 测试 binding、commands、ack、send、reconcile。真实 page、command_envelope、apply_projection 和收据匹配均参与。覆盖同轮取消零开工、已接单未运行取消、重放、错请求、错域、两 ID、序号、处置及问题流隔离。由 create_app().openapi() 重新生成 53 paths / 67 operations。 |
| 2.8 | test_s_read_and_projection、test_w3_audit_and_q1 使用 Owner/Admin、创建者和受授 Coach、仅场馆、仅 Asset、撤销与越域。读接口使用 S-read 谓词及一条无锁投影查询。assigned → accepted → completed 的 revision 为 1 → 2 → 3。仅显示本分配正常采集和冲突事件数。 |

### 需转告 Mike

- **Q1 BREAKING** 单独取消任务后补投的采集只得 conflict_recorded，不能再发起按需同步。缺失、越域、错来源或仅有冲突收据统一 404 capture_not_found。取消前正常采集仍按当前权限和状态检查。既有请求不回填。
- **Q6** 下一连续号用新 event_id 复用已消费 capture_id 返回 422 validation_error，不消费序号。Edge 按 R5 暂停该分配流待人工诊断，不能改 ID 跳号。普通重试使用原信封。
- **Q7=A** User 使用 `GET /api/v1/tenants/{tenant_id}/sites/{site_id}/training-sessions/{session_id}/training-task` 查看任务、冲突计数和可选采集。Session read grant 不授予创建同步请求的权限。
- binding 在本机核验作用域与代次。节点 Bearer 拉取 commands，固定 through，持久接收后 POST command-acks，再投递原信封并对账。请求 ID、代次和认证上下文保留在本地。下例为已消费接单、命令头和 ACK 均为 1 的合成采集。

`POST /api/v1/edge/sync/events`

```json
{
  "schema_version": 1,
  "event_id": "00000000-0000-4000-8000-000000000011",
  "type": "capture.recorded",
  "tenant_id": "00000000-0000-4000-8000-000000000001",
  "site_id": "00000000-0000-4000-8000-000000000002",
  "edge_node_id": "00000000-0000-4000-8000-000000000003",
  "session_id": "00000000-0000-4000-8000-000000000004",
  "task_id": "00000000-0000-4000-8000-000000000005",
  "assignment_id": "00000000-0000-4000-8000-000000000006",
  "task_version": 1,
  "sequence": 2,
  "occurred_at": "2026-11-18T03:00:00Z",
  "payload": {
    "capture_id": "00000000-0000-4000-8000-000000000012",
    "device_id": "00000000-0000-4000-8000-000000000007",
    "device_observed_at_raw": "unsynced-camera-001"
  }
}
```

提交后返回 200，丢失时重投原信封。

```json
{"event_id":"00000000-0000-4000-8000-000000000011","assignment_id":"00000000-0000-4000-8000-000000000006","sequence":2,"disposition":"applied"}
```

`GET /api/v1/edge/sync/reconcile?assignment_id=00000000-0000-4000-8000-000000000006` 返回 200。省略查询参数只返回前两个水位。水位不能代替收据。

```json
{"command_head":1,"acked_through":1,"assignment_id":"00000000-0000-4000-8000-000000000006","next_edge_seq":3,"task_version":1,"projection_revision":2,"status":"accepted"}
```

### 需负责人更新 Notion

请将 [AG-M 登记表对应任务](https://app.notion.com/p/410f602574aa8181a19ae87e25b62b4d) 的 AG-M10 改为已替换。仓库登记已置 replaced。未修改 Notion。

### 交接 M4.4

| 项目 | 本轮 Cloud 或独立协议证据 | 联调待测 |
| --- | --- | --- |
| 重连、收据与进程故障 | HTTP 测试客户端、真实 Edge 账本、命令追平、错序、重复、回滚、忽略已提交响应后补取 | 双进程独立持久卷，真实掉线、丢响应、进程中断与恢复，跨节点隔离 |
| 取消及安全挂起 | PG 双顺序、同轮命令、冲突链与无 ACK 停止 | 网络分区下执行器安全收口、停机通知、重启挂起和有审计的解挂 |
| 凭据与长离线 | 精确 UTC、锁等待跨期、撤钥、代次与重新签发 | 35 天整卷、同卷恢复、异节点不可继承、积压与重试预算 |
| M1 | 上行不产生媒体与授权 | 未批准时观测双端零上传网络请求和对象写入 |
| M2 | 正常采集准入、授权及幂等意图 | 人工批准具体合成件并绑定批准引用与 Asset/UploadSession |
| M3 | 分片、续传与身份检查 | 双端进程中断后沿原批准与原意图续传 |
| M4 | 真实存储套件检查 completing 不可读、校验发布和失败收口 | 按批准链注入摘要、长度、格式和版本错误 |
| M5 | 当前凭据、撤权、截止和媒体签名门槛 | 批准后失权、已签 URL 生命周期与双端补签拒绝 |
| M6 | 事件无删除动作，独立 Edge 保留测试 | 同卷原件 SHA-256 对照与零自动删除取证 |
| M7 | 既有 M3 多片布局和对账回归 | 明确批准 20 MiB 合成 MP4，首片后重启，仅补缺片，固定 ffprobe 与双端证据 |

### tasks.md 仍未勾选项与原因

仅留 3.1。Q5 要求先归档 define-on-demand-media-sync-boundary，确认主规格 cloud-media-sync-request 存在、四个原场景衔接及前案 1.1 的 Mike 签认或获批移交。前案 S2 尚须记录单采集单活动传输由应用串行化保障。未执行 Archive。

### 待负责人决定

- 保持前案报告不变。登记测试只把 `docs/verification/on-demand-media-sync-boundary-apply.md` 冻结 SHA-256 的原版中 AG-M10 引用视作历史，追加同样标记会被反例拒绝。若未来要编辑这份历史报告，需同步复核引用。无新增占位。
- 同一节点两台相机各投不同 capture_id。拼接产物如何表示来源仍待另案决定。未为 AnalysisTask 或 AG-M06 扩展 v1。媒体契约概览的历史总数保留，实际 API 数量以快照为准。

### PG17 竞争与锁序

在 `test_postgresql_inbox.py` 和 `test_postgresql_task_control.py` 中逐例交换先提交方。对每例 JUnit 校验两个业务 PID 及独立监控 PID 两两不同，`wait_event_type=Lock` 且第一方出现在第二方的 `pg_blocking_pids`。锁超时 12 秒，语句超时 18 秒，观测与线程等待另有上限。40P01、超时、未实际阻塞或线程未产出结果均失败。无应用层重试。

| 用例 | 组合 | 最终状态、行数与水位 |
| --- | --- | --- |
| test_r3_r4 | 等义重投、同 ID 异内容、同号换 ID、3 与 2 竞投、写 Inbox 后中断，各双向，共 10 | 前置接单后，一条正常采集；一般 Inbox 2 行、期望 3、revision 2。缺序先到则 409 报期望 2，补齐后与按序相同，3 行、期望 4、revision 3。命令头 1。 |
| test_r6_l3 | 完成与单任务取消、父取消各双向，共 4 | Inbox 3 行、期望 4、revision 3。完成先提交保留 completed/v1 和 1 条命令，单取消 409，父取消成功。反向保留 cancelled/v2 和 2 条命令，保存真实 completed 冲突。 |
| test_l4 | 首次上行或重放与撤钥、停用、UTC 跨锁到期，各双向，共 12 | 已有接单。首次消费被拒只留 1 行、期望 2。消费获胜或原已提交则 2 行、期望 3，任务 revision 2。失效响应 401 不带旧收据。UTC 案例由监控确认阻塞后推进时钟，反向在事件完成后推进。 |
| test_l2_assignment | 同键、异键、父取消，共 6 | 至多 1 个任务和分配。命令头 0、1 或 2，序号连续。 |
| test_concurrent_cancellations | 两类操作与同键、异键组合，共 6 | 仅 1 条指派和 1 条取消，revision 2。 |
| test_l1_l3_same_session | 两类取消与请求、撤回、意图、重放、查询、中止、发布，共 28 | 使用真实接单与采集。命令头 2。父取消封住未完成上传，已发布不回退。单任务取消保留原媒体语义。 |
| test_l1_edge_and_worker | 意图重放、查询、中止与 worker，共 6 | 任务保持 accepted。中止先行则 aborted/failed，合法发布则 fulfilled/completed/ready。 |

另行检查两条 `test_pg_events_lock_order`，首次采集和重放记录的实际 FOR UPDATE 顺序均为 training_sessions → training_tasks（含固定 Assignment）→ edge_nodes → edge_credentials → devices → assignment_streams。收据在末端读取，追加新行由事务唯一键保护。媒体重放 SQL 顺序继续由 test_pg_replay_lock_order 核对。上述 SQL 顺序检查与降级守卫不计入 72 个竞态。

### 测试过程与环境

- Python 3.13.13 独立环境，Cloud 按 requirements-dev.lock 安装。测试只操作隔离数据库，未迁移业务库。普通套件跳过 PG 与真实存储，PG 套件跳过 SQLite 专项与真实存储。各环境结果有重叠。
- 初次媒体降级测试提前遇到 0007 守卫，改为在 0005 独立构造历史请求，另测 0007。SQLite 在连接提交钩子报错后曾复用异常连接，现丢弃该连接，并分别测试写入后中断与连接提交中断。登记测试曾发现前案的历史标记，已按上文限制处理。
- 首轮 PG 441 通过、1 失败、198 跳过，原因是竞争中临时注册监听导致 SQLAlchemy 迭代列表变化。已改为两线程运行前安装、结束后移除。第二轮 445 通过、1 失败、199 跳过，72 个竞态均通过。此轮与 SQLite 分别发现同一个显式 null 问题，已将长度约束限制到字符串分支，保留显式 null 拒绝断言。最终按完整命令重跑。
- 额外只读运行 Edge 的 test_adapter、test_ledger、test_recovery、test_remediation、test_reverification。初次相对 PYTHONPATH 在切换目录的子进程失效，改用绝对源码路径及 Edge 锁定依赖独立环境，138 passed in 51.03s，0 跳过。未修改 Edge。
- macOS 的 RLIMIT_AS 限制见 PR 1 记录。本轮未在本机绕过限制或将 PG 夹具视为存储验收。RustFS 以 Linux CI 的 Isolated media transfer 作业为准。

### 最终本机命令与实际输出

下列五项退出码均为 0。OpenSpec 的 INFO 仅影响 Q5。PG17 隔离实例已清理，JUnit 核查上述 72/72 个双连接竞态均通过，未出现死锁或超时。SQLite 警告来自 Starlette 和日期适配器弃用提示，PG 的 1 条为 Starlette 弃用提示。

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
463 passed, 183 skipped, 203 warnings in 62.34s (0:01:02)

python scripts/test-postgresql.py
PostgreSQL categories: shared=283, postgresql=164
447 passed, 199 skipped, 1 warning in 134.02s (0:02:14)
{"run_id": "2e5e379db3ba9ff8", "result": "passed", "cleanup": "removed"}

export GIT_CONFIG_COUNT=0; git diff --check
```

差异检查无输出。OpenSpec Apply 进度 13/14，本组 8/8。实现提交 `1e57048` 的 [Linux RustFS 作业](https://github.com/TuIanL/zhiyong-swim-platform/actions/runs/50575094567/job/156055576273) 已通过并清理隔离资源。最终提交的 CI 状态见 [PR 检查](https://github.com/TuIanL/zhiyong-swim-platform/pull/24/checks)。
