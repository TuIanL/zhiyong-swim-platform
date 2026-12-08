# M4.2 Edge Runtime Persistence · Remediation

## 1. 结论与基线

本轮修复原独立 Verify 的 C1–C3 和 W1–W12。逐项状态为 **Remediated - Awaiting Re-Verify**。隔离自检通过后具备提交第二轮独立 Verify 的工程条件。独立 Finding 关闭和 Archive 准入由第二轮 Verify 决定。

| 对象 | Git SHA |
| --- | --- |
| 执行时远端 main 与 PR #9 base | `fa985a33926cf166b121e8b748c2b54ab7bd7e65` |
| 原 Apply 起点 | `4dc3ec368578174edfd048f7ca94a54906ebc2bc` |
| 原实现 Head | `1eeb049c800d8e4ba04626c652455137561aa5c8` |
| 原实现 tree | `bc92b2fd37d2bad7d12da76b169a9b7ed5f17aad` |
| 原 Apply 报告 Head | `4a1d2ce070fbce9b35f5f76be34c36c27f5b43d5` |
| 原 Verify 报告与本轮起点 | `813a89fd268eb71ff6fbecda49e132ffb940bd65` |
| 本轮实际测试的实现 Head | `0774a40e313e0a3a4331f9391ecbee3619caa234` |
| 本轮实际测试的实现 tree | `bd8c2a3fe60419716575bcb857e774ba0cc59c04` |

