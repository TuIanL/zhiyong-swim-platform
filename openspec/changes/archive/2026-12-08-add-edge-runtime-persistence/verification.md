# M4.2 Edge Runtime Persistence · 独立 Verify

## 1. 结论

**行为验证未通过。阻断 Archive，建议由负责人单独授权 Remediation。** 固定实现的独立复现为 **79 passed，0 failed，0 skipped，0 warnings**。全部 46 个 T 编号均有执行记录。附加合成探针证实了现有套件未覆盖的组合路径。

| 维度 | 结论 |
| --- | --- |
| 完整度 | 40/40 Tasks 已勾选。固定 Delta 有 9 条新增 Requirement、54 个 Scenario。委托任务中的 50 与固定文件实际计数不同，以固定文件为准。全部 46 个测试编号在清单中唯一且有真实执行记录。 |
| 正确性 | 9 条 Requirement 均可定位实现。部分单路径符合，跨身份账本、独占锁、安全停止、协议水位和恢复/重试仍有违约。 |
| 一致性 | 独立包和 SQLite 正常事务路径符合边界。M4.1 D1–D6、Q1–Q7 与 M4.2 的交接文本均保留，实际 Edge 执行未完整继承 D2–D5。 |
| Findings | **3 CRITICAL、12 WARNING、1 SUGGESTION**。C1–C3 与 W1–W12 本轮阻断 Archive。S1 可留给输入管线和生产容量评审。 |

## 2. 固定 Git 基线

