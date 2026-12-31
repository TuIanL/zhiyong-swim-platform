# ES-05 本地设计

## 已批准决策

Mike 于 2026-12-26 确认 #31 的三项整改。SQLite 和 Runtime 事务认领沿用，分析任务以 `analysis_task_id` 标识并关联 `capture_id`，录像和分析各自认领、各自取消。临时 hold 只暂停；解除后用原运行 ID、尝试号和已核验的证据继续。停止证明不足时挂起并记录诊断。[TG 正式评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/31#pullrequestreview-6511937416) · [Mike 对 #31 的确认](https://github.com/TuIanL/zhiyong-swim-platform/pull/31#issuecomment-8089471655)

Mike 同日确认 #28 的 `run_started` 409 拒绝原因及判定顺序。`failed` 与 `cancelled` 停止本地执行并保留证据。`cancel_pending` 停止本地执行后发 `cancel-ack`。`attempt_not_allowed` 挂起且无需取消确认。缺失或未知原因时停止执行，只尝试一次 `cancel-ack`，被拒则挂起核实。重放仍检查任务状态和取消标记。Cloud 试点每任务仅一次运行，即 `attempt=1`。可核验的崩溃恢复沿用原运行 ID、参数和目录。已确认终态失败后由用户新建任务。离线 Mock 的显式重试仍可为同一任务建立新运行。#28 已合入 `main`，Cloud 接入以已发布的契约为准。[AnalysisGateway v1](../../../docs/contracts/analysis-gateway-v1.md) · [Mike 对 #28 的确认](https://github.com/TuIanL/zhiyong-swim-platform/pull/28#issuecomment-8089467697)

#33 已合入 `main`，提供 Edge 凭据下的待上传录像只读查询。该查询与分析分派、认领和取消分属独立接口。[录像查询契约](../../../docs/contracts/cloud-capture-media.md)

## 登记、认领与存储

显式注入 `MOCK(AG-M04)` Worker 时启用 `Runtime.analysis`。调用方登记合成 `capture_id` 和输入 ID/revision，重复登记只接受原绑定。`edge_0004` 在尚未合并的迁移中追加这组记录。Runtime 在既有独占目录锁、单实例调度锁和 `BEGIN IMMEDIATE` 下认领并预留批次。`Runtime.work_once()` 分别推进录像和分析。Worker 只接收本次批次的绑定并返回观察记录。分析取消由单独的本地入口落账。

每个尝试持久保存一对一的本地 `run_id` 与 `analysis_run_id`，使用独立私有目录。批次编号用于不可变证据文件，处理位置只在提交检查点时推进。停止后继续同一个位置会使用新的批次编号，原停止证明留存。账本接受非负位置。Mock 执行器仍仅产生两步数据。

## 临时暂停与取消

临时 hold 期间停止发放新批次。已落盘的普通观察记录保留到解除后重放。收到匹配的退出码 20 和 stopped 记录时，原位置、检查点和运行绑定保持可恢复。解除 hold 后仍用同一个尝试推进。缺失或冲突的运行证据进入 `held`，并在同一账本事务登记 `recovery` 诊断。

已提交的成功保留。取消门先提交时，先前活动批次返回的迟到结果留作文件证据，需要人工核实停止。未认领直接取消，依据为 `not_started`。已认领且能证明不存在活动进程时，记录 `no_active_process`。有活动进程时，Runtime 向已就绪的同次子进程发 SIGTERM，仅在退出码 20 和 stopped 绑定均匹配时确认取消。未来 Cloud 对应路径分别为未启动的 `cancel-ack` 和已启动的 `run_finished(cancelled)`。本切片只记录本地裁决依据。

人工核实时从 `Runtime.diagnostics()` 定位 `node` 下的 `analysis:<analysis_task_id>`，用 `Runtime.analysis.get()` 查看运行绑定、批次及 `hold_reason`。在隔离环境核对子进程是否退出，以及同目录的检查点和观察文件。保留现场，交由负责人裁决。一般的账本 `resolve()` 不解除这类挂起，人工确认后的状态恢复入口留待后续设计。

## 真实接入待办

- 接入 #25 原运行 ID、参数和目录的崩溃恢复，由引擎复验已有结果或从有效检查点恢复。
- 将真实分析放到独立线程或调度循环，验证录像、同步、取消及状态快照持续推进，按真实媒体运行重新设定 15 秒 Mock 超时。
- 复核 Mock 的 16 KiB 输出、固定信封比较及两步位置语义。确认真实 Q6 的输入/句柄交付、停止证明、结果与脱敏错误收取。
- 按已合入的 #28 绑定实现 Edge 侧客户端，验证 `run_started` 拒绝原因、`cancel-ack` 与 `run_finished(cancelled)` 的分界，以及成功时的 Cloud 接纳回执和跨端竞态。AG-M05 的实际 Edge 摘要、1.4b 和真实联合验收各自补证。
