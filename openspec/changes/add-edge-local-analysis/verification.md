# ES-05 本地验证

## 初次送审候选

### 候选与环境

- 基线 `12855565ed563eecce6607d9824e7c5b38aea00f`。从该提交导出 Edge 模块并叠加本地候选代码和测试。
- 复用已有 QEMU Debian 13.8 amd64、ext4 和 Python 3.13.5。`python -m pip check` 通过。用例各自使用隔离临时账本。
- 最终候选叠加归档 SHA-256 为 `de821800609cedd27b216730c2655755853a7725264d11b679956f6fcd3ac437`。本地运行产物位于 `var/es05-lifecycle-final/`。

### 已完成验证

`openspec validate --all --strict` 通过 16 项。既有 Cloud 同步 Change 的 `cloud-media-sync-request` 仍有 delta 归档提示，OpenSpec 当前校验退出码为 0。

在 Edge 模块根执行 `python -m pytest -q -ra -p no:cacheprovider --basetemp "$work/pytest-es05" -o junit_family=xunit1 --junitxml "$work/es05-junit.xml" tests/test_local_analysis.py`，14 项通过。

- 旧账本显式升级、已接单派工保留、绑定幂等、防止重复认领，以及现有 Assignment / Outbox 行为边界。
- 同次重启恢复、持久检查点缺失与在途批次缺证据时挂起、Worker 篡改绑定被拒、同一运行可重放结果文件。
- 真实 SIGTERM 后 Mock 子进程退出码 20 与匹配停止记录、错误退出码拒绝、取消前已落账成功保留，以及取消门先落账时仅保留迟到结果文件。
- 脱敏失败收取、显式重试、一对一身份历史与独立结果目录。

在同一候选上执行 `python -m pytest -q -ra -p no:cacheprovider --basetemp "$work/pytest-edge" -o junit_family=xunit1 --junitxml "$work/edge-junit.xml" tests`，227 项通过、0 失败、0 跳过，耗时 537.37 秒。专项与全量 JUnit XML、归档和命令脚本保存在本地运行目录。

## PR #31 整改验证

- PR 原 HEAD `e4faff9592a4e4113f3386f60a5225461311adfe`。在新 `main@9daa8502129dd1baed6641a936d477a7461caf9e` 导出树上叠加本地候选。原基线与新基线的 Edge 模块树均为 `35f126caa97d8784732bcb11deedbfde5540f464`。本地分支保持原 PR HEAD。[评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/31#pullrequestreview-6511937416)
- 最终候选叠加归档 SHA-256 为 `a3d2fe23d285c9e28aab926c7831aa8e2d82669ea87c65fb74741831c4c60b61`，运行目录为本工作树 `var/es05-review-31/`。
- 复用原 Debian 13.8 amd64 QEMU 和现有 Python 3.13.5 虚拟环境。来宾目录为 `/home/debian/es05-review31.AKdn9Ho4`，文件系统为 ext4。HTTP 用例使用系统分配的端口。`python -m pip check` 通过。
- 在新 `main` 叠加整改后的 OpenSpec 上运行 `openspec validate --all --strict`，16 项通过。现有 `cloud-media-sync-request` delta 仍有归档提示。
- 执行 `python -m pytest -q -ra -p no:cacheprovider --basetemp "$work/pytest-es05" -o junit_family=xunit1 --junitxml "$work/es05-junit.xml" tests/test_local_analysis.py`，23 项通过，耗时 121.78 秒。专项通过 `Runtime.work_once()`、录像认领和分析取消入口验证任务独立登记、两侧取消隔离、临时 hold 后的证据重放及同次恢复、未启动与批次间取消、活动进程停止证明和缺证据诊断。
- 对同一组合候选执行 `python -m pytest -q -ra -p no:cacheprovider --basetemp "$work/pytest-edge" -o junit_family=xunit1 --junitxml "$work/edge-junit.xml" tests`，236 项通过、0 失败、0 跳过，耗时 574.68 秒。日志、两份 JUnit XML 和台架命令脚本保存在 `var/es05-review-31/`。

## 交付边界

证据覆盖 `MOCK(AG-M04)` 场馆本地切片。真实引擎接入、Cloud 接纳、跨端终态冲突和 1.4b 验收各自需要后续证据。

## 同步新 main 的本地复验

- 基线 `8ca85e0682bdd9c77b4e1e800b388c4bb7de4e4b`，Edge 模块基线树仍为 `35f126caa97d8784732bcb11deedbfde5540f464`。在独立副本应用原 PR 及 10 处未暂存整改的组合补丁。9 个代码和测试文件与上一轮台架候选在行尾归一后逐文件一致。该副本另外更新本设计的 #28 和 #33 合入状态及本验证记录。
- 已合入的 #28 保留 Cloud `attempt=1`、四种启动拒绝原因以及未启动 `cancel-ack`、已启动 `run_finished(cancelled)` 的分界。离线重试属于本地 Mock。#33 是 Edge 待上传录像的独立只读查询。[Cloud 分析任务](https://github.com/TuIanL/zhiyong-swim-platform/pull/28) · [录像查询](https://github.com/TuIanL/zhiyong-swim-platform/pull/33)
- 在 `Zhiyong-WSL2` Debian 13.8、ext4、Python 3.13.5 的独立临时目录以 `nice -n 10` 串行执行 `pytest`。范围为 `tests/test_local_analysis.py`、`test_T03_upgrade_and_unknown` 和 `test_REVERIFY_W8_upgraded_ledger_requires_its_manifest`。25 项通过，0 失败、0 跳过，18.38 秒。覆盖三项整改、`edge_0001` 至 `edge_0003` 到候选 `edge_0004` 的迁移与清单约束。此前 `/tmp` 快检位于 tmpfs，另有 25 项通过，迁移结论以 ext4 记录为准。
- 新基线上 `openspec validate --all --strict` 18 项通过。现有 `cloud-media-sync-request` delta 仍有归档提示。Edge 全量沿用 Dot 在 WSL2 对相同 Edge 源码树取得的 236 项通过记录。本轮为避免和 ES-03 争用资源，范围限于专项和迁移用例。运行日志和 JUnit 位于原工作树 `var/es05-sync-8ca85e0/`。
