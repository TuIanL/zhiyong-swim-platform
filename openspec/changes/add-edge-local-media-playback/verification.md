# ES-04 实施与验证记录

## 任务 1.1 与 1.2

2026-12-11 15:20–15:26（北京时间），在 QEMU Debian 13.8 amd64 隔离环境验证。以 `main` 的 `bae4080f96d2a034445a344e3099b41732318157` 导出 Edge 模块，依次叠加本轮实现和测试文件。使用 Python 3.13.5、pytest 8.4.2、FFmpeg/ffprobe `7:7.1.6-0+deb13u1` 与 MediaMTX `v1.22.1`。

- 1.1 单独运行时 3 项通过。最终候选的目录与引用测试共 10 项通过，0 失败、0 跳过。覆盖历史录制意图、相同时间戳与含小数的时间戳分页、空页、不可见记录、16 MiB 边界、文件丢失或替换及验证读取过程中增长。
- 随后执行 ES-02 文件发布、重试、账本与恢复相关的已有回归，8 项通过，37 项因筛选未执行。

```sh
python -m pytest -q -ra -p no:cacheprovider --basetemp "$EDGE_MEDIA_TEST_TEMP" \
  services/edge-runtime/tests/test_media.py
python -m pytest -q -ra -p no:cacheprovider --basetemp "$EDGE_REFERENCE_TEST_TEMP" \
  services/edge-runtime/tests/test_recording.py services/edge-runtime/tests/test_reverification.py \
  -k 'verified_segment_is_available or revocation_after_file_publish or existing_file_intent or replay_rejects_conflicting_bytes or interrupted_publication or W10_audits'
```

在基线代码下运行既有 `record-publication-smoke`，为 RTSP 和 SRT 分别录制、发布两段合成 MP4。脚本导出的换行在 Debian 隔离副本中规范化为 LF 后运行。录制后用 ES-04 目录和有界引用重新打开同一数据目录中的 4 段录像，逐段将文件 ID、大小、SHA-256 和账本序号与 ES-02 发布记录比对。两份账本的 FileRecord、CaptureFact、Outbox 和 Assignment 记录在读取前后均一致，台架退出后端口已释放。

| 协议 | 序号 | 文件 ID | 大小（字节） | 读取 SHA-256 |
| --- | ---: | --- | ---: | --- |
| RTSP | 2 | 241b4fab-3ca1-4e79-89ed-bdfb0b9fbee8 | 2322567 | e44b3a2d8acbacf27eda02f95f5d305062710bab813737f7beb4acb32ce14033 |
| RTSP | 3 | 731fd731-d412-487a-9f81-a0d5a565c60b | 673626 | 3669ea0830cda8be5ad3d323f9ff1093778d131ac9b3c574f367ffa55e364481 |
| SRT | 2 | 4c9840a3-f66e-488f-bdc2-c8213abc900e | 2291426 | 1e73b8be949be56307689c6f24a276e6402be047151c548f8baafb30bdaca860 |
| SRT | 3 | ce2ace15-a7ef-4437-bd85-f38e44d9a632 | 938090 | 55811b93d05b4ad03d2f9a517e2dd1ac086f2b7955d7e2b40a99c74feaca4e0b |

本阶段核对目录及 FileStore 引用。按件时长核验与 HTTP 回放的验收对应任务 2.2、2.3 和 3.2。

## 任务 2.1

2026-12-11 15:41:52–15:43:59（北京时间），在 QEMU Debian 13.8 amd64、Python 3.13.5、pytest 8.4.2 上复验目录 HTTP 接入。使用同一 `main` 基线导出并叠加本轮工作树的 Edge 源码和测试。首轮测试在收集阶段发现公用夹具的子进程引导字符串有语法错误，修正后的完整复跑结果如下。