独立 clone 的 Git 对象与 GitHub 树交叉核对。再次从 GitHub 取回实现 SHA，使用干净 detached checkout 安装和运行。A–D 四批共用运行时事务和 Edge Schema 升级，因此实现与回归测试合入同一提交，报告单独提交。原 Apply 与 Verify 文档按 Git 比对逐字节相同。 [PR #9](https://github.com/TuIanL/zhiyong-swim-platform/pull/9) · [原 Apply](edge-runtime-persistence-apply.md) · [原独立 Verify](../../openspec/changes/archive/2026-12-08-add-edge-runtime-persistence/verification.md)

## 2. Finding 修复追溯与证据

修复前一列使用原探针在原实现树重新执行的结果。修复后一列使用最终实现 SHA 上的正式 pytest 断言。回归名称中的下划线对应 Finding 编号中的连字符，例如 `test_REG_C1_*` 对应 REG-C1。完整用例和参数保存在 JUnit。以下 15 项分别保持待独立复验。 [EPR 与场景](../../openspec/changes/archive/2026-12-08-add-edge-runtime-persistence/specs/edge-runtime-persistence/spec.md) · [历史验收矩阵](../../openspec/changes/archive/2026-12-08-add-edge-runtime-persistence/tasks.md#隔离测试编号) · [正式回归用例](../../services/edge-runtime/tests/test_remediation.py)

| Finding 与原 EPR / Scenario | 修复前证据 | 修复与修复后证据 | 原 T |
| --- | --- | --- | --- |
| C1 · EPR-01 不同 Node 试图复用目录 / EPR-04 ACK 收据精确匹配 / EPR-09 本地账本或文件存储不可用 | `before-storage.log` 中换入其他合法账本后仍 ready，并在原认证作用域派送异节点信封 | `Repository.assert_live` 固定已打开的活动 DB 对象，并核验 SQLite 连接读到的 Tenant/Site/Node/Runtime install ID。写入、提交和派送前复核，失效后诊断脱敏。REG-C1 验证异节点、同节点异实例、缺库及读取后派送前替换，外部调用数与原信封保留均有断言。 [DB](../../services/edge-runtime/src/edge_runtime/db.py) · [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-10、20–22、39 |
| C2 · EPR-01 同目录第二 Runtime 或初始化/升级竞争 | `before-storage.log` 中移动锁文件后两个独立进程同时 ready | 对独占 fd 的根目录对象持有 flock，运行中检查路径与受控子目录身份。REG-C2 启动真实独立进程，分别移动、删除并重建标记文件，同时检查 init / upgrade / verify-files 竞争，以及 SIGKILL 释放锁。 [Layout](../../services/edge-runtime/src/edge_runtime/paths.py) | T-20、23–25、39 |
| C3 · EPR-03 取消与开工竞争 / EPR-08 已验证停用触发持久挂起、stopped_by_cancel 需要实际停止证据 | `before-execution.log` 中 Recovery 在先时，取消和 Hold 两条路径的停止调用均为 0 | 将正常推进与安全停止分开。持久停止请求绑定 Assignment、run ID、检查点和原因，停止证明与取消终态原子提交。REG-C3 覆盖取消、Hold、同时存在、错误 run、停止异常、迟到取消和停止后提交前进程退出。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) · [迁移](../../services/edge-runtime/src/edge_runtime/migrations/versions/r0003.py) | T-14–16、35 |
| W1 · EPR-02 命令事务提交后才发送 ACK / ACK 状态与 Inbox/Task 阶段分离 | `before-protocol.log` 中请求目标 1，越位 3 和回退 0 均获接受 | 持久登记本次目标，确认区间为请求目标至当前本地连续 applied。合法延迟响应对更高已确认值执行幂等操作，越界只诊断。REG-W1 覆盖乱序、越位、重复、合法的旧请求更高观察值及重启。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-04、05、32、44 |
| W2 · EPR-02 固定命令水位跨重启 / EPR-03 Cloud Task 投影 revision 重放与乱序 / EPR-04 ACK 收据精确匹配 / EPR-07 无法补齐的本地游标 | `before-protocol.log` 的 head 1、acked 4、next seq 999 写入了投影 | 校验节点双水位及上行期待号与持久历史的关系。Cloud 下行领先要求补拉，合法上行领先保留待发以补收据，旧期待号按保留原件重放。不可解释水位阻断对应流。REG-W2 验证不错误应用投影、保留收据和事件字节、从原序号补投。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-10、31、44、45 |
| W3 · EPR-02 连续流中第 N 条命令非法 / EPR-04 同 ID 异内容或序号有缺口 / EPR-05 单个 Assignment 永久错误 / EPR-07 无法补齐的本地游标 | `before-protocol.log` 的 `sequence_gap` 被永久拒绝，后续有效页未请求 | 校验作用域和结构化 409。可恢复缺口以原 Cursor 或原信封补齐，冲突和不可恢复缺口保留证据。REG-W3 核对各 code、未知 code、原已确认前缀补投及序号。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-08–10、19、30、44 |
| W4 · EPR-08 通用认证失败不触发挂起 / EPR-09 身份匹配但离线启动 | `before-protocol.log` 与 `before-execution.log` 中对账 401 后仍可发送或接单 | 四条路由的相关 401 持久拒绝当前代，停止本轮请求、新接单和派送。原已接单任务按离线规则工作。换代后先确认有效对账再开放接单和派送。REG-W4 覆盖四条路由、跨重启、换代重对账及迟到旧代的 200 / 401。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-15、16、20、21 |
| W5 · EPR-05 重试预算耗尽 / EPR-02 固定命令水位跨重启 / EPR-07 无法补齐的本地游标 | `before-execution.log` 中晚于 30 秒的请求/响应仍成功，失败探测复回约 1 秒退避。周期对账误清暂停见 `before-protocol.log` | 发送前预约持久失败轮次，限制剩余请求时间，丢弃跨截止响应。按流保存次数、首次时间、冷却和 Retry-After。成功有效重连对账或明确人工恢复才按权限重置，周期对账只刷新视图。REG-W5 覆盖绝对截止、旧预算、时钟回拨、重启、冷却失败与成功、有效重连和分配隔离。原隔离 Adapter 时序用例覆盖长 Retry-After、连接与总请求耗时。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-10、17、19、31、44 |
| W6 · EPR-05 单个 Assignment 永久错误 / EPR-08 Assignment 恢复阻断不连坐 | `before-execution.log` 中第一条在途时阻断第二条，仍为第二条确认收据 | 每个候选在 SQLite 短事务重新校验资格，预约提交为派送授权点，网络 I/O 在事务外。REG-W6 用并发屏障实测第二条被拦截，第一条和第三条合法确认。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-19、33–35 |
| W7 · EPR-07 无法补齐的本地游标 / EPR-08 解除单项原因不清除其他恢复阻断 | `before-execution.log` 的 0.05 秒预算仍等待 0.203 秒 | 绑定恢复记录的隔离操作者证明交由无账本句柄的受控子进程核验。墙钟超时终止并回收子进程、审计操作者，最终事务重新读取记录与账本不变量。REG-W7 在短预算下实测长证据检查被截断，Recovery 仍开放。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-18 |
| W8 · EPR-01 未知 Schema 版本 / EPR-07 Schema 候选升级失败、Schema 切换前后进程中断 | `before-storage.log` 中同 revision 缺身份触发器仍 ready | 从版本化迁移生成参考 SQLite catalog，对照实际结构、外键与账本不变量。升级核对 manifest 报告的源、候选、快照和切换边界。REG-W8 实际删除或更改触发器、UNIQUE、FK、CHECK、索引列，破坏候选库与 manifest 摘要，验证保留源库。 [DB](../../services/edge-runtime/src/edge_runtime/db.py) | T-03、41、42 |
| W9 · EPR-04 同一事实重复提交、提交时生成并保存事件 / EPR-06 暂存文件通过验证后发布 | `before-storage.log` 中无文件入口抢占同键，FileRecord 卡在 published | 承诺文件意图和直接入库在同一事实键下互斥；对现有事实精确比较，冲突留证据。REG-W9 以两连接并发、反向先后和重启验证稳定 file/event/capture ID、序号、信封和摘要。 [FileStore](../../services/edge-runtime/src/edge_runtime/files.py) · [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-07–09、11、33、34、46 |
| W10 · EPR-06 文件与数据库状态不一致 / EPR-07 启动扫描及分级文件校验 | `before-storage.log` 中存在 Recovery 的未完成文件 hashed=0 | 启动与完整巡检在 Recovery 下仍核验字节，另记缺失/摘要等原因。完整巡检只检查和诊断。REG-W10 验证两个阻断的文件实际参与 SHA-256、损坏独立诊断、原状态与原始字节保留。 [FileStore](../../services/edge-runtime/src/edge_runtime/files.py) · [CLI](../../services/edge-runtime/src/edge_runtime/cli.py) | T-11–13、36–43、46 |
| W11 · EPR-01 首次绑定身份及凭据轮换 / EPR-07 无法补齐的本地游标 | `before-boundary.log` 中已有绑定可在空目录显式初始化零游标 | 使用独立可信隔离测试注册表的一次性新绑定记录。重复 init 对已有账本幂等，旧节点丢账本进入恢复。REG-W11 与 CLI 冒烟验证无证明拒绝、一次性消耗、旧节点恢复提示。 [绑定夹具](../../services/edge-runtime/src/edge_runtime/binding.py) · [DB](../../services/edge-runtime/src/edge_runtime/db.py) | T-01、02、21、22 |
| W12 · EPR-04 提交时生成并保存事件 / M4.1 D2 规范化与指纹 | `before-boundary.log` 中上行保存 `.123000Z` | 在首次落盘前统一事件时间成 UTC Z、最多六位、去尾零。原设备时间字符串与历史信封保持原值。REG-W12 对比等义时区、固定 SHA-256、重启后原始字节和收据。 [协议](../../services/edge-runtime/src/edge_runtime/protocol.py) · [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) | T-07、10、29 |

## 3. 迁移与 M4.1 兼容

- Edge `edge_0003` 新增停止请求/证明、人工恢复审计、同步预算、认证观察、对账水位和精确事件补投位置。旧迁移 `edge_0001`、`edge_0002` 沿用原定义，升级在锁内通过候选 SQLite 与 Backup API 执行。导入旧待发预算，隔离旧版本允许的越位 ACK 观察值并保留快照证据。Inbox、本地 Cursor、已接单历史及原 Outbox 字节与序号保持原值。
- 已有历史文件冲突或其他账本不变量受损时，候选升级拒绝推进并保留原件，由操作者查证。旧信封保留其原字节及原 SHA-256，新信封在生成时规范化。
- 重连使用持久 Cursor 先补控制，再补 ACK、原事件及双向对账。Cloud ACK 线索、Cloud 命令版本、Projection Revision 和 Edge 运行阶段各自独立。Cloud 期待序号不能替代匹配收据。取消终态由持久应用的取消以及实际停止证明共同产生。P01–P10 继续适用于隔离 profile。 [M4.1 正式契约](../contracts/cloud-edge-sync-v1.md) · [P01–P10](../architecture/cloud-edge-sync-v1.md#timing-register)
- 原 T-32 曾把本地 applied=1 时收到的 3 认作成功。修正为拒绝 3、保留未确认状态，随后验收正确的 1。T-45 保留双版本独立性，用合法范围内的期待号验证等 revision 重放，再单独断言 999 被拒绝。T-05 / T-31 / T-44 跨过已登记的退避时点后继续既有轨迹。T-18 改为真实墙钟超时。T-39 先断言旧 Runtime 失去访问资格，再从隔离原账本读取核对零采集。T-41 / T-42 的旧库夹具保留原数据、Schema 及升级崩溃窗口。 [历史验收矩阵](../../openspec/changes/archive/2026-12-08-add-edge-runtime-persistence/tasks.md#隔离测试编号)

## 4. 实际运行与静态验证

macOS 27.2.1 arm64、CPython 3.13.13、SQLite 3.51.2。独立虚拟环境从锁文件安装 12 个当前平台依赖，非 editable 安装 `zhiyong-edge-runtime==0.1.0`。使用本地 SQLite/WAL、合成媒体与任务、MockCloudAdapter、确定性 Worker、真实独立进程、两连接与回环 HTTP。详细依赖和运行时加载路径见 `environment.log`。

**125 passed / 0 failed / 0 skipped / 0 warnings（79 个原有用例及 46 个新增回归用例）**。原 79 个用例均保留，覆盖 T-01–T-46；新增用例均关联本报告的 Finding 矩阵。CLI 冒烟通过，重复 init、显式升级 `edge_0002 → edge_0003`、文件巡检及回环的 `/healthz`、`/readyz`、`/diagnostics` 有实测记录。

```sh
uv venv --no-project --python /path/to/python3.13 /tmp/m42-venv
uv pip install --python /tmp/m42-venv/bin/python -r requirements-dev.lock
uv pip install --python /tmp/m42-venv/bin/python --no-build-isolation --no-deps .
uv pip check --python /tmp/m42-venv/bin/python
/tmp/m42-venv/bin/python -m pytest -q -o junit_family=xunit1 --junitxml=/tmp/m42-remediation.xml
```

OpenSpec Change strict、Cloud 主规格 strict 6/6、归档 strict 7/7 通过。9 项 EPR、54 个 Scenario、40/40 Tasks、46 个原始测试编号与独立 Verify 基线一致。相对链接 57 个、锚点 13 个、JSON 样例 10 个、Python 文件 21 个和 `git diff --check` 检查通过。依赖锁校验通过。Cloud 六份主规格、Cloud 源码与迁移、OpenAPI、Cloud CI 以及根依赖与 main 一致。

## 5. 原始证据与复现

原 Verify 目录 `/private/tmp/swim-m42-independent.8twb7M/evidence/` 可读。本轮只读校验并复制探针、日志及 JUnit 到 `/private/tmp/swim-m42-remediation.89BN51/original/`。原 JUnit SHA-256 为 `f3c7a9f85fdb4b6c99fea2be84f5f0c0b5412ee42a20913ec04d38c02da25fd2`。从 `1eeb049` 的业务树用历史 Verify 非 editable 基线环境和相同四份探针重新复现，复现日志与复制来的原日志分别保存。

本轮证据目录为 `/private/tmp/swim-m42-remediation.89BN51/evidence/`。以下摘要覆盖独立执行的原始文件。仓库 CI 作为固定报告 Head 上另行追踪的 M1–M3 Cloud 兼容性证据，范围以 PR 正文为准。

| 证据 | SHA-256 |
| --- | --- |
| `before-storage.log` | `85158d85afa26ec359345b95aa689f2684d5817e0db8f2f84c0ef2c8f81b24bf` |
| `before-execution.log` | `113828b4eeb7ab2b4c35c8809294ae2d24bd20e79df35101302bc4eddb8a3911` |
| `before-protocol.log` | `4da635f09799796e5d38b6b41a072db8f966830ea2d414bf6556a769a1f54361` |
| `before-boundary.log` | `7c9afd10ef80cff992443ce7ac4b051fcd15d83645e39cff21dfc0521598169d` |
| `remediation.xml` | `f5897e8aea26c947d3f1df32bce7750966316554f18bd781006c9f6f3f48e465` |
| `pytest.log` | `bf7c088b4850c16a2e016d987a79c945325f9d952b232f891219b88f8cad365e` |
| `cli-smoke.log` | `0c9f34fdf2078452845ac6eaece4b542927ba63697a1dc7e653492437f0fcf75` |
| `environment.log` | `bf04a2c40c436a1afce5aee914b638eb4ea6cf5cb92e35e552c7a66d2bc50aa8` |
| `strict.log` | `c88742828eb9abc408fdf4adfdb1a91647376a068dcdbcee8e1686e03159d26f` |
| `static.log` | `def425e3f3108364a9f5df707e3a42839e82bad71fc25f5141fe2b83bdb55a69` |

## 6. 待复验与环境边界

- S1 大文件流式 staging 留给后续采集输入及生产容量评审。
- Linux 实测为 **Not verified**。本机 Docker CLI 存在，Docker daemon socket 不可用。Linux 上的目录 flock、renameat2、dirfd/no-follow、目录 fsync 和 WAL 需在可用环境复验。
- 实际掉电、真实生产挂载和物理盘满、场馆 Worker 停止证明、生产注册/授权、持续离线后的真实双端重连及媒体续传沿用既定的 M4.3/M4.4 和现场验收边界。隔离运行账号需独占本地持久卷，具备特权和挂载权限的维护操作须遵守停机边界。
- [PR #9](https://github.com/TuIanL/zhiyong-swim-platform/pull/9) 保持 Open / Draft / 未合并。等待负责人另行授权第二轮独立 Verify。
