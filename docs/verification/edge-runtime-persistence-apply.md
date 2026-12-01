# M4.2 Edge Runtime Persistence Apply 验收报告

## 提交与环境

| 项目 | 实际取证 |
| --- | --- |
| Change | `add-edge-runtime-persistence` |
| 分支 | `docs/m4-2-edge-runtime-persistence` |
| 审查时 main / PR base | `fa985a33926cf166b121e8b748c2b54ab7bd7e65` |
| Apply 起点 | `4dc3ec368578174edfd048f7ca94a54906ebc2bc` |
| 运行验收 checkout SHA | `1eeb049c800d8e4ba04626c652455137561aa5c8` |
| 实现文件树 | `bc92b2fd37d2bad7d12da76b169a9b7ed5f17aad` |
| 隔离环境 | macOS arm64、CPython 3.13.13、SQLite 3.51.2，独立锁文件与非 editable 包安装 |
| 模拟边界 | 临时 SQLite/WAL 和本地文件卷、MockCloudAdapter、FakeClock/FakeNetwork、确定性 Worker、127.0.0.1 |
| PR | [#9](https://github.com/TuIanL/zhiyong-swim-platform/pull/9)，Draft，未合并 |

使用干净 checkout 从锁文件安装依赖后，以 `uv pip install --offline --no-build-isolation --no-deps .` 安装 Edge 包。通过 `edge-runtime init` 两次、`edge-runtime upgrade`、`edge-runtime verify-files` 和测试中的 `serve` 回环访问确认入口。业务数据为临时目录中的合成输入。

## 结果

`python -m pytest -q -o junit_family=xunit1 --junitxml=/tmp/m42-acceptance.xml`

实际通过 **79 个用例，0 失败、0 跳过**。T-01–T-46 均已执行。额外 3 个用例覆盖 P01/P02、P04/P07/P08/P09 和 M4.4 媒体边界。命令与文件崩溃用例使用独立子进程和原持久目录重启。SQLite 写入竞争用独立连接验证，文件错误及磁盘空间错误通过定向故障注入复现。

| 验收编号 | 通过子用例数 |
| --- | ---: |
| T-01 | 1 |
| T-02 | 1 |
| T-03 | 1 |
| T-04 | 1 |
| T-05 | 1 |
| T-06 | 1 |
| T-07 | 1 |
| T-08 | 1 |
| T-09 | 1 |
| T-10 | 1 |
| T-11 | 1 |
| T-12 | 1 |
| T-13 | 2 |
| T-14 | 1 |
| T-15 | 1 |
| T-16 | 1 |
| T-17 | 1 |
| T-18 | 1 |
| T-19 | 1 |
| T-20 | 1 |
| T-21 | 1 |
| T-22 | 3 |
| T-23 | 1 |
| T-24 | 1 |
| T-25 | 1 |
| T-26 | 2 |
| T-27 | 2 |
| T-28 | 3 |
| T-29 | 8 |
| T-30 | 1 |
| T-31 | 1 |
| T-32 | 1 |
| T-33 | 1 |
| T-34 | 1 |
| T-35 | 2 |
| T-36 | 1 |
| T-37 | 4 |
| T-38 | 1 |
| T-39 | 5 |
| T-40 | 2 |
| T-41 | 4 |
| T-42 | 2 |
| T-43 | 1 |
| T-44 | 1 |
| T-45 | 1 |
| T-46 | 4 |

T-43 的合成卷包含 2 条文件记录、52 字节和 1 个孤立文件。快速扫描核验 1 条历史记录，扫描总耗时 3.26 ms，DB 查询 0.41 ms，未完成项恢复 2.00 ms，全量摘要巡检 0.14 ms，就绪 5.61 ms。该样本用于区分扫描路径和验证恢复行为。

原始 JUnit 证据的 SHA-256 为 `eb7d9a789da8eb31566e500f2d6e68959e9c3a27f844c59e768cb8964f774254`。

## 静态和阶段边界

- Change strict 通过，主规格 strict 6/6，归档 strict 7/7。
- `git diff --check` 通过。Diff 范围核对了 Cloud 模块、Cloud 六份主规格、OpenAPI、M4.1 契约、Cloud 迁移、根依赖及 CI 工作流。
- Cloud 既有 CI 属于 Cloud/M1–M3 回归。Edge 验收依据本报告给出的隔离运行结果。
- 文件系统实测覆盖当前 macOS 本机卷与 no-replace rename。Linux 实机、断电、生产挂载及容量/保留策略留待目标环境验收。M4.3 Cloud 同步服务和 M4.4 双端及 M3 媒体联调分别取证。
- 本次提交等待负责人评审，PR 保持 Draft。