- 7 项目录 HTTP 用例和 10 项既有目录与读取用例全部通过。覆盖默认关闭、启用时凭据配置检查、缺失或错误凭据、重复授权头、合法查询与分页、非法参数、未知录像路径、Runtime 身份不匹配及原诊断接口。
- 6 项既有回环服务、就绪诊断与 Runtime 目录锁回归通过，72 项因筛选未执行。
- 用任务 1.1 和 1.2 的两份隔离合成录像账本实测。RTSP、SRT 各返回 2 条录像，未认证请求返回 `401`，认证后返回 `200`。逐段回对 `file_id`、`capture_id`、预期大小和 SHA-256，并确认服务正常退出。

```sh
python -m pytest -q -ra -p no:cacheprovider --basetemp "$EDGE_HTTP_TEST_TEMP" \
  services/edge-runtime/tests/test_media_http.py services/edge-runtime/tests/test_media.py
python -m pytest -q -ra -p no:cacheprovider --basetemp "$EDGE_HTTP_REGRESSION_TEMP" \
  services/edge-runtime/tests/test_recovery.py services/edge-runtime/tests/test_remediation.py \
  -k 'T20_offline_loopback or T23_single_runtime or T24_init_upgrade or T25_sigkill or REG_C2_marker'
```

本阶段通过本机目录返回账本记录的元数据。单段实际时长、摘要的 HTTP 核验及播放接口对应任务 2.2 和 2.3。

## 任务 2.2

2026-12-11 15:52:06–15:54:08（北京时间），在 QEMU Debian 13.8 amd64 上使用 `main` 基线导出和本轮工作树源码运行。Python 3.13.5，pytest 8.4.2，Debian FFprobe `7.1.6-0+deb13u1`。

| 场景 | HTTP 结果与校验 |
| --- | --- |
| 有效 MP4 | `200`，同一文件引用计算实际时长、大小和完整 SHA-256。 |
| 大小不符 | `409 file_size_mismatch`，保留对象并记录文件恢复阻断。 |
| 摘要不符 | `409 file_digest_mismatch`。同大小且已恢复原文件修改时间的故障样例也被完整哈希识别。 |
| 无效 MP4 | `409 invalid_recording_mp4`，保留对象，向客户端返回脱敏错误。 |
| 探测超时 | 通过私有测试进程触发 5 秒限时并验证子进程已回收，返回 `503 recording_probe_timeout`，原片继续可引用。 |

目录、文件引用和核验 HTTP 测试共 23 项通过。ES-02 发布幂等、撤销和恢复等相关回归 8 项通过，37 项因筛选未执行。故障用例核对了原始媒体、CaptureFact 与 Outbox 事件身份。

```sh
python -m pytest -q -ra -p no:cacheprovider --basetemp "$EDGE_VERIFY_TEST_TEMP" \
  services/edge-runtime/tests/test_media_verification.py services/edge-runtime/tests/test_media_http.py \
  services/edge-runtime/tests/test_media.py
python -m pytest -q -ra -p no:cacheprovider --basetemp "$EDGE_VERIFY_REGRESSION_TEMP" \
  services/edge-runtime/tests/test_recording.py services/edge-runtime/tests/test_reverification.py \
  -k 'verified_segment_is_available or revocation_after_file_publish or existing_file_intent or replay_rejects_conflicting_bytes or interrupted_publication or W10_audits'
```

用任务 1.1 和 1.2 的 ES-02 合成录像账本，沿目录返回的核验链接逐段发起认证请求。HTTP 实测时长和原片独立 FFprobe 一致，大小与原片文件大小一致，SHA-256 与独立重算值一致，并逐段匹配 ES-02 发布记录。

