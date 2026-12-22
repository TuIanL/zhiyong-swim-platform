# Edge 本机媒体有界并发验收

## 验证范围与基线

Edge 实测提交为 `9fc0e32ab155d32f3812667f71bc90449852d562`，模块树 `f84a57b4ac67011f563c12e9f0f79b4f04ca30d4`，包含远端 `main@49d7ab30bdb468c526ba4c11223acc23fe3a81be`。验收环境为 Debian 13.8 amd64 QEMU 的 ext4，使用 Python 3.13.5、FFmpeg 7.1.6 和独立合成录像账本。干净检出后从对应 Edge 源码安装模块，并核对锁定依赖与 `pip check`。

目录、核验和回放共享两个媒体名额。超过媒体上限立即返回 `503 media_busy`，HTTP 处理线程达到总上限返回 `503 server_busy`。健康与就绪读取协调线程发布的状态快照，媒体名额不会被健康检查占用。控制台对两类繁忙响应统一提示稍后重试。 [ES-03 PR #22](https://github.com/TuIanL/zhiyong-swim-platform/pull/22)

协调线程负责 Runtime 生命周期。SQLite 在执行线程使用独立连接，WAL 和有限写入重试沿用现有账本机制。每个媒体请求在传输前完成校验，使用独立文件描述符和读取偏移，传输期间释放 SQLite 事务。停服时依次停止接收请求、关闭活动连接、回收请求线程，最后关闭 Runtime 及共享目录描述符。 [Edge 本机媒体并发与关闭顺序](../../services/edge-runtime/README.md#本机媒体并发与关闭顺序)

## 已完成验证

- 在 Debian 13.8 QEMU 的干净检出中执行 `python -m pytest -q -ra -p no:cacheprovider services/edge-runtime/tests`。已合入的提供方基线 201 项通过，并发候选 202 项通过，均无失败或跳过。 [ES-03 4.2 回归记录](https://github.com/TuIanL/zhiyong-swim-platform/blob/21b34629a54587c51184efde81791afb2af49a3c/openspec/changes/add-edge-venue-console/verification.md#任务-42-debian-回归与回退验收)
- 原生 Chromium 联测播放并拖动由 ES-02 实际录制的两段 RTSP MP4，退出后的健康、目录与内容请求均为 `401`。对应 FileRecord、CaptureFact、Outbox 和录像摘要核对一致。 [Debian Chromium 与账本证据](https://github.com/TuIanL/zhiyong-swim-platform/blob/21b34629a54587c51184efde81791afb2af49a3c/openspec/changes/add-edge-venue-console/verification.md#chromium-与账本复验)
- 控制台复验对照了实际 Edge：并发满时返回 `503 media_busy` 且健康保持就绪，释放名额后原会话重试返回 `200`。未初始化账本返回 `503 runtime_not_ready`。 [目录繁忙映射复验](https://github.com/TuIanL/zhiyong-swim-platform/blob/b9db5dbf2b3e3fef1967f5b3d529c9affdd0a36a/openspec/changes/add-edge-venue-console/verification.md#独立-verify-修复录像目录繁忙映射)

## 发布前独立复跑

从本地 Git bundle 干净检出同一 Edge 候选，从源码构建并安装到独立目录，确认测试导入该安装包。对原生 `edge_runtime.cli serve --local-media` 执行以下回归，合成 MP4 大小为 15 MiB。

```sh
python -m pytest -q -s -ra -p no:cacheprovider \
  services/edge-runtime/tests/test_media_playback.py \
  -k 'saturates_only_media or releases_stream'
openspec validate add-edge-local-media-playback --strict
openspec validate --specs --strict
```

| 验收项 | 实测结果 |
| --- | --- |
| 两路播放占满媒体名额 | 六次 `/healthz` 和 `/readyz` 均为 `200`，最慢 `0.010` 秒，满足 1 秒预算。 |
| 超过媒体上限 | 多出的请求在 `0.006` 秒返回 `503 media_busy`，目录请求也返回 `503`。 |
| 客户端断开 | `0.013` 秒后两个媒体描述符及对应请求线程均已回收，下一次 Range 可读取原文件。 |
| 服务关闭 | `0.327` 秒完成退出，监听端口关闭、进程销毁，原录像与账本仍可读取。 |

并发与资源释放用例 3 项通过，其余 3 项因本轮选择条件未运行。ES-04 变更及 9 项主规格 strict 校验通过。两个媒体槽位和线程关闭路径的实现与全量回归使用同一 Edge 模块树，发布提交附加这份验收记录。

## TG 评审整改复验

基于 `main@9cce1fd95b9c5e149f3e903c431c4ab179148346` 的整改候选 `174b7947321d80e3b3c9e8cde2e4d16ef8764d71`，Edge 树 `35f126caa97d8784732bcb11deedbfde5540f464`。协调线程在报告故障后维持 Runtime 的上下文，待 HTTP 请求结束再按异常退出，保留 `clean=0`。账本失效时立即停止 detached worker，已打开请求的数据库及文件描述符仍可安全回收。正常停服保留 `clean=1`。 [TG 评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/26#pullrequestreview-6455864619)

在既有 Debian 13.8 amd64 QEMU 台架的 ext4 中干净检出，Python 3.13.5、FFmpeg 7.1.6。从候选源码安装到独立目录并核对导入来源和 `pip check`。运行 `python -m pytest -q -s -ra -p no:cacheprovider`，覆盖 `test_media_playback.py`、`test_media_http.py`、`test_media_verification.py`，**26 项通过**。OpenSpec ES-04 变更及 9 项主规格 strict 通过，检出保持干净。

| 场景 | 实测 |
| --- | --- |
| 协调线程注入 SQLite `OperationalError`、`ValueError` 后 SIGTERM | 两种故障均先返回未就绪，再在停服后保持 `clean=0`。正常 SIGTERM 后为 `clean=1`。 |
| 活跃媒体请求期间注入 `db.invalid` | 在停服前观察到 detached worker 停止。活动流的媒体和账本 FD 在清理前可用，随后按原顺序释放。新目录请求返回 `503`，停服后 `clean=0`。 |
| 真实两路慢流占满媒体槽位 | 健康及就绪检查最慢 `0.009` 秒，超限 `0.008` 秒返回 `503 media_busy`，断开 `0.014` 秒释放请求线程和文件引用，停服 `0.327` 秒完成进程退出。 |

上述回归覆盖本次 Edge 变更。真实 Chromium 组合回放仍按评审约定在 #26 合入后从最新 `main` 复验。
