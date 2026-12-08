# M4.2 Edge Runtime Persistence · 第二轮独立 Verify

## 1. Archive 准入结论

**本轮不准入 Archive。** 独立重装复跑 125 个用例全部通过。五条额外组合路径复现 W2、W4、W5、W8、W10 的残留缺口，均为 **WARNING**，在本轮保持开放。其余十项在 M4.2 隔离范围内复验通过。原 S1 大文件流式 staging 仍为后续采集与容量评审事项。

| 维度 | 结果 |
| --- | --- |
| Completeness | 40/40 Tasks；9 项 EPR、54 个 Scenario；原 T-01–T-46 与 46 个新增 Finding 回归均实际执行 |
| Correctness | 原回归全部通过。5 条补充探针确认相应行为仍有缺口，涉及对账、认证、重试、升级身份和文件巡检 |
| Coherence | 本地事务、文件发布与阶段边界保持一致。上述 5 项尚未完整满足已批准的边界条件 |
| Finding | 0 个新增 CRITICAL，5 个仍开放的 WARNING，1 个原有后续 SUGGESTION |

## 2. 固定 Git 基线与证据范围

| 对象 | SHA |
| --- | --- |
| 开始复验时 GitHub main / PR #9 base | `fa985a33926cf166b121e8b748c2b54ab7bd7e65` |
| 第一轮独立 Verify 报告 | `813a89fd268eb71ff6fbecda49e132ffb940bd65` |
| 本轮实际安装并运行的实现 | `0774a40e313e0a3a4331f9391ecbee3619caa234` |
| 本轮实际实现 Git tree | `bd8c2a3fe60419716575bcb857e774ba0cc59c04` |
| 开始复验时 PR #9 Head / Remediation 报告 | `426c905a67c5eea236ed1cc8e1d030e378d45730` |
| 开始复验时 PR tree | `bb14e33744e832d94d1ee395e9fe136eca421ebc` |