| 协议 | 文件 ID | 时长（秒） | 大小（字节） | HTTP 实测 SHA-256 |
| --- | --- | ---: | ---: | --- |
| SRT | 4c9840a3-f66e-488f-bdc2-c8213abc900e | 10 | 2291426 | 1e73b8be949be56307689c6f24a276e6402be047151c548f8baafb30bdaca860 |
| SRT | ce2ace15-a7ef-4437-bd85-f38e44d9a632 | 4 | 938090 | 55811b93d05b4ad03d2f9a517e2dd1ac086f2b7955d7e2b40a99c74feaca4e0b |
| RTSP | 241b4fab-3ca1-4e79-89ed-bdfb0b9fbee8 | 10 | 2322567 | e44b3a2d8acbacf27eda02f95f5d305062710bab813737f7beb4acb32ce14033 |
| RTSP | 731fd731-d412-487a-9f81-a0d5a565c60b | 2.84 | 673626 | 3669ea0830cda8be5ad3d323f9ff1093778d131ac9b3c574f367ffa55e364481 |

本阶段交付逐段核验接口，媒体流式回放的验收对应任务 2.3。

## 任务 2.3

2026-12-11 16:06:23–16:09:16（北京时间），在 QEMU Debian 13.8 amd64 使用 `main` 基线导出和本轮工作树源码实测。Python 3.13.5，pytest 8.4.2，Debian FFmpeg `7.1.6-0+deb13u1`。

- 28 项回放、核验、目录和文件引用测试全部通过。覆盖完整文件、闭区间、开放尾端、后缀、末字节、重复或多区间请求、全越界和摘要失败。
- 以 15 MiB 合成 MP4 保持请求处于发送中，在 `/proc` 核对服务持有媒体文件描述符。客户端断开后验证该描述符消失、`/readyz` 返回 `200`，并成功读取同一文件的尾部。传输中向服务发送 `SIGTERM`，验证服务正常退出、回环端口关闭、同一数据目录的 Runtime 锁可以重新取得。原片和采集、Outbox 记录均保留。
- 既有离线回环、就绪诊断、运行目录锁相关回归 4 项通过，28 项因筛选未执行。

```sh
python -m pytest -q -ra -p no:cacheprovider --basetemp "$EDGE_PLAYBACK_TEST_TEMP" \
  services/edge-runtime/tests/test_media_playback.py services/edge-runtime/tests/test_media_verification.py \
  services/edge-runtime/tests/test_media_http.py services/edge-runtime/tests/test_media.py
python -m pytest -q -ra -p no:cacheprovider --basetemp "$EDGE_PLAYBACK_REGRESSION_TEMP" \
  services/edge-runtime/tests/test_recovery.py \
  -k 'T20_offline_loopback or T23_single_runtime or T24_init_upgrade or T25_sigkill'
```

复用 ES-02 发布的 RTSP、SRT 各两段实录。逐段核对完整响应 `200` 的大小和 SHA-256、尾部 64 字节的 `206` 响应头和实际内容、起点等于文件大小时的 `416`，再使用 FFmpeg 直接解码已认证的本机 HTTP 地址。四段解码均以退出码 `0` 结束。

| 协议 | 文件 ID | 完整大小（字节） | 尾部 Content-Range |
| --- | --- | ---: | --- |
| RTSP | 731fd731-d412-487a-9f81-a0d5a565c60b | 673626 | bytes 673562-673625/673626 |
| RTSP | 241b4fab-3ca1-4e79-89ed-bdfb0b9fbee8 | 2322567 | bytes 2322503-2322566/2322567 |
| SRT | ce2ace15-a7ef-4437-bd85-f38e44d9a632 | 938090 | bytes 938026-938089/938090 |
| SRT | 4c9840a3-f66e-488f-bdc2-c8213abc900e | 2291426 | bytes 2291362-2291425/2291426 |

回放使用同一已校验描述符和 64 KiB 分块。响应发送总预算为 10 秒，单次写入等待上限为 5 秒。

## 任务 3.1

