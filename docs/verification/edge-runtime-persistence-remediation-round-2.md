# M4.2 Edge Runtime Persistence · 第二轮 Verify 定向修复

## 1. 结论与基线

本轮针对 W2、W4、W5、W8、W10 的定向修复和实现回归已完成。五项状态均为 **Remediated — Awaiting Re-Verify**。独立复验、Finding 关闭和 Archive 准入由负责人另行决定。 [PR #9](https://github.com/TuIanL/zhiyong-swim-platform/pull/9) · [第二轮 Verify 证据](../../openspec/changes/archive/2026-12-08-add-edge-runtime-persistence/verification-round-2.md)

| 对象 | SHA |
| --- | --- |
| 执行时远端 main / PR base | `fa985a33926cf166b121e8b748c2b54ab7bd7e65` |
| 上轮独立复验实测实现 | `0774a40e313e0a3a4331f9391ecbee3619caa234` |
| 本轮起点 / 第二轮独立 Verify 报告 | `57660b17ce856d9e4a28fce0ee74657d9421c410` |
| 本轮干净检出实际测试实现 | `2ca9d274813ac3af497f9604747fbb76bc908b27` |
| 本轮实测实现 tree | `94ddd48216d56e1e94b39acd76db3475c8708c5b` |

在新 clone 中实施。GitHub 实现树与本地提交树逐项一致。再次从 GitHub 取回实现 SHA，使用独立检出和虚拟环境安装及运行。修复和回归用例在实现提交中，报告单独提交。

## 2. 逐项回归

| Finding 与契约 | 修复前 | 修复与实测断言 |
| --- | --- | --- |
| W2 · EPR-02/03/04/07，固定命令水位与双向对账 | 同一 head 的旧快照在合法 ACK 之后到达，被判为回退并写入全局阻断。 | Reconcile 发出前读取持久节点水位基准。响应若满足发出时的已知下限、仅落后于随后发生的本地提交，按迟到快照处理，保留已知水位和健康分配。若低于发出时已知的水位，继续诊断及阻断。两种顺序用真实并发屏障验证。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) |
| W4 · EPR-08/09，R7 同 Node 换代与 401 | 持久状态仅按等值拒绝最近一次 401 的代次，重启可再次使用更早代次。 | 使用现有的 `sync_auth` 持久代次字段。低于已确认代次、或不高于已拒代次的绑定保持不可用；请求、在途响应及接单门槛使用同一判断。同 Node 的更高代次对账后可继续派送原信封，普通 401 保持 Hold 为空。回归覆盖两代 401、重启、跳代轮换和已确认代次以下的重新加载。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) |
| W5 · EPR-02/05/07，P06/P07 | 格式错误或越位的 HTTP 200 ACK 可删除当前轮次，普通调度器持续发起新请求。 | 无效响应按同一 ACK 流累计失败与退避。合法、关联且满足水位约束的响应才能结束这一轮。回归验证四次上限、持久冷却、重启、失败探测延续冷却和成功探测确认。原 T-32 与 REG-W1 保留水位断言，并按退避时点继续实际请求。 [Runtime](../../services/edge-runtime/src/edge_runtime/runtime.py) |
| W8 · EPR-01/07，升级切换与 RuntimeIdentity | activated manifest 仅核对目标 revision。另一安装实例的同 Node 账本可在重启时被接受。 | 从现有 manifest 所指向、摘要及源 revision 均匹配的只读升级快照取得安装身份，并与活动账本比较。候选切换前也对照来源身份。同安装正常写入后仍可重启；异安装、快照缺失和快照损坏均拒绝就绪，保留账本、快照及 manifest。 [SQLite 持久化](../../services/edge-runtime/src/edge_runtime/db.py) |
| W10 · EPR-06/07，发布冲突与启动巡检 | 同键 staging 和 final 共存且已有 Recovery 时只核验一个副本。 | 对同键暂存和最终对象逐个核验，记录发布冲突与对象各自的异常。既有 Recovery 和两份文件保留，巡检不推进 FileRecord 或产生新事实。测试覆盖仅 final 损坏和两个对象均有异常。 [文件存储](../../services/edge-runtime/src/edge_runtime/files.py) |