独立克隆、fetch 并交叉核对 PR 元数据。固定实现与初始 PR Head 之间仅新增 Remediation 报告。使用另一个干净 detached checkout、新虚拟环境和从锁定缓存安装的依赖，非 editable 安装 Edge 包。此次 JUnit、日志和探针均来自本次实际运行。 [PR #9](https://github.com/TuIanL/zhiyong-swim-platform/pull/9) · [原独立 Verify](verification.md) · [Remediation 报告](../../../../docs/verification/edge-runtime-persistence-remediation.md)

## 3. 逐项复验

下表的 REG 用例均通过。存在组合路径反例的 Finding 保持开放。EPR 编号沿用 Change 的验收追溯。 [行为 Delta](specs/edge-runtime-persistence/spec.md) · [T 编号与责任矩阵](tasks.md#隔离测试编号) · [M4.1 API 契约](../../../../docs/contracts/cloud-edge-sync-v1.md) · [正式决策](../../../../docs/decisions/0004-cloud-edge-sync-v1.md)

| Finding | EPR | 执行数 | 独立结论 |
| --- | --- | ---: | --- |
| C1 | EPR-01/04/09 | 4 | 通过。运行中换入异 Node、同 Node 异安装、空路径及读取后换库均停止普通读写和派送。诊断脱敏，原信封保留。 |
| C2 | EPR-01 | 2 | 通过。实际独立进程竞争；锁标记移动和重建均保持排他。init、upgrade、巡检被拒，SIGKILL 后可再启动。 |
| C3 | EPR-03/08 | 7 | 通过。既有 Recovery 下，取消和 Hold 仍可请求停止。错误 run、停止异常和崩溃保持证明边界，未重复生成终态。 |
| W1 | EPR-02 | 2 | 通过。合法较高 ACK、迟到旧 ACK、越位和回退按不同规则处理。协议失败对预算的影响见 W5。 |
| W2 | EPR-02/03/04/07 | 2 | **开放。** 非法水位保留原事实，合规补投通过。另测同一 head 的合法迟到 Reconcile 会写入全局阻断。 |
| W3 | EPR-02/04/05/07 | 5 | 通过。结构化 409 分流，可恢复缺口重拉或重放原信封。无跳号或静默确认。 |
| W4 | EPR-08/09 | 6 | **开放。** 四条路由的当前代 401、当前代换代及在途旧响应断言通过。连续两代先后拒绝后，启动仍会使用更早的已拒代次发请求。 |
| W5 | EPR-02/05/07 | 3 | **开放。** 命令和 Outbox 的重试、冷却和独立恢复通过。普通调度器遇到持续语义无效的 HTTP 200 ACK 会删除预算并超过 P06。 |
| W6 | EPR-05/08 | 1 | 通过。并发屏障验证阻断提交早于逐项授权时不会派送，已经在途和其他健康分配仍按匹配收据处理。 |
| W7 | EPR-07/08 | 1 | 通过。真实墙钟截止结束子进程等待，开放记录及操作者审计保留，回写前复查记录。 |
| W8 | EPR-01/07 | 8 | **开放。** 结构定义、损坏候选、prepared manifest 的负向测试通过。activated manifest 缺少对同 Node 不同安装实例的启动连续性校验。 |
| W9 | EPR-04/06 | 2 | 通过。两条采集入口竞争同一事实键，重新打开同一账本后仍保持稳定的文件关联、事件、序号与指纹。 |
| W10 | EPR-06/07 | 1 | **开放。** 单个已阻断的未知/损坏文件会核验并诊断。同键 staging 和 final 同时存在时，已阻断分配的完整巡检漏掉 final 异常。 |
| W11 | EPR-01/07 | 1 | 通过。在同一可信隔离注册表中测试一次性证明、重复 init、已登记节点丢账本。生产注册授权留后续阶段。 |
| W12 | EPR-04 | 1 | 通过。规范化时间和固定 SHA-256、原设备时间字段、重启和重投时原字节均实测。 |

## 4. Archive 阻断证据

五条复验探针直接通过已安装的包执行，使用 MockCloudAdapter、真实临时 SQLite 和合成文件。在 repo 外保存完整脚本与输出。以下行号固定于实际测试实现 SHA。

### W2 · 合法迟到的 Reconcile 被误判为节点水位回退

- **契约与位置**：EPR-02 固定命令水位、EPR-07 无法补齐的本地游标；`runtime.py:758–769,959–1002`。
- **复验**：对账快照为 `head=2, acked=1`，用屏障保持在途。随后另一个合法 ACK 先持久确认为 2，再交付旧快照。结果为 `reconcile_command_watermark_regressed`，两个健康分配均未发送，待发 2 条。已确认水位仍为 2。
- **修复验收方向**：用请求关联及本地观测代次区分在途旧快照与真实矛盾。旧响应不回退任何水位，不对健康节点建立全局恢复阻断。真正越界继续触发阻断。

### W4 · 重启可再次使用已拒绝的更早凭据代次

- **契约与位置**：EPR-08 通用认证失败、M4.1 R7/S7.1–S7.2；`runtime.py:83–88,158–189`、`migrations/versions/r0003.py:28–34`。
- **复验**：同 Node 的第 0、1 代顺序收到有效关联 401。持久记录只保留最近拒绝的 1。重启加载第 0 代夹具后仍发出 `reconcile` 请求。原 Outbox 保留且无收据，合成 Cloud 未接受请求。
- **修复验收方向**：用持久单调凭据代次或可信的逐代失效记录拒绝代次回退。新增多次拒绝和重启加载旧代测试，核对原待发项仍保留。

### W5 · 无效 ACK 会清空 P06 的重试轮次

- **契约与位置**：EPR-02 ACK 水位、EPR-05 重试预算耗尽、P06/P07；`runtime.py:447–499,1017–1044`。
- **复验**：固定 `applied=1`，普通 `sync_once` 持续收到格式合法但越界的 `acked_through=2`。观察值一直为空，但代码在验证前删除流预算。8.75 秒虚拟时间内发出 7 个 ACK，持久 ACK 重试状态为空，超过同一失败轮最多 4 次请求的限制。
- **修复验收方向**：把无效成功体纳入有界失败轮次。区分有效接受、关联旧响应与协议失败，后者不得重置预算。覆盖普通调度、恢复与持续错误响应。

### W8 · 已完成升级的 manifest 无法确认活动账本的安装身份

- **契约与位置**：EPR-01 RuntimeIdentity、EPR-07 Schema 切换与启动扫描；`db.py:196–216,302–315`。
- **复验**：显式升级 `edge_0002 → edge_0003` 后保留 activated manifest 与原活动库，模拟维护误选同 Node、同 revision、不同 `runtime_instance_id` 的合法账本并重启。Runtime 报 ready，并打开了另一个安装的账本。原库作为旁证保留，未观察到覆盖或数据删除。
- **修复验收方向**：为已验证升级链保留稳定安装身份。activated 后允许账本正常写入，同时校验活动账本仍属于该安装。对合法恢复与同 revision 异安装分别验收。

### W10 · 受阻文件的完整巡检遗漏同键 final 对象

- **契约与位置**：EPR-06 文件与数据库状态不一致、EPR-07 启动分级校验；`files.py:236–297`。
- **复验**：已开放其他 Recovery 的 `staged_verified` 记录同时有正确的 staging 和未验证的同键 final。启动和 exhaustive 各 hash 1 份，孤立对象计数均为 0，只有原 Recovery。两份字节都保留，未推进状态或产生 CaptureFact。
- **修复验收方向**：巡检核对同一 intent 的 staging 与 final 共存条件，报告独立异常，保留两份文件和原 Recovery，继续禁止业务引用。

## 5. 安装、回归与静态验证

macOS 27.2.1 arm64、CPython 3.13.13、SQLite 3.51.2、pytest 8.4.2。从锁文件安装 12 个平台依赖，独立安装 Edge 包并用实际 `site-packages` 路径确认。CLI 实测包含无证明拒绝、正常/重复初始化、显式升级、巡检、回环 healthz/readyz/diagnostics。

**125 passed / 0 failed / 0 skipped / 0 warnings，14.19 秒**。原套件 79 个，其中 76 个参数化执行对应 T-01–T-46，另 3 个覆盖适配器/阶段边界。新增 REG 46 个，15 个 Finding 每项至少 1 个。另 5 条专项探针解释绿灯套件未覆盖的组合路径。

```sh
uv venv --no-project --python /path/to/python3.13 /tmp/m42-reverify-venv
uv pip install --python /tmp/m42-reverify-venv/bin/python -r requirements-dev.lock
uv pip install --python /tmp/m42-reverify-venv/bin/python --no-build-isolation --no-deps .
uv pip check --python /tmp/m42-reverify-venv/bin/python
/tmp/m42-reverify-venv/bin/python -m pytest -ra -o junit_family=xunit1 --junitxml=/tmp/m42-reverify.xml
```

OpenSpec Change strict、主规格 strict 6/6、归档 strict 7/7、任务及 JUnit 追溯、Markdown 相对链接/锚点、JSON、Python 编译、依赖一致性与 Git diff 检查通过。原 Apply、第一轮 Verify、Remediation、Tasks、M4.1 契约、六份 Cloud 主规格、Cloud 源码/迁移、OpenAPI 与 Cloud CI 配置均保持原版本。

## 6. 原始证据与未验证范围

证据目录为 `/private/tmp/swim-m42-reverify.HP57xr/evidence/`。专项探针在该目录，用固定实现的测试辅助函数并由独立 venv 导入已安装的包。仓库 Cloud CI 单独追踪，仅覆盖 M1–M3。

| 文件 | SHA-256 |
| --- | --- |
| `reverify.xml` | `93ddc01cd32dd80e11b6ae63de2b6aed3c3c7b85c71ec2859efc656059b34c42` |
| `pytest.log` | `5567cf37b648a3e24711722ea8e58ec8512ce2e12a1470aac4121c89682fb146` |
| `reverify_boundaries.py` | `8ef4877e167333d512356aceff36337c7e1f23bc6fef09f74de1c4132b7e4574` |
| `reverify-boundaries.log` | `cc5715709ed0c6e3ede077746b62017e08b3f47a02abe97d36d88857196dde55` |
| `strict.log` | `fd007fe81d17ccc20914cbe713cc0974e9de93ab27fdf81e3ae7b89ca74ec278` |
| `cli-smoke.log` | `ac9c46161c4a66875d3f574c313e458fabf7f3b485200060e51c9fc13063cb38` |
| `environment.log` | `9a08bdd7fbadbdf939c6a3bcee72a78176869fa31d2de50db842e10f43ba4382` |

Linux 实机为 **Not verified**，本机 Docker daemon 不可用。真实 Cloud 鉴权与双端联调、真实掉电、生产存储与现场 Worker 停止证明仍属后续阶段。当前五项均在 M4.2 隔离环境复现，第二轮 Verify 结论保留在 Draft PR，等待负责人决定后续处置。