2026-12-11 16:23:14–16:26:11（北京时间），从 `main` 基线 `bae4080f96d2a034445a344e3099b41732318157` 加入当前 ES-04 工作树内容，在 QEMU Debian 13.8 amd64 生成独立验收提交 `2bcc2e5a642bbb987b85df71dfb1e28e2ca4d19d`，树为 `1a779eebd1bd3a80d4e2de24b21f0c752e86320e`。从该提交重新克隆并检出，运行前后均用 `git status --porcelain --untracked-files=all` 核对干净状态。使用 Python 3.13.5、Debian FFmpeg/ffprobe `7:7.1.6-0+deb13u1`、MediaMTX `v1.22.1`。按现有锁文件核对已安装依赖，并从该检出的归档离线安装 Edge 包。

用现有 ES-02 台架生成合成 RTSP 源，通过原录制 CLI 发布两段 MP4。录制进程回收、推流和转发停止后，以 `edge-runtime serve --local-media --port 0` 两次启动服务。两次均使用相同的隔离数据目录和身份绑定，第一次退出后再启动第二次，分别请求 `/readyz` 和认证目录接口 `GET /v1/local/recordings`。两次目录均返回两条记录，文件标识与目录字段完全一致。

```sh
bench=services/edge-runtime/tests/es02_bench/bench.sh
bash "$bench" check
bash "$bench" fixture "$EDGE_TASK31_DIR/source.mp4"
bash "$bench" serve &
bash "$bench" publish "$EDGE_TASK31_DIR/source.mp4" &
python services/edge-runtime/tests/es02_bench/publication_smoke.py \
  rtsp rtsp://127.0.0.1:18554/es02 "$EDGE_TASK31_DIR"
```

首轮全表比较遇到台架撤销后的 `training_task.finished` 追加事件。只读诊断确认两条 FileRecord、CaptureFact 与原有 Outbox 记录保持一致。复跑使用 ES-02 发布时的账本导出作对照，逐条复核录像对应的 `capture.recorded` 事件及其信封、摘要和序号。发布前置验证、两次目录查询与最终账本投影均一致。账本证据 SHA-256 为 `29b7cfedfc5b9826448f58c65641d1a7bc4d94042cc41e34f188260c38eb7a67`。

| 文件 ID | CaptureFact 标识 | Outbox 事件 ID | 序号 | 时长（秒） | 大小（字节） |
| --- | --- | --- | ---: | ---: | ---: |
| 7a6e7917-a61e-403f-b7c8-8589abb33aea | db6838fe-ee16-5312-b252-4d335560f93e | 9831ea18-ee52-4468-a124-ca17c2f89323 | 2 | 10 | 2325675 |
| 21fb2682-8898-4c9c-8005-1d4644e8ddf2 | 9106aba8-83d4-5829-93df-73aa2687a26e | ef4f5259-4a2b-4191-99f2-63402dedc7f2 | 3 | 2.56 | 574568 |

两段录像的目录预期大小和 SHA-256 均与 FileRecord 及 ES-02 发布事件一致。逐段 HTTP 内容和播放的集成验收对应任务 3.2。

## 任务 3.2

2026-12-11 16:31:35–16:32:51（北京时间），在 QEMU Debian 13.8 amd64 复用 3.1 的干净检出、已安装 Edge 包和原隔离数据目录。检出为 `2bcc2e5a642bbb987b85df71dfb1e28e2ca4d19d`，树为 `1a779eebd1bd3a80d4e2de24b21f0c752e86320e`，验收前后 Git 工作区均干净。使用 Python 3.13.5、Debian FFmpeg/ffprobe `7.1.6-0+deb13u1` 和 GNU coreutils 9.7。

从带认证的 `GET /v1/local/recordings` 读取 3.1 的两个文件 ID。逐段请求目录条目的 `/verification`，两段均返回 `200`，实际大小和摘要也分别等于接口返回的账本预期值、FileRecord 及 ES-02 发布记录。时长与 ES-02 发布记录一致。独立复核直接读取已发布对象。

```sh
ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$object"
wc -c -- "$object"
sha256sum -- "$object"
```

