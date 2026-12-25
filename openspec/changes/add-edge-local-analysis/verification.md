# ES-05 本地验证

## 候选与环境

- 基线 `12855565ed563eecce6607d9824e7c5b38aea00f`。从该提交导出 Edge 模块并叠加本地候选代码和测试。
- 复用已有 QEMU Debian 13.8 amd64、ext4 和 Python 3.13.5。`python -m pip check` 通过。用例各自使用隔离临时账本。
- 最终候选叠加归档 SHA-256 为 `de821800609cedd27b216730c2655755853a7725264d11b679956f6fcd3ac437`。本地运行产物位于 `var/es05-lifecycle-final/`。

## 已完成验证

`openspec validate --all --strict` 通过 16 项。既有 Cloud 同步 Change 的 `cloud-media-sync-request` 仍有 delta 归档提示，OpenSpec 当前校验退出码为 0。

在 Edge 模块根执行 `python -m pytest -q -ra -p no:cacheprovider --basetemp "$work/pytest-es05" -o junit_family=xunit1 --junitxml "$work/es05-junit.xml" tests/test_local_analysis.py`，14 项通过。

- 旧账本显式升级、已接单派工保留、绑定幂等、防止重复认领，以及现有 Assignment / Outbox 行为边界。
- 同次重启恢复、持久检查点缺失与在途批次缺证据时挂起、Worker 篡改绑定被拒、同一运行可重放结果文件。
- 真实 SIGTERM 后 Mock 子进程退出码 20 与匹配停止记录、错误退出码拒绝、取消前已落账成功保留，以及取消门先落账时仅保留迟到结果文件。
- 脱敏失败收取、显式重试、一对一身份历史与独立结果目录。

在同一候选上执行 `python -m pytest -q -ra -p no:cacheprovider --basetemp "$work/pytest-edge" -o junit_family=xunit1 --junitxml "$work/edge-junit.xml" tests`，227 项通过、0 失败、0 跳过，耗时 537.37 秒。专项与全量 JUnit XML、归档和命令脚本保存在本地运行目录。

## 交付边界

证据覆盖 `MOCK(AG-M04)` 场馆本地切片。真实引擎接入、Cloud 接纳、跨端终态冲突和 1.4b 验收各自需要后续证据。