11 个合同回归在修复前的固定包上首先执行。9 个负例失败，2 个对照通过。修复后用完全相同的 11 个用例复跑成功。回归文件和 JUnit 中逐项保留试验名与参数。 [五项合同回归](../../services/edge-runtime/tests/test_reverification.py) · [签认 P06/P07](../architecture/cloud-edge-sync-v1.md#timing-register) · [行为规格](../../openspec/changes/archive/2026-12-08-add-edge-runtime-persistence/specs/edge-runtime-persistence/spec.md)

## 3. W8 兼容边界

沿用已批准的升级快照保留和显式恢复流程。证明来自已有 manifest 字段和已保留升级快照，无新增数据库迁移或 manifest 格式。活动库仍按 SQLite 规则正常写入。整文件候选摘要仅用于识别 prepared 切换，activated 后按快照证明核对稳定的 RuntimeIdentity。快照缺失或摘要无法复核时保留文件，报告不能就绪。生产数据容量及快照保留期限沿用既有待定事项。 [批准的升级设计](../../openspec/changes/archive/2026-12-08-add-edge-runtime-persistence/design.md)

## 4. 实际回归与静态验证

macOS 27.2.1 arm64、CPython 3.13.13、SQLite 3.51.2、pytest 8.4.2。使用锁文件安装平台依赖，独立非 editable 安装 Edge 包，确认 `site-packages` 加载路径。所有测试使用合成任务、MockCloudAdapter、隔离临时卷及回环 HTTP。

**136 passed / 0 failed / 0 skipped / 0 warnings，15.20 秒**。原 T-01–T-46、第一轮 46 个 Finding 回归及本轮 11 个合同回归全部实际执行。CLI 冒烟覆盖 init、重复 init、无证明拒绝、显式升级、完整巡检和三个回环诊断端点。

```sh
uv venv --no-project --python /path/to/python3.13 /tmp/m42-fix-venv
uv pip install --python /tmp/m42-fix-venv/bin/python -r requirements-dev.lock
uv pip install --python /tmp/m42-fix-venv/bin/python --no-build-isolation --no-deps .
uv pip check --python /tmp/m42-fix-venv/bin/python
/tmp/m42-fix-venv/bin/python -m pytest -ra -o junit_family=xunit1 --junitxml=/tmp/m42-fix.xml
```

OpenSpec Change strict、主规格 6/6、归档 7/7 通过，保留 9 EPR、54 个 Scenario、40/40 原 Tasks 及所有原 T 编号。相对链接、锚点、JSON、Python 编译、依赖与 `git diff --check` 通过。Cloud、M4.1、既有迁移、CI 配置、已批准规格及历史报告经 Git 核对保持已批准版本。仓库 Cloud CI 单独追踪，覆盖 M1–M3。

## 5. 证据与未验证范围

原始证据目录为 `/private/tmp/swim-m42-remediation2.uBUANu/evidence/`。

| 文件 | SHA-256 |
| --- | --- |
| `pytest.xml` | `6d755e5ec31d1faa2efbc7eb58060e0bb89c59c70266de8da374c2dbab24b807` |
| `pytest.log` | `d00628c736cf83b96b26a92f7329e7ebb9d8d684acfee40f788a73f60ad5d58e` |
| `before.log` | `678ceaa32ab8bcae803e7757bd077d28eb95291bfc244dd626e9d172843b0258` |
| `strict.log` | `c88742828eb9abc408fdf4adfdb1a91647376a068dcdbcee8e1686e03159d26f` |
| `cli-smoke.log` | `2aeab54e0de66006414c6bc24054aec8bd94ca973962a28920798f9dc81f7dee` |
| `environment.log` | `62a29adbed35bfb69e9cf0bd416a18b6ced443aa4aca8ca5046ebcb1dc7787d4` |
| `static.log` | `c0616669a18a070a09179b790913be7be5e85a7a28e7456e0c8469b3c78712fe` |

Linux 实测为 **Not verified**。本机 Docker daemon 不可用。真实场馆文件系统、物理掉电/盘满、真实 Cloud/生产授权和现场 Worker 停止证明由后续阶段验收。五项状态停在 **Remediated — Awaiting Re-Verify**，PR 保持 Open / Draft / 未合并。