| 文件 ID | 时长（秒） | 大小（字节） | SHA-256 |
| --- | ---: | ---: | --- |
| 7a6e7917-a61e-403f-b7c8-8589abb33aea | 10.000000 | 2325675 | a103ac632add0c02f3544846bfe36361f7e3048f6137467fe04755bfd5c48e05 |
| 21fb2682-8898-4c9c-8005-1d4644e8ddf2 | 2.560000 | 574568 | 515242c1609097b0983ab5b40276fceebc136bd510b006be3215cbb563ef936f |

两段完整响应均为 `200`、`Content-Type: video/mp4`，正文长度等于 `Content-Length`，正文 SHA-256 等于对象摘要。两段媒体响应均声明 `Accept-Ranges: bytes`。对 `Range: bytes=16-47`，两段均返回 `206` 和 `Content-Length: 32`，这 32 字节与磁盘对象及完整响应的同一位置逐字节一致。对从文件末尾后一字节开始的区间，两段均返回 `416`、`Content-Type: application/json`、`Content-Length: 34` 和 `range_not_satisfiable`。以下序号对应 3.1 的 `capture.recorded` Outbox 事件。

| Outbox 序号 | `200` Content-Length | `206` Content-Range | `416` Content-Range | `206` 正文十六进制 | FFmpeg 退出码 / 视频帧数 |
| ---: | ---: | --- | --- | --- | --- |
| 2 | 2325675 | bytes 16-47/2325675 | bytes */2325675 | 69736f6d69736f32617663316d70343100000008667265650023751c6d646174 | 0 / 250 |
| 3 | 574568 | bytes 16-47/574568 | bytes */574568 | 69736f6d69736f32617663316d70343100000008667265650008bff96d646174 | 0 / 64 |

FFmpeg 携带临时认证头，直接从回环 HTTP 内容地址读取并解码视频流。使用 `-xerror -map 0:v:0 -nostats -progress pipe:1 -f null -` 记录退出码及末次帧数。

每种故障使用独立的临时账本和文件对象。丢失夹具将对象移离受管路径，阻断夹具预置 `file_unavailable` 恢复诊断，摘要故障夹具修改一个字节并保留原大小和 mtime。完整请求和后续区间请求均只返回 JSON 错误，发送的媒体字节均为 0。

| 故障 | 首次完整请求 | 后续 `Range: bytes=0-31` |
| --- | --- | --- |
| 文件丢失 | 404 not_found | 404 not_found |
| 恢复阻断 | 404 not_found | 404 not_found |
| SHA-256 不符 | 409 file_digest_mismatch | 404 not_found |

三个夹具均保留存储介质，故障后就绪检查仍返回 `200`。使用 SQLite 只读事务逐行比较验收前后的 FileRecord、CaptureFact 与 Outbox。原账本的 2 条 FileRecord、2 条 CaptureFact 和 4 条 Outbox 记录完全一致，其中两条 `capture.recorded` 保持原有事件 ID、序号和信封内容。三个夹具的对应账本记录也完全一致。原账本证据 SHA-256 为 `43b50b5187501bd2f6c5e447e69a7231c82543f29f9eff5dbe84048d6a90520d`。

## 任务 3.3

### 3.1 与 3.2 脱敏验收

| 任务 | 结论 |
| --- | --- |
| 3.1 目录与重启 | ES-02 通过合成 RTSP 源发布两段 MP4。停止录制后，ES-04 在同一个隔离账本中核对 FileRecord、CaptureFact 与 Outbox 的对应关系，两次启动返回相同的文件标识。 |
| 3.2 核验与播放 | 两段分别为 10.00 秒、2,325,675 字节和 2.56 秒、574,568 字节。HTTP 核验与 `ffprobe`、`wc -c`、`sha256sum` 独立复核一致，两段均通过 `200` 完整解码、`206` 区间逐字节比较和 `416` 越界拒绝。文件丢失、恢复阻断和摘要错误均拒绝回放，发送的媒体字节为 0。原有 2 条 FileRecord、2 条 CaptureFact 和 4 条 Outbox 记录逐行一致。 |

### Debian 13 全量回归与 OpenSpec 校验