| 对象 | 核对结果 |
| --- | --- |
| 远端 main / PR base | `fa985a33926cf166b121e8b748c2b54ab7bd7e65` |
| Apply 起始 Head | `4dc3ec368578174edfd048f7ca94a54906ebc2bc` |
| 源码及实测 checkout | `1eeb049c800d8e4ba04626c652455137561aa5c8` |
| 通过 Git 与 GitHub API 双重核对的实现 tree | `bc92b2fd37d2bad7d12da76b169a9b7ed5f17aad` |
| 文档及 Apply 报告 checkout | `4a1d2ce070fbce9b35f5f76be34c36c27f5b43d5` |
| PR | [#9](https://github.com/TuIanL/zhiyong-swim-platform/pull/9) · `docs/m4-2-edge-runtime-persistence` · Open / Draft / 未合并 |

本次重新从 GitHub fetch 到新的隔离仓库，另建干净实现 checkout，原工作区未参与。实现 Head 到文档 Head 的 Diff 只新增 Apply 报告、勾选最后三条 Task，业务代码、测试、运行配置和依赖一致。M4.1 契约、Cloud 六份主规格、Cloud 模块和迁移、OpenAPI、根依赖及 Cloud CI 与 main 一致。

## 3. 方法、环境与安装

三路独立审查分别检查协议、SQLite 与文件、运行时与测试。主审以固定 SHA 复跑、执行独立 CLI 冒烟、复核源码与探针结果，再按 Completeness / Correctness / Coherence 汇总。审阅依据为 M4.1 正式 [API 契约](../../../../docs/contracts/cloud-edge-sync-v1.md)、[架构](../../../../docs/architecture/cloud-edge-sync-v1.md)、[ADR 0004](../../../../docs/decisions/0004-cloud-edge-sync-v1.md)、[归档](../2026-11-20-define-cloud-edge-sync-contract/)，以及本 Change 的 [Proposal](proposal.md)、[Design](design.md)、[Tasks](tasks.md)、[Spec Delta](specs/edge-runtime-persistence/spec.md) 和[原 Apply 报告](../../../../docs/verification/edge-runtime-persistence-apply.md)。逐条沿 Requirement → Scenario → Task → Test 对照生产路径与断言。

实测为 macOS 27.2.1 arm64、CPython 3.13.13、SQLite 3.51.2，与 Apply 记录的关键版本一致。使用新环境和新依赖缓存，锁定安装 12 个活动平台依赖，非 editable 安装 `zhiyong-edge-runtime 0.1.0`，从 venv 的 site-packages 加载。依赖一致性检查通过。临时目录内使用 SQLite/WAL、合成字节、MockCloudAdapter、FakeClock/FakeNetwork 和确定性 Worker。没有复用 Apply 的运行时虚拟环境或测试结果。

从固定实现检出的 `services/edge-runtime` 执行：

```sh
uv venv /tmp/m42-verify-env
uv pip install --python /tmp/m42-verify-env/bin/python -r requirements-dev.lock
uv pip install --no-build-isolation --no-deps --python /tmp/m42-verify-env/bin/python .
uv pip check --python /tmp/m42-verify-env/bin/python
/tmp/m42-verify-env/bin/python -m pytest -q -o junit_family=xunit1 --junitxml=/tmp/m42-independent-verify.xml
```

独立 console-script 冒烟通过两次 `init`、显式 `upgrade`、`verify-files` 和 `serve`。三个回环端点返回 200，`ready=true`、`sync=paused`。安装后及 pytest 结束时实现 checkout 均干净。隔离进程测试的 127.0.0.1 权限仅用于本机回环。

## 4. EPR 审核

| EPR / Scenario 数 | 正常路径证据 | 未通过或不完整的分支 |
| --- | --- | --- |
| EPR-01 / 6 | `paths.py:48–110`、`db.py:104–122,167–193`，T-01–03/21–25/41–42。初始成库、重复 init 保留行、未知 revision 拒绝、同 Node 换代、首次打开时拒绝异 Node、固定同一锁文件的进程竞争及 kill 后释放均实测。单例和不可变触发器存在，身份行不含凭据。 | 生命周期中账本替换 C1、锁路径替换 C2、结构验证 W8、新绑定证明 W11。 |
| EPR-02 / 9 | `protocol.py:64–121,162–192`、`runtime.py:121–277`，T-04/05/26–32/44。原始 UTF-8 字节、50 条、严格字符/类型、重复键、UUID/UTC、固定轮次、合法前缀、坏页零推进、重放与重启有证据。Inbox、命令效果和 Cursor 用同事务。 | ACK 返回值 W1，结构化 409 分支 W3，下行预算 W5。 |
| EPR-03 / 6 | `runtime.py:279–354,435–466`，T-06/14/16/35/45。接单与 accepted 事件同事务，claim 串行化。首次、高/旧/同 revision 和版本回退按 T-45 核对。投影事务不写本地 Assignment、检查点、CaptureFact 或 Outbox。 | Session/Node 隔离的 C1，取消后停止组合 C3。投影版本逻辑成立，Reconcile 全响应仍有 W2/W4。 |
| EPR-04 / 7 | `runtime.py:285–299,356–396,488–546`，T-06–10/13/16/33–34/46。重复采集保留一个 ID、序号与业务效果；独立连接并发写入保持连续；收据匹配正常路径和取消后旧事实保留得到验证。 | C1/W2/W3/W6/W9/W12。取证未发现正常重试删除未确认事实；错误作用域、诊断和规范化仍须修正。 |
| EPR-05 / 2 | `runtime.py:472–485,513–546`，T-17/19 与时序补充用例。稳定事件、429 等待和另一健康分配继续投递得到验证。 | P06/P07 的动态边界 W5，待发批次失效 W6，恢复分流 W3。 |
| EPR-06 / 7 | `files.py:58–227`，T-11–13/36–40/46。顺序为 intent、staged_verified、rename/fsync、独立 published、最终 available/事实/Outbox。四个退出窗口使用真实子进程和相同卷，正常恢复最多一份业务记录，未到 available 拒绝引用。事件收据与媒体授权分离。 | 同一 capture ID 的元数据/文件路径竞争 W9；Linux 和真实掉电未验，流式输入 S1。 |
| EPR-07 / 6 | `db.py:125–250`、`files.py:231–275`，T-03/14/18/31/41–43/45/46。独占锁下 SQLite Backup API、一致快照、独立候选、manifest/fsync、原子替换和两种正常崩溃窗复现。 | 结构验证 W8、部分文件扫描 W10、操作超时 W7。错误摘要的 manifest 分支只做代码走查，Not verified（未执行负向实际切换）。 |
| EPR-08 / 7 | `runtime.py:301–433`，T-15/16/18/19/35。普通掉线不置 Hold，重启后多原因按项解挂，正常取消路径在 Worker stop 返回后提交终态。 | 停止路径 C3，Reconcile 401 W4，当前批次阻断 W6，人工等待 W7。 |
| EPR-09 / 4 | `cli.py:23–84`、`runtime.py:609–636`，T-20/22/23 及独立 CLI。回环且脱敏，缺卷 not-ready，异绑定与第二实例不 ready，启动扫描阶段不发布 ready。 | 运行中换库/换锁 C1/C2。部分复合巡检路径 W10。 |

SQLite 正常路径额外核对：`db.py:34–43,255–281` 与 `runtime.py:38–58,219–252,285–299` 显式 WAL/FULL 与 BEGIN IMMEDIATE，故障回滚后重读，SQLITE_BUSY 在写单元有界重试。捕获、Outbox、序号、可用状态在最终提交单位内，网络、Worker 调用与文件 fsync 在写事务外。约束和启动后失效边界见 Findings。T-36–38 注入错误码/持久化屏障故障，不是物理满盘、跨挂载或掉电测试。

## 5. 测试复现与有效性

**79 passed / 0 failed / 0 skipped / 0 warnings，8.50 秒。** 76 个子用例映射到 T-01–T-46，另外 3 个是时序、重连次序和媒体边界。核对 JUnit 为真实执行项，无 skip/xfail 痕迹。表中的“通过”只表示该编号的现有断言通过，“部分”与“预期错误”标记它不能单独证明的批准行为。

| 编号 | 实跑通过 | 独立审查说明 |
| --- | ---: | --- |
| T-01 | 1 | 显式 init 前无库，完成后 revision 与 readiness 正确。 |
| T-02 | 1 | 重复 init 后身份、命令、任务和 Outbox 行逐项相同。 |
| T-03 | 1 | 旧 revision 升级和未知 revision 拒绝。结构损坏见 W8。 |
| T-04 | 1 | 真实子进程提交前退出，命令事务回滚，ACK 请求仍为 0。 |
| T-05 | 1 | 真实子进程持久接收后退出，丢 ACK 重发且未接单。 |
| T-06 | 1 | 接单事务故障回滚，accepted 事件一次性产生，运行 ID 仍为空。 |
| T-07 | 1 | 重复采集复用原 Event ID、序号和 envelope。 |
| T-08 | 1 | 异参保留旧信封，建立局部恢复记录。 |
| T-09 | 1 | 两个 Assignment 分别连续编号。 |
| T-10 | 1 | 丢响应后重启，相关请求和收据错配拒绝，正确收据可重复验证。 |
| T-11 | 1 | 真实部分文件崩溃后保留已写字节，零采集事实。 |
| T-12 | 1 | 真实 rename 后退出，重启后唯一业务事实。 |
| T-13 | 2 | 最终提交后重启，分别核对可引用与文件损坏阻断。 |
| T-14 | 1 | 真实进程退出后从同 run/checkpoint 继续。 |
| T-15 | 1 | 多原因 Hold、解挂和普通认证失败有证据，组合停止分支 C3 未覆盖。 |
| T-16 | 1 | 保留取消前的原采集和完成事实，Mock 给匹配冲突收据。 |
| T-17 | 1 | 四次失败、冷却与保留信封。动态绝对预算仍有 W5。 |
| T-18 | 1 | 记录跨重启且单项审计有效。虚拟时钟覆盖超时结果，等待上限见 W7。 |
| T-19 | 1 | 正常局部永久失败不连坐。批次资格失效 W6 是额外探针。 |
| T-20 | 1 | 独立进程回环健康/诊断及缺对象目录拒绝就绪。 |
| T-21 | 1 | 同 Node 换代延续原身份/游标/Outbox。 |
| T-22 | 3 | 三种 scope 初始错配均拒绝。运行中 DB 对象变化不在本例，见 C1。 |
| T-23 | 1 | 真实第二进程争同一正常锁失败。 |
| T-24 | 1 | 服务与 init/upgrade 共享锁，独占目录在反向竞争中拒绝服务。反向测试用 Layout 持锁，不是暂停中的迁移进程。 |
| T-25 | 1 | 真实 SIGKILL，残留锁文件与内核释放均实测。锁路径更换见 C2。 |
| T-26 | 2 | 原信封 8192 通过，8193 拒绝。 |
| T-27 | 2 | 50 条接受、51 条整页不应用。 |
| T-28 | 3 | 重复字段、未知字段与 UUID 形式拒绝。 |
| T-29 | 8 | 8 组版本、方向、整数、UTC/null 输入均拒绝。 |
| T-30 | 1 | 非法 N 有界、不写后缀，重启后仍阻断该命令流。 |
| T-31 | 1 | 真实进程中断后继续固定 through。 |
| T-32 | 1 | 请求保持本地游标，但测试错误断言越位响应应成功，见 W1。 |
| T-33 | 1 | 线程屏障和独立写连接验证不同事实连续分配。 |
| T-34 | 1 | 线程屏障和独立写连接验证同事实只提交一次。 |
| T-35 | 2 | 两线程和独立事务确证两种 claim/cancel 顺序及停止结果。复合恢复阻断 C3 不在本例。 |
| T-36 | 1 | 注入 staging 与 final ENOSPC、SQLite FULL，检查状态、文件、无错误 Outbox 与重启补偿。 |
| T-37 | 4 | 四类 fsync/屏障故障注入，文件不提前开放，恢复保留。 |
| T-38 | 1 | 注入 EXDEV，保留 staging，不复制、不开放引用。真实跨挂载 Not verified。 |
| T-39 | 5 | 路径、两类 symlink、hardlink、已有目标、根替换验证。运行中 DB/锁替换是 C1/C2 的独立新用例。 |
| T-40 | 2 | 分别验证缺失/损坏 final 与孤立字节保留、禁止引用。 |
| T-41 | 4 | 四种真实进程中断及原库行复核。未注入真实坏约束候选，见 W8。 |
| T-42 | 2 | 切换前后真实进程退出、manifest 完成与快照核对。错误摘要实际切换负向 Not verified。 |
| T-43 | 1 | 固定数据集覆盖 metadata、hash、补偿及孤立扫描。已阻断文件巡检 W10 未覆盖。 |
| T-44 | 1 | 正确尾页、错误尾游标、空页、同轮原命令重放和续取；409 分流见 W3。 |
| T-45 | 1 | 首次、高/旧/同 revision、回退及本地事实隔离。跨水位一致性 W2 未验证。 |
| T-46 | 4 | 四个真实进程退出窗复用同卷，恢复后的采集、Outbox、序号为一份；原 Event ID 在 final 已提交窗保持。未断言所有重启前后 canonical 信封字节及跨 API 文件身份，见 W9。 |

## 6. 证据索引

原始证据位于 `/private/tmp/swim-m42-independent.8twb7M/evidence/`。GitHub 连接器无本地附件上传入口。本报告仅引用本机证据路径及 SHA-256。探针为临时隔离目录、合成身份及本机 Mock，不访问实际 Cloud 或场馆数据。下表同时给出完整复现命令所需的脚本和输出。先进入上述临时根目录，在该目录执行 `PYTHONPATH="$PWD/code/services/edge-runtime/tests" venv/bin/python evidence/<脚本名>.py`。

| 证据文件 | SHA-256 |
| --- | --- |
| m42-independent-verify.xml | f3c7a9f85fdb4b6c99fea2be84f5f0c0b5412ee42a20913ec04d38c02da25fd2 |
| pytest.log | 286eeda13fd1a5bebe46d940cddbd9cd723e96369bf9110434d42c1bca188a90 |
| cli.log | 79f1c97518215d815062b1f80dd454d3c2a9018158f3e7bea9f858fb6c4be298 |
| cli_smoke.py | fce24de6c434d303b5148ebcefbf4974057aef21be9d9627193ef1c20be88c74 |
| static.log | 0889a878914c3a47d3204ae03a4cda38c3c91228179992dfb797dc64d3054851 |
| verify_static.py | b66f705d18880b3b62aefb23ec3c6a7a821db8c745a35318caeb202ca9e2ea71 |
| storage_probe.py | 01a171b2fe0c35fc34497f0c209e7163497d431720ed931e0e0d29ed6f12d3b6 |
| storage_probe.log | 85158d85afa26ec359345b95aa689f2684d5817e0db8f2f84c0ef2c8f81b24bf |
| execution_probe.py | 04dfdc2e80dfa5f793eee4601e567e30e9bf01923e212dba31b60dde10733781 |
| execution_probe.log | 166ee5112c7e779fbf9c58b1a4027421583bec52997aaa4b82004875b0f5ff5b |
| protocol_probe.py | 9f20d6d5d1c49ec0b671ea208e12dfd6fe6ba323558f7ac1a28529ce2c5c3310 |
| protocol_probe.log | 4da635f09799796e5d38b6b41a072db8f966830ea2d414bf6556a769a1f54361 |
| boundary_probe.py | 59354362046c9b63e5c9a506b543d5c967b691f70939d1905b91b409224d50f8 |
| boundary_probe.log | 7c9afd10ef80cff992443ce7ac4b051fcd15d83645e39cff21dfc0521598169d |

T-43 实测包含 2 个文件记录、1 个孤立文件。完整 JUnit 属性记录 DB/元数据/恢复/摘要/就绪耗时。正常 fixture、精确故障注入与增量复合探针分别取证。物理设备断电、真实磁盘满载、真实跨挂载、生产卷和现场 Worker 均为 Not verified。

## 7. 高优先级 Findings

所有文件定位以固定实现 SHA 为准。下列 CRITICAL 均阻断 Archive。

### C1 · 运行中换入其他绑定的账本仍可投递

- **Requirement / Scenario**：EPR-01「不同 Node 试图复用目录」、EPR-04「ACK 收据精确匹配」、EPR-09「本地账本或文件存储不可用」，D1、R1/S1.1 和 S1-R4。
- **位置与触发**：`runtime.py:38–47,513–529`，`db.py:259–273`，`paths.py:91–100`。运行中的受控目录发生错误账本恢复，同一个已固定的 DB 父目录中，活动 DB 文件被换成另一 Node 的合法账本。启动时已做的身份校验不随 Repository 重开连接。Layout 只固定目录项，Dispatcher 根据旧绑定构造请求。
- **实际 / 预期**：`storage_probe.log` 显示原待发 0、换库后待发 1、仍 ready，原绑定的 Mock 请求携带另一绑定的信封。应在读取、业务写入或投递之前拒绝活动 DB 对象/身份变化。实际 Cloud 没有收到数据，其认证拒绝能力不能替代 Edge 本地隔离。
- **影响 / 修复方向**：本地工作状态可跨身份读取和进入错误发送路径。固定可验证的活动库身份与连接写边界，每次重连绑定校验，遇对象变化进入 not-ready，并加入发送前信封与当前绑定一致性检查。用合成替换时序做回归。

### C2 · 锁文件路径变化可产生两个就绪进程

- **Requirement / Scenario**：EPR-01「同目录第二 Runtime 或初始化/升级竞争」，V6/V8。
- **位置与触发**：`paths.py:49–57,91–100`。运行锁持有期间，受控维护将锁文件路径移走。旧进程持有原 inode 的 flock，新进程为同一路径创建并锁住另一 inode。
- **实际 / 预期**：`storage_probe.log` 中原 Runtime 与新独立子进程均 ready。T-23–25 验证了稳定锁路径下的竞争和退出。对同一数据根，应始终只有一个可调度或派送的进程。
- **影响 / 修复方向**：两个消费者可以对同一 SQLite/WAL 请求外部后果，单写事务不能代替运行期排他。将排他性绑到不可随普通文件轮换改变的根对象，并验证根和锁身份，丢失独占证据立即闭门。覆盖正常竞争和锁路径变化。

### C3 · 已恢复阻断的运行中 Assignment 收不到强制停止请求

- **Requirement / Scenario**：EPR-08「已验证停用触发持久挂起」「stopped_by_cancel 需要实际停止证据」，EPR-03「取消与开工竞争」，D4/D5、R6/S6.3。
- **位置与触发**：`runtime.py:332–354,398–405`。真实运行已到检查点，Assignment 后续因事实冲突进入恢复阻断，再收到可信 Node Hold 或持久应用取消。
- **实际 / 预期**：`tick_worker` 在读取 Hold 或调用 Worker 之前因恢复记录返回。独立合成探针分别得到 `worker_stop_calls=0`、phase 仍 running、检查点停在 1，Hold/取消已入库，无真实停止结果。该探针证明遗漏协作停止，不推断物理执行器真实运动。预期恢复阻断禁止普通推进，同时已运行 Worker 必须仍收到安全收口请求。
- **影响 / 修复方向**：无法证明已执行任务安全收口。把停止信号和终止证明从普通工作资格中分流，保留局部故障证据，加入重启前后 Hold/取消叠加恢复阻断测试。

## 8. WARNING Findings

W1–W12 均为本轮 Archive 阻断项。各项影响在相应处说明。

| Finding | 对应 Requirement / Scenario 与定位 | 触发、实际与证据 | 预期及修复方向 |
| --- | --- | --- | --- |
| W1 · Command ACK 接受越位和倒退 | EPR-02「命令事务提交后才发送 ACK」「ACK 状态与 Inbox/Task 阶段分离」，D3、R3/S3.2。`runtime.py:255–277,584–589`、`test_ledger.py:370–383` | 已提交及请求均为 1，返回 3 仍成功并持久；随后合法格式的 0 也回写。探针中 applied=2、observed=3 时抑制后续 ACK。T-32 明确将越位 3 作为通过条件。请求目标本身未越界，命令未被跳过。 | 确认水位必须与本次请求、持久游标及已确认历史一致，越界/倒退保留原观察值并诊断。记录尝试与确认仍分开，改用负向断言并测并发/重启。 |
| W2 · Reconcile 水位仅做类型校验 | EPR-02/03「固定命令水位跨重启」「Cloud Task 投影 revision 重放与乱序」，EPR-04/07 与 D3、R4/S4.2。`runtime.py:435–466,548–573`、`test_ledger.py:478–500` | 合成应答 command_head=1、acked_through=4、next_edge_seq=999，实际本地上行尾后为 2。响应仍成功写入投影，无恢复诊断。未确认事件原件仍留队，代码也没有判断远端领先时如何取得精确收据或诊断越过本地尾部。T-45 测试刻意让独立水位与投影 revision 分开，但对超出本地尾部的 999 只断言重复。 | 验证 ACK 不高于 Cloud head，比较 Cloud head/ACK 与本地 Cursor，按 Assignment 比对上行期待号。有效领先应继续保留、按 ID 补收；不可能的领先或不可恢复缺口进入相应作用域诊断。保持 revision/task version 分离，水位不可销账。 |
| W3 · 两类 409 被合并成永久拒绝 | EPR-02/04/05/07「连续流中第 N 条命令非法」「无法补齐的本地游标」「单个 Assignment 永久错误」，R4/S4.1/S4.3。`runtime.py:138–151,538–546` | 命令请求返回可恢复 `409 sequence_gap` 后被标记 `command_fetch_rejected`，下一可用页不再请求，本地保持 0。上行代码同样将全部 409 当永久拒绝。已提交数据保留，但合法补拉/补投停摆。 | 解析结构化 code，把可补缺口、不可恢复缺口与完整性冲突分开；有证据可恢复时按已提交位置补拉或按具体事件重放，禁止跳号。 |
| W4 · Reconcile 401 不暂停当前绑定 | EPR-08「通用认证失败不触发挂起」、EPR-09「身份匹配但离线启动」，R7/S7.1/P09。`runtime.py:104–117,548–573,629–631` | 相关对账返回 401 后仍继续请求，诊断显示 sync=available，同代凭据仍可接受或发送并确认事件。两份 Mock 探针确认。未误设 SafetyHold，这一点符合规范。 | 对四类请求统一失效同一代认证，停止本轮额外请求和待接单入口，等待可信换代后恢复。继续保留旧事实及已接单本地工作。 |
| W5 · P06/P07 的时效判断、复位与冷却不完整 | EPR-05「重试预算耗尽」，EPR-02/07，无公网挂起，P06–P09。`runtime.py:155–168,472–485,513–529,567–573` | P06 只在失败后算下一次候选等待。可在 t=45s 仍进行旧预算的第 N 次请求，t=29s 发起的 5 秒请求在 t=34s 仍验收。在非重连的周期对账中，当前凭据的普通成功对账清空分配暂停状态；下行失败的冷却探测后重试重新变为 1.095s。原事件不丢失，但负载边界被突破。 | 持久化轮次绝对期限、出队前判定并传递剩余请求预算。只按签认授权来源复位。失败探测维持冷却与原预算，尊重 Retry-After。 |
| W6 · Outbox 下一分配的已失效资格仍被使用 | EPR-05「单个 Assignment 永久错误」、EPR-08「Assignment 恢复阻断不连坐」。`runtime.py:513–543` | Dispatch 批次先查询全部可投递首项。首项 in-flight 期间第二 Assignment 被恢复阻断，循环仍发送并确认第二条，探针记录两条收据。受影响的第二条在阻断提交时尚未派送。 | 在每项派送时以持久资格做原子授权，区分已在途请求的收据与尚未发起发送。只让本分配受阻。 |
| W7 · 人工证据回调没有实际截止 | EPR-07「无法补齐的本地游标」、EPR-08「解除单项原因不清除其他恢复阻断」，P10。`runtime.py:414–426`、`test_ledger.py:245–260` | 实现同步等待检查函数，结束后才比对耗时。以同一机制缩短测试预算至 0.05s，实际返回耗时约 0.205s，阻断仍在。T-18 即时推进虚拟时钟只证明提交条件，未证明能中止等待。 | 将证据收集置于有截止、失败可终止的执行边界。达到 300s 应结束本次尝试并留审计，恢复仍开放待处理。 |
| W8 · Schema 验证只检查部分对象名称 | EPR-01「未知 Schema 版本」、EPR-07「Schema 候选升级失败」「Schema 切换前后进程中断」。`db.py:104–145,229–250` | 正确 revision 但 synthetic ledger 缺失 `immutable_identity_update` 触发器仍 ready。代码核对 integrity/FK 数据和表名、部分索引名称，缺少相应 UNIQUE、CHECK、FK、触发器定义和索引列的结构验证。T-41 在验证阶段中止，不等同于坏候选被拒绝。 | 以版本元数据清单验证结构与数据不变量并加入实际损坏候选/manifest 负例；拒绝结构不符的活动或候选库，保留快照。 |
| W9 · 采集 ID 的两条入口没有共用保留 | EPR-04「同一事实重复提交」「提交时生成并保存事件」、EPR-06「暂存文件通过验证后发布」。`files.py:66–85,172–188`、`runtime.py:374–396` | FileRecord 持久为 staged_verified 时，同 capture ID 走无文件入口可先入队一份 file_id=NULL 的事实。随后发布返回无事实，状态卡在 published、capture_conflict。探针证实未重复占号也未删除文件，但两入口先后顺序可改变文件关联。T-46 不覆盖这一组合。 | 两入口共享受约束的事实键保留和最终提交规则。核对相同输入的 Event ID、File ID、canonical envelope 跨重启均不变，并测试冲突保留。 |
| W10 · 完整巡检跳过已被阻断的未完成文件 | EPR-07「启动扫描及分级文件校验」、EPR-06「文件与数据库状态不一致」。`files.py:231–275`、`cli.py:106–108` | 已有 Assignment RecoveryRecord 的 staged_verified 文件即使内容改变，启动和 `verify-files` 的 exhaustive 路径也跳过该项，实测 hashed=0、无新增文件诊断，保持局部阻断。没有开放该文件引用。T-43 只覆盖健康可用、可收敛 staging 及孤立项。 | 将只读完整性巡检与推进状态分开。对阻断态仍按规定核验字节并记录专门原因，不因已存在其他原因跳过。 |
| W11 · 空卷初始化未证明节点是新绑定 | EPR-01「首次绑定身份及凭据轮换」、EPR-07「无法补齐的本地游标」，M4.1 D3/S4.3。`db.py:167–193`、`cli.py:29,99–104` | 启动不会自动成库，已有目录也不会被 init 覆盖。但对已存在的合成绑定，另一个空卷只需显式 init 和相同配置 UUID 即被接受，新的游标为 0。代码无新绑定验证证据与恢复入口选择。 | 空卷初始化必须经新绑定证明；已有节点丢卷走需恢复路径。M4.2 用可信测试绑定证据建模，实际注册授权留 M4.3/M4.4 接口。 |
| W12 · 上行发生时间未用同一规范化 | EPR-04「提交时生成并保存事件」，M4.1 D2「规范化与事件指纹」。`adapters.py:28–29`、`runtime.py:285–298`、`protocol.py:41–56,188–192` | 假时钟的 .123 秒保存在上行 Outbox 为 `.123000Z`，同一输入按规范应是 `.123Z`。字段与事件在重试时依旧不可变，格式和据此计算的本地指纹却与规范形式不同。 | 在首次写入前统一时戳规范化，对比下行等价 UTC、上行生成值和固定规范指纹。已提交记录保留原件，修复迁移单独评审。 |

## 9. SUGGESTION 与 Not verified 边界

- **S1 · 大文件流式 staging**。EPR-06「暂存文件通过验证后发布」，`files.py:58–65,94–106`。目前要求完整 Python bytes，写入切片还会产生额外临时对象。合成短数据验证了提交顺序，未验证真实视频尺寸的 RSS。建议在完整采集输入设计中使用有界块读取、增量 SHA-256、流式暂存和空间配额，保留同一事务语义。M4.2 当前批准的是隔离合成输入，因此此建议独立于 Archive 阻断项。
- **Linux Not verified**。Docker CLI 存在但本机未提供运行中的 daemon。代码走查确认 Linux 使用 POSIX flock、dirfd/no-follow、`renameat2(RENAME_NOREPLACE)`，无原语时失败。Linux 的 libc/内核/文件系统支持、目录 fsync、真实挂载权限与真实 SQLite WAL 断电耐久均需目标卷重复取证。
- **真实场馆 Not verified**。生产盘满、设备/凭据托管、真实视频规模、挂载与掉电耐久、实际 Worker 外部副作用和停止证明、生产运维流程仍需实机验证。macOS 合成测试只证明本轮隔离条件下运行。

## 10. M4.1 继承与阶段切分

- D1、Q1/Q2 的本地流键、每 Session 单 Task、每 Task 单 Assignment 和 Cloud 投影分权有对应约束。C1 与 W11 仍使实际身份生命周期不完全符合契约。D4/W1 的已经生成事实、本地取消投递和终态分权有隔离证据。组合停用设备 W3.1 的正式裁决留 M4.3/M4.4。
- D2/D3、Q4/Q6 的 A1/A2、R3/S3、R4/S4 与 S1-R1–R4 的正常及大部分负向窗口得到验证。计数、顺序、原件和收据目标一致性见本报告，W1–W6/W12 是本阶段语义缺口。ACK 发生在命令事务之后，接单和执行资格各自提交。Cloud ACK 观察值仍需更严的防护。
- D5/Q3、R5/S5、R6/S6、R7/S7 的普通离线、未接单等待、同绑定复用和多原因 Hold 走通；C3/W4/W6/W7 为剩余本地复合路径。
- Q5/Q7 和 D6 的 M1–M7 留在相应责任阶段。M4.2 实测事件确认不触发或替代 M3 上传、授权或 VideoAsset.ready，也不删除原片。M4.3 负责 Cloud 正式任务控制、Cloud Inbox/收据/投影、PostgreSQL 并发和授权。M4.4 用真实两个进程、独立卷与 HTTP 故障演练重连及批准媒体上传续传。后两阶段均 Not verified。

## 11. OpenSpec、静态检查和 Archive

- `openspec validate add-edge-runtime-persistence --strict`、`openspec validate --specs --strict`（6/6）与 `openspec validate --archived --strict`（7/7）通过，`spec-driven` 的轨迹显示 40/40。所有 46 个条目的文本与 Apply 起点一致，前 20 条与最初 Proposal 一致。
- `git diff --check` 通过。19 个 Markdown 相对链接、其中 10 个锚点、10 个 JSON 样例和 18 个 Python 文件静态编译通过。固定代码与交付文档已分开取证。Cloud 六份主规格、OpenAPI、Cloud migration、根依赖与 CI 无变化。
- [Apply 文档 Head 的 Cloud PR CI](https://github.com/TuIanL/zhiyong-swim-platform/actions/runs/46651692090) 与 [push CI](https://github.com/TuIanL/zhiyong-swim-platform/actions/runs/46651676717) 已成功，运行绑定文档 Head `4a1d2ce`，是 Cloud/M1–M3 回归。独立 Edge 的证据是本报告的固定代码复跑与探针。
- **Archive 不准入。** 由负责人另行授权 Remediation 后，优先修正 C1–C3，再处理协议与恢复 Warning。建议先将负向探针转为正常测试断言，重新锁定测试 SHA 并对全套隔离矩阵复验。当前 PR 保持 Open / Draft / 未合并，停在 Verify。
