# M4.3 PR 1 验证记录

本次只执行任务组 1。验收映射、命令输出、失败重跑与环境限制见 [Cloud Apply 报告](../../../docs/verification/cloud-sync-inbox-apply.md)。本记录供独立复核，不替代后续 Verify 或 Archive。

- 1.1–1.3 对应 `test_task_control.py`、`test_media_sync_migration.py` 和 `test_postgresql_task_control.py`。核验父级归属、固定分配、幂等收据、取消联动、事务回滚和真实数据库竞争。
- 1.4 对应 `test_paged_commands_and_monotone_ack`、`test_replay_authority_and_wire_errors` 与 `test_busy_delivery_has_retry_hint`。F1 由 test_reconcile_projection_revision 核对两类取消的修订号 1 → 2 及重放不变。next_edge_seq 仍为 1。
- 1.5 对应 `test_pg_replay_lock_order`、`test_l1_l3_same_session`、`test_l1_edge_and_worker` 和原有按需同步套件。PG 的 worker 用例复用已有媒体夹具，不代替实际对象存储验收。macOS 的独立 RustFS 测试有 11 项失败，需核对 Linux CI。

Q1、Q6、Q7 对应的任务组 2 尚未实施，Q5 仍约束归档。禁止将本次验证解读为真实双端重连、报告生成或场馆试点通过。


## PR 1 独立复核修订

F1 的双库列约束、回滚与对账测试见 Apply 报告。另行加载真实 Edge 源码对两条取消路径调用 apply_projection，均得到 applied、applied、duplicate。S1 在 test_concurrent_cancellations 增补六个双向竞争用例，S2 在 test_published_migrations_are_unchanged 覆盖已发布的 0005。任务勾选范围不变。

## PR 2 上行、对账与验收

[Draft PR #24](https://github.com/TuIanL/zhiyong-swim-platform/pull/24) 的实现提交为 `1e570482afcf2e146117d16c05328f96bc41aed8`。完整命令、重跑、PG17 行数与水位、Mike 对接样例、Notion 交接和 M4.4 边界见 [Apply 报告 PR 2 章节](../../../docs/verification/cloud-sync-inbox-apply.md#pr-2-上行对账与采集准入)。

- 2.1–2.4 由 `test_sync_inbox.py`、`test_postgresql_inbox.py` 核验严格事件、去重、连续水位、接单因果、两类取消、终态、设备冲突、凭据 UTC 边界、锁等待与回滚。0007 拒绝降级丢失上行证据，迁移守卫固定 0006。
- 2.5–2.6 由六项绑定、媒体请求、权限与迁移测试、PG 双向阻塞和 Linux 隔离 RustFS 验证。正常投影与原始收据共用一行。AG-M10 已替换。
- 2.7–2.8 由 `test_sync_edge_wire.py` 调用真实 Edge 账本及协议消费者，`test_s_read_and_projection` 与 `test_w3_audit_and_q1` 验证 S-read、任务修订号和采集可见性。无真实双端掉线或 35 天整卷演练。
- 只保留 3.1，Q5 限制归档。未做独立 Verify、Archive 或 Notion 更新。