北京时间 2026-12-12 01:19:40–01:21:19，在启用 WHPX 的 QEMU Debian 13.8 amd64 干净检出中执行。远端 `main` 基线为 `2d1dfa39e7dfd6bab004594a5ff767c2d27a6d8b`，实测提交为 `2b03678710406f78186abd641d8e0cc0df2c5784`，实测树为 `4e9bae43091bffe0fb83b883330ccdae8acfe42f`。其 Edge 产品源码树 `9713358cacdd8e237e6830f6898f99c4e694cea6` 与 3.1、3.2 的实测版本一致。核对锁定依赖，离线构建并安装实测提交的 Edge 包，运行前后均核对 Git 工作区干净。

工具版本为 Python 3.13.5、pytest 8.4.2、FFmpeg/ffprobe `7.1.6-0+deb13u1` 和 OpenSpec 2.1.1。Debian 上的 OpenSpec 二进制使用官方 Linux amd64 发布资产，已核对 SHA-256。 [OpenSpec 2.1.1 发布页](https://github.com/Fission-AI/OpenSpec/releases/tag/v2.1.1)

```sh
python -m pip check
python -m pytest -v -ra -p no:cacheprovider -o junit_family=xunit1 -o console_output_style=progress \
  --basetemp "$work/pytest-temp" --junitxml "$work/edge-junit.xml" services/edge-runtime/tests
openspec validate --changes --strict
openspec validate --specs --strict
```

早先的回归未完整跑完。JUnit 及定向复现确认，无效凭据的三个参数化用例均触及 6 秒的测试子进程超时。将这三个用例的等待上限调整至 30 秒后，从最新 `main` 基线重新运行全部用例。三个用例仍核对退出码 `1`、空标准输出和完整的脱敏错误。软件模拟台架的完整运行中有 195 项通过、3 项失败，失败均为既有锁用例的 `init` 子进程触及 5 秒或 8 秒的测试超时。最终在同一来宾启用 WHPX 并重新检出，保留这些锁用例的原有超时和断言。

最终 Edge 全量回归 198 项通过，0 失败、0 跳过、0 排除。OpenSpec 严格校验通过 2 个变更和 9 份主规格。

## 交付

验收证据已回链至面向 main 的独立 PR。 [PR #17](https://github.com/TuIanL/zhiyong-swim-platform/pull/17)

## 独立 Verify 修复复验

北京时间 2026-12-12 23:19:05–23:20:48，在启用 WHPX 的干净 QEMU Debian 13.8 amd64 检出复验 PR #17。基线 `main` 为 `671c1439c3bd3514bf8197d810cda44971b7a784`，实测提交为 `cfaa992dabd0a90b0d487d299fde5ee3cb499f7f`。使用 Python 3.13.5、pytest 8.4.2、Debian ffprobe `7.1.6-0+deb13u1` 和 OpenSpec 2.1.1。Edge 包从实测检出离线构建。

核验与回放在共用的有界 SHA-256 读取遇到磁盘 I/O 错误时，经既有恢复通道登记 `file_unavailable`。首个 HTTP 请求返回脱敏 `503 recordings_unavailable`，后续核验与区间读取均返回 `404`，目录排除已阻断录像。测试对两个入口分别注入 `EIO`，核对录像字节、CaptureFact、Outbox 事件标识、序号和摘要保持一致，并确认服务仍就绪。

同一批新增用例对照修复前代码，在跟进请求应返回 `404` 的断言处出现 2 个预期失败。修复后的 Edge 全量回归 200 项通过，0 失败、0 跳过、0 排除。OpenSpec strict 校验通过 3 个变更和 9 份主规格。

```sh
python -m pytest -q -ra -p no:cacheprovider -o junit_family=xunit1 \
  --basetemp "$work/pytest-temp" --junitxml "$work/edge-junit.xml" services/edge-runtime/tests
openspec validate --changes --strict
openspec validate --specs --strict
```
