# M4.3 PR 1 验证记录

本次只执行任务组 1。验收映射、命令输出、失败重跑与环境限制见 [Cloud Apply 报告](../../../docs/verification/cloud-sync-inbox-apply.md)。本记录供独立复核，不替代后续 Verify 或 Archive。

- 1.1–1.3 对应 `test_task_control.py`、`test_media_sync_migration.py` 和 `test_postgresql_task_control.py`。核验父级归属、固定分配、幂等收据、取消联动、事务回滚和真实数据库竞争。
- 1.4 对应 `test_paged_commands_and_monotone_ack`、`test_replay_authority_and_wire_errors` 与 `test_busy_delivery_has_retry_hint`。F1 由 test_reconcile_projection_revision 核对两类取消的修订号 1 → 2 及重放不变。next_edge_seq 仍为 1。
- 1.5 对应 `test_pg_replay_lock_order`、`test_l1_l3_same_session`、`test_l1_edge_and_worker` 和原有按需同步套件。PG 的 worker 用例复用已有媒体夹具，不代替实际对象存储验收。macOS 的独立 RustFS 测试有 11 项失败，需核对 Linux CI。

Q1、Q6、Q7 对应的任务组 2 尚未实施，Q5 仍约束归档。禁止将本次验证解读为真实双端重连、报告生成或场馆试点通过。


## PR 1 独立复核修订

F1 的双库列约束、回滚与对账测试见 Apply 报告。另行加载真实 Edge 源码对两条取消路径调用 apply_projection，均得到 applied、applied、duplicate。S1 在 test_concurrent_cancellations 增补六个双向竞争用例，S2 在 test_published_migrations_are_unchanged 覆盖已发布的 0005。任务勾选范围不变。
