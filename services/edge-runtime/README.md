# Edge Runtime · M4.2 隔离持久化

独立 Python 包与 SQLite 文件账本。场馆 Runtime 的 Cloud 通信使用确定性 Mock 适配器。隔离服务只绑定回环地址，使用合成输入和独立测试目录。

## 从干净检出验证

在本目录用 Python 3.11 或更新版本建立单独环境。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.lock
python -m pip install --no-build-isolation --no-deps .
export EDGE_PROFILE=isolated
export EDGE_DATA_DIR="$(mktemp -d)"
export EDGE_TENANT_ID=00000000-0000-4000-8000-000000000001
export EDGE_SITE_ID=00000000-0000-4000-8000-000000000002
export EDGE_NODE_ID=00000000-0000-4000-8000-000000000003
edge-runtime init
edge-runtime init
edge-runtime serve --port 8765
```

在同一机器的另一个终端请求 `http://127.0.0.1:8765/healthz`、`/readyz` 和 `/diagnostics`。本地就绪与云同步暂停可同时成立。使用 `Ctrl+C` 释放运行锁。停止服务后可运行 `edge-runtime verify-files` 进行完整摘要巡检，或运行 `edge-runtime upgrade` 显式校验和升级已有账本。

```sh
python -m pytest -q -o junit_family=xunit1 --junitxml=/tmp/m42-junit.xml
```

测试在临时目录初始化独立账本。HTTP 和进程锁用例需要本机回环权限。测试函数名中的 T 编号对应 [验收矩阵](../../openspec/changes/add-edge-runtime-persistence/tasks.md#隔离测试编号)。额外用例覆盖隔离时序和媒体边界。

## 账本与恢复

- 数据根目录由当前用户独占，初始化、升级、启动持同一 OS 锁。SQLite 使用独立 schema、WAL、FULL 同步和外键。相同 Tenant/Site/Node 可继续使用原目录，凭据轮换不改变绑定。身份不匹配时使用正确配置恢复，保留原数据目录。
- 启动只核对 schema 和已持久状态。先看 readiness 和脱敏诊断，再在停止服务且持有锁时处理文件或数据库问题。升级通过 SQLite Backup API 保存一致快照，验证候选库后执行同卷原子切换。若切换前退出且 manifest 已准备，可用 `edge-runtime upgrade --retry-prepared` 在验证原库摘要后重新准备候选，原快照及前次记录保留。未知或不匹配的库交由操作者核对，禁止用空库覆盖。
- 命令页通过页尾和连续序号预检后，Inbox、效果和 Cursor 对每条命令原子提交。ACK 取本地连续 Cursor。超过固定水位的响应、错配作用域、非法信封、版本和序号都不能产生业务效果。Reconcile 的投影 revision 与已应用命令版本独立。
- 已接单事实、CaptureFact 或执行终态与原始 Outbox 同事务写入。每 Assignment 独立顺序和重试预算，只有匹配收据才能确认。普通断网或凭据失效暂停同步，已接单的确定性执行按本地检查点继续。Node SafetyHold 的每项原因分别持久记录，取消的终态须由同一执行身份的安全停止结果证明。
- Edge 通过唯一文件 ID 派生受控相对路径。暂存校验后同卷 no-replace rename，依次提交 `published` 和 `available`。后者与原采集事实、事件和分配序号同事务。未到 `available` 或仍有未解决文件问题时禁止业务引用。正常历史文件可按元数据快速核验，异常关闭、变化文件和未完成阶段使用完整 SHA-256。发现孤立文件、缺失、损坏或不确定归属时保留原证据，并用诊断检查恢复原因。
- 隔离 Python 接口可使用 `Runtime.release_hold(hold_id, actor, justification, verified=True)` 审计解除一项已验证原因。恢复记录通过 `Runtime.resolve(recovery_id, actor, justification, check)` 处理，`check` 由测试操作者提供独立验证，账本连续性在提交前复核。超时或仍有其他原因时保持阻断。诊断 HTTP 保持只读。

Cloud 侧分页、正式投影和回执由 M4.3 实现，真实双端通信与 M3 审批上传链路由 M4.4 验收。生产用数据库、存储卷与备份保留、凭据管理、诊断配置及停用通知需要独立评审。

参考 [M4.1 契约](../../docs/contracts/cloud-edge-sync-v1.md) 和 [场馆 Profile](../../deploy/venue/README.md)。
