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
export EDGE_ISOLATED_BINDING_REGISTRY="$(mktemp -d)/bindings.sqlite3"
python - <<'FIXTURE'
import os
from edge_runtime.binding import IsolatedBindingRegistry

scope = tuple(os.environ["EDGE_" + k] for k in ("TENANT_ID", "SITE_ID", "NODE_ID"))
IsolatedBindingRegistry(os.environ["EDGE_ISOLATED_BINDING_REGISTRY"]).register_fixture(scope)
FIXTURE
edge-runtime init
edge-runtime init
edge-runtime serve --port 8765
```

在同一机器的另一个终端请求 `http://127.0.0.1:8765/healthz`、`/readyz` 和 `/diagnostics`。本地就绪与云同步暂停可同时成立。使用 `Ctrl+C` 释放运行锁。停止服务后可运行 `edge-runtime verify-files` 进行完整摘要巡检，或运行 `edge-runtime upgrade` 显式校验和升级已有账本。

```sh
python -m pytest -q -o junit_family=xunit1 --junitxml=/tmp/m42-junit.xml
```

以上注册表由隔离测试操作者在数据根之外发放一次性新绑定。注册表必须与账本一起纳入隔离环境管理。已登记节点丢失账本时恢复原账本，原证明不能重用。样例权限边界为受信任的本机账户和文件系统，真实 Cloud 注册证明留给后续跨系统验收。

测试在临时目录初始化独立账本。HTTP 和进程锁用例需要本机回环权限。测试函数名中的 T 编号对应 [验收矩阵](../../openspec/changes/archive/2026-12-08-add-edge-runtime-persistence/tasks.md#隔离测试编号)。额外用例覆盖隔离时序和媒体边界。

## M4.4 本机 Cloud 控制同步

`edge-runtime sync-local-cloud` 在隔离台架执行一轮控制同步。先通过 Cloud 的正式管理入口签发专用测试节点凭据，并为这个新节点初始化独立 Edge 账本。配置 `EDGE_PROFILE=isolated`、`EDGE_DATA_DIR` 和与账本一致的 `EDGE_TENANT_ID`、`EDGE_SITE_ID`、`EDGE_NODE_ID`。

从进程环境提供 `EDGE_CLOUD_ORIGIN`（形如 `https://127.0.0.1:<port>`）、`EDGE_CLOUD_CA_FILE`（测试 CA 文件）、`EDGE_CLOUD_TOKEN` 和该凭据的 `EDGE_CLOUD_CREDENTIAL_GENERATION`。测试 Cloud 的证书须包含 `127.0.0.1` 的 IP SAN。凭据留在环境中。Edge 先用现有 heartbeat 核对节点 ID，再调用 v1 的命令、ACK、事件和对账接口。退出前报告本地已应用的命令水位、是否追平和待发事件数。事件确认仍以精确回执写入账本为准。

台架需要让单轮命令独占测试账本。使用同一组环境变量运行 `edge-runtime serve --local-cloud-sync --port 0`，可在本机服务中启用常驻同步。未传 `--local-cloud-sync` 时仍用离线 Mock。

常驻同步在独立线程处理，沿用账本里的重试和对账规则。传输中断后先把当前绑定标为已断开，重新核对节点，再从已持久游标拉取命令。关闭时先停止新增同步请求，等待同步线程及 HTTP 请求退出后才释放账本。测试凭据由受控重启更换。已触发 `401` 的凭据按现有代次门槛保持暂停，等待认证恢复流程确认。

本入口只处理控制同步。MP4 导入、媒体上传及远端部署分别验收。 [云边同步契约](../../docs/contracts/cloud-edge-sync-v1.md)

### 三步试点串行流程

在同一隔离账本用常驻同步取得 Cloud 分配，进入已有接单和运行流程。停止占用账本的进程后，用下文的 `import-mp4` 导入已拼接成品并保留 `capture_id`。重新运行常驻同步，由 Cloud 接纳同一条采集。Cloud 侧有权用户发出媒体同步请求后，停止占用账本的进程，再执行 `upload-local-cloud`。三个入口沿用现有进程锁。每次按该顺序切换时使用同一节点和数据目录。

## #33 本机按需上传续传

`edge-runtime upload-local-cloud` 处理本机隔离台架中最早的一条待上传请求。先在 Cloud 接纳对应节点的采集，再由有权用户为同一训练课、节点、设备和采集发起媒体同步请求。Edge 用已绑定的隔离账本及短期节点凭据按件匹配，并在上传前核对原件大小和 SHA-256。

操作者配置 `EDGE_PROFILE=isolated`、账本目录和绑定三元组，再从进程环境提供 `EDGE_CLOUD_ORIGIN`（`https://127.0.0.1:<port>`）、`EDGE_CLOUD_CA_FILE`、`EDGE_CLOUD_TOKEN`、`EDGE_CLOUD_CREDENTIAL_GENERATION` 和 `EDGE_STORAGE_ORIGIN`（`http://127.0.0.1:<port>`）。Cloud 须配置隔离存储及媒体 worker。节点凭据只发给 Cloud，分片 PUT 只访问显式配置的对象存储回环地址。

命令默认运行一轮，返回准备中或完成中时可在 worker 处理后重跑。显式使用 `--watch` 时每 30 秒轮询，瞬态失败退避并遵守 `Retry-After`。每轮期间需要独占账本，轮询间隔不持有账本。重启沿用 Cloud 的上传会话、已确认分片和固定幂等键。分片为 16 MiB，对象受 Cloud 当前 2 GiB 协议上限约束，原件继续留在本地。 [按需上传契约](../../docs/contracts/cloud-capture-media.md)

## ES-04 本机录像目录

录像目录默认关闭。先结束使用同一数据目录的录制进程，再以原有隔离配置、原数据目录和原 Tenant/Site/Node 启用目录。在同一个 Shell 中生成台架凭据、启动服务和发起查询。

启用 `--local-media` 时，`EDGE_LOCAL_MEDIA_TOKEN` 至少需要 32 个字符，并符合现有 Bearer 字符规则。缺失、过短或格式无效时，服务在监听端口前退出，返回 `invalid_local_media_token`。开发环境原有短 Token 请用下面的命令重新生成，并同步更新使用该凭据的本机调用方。

```sh
export EDGE_LOCAL_MEDIA_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
edge-runtime serve --local-media --port 8765 &
edge_media_pid=$!
```

待服务就绪，在同一终端请求 `127.0.0.1`。`curl` 从标准输入接收认证头，凭据保留在授权头中。

```sh
printf 'header = "Authorization: Bearer %s"\n' "$EDGE_LOCAL_MEDIA_TOKEN" |
  curl --fail --silent --show-error --noproxy 127.0.0.1 --config - 'http://127.0.0.1:8765/v1/local/recordings?limit=20'
```

`items` 返回 `file_id`、`capture_id`、`device_id`、账本时间 `occurred_at`、预期大小 `expected_size_bytes` 、预期摘要 `expected_sha256` 、核验链接 `verification_url` 和回放链接 `content_url`。`limit` 默认 20，范围为 1–50。下一页的 `cursor` 取响应中的 `next_cursor`，调用方按查询参数进行 URL 编码。末页的 `next_cursor` 为 `null`。

目录关闭时返回 `404`，无效凭据返回 `401`，账本未就绪返回 `503`，非法分页参数返回 `400`。显式启用时需要有效的 `EDGE_LOCAL_MEDIA_TOKEN` 才能启动。`/healthz`、`/readyz` 和 `/diagnostics` 仍可通过原地址查询。测试结束后用 `kill "$edge_media_pid"` 停止后台服务。

### 按文件核验

沿用同一授权头请求目录条目的 `verification_url`，即 `GET /v1/local/recordings/{file_id}/verification`。成功响应包含实际 `duration_seconds`、`size_bytes`、`sha256` 和账本预期大小、摘要。大小或摘要不符、MP4 无法解析时返回 `409`，并按文件恢复流程阻断后续引用。探测为 `ffprobe` 设置 5 秒超时，超时返回可重试的 `503 recording_probe_timeout`。原始文件保留供复核。

### 本机 MP4 回放

目录条目的 `content_url` 指向 `GET /v1/local/recordings/{file_id}/content`。同一凭据授权后，完整请求返回 `200` 和 `video/mp4`。服务先从已登记的文件描述符完整核对大小及 SHA-256，再从该描述符分块发送内容。将下面的 `edge_recording_file_id` 设置为目录条目中的 `file_id`，可分别核对完整文件与前 32 字节。

```sh
edge_download="$(mktemp --suffix=.mp4)"
printf 'header = "Authorization: Bearer %s"\n' "$EDGE_LOCAL_MEDIA_TOKEN" |
  curl --fail --silent --show-error --noproxy 127.0.0.1 --config - \
    --output "$edge_download" "http://127.0.0.1:8765/v1/local/recordings/$edge_recording_file_id/content"
ffmpeg -nostdin -v error -xerror -i "$edge_download" -map 0:v:0 -f null -

printf 'header = "Authorization: Bearer %s"\n' "$EDGE_LOCAL_MEDIA_TOKEN" |
  curl --fail --silent --show-error --noproxy 127.0.0.1 --config - \
    --header 'Range: bytes=0-31' --dump-header - --output /dev/null \
    "http://127.0.0.1:8765/v1/local/recordings/$edge_recording_file_id/content"
```

回放支持 `bytes=起点-终点`、`bytes=起点-` 和 `bytes=-长度`。部分响应返回 `206`，并在 `Content-Range` 标明起止位置、在 `Content-Length` 标明实际发送字节数。全越界或多区间请求返回 `416` 与 `Content-Range: bytes */文件总字节数`。客户端断开时服务关闭文件引用，后续请求可继续使用同一录像。 [HTTP Range 语义](https://www.rfc-editor.org/rfc/rfc9110.html#section-14.2)

### 本机媒体并发与关闭顺序

- 目录、核验和回放在鉴权及就绪检查后共用两个媒体名额。名额用尽立即返回 `503 media_busy`，媒体请求不在应用内排队。服务同时最多运行六个 HTTP 请求处理线程，为健康、就绪等非媒体请求保留容量。连接层达到上限时返回 `503 server_busy`。
- Runtime 由单个协调线程进入、驱动并退出。健康请求只读取在锁内置换的快照，序列化和网络输出在锁外进行。停服先关闭监听和请求连接，等待请求线程结束，再通知协调线程关闭 Runtime。协调线程运行故障时先发布未就绪状态，保留目录和账本描述符到请求线程结束。
- 每次 SQLite 读取和写入在执行线程打开并关闭自己的连接。运行账本使用 WAL，故障诊断等写入沿用 `BEGIN IMMEDIATE` 和有限的 `SQLITE_BUSY` 重试。媒体传输期间没有持有 SQLite 事务。
- 每个媒体请求打开自己的 FileStore 文件描述符，保留现有的共享目录描述符固定、独立文件偏移、对象身份及摘要校验。响应正文使用非阻塞写入，沿用单块 5 秒和整次发送 10 秒预算。请求在上下文退出时关闭引用，再归还媒体名额。断开连接、IO 超时或服务关闭均走该释放路径。

## ES-02 合成流台架

在 Debian 13 amd64 来宾的仓库根目录运行以下命令。台架使用同一个合成 H.264 视频，通过 MediaMTX 提供回环 RTSP 和 SRT。FFmpeg 和 ffprobe 随 Debian 的 `ffmpeg=7:7.1.6-0+deb13u1` 安装。MediaMTX 固定为 v1.22.1，脚本在解包前核对官方发布资产的 SHA-256。 [Debian FFmpeg 包](https://packages.debian.org/trixie/amd64/ffmpeg) · [MediaMTX 发布页](https://github.com/bluenviron/mediamtx/releases/tag/v1.22.1)

```sh
bench=services/edge-runtime/tests/es02_bench/bench.sh
bash "$bench" prepare
bash "$bench" smoke
```

`prepare` 核对 RTSP 输入、SRT 协议、MP4 封装、H.264 解码与编码能力。`smoke` 生成 640×360、25 fps 的循环合成源，分别拉取 RTSP 和 SRT，封装为 MP4 并完整解码。它在中途停止并重新启动推流，核对两种协议都能再拉取。`var/es02-bench/run.*` 保留探测 JSON 和服务日志，实测码率、关键帧间隔和 SHA-256 输出到终端。设置 `ES02_BENCH_DIR` 可使用另一独立目录。

需要手动模拟断流时，在三个终端分别运行以下命令，三者使用相同的工作目录。先启动转发服务，再启动合成源，最后拉取。按 `Ctrl+C` 停止第二个终端的推流命令，再执行同一命令恢复。每次拉取指定新的输出文件名。

```sh
# 终端 1
bash services/edge-runtime/tests/es02_bench/bench.sh serve

# 终端 2
bash services/edge-runtime/tests/es02_bench/bench.sh fixture var/es02-bench/manual-source.mp4
bash services/edge-runtime/tests/es02_bench/bench.sh publish var/es02-bench/manual-source.mp4

# 终端 3
bash services/edge-runtime/tests/es02_bench/bench.sh capture rtsp var/es02-bench/manual-rtsp.mp4
bash services/edge-runtime/tests/es02_bench/bench.sh capture srt var/es02-bench/manual-srt.mp4
```

手动测试的输入地址为 `rtsp://127.0.0.1:18554/es02` 和 `srt://127.0.0.1:18890?streamid=read:es02&latency=120000`。

Debian 13.8 amd64 来宾上，`bash -n`、`prepare` 和 `smoke` 均退出 `0`。RTSP 和 SRT 在停止前和恢复后各生成一份可完整解码的单路 H.264 MP4，四份样本的最大关键帧间隔均为 2.000 秒。停止推流期间，RTSP 拉取失败，恢复后两种协议均重新收流。

| 拉取协议与阶段 | 时长（秒） | 大小（字节） | 码率（bit/s） |
| --- | ---: | ---: | ---: |
| RTSP 停止前 | 6.000 | 1,429,281 | 1,905,708 |
| SRT 停止前 | 6.000 | 1,380,413 | 1,840,550 |
| RTSP 恢复后 | 5.640 | 1,299,470 | 1,843,219 |
| SRT 恢复后 | 6.000 | 1,386,768 | 1,849,024 |

这组数据来自回环合成流。后续录制分段、超时策略和重连退避按相应任务另行验证。

### ES-02 分段录制

在 Debian 13 上激活已安装 Edge 模块的虚拟环境。用上面的 `serve` 和 `publish` 命令启动台架，再在另一个终端从仓库根目录执行以下命令。SRT 测试时将 `EDGE_RECORD_SOURCE` 替换为上面的 SRT 地址。

```sh
install -d -m 0700 var/es02-recordings
export EDGE_PROFILE=isolated
export EDGE_RECORD_SOURCE='rtsp://127.0.0.1:18554/es02'
edge-runtime record --scratch-dir var/es02-recordings --seconds 26
```

省略 `--seconds` 可持续录制，使用 `Ctrl+C` 或向录制入口发送 `SIGTERM` 停止。每次录制使用新的 `0700` 工作目录，输出文件权限为 `0600`。分段目标为 10 秒，在关键帧切开。结束时封口的尾段可能更短。每个 `segment_sealed` JSON 行记录独立解码通过的分段及其时长、帧率、字节数和 SHA-256。可在启动命令末尾重定向标准输出至 JSONL 文件以保留证据。

录制子进程通过 Debian 的 `prlimit` 设置 16 MiB 单文件写入上限。封口校验只处理 FFmpeg 报告已完成的文件，并在探测、解码前检查文件大小与类型。恰好 16 MiB 的完整 MP4 可通过。触发写入上限时录制结束，未完成文件保留在私有目录供诊断。 [FFmpeg 分段封装器](https://ffmpeg.org/ffmpeg-formats.html#segment_002c-stream_005fsegment_002c-ssegment) · [prlimit](https://man7.org/linux/man-pages/man1/prlimit.1.html)

完成 `prepare` 后，可用以下命令重跑两种协议的分段验证。命令会自行启停合成源，保存 `rtsp-segments.jsonl` 与 `srt-segments.jsonl` 到台架的本次运行目录。

```sh
bash services/edge-runtime/tests/es02_bench/bench.sh record-smoke
```

Debian 13.8 台架实测的六个分段均以 25 fps 独立解码通过。逐段字节数与 SHA-256 见运行 JSONL。

| 协议 | 分段时长（秒） | 最大分段大小（字节） |
| --- | --- | ---: |
| RTSP | 10.00、10.00、5.20 | 2,325,675 |
| SRT | 10.00、10.00、6.00 | 2,327,133 |

另用约 52.5 Mbit/s 的合成源验证硬上限。两种协议的未封口文件均停在 16,777,216 字节，录制入口报 `segment_too_large`。大小恰好为 16,777,216 字节的完整 MP4 通过校验，增加 1 字节即被拒绝。

Edge 模块在同一来宾运行 `python -m pytest -q -ra --basetemp var/pytest tests`，结果为 139 项通过、2 项失败。新增录制测试 3 项均通过。两项账本复验 `test_REVERIFY_W10_audits_both_known_objects_under_recovery` 在原始提交 `2a3d1e1` 上也出现同样的摘要计数差异。

### ES-02 登记前校验与临时积压

录制入口收到 FFmpeg 的封口通知后，以单段原始文件大小为读取上限，再读最多 1 字节检测增长。校验会检查读取和解码期间的文件身份、大小及变更时间。通过校验的不可变 `bytes` 逐段交给同步处理回调，回调返回后才处理下一段。

每次录制默认允许最多 **3 个在写、待校验或待交接的片段**，本次私有目录累计媒体文件的停止阈值为 **64 MiB**。可通过 `--max-pending` 和 `--max-scratch-bytes` 调整，后者以字节为单位。独立监控每 100 毫秒核对一次。待交接片段数量超过限制时诊断为 `recording_pending_limit`，临时文件总量达到阈值时诊断为 `recording_scratch_limit`。达到任一条件即停止本次采集，已完成片段和证据保留在原目录。目录阈值按采样触发，停止前仍可能有少量在途写入。单段继续受 16 MiB 写盘硬上限约束。

下列台架命令对 RTSP 和 SRT 分别验证积压和目录阈值，逐段核对交接内容及保留文件的 SHA-256。测试用例另覆盖恰好 16 MiB、超出 1 字节、读取中增长、缺少封口通知及拥有 MP4 元数据但不能解码的文件。

```sh
bash services/edge-runtime/tests/es02_bench/bench.sh record-backlog-smoke
```

Debian 13.8 实测中，将待处理限制设为 1、目录停止阈值单独设为 3 MiB。两种协议均在各自的两轮测试中停止，四轮都保留首段 10 秒录像，其 SHA-256 与登记前交接的字节一致。目录预算触发后，RTSP 和 SRT 目录的实测文件总量分别为 3,364,836 和 3,366,294 字节。

2.2 的录制测试 8 项全部通过。Edge 回归执行 `python -m pytest -q -ra --basetemp var/pytest-edge tests -k 'not test_REVERIFY_W10_audits_both_known_objects_under_recovery'`，144 项通过，上述两项基线失败本轮排除。

### ES-02 首帧与断流监督

录制入口独立读取 FFmpeg 的封口通知和约每秒一组的结构化进度。帧数或视频时间必须超过各自已见最大值才刷新单调时钟。启动后 **10 秒**无首次推进报 `recording_first_frame_timeout`，有进度后 **5 秒**无推进报 `recording_stream_timeout`。进程提前异常退出时报告实际故障类别。超时后先发送 `SIGTERM`，**2 秒**后仍在运行则发送 `SIGKILL`，随后回收子进程。超时前已收到封口通知的片段仍按原流程校验，超时后发出的尾段通知不进入交接。 [FFmpeg 结构化进度](https://ffmpeg.org/ffmpeg.html#toc-Advanced-options)

同一服务用户在同一 Linux 网络命名空间内按配置来源互斥。RTSP 使用协议、主机、端口和路径。SRT 使用协议、主机、端口和 `streamid`。另一次启动即使用不同临时目录也会收到 `recording_source_in_use`。互斥句柄由录制子进程继承，子进程结束后才释放。 [Linux 抽象 Unix 域套接字](https://man7.org/linux/man-pages/man7/unix.7.html)

推流端提前结束时，即使 FFmpeg 正常退出，Edge 也会识别输入 EOF 并以 `recording_source_eof` 进入退避重连。指定录制时长时，重连继续使用剩余的视频时长预算。

以下命令在两种协议中暂挂合成源，检查首帧和断流诊断、同源互斥、已封口片段摘要及进程回收。SRT 另暂挂录制子进程，测量 `SIGTERM` 挂起后到强制回收的实际间隔。

```sh
bash services/edge-runtime/tests/es02_bench/bench.sh record-watchdog-smoke
```

Debian 13.8 台架的实测用时包括退出与回收。首帧列从入口报告启动计时，断流列从台架暂挂输入计时。两种协议均拒绝了同源并发启动，并在断流后保留首段录像，复核 SHA-256 一致。

| 协议 | 首帧超时退出（秒） | 断流退出（秒） |
| --- | ---: | ---: |
| RTSP | 10.345 | 7.767 |
| SRT | 10.408 | 6.699 |

SRT 强制退出测试从观察到 `SIGTERM` 挂起到进程回收实测为 2.269 秒，含进度监督的采样、信号与回收开销。可控时钟测试核对了 10 秒、5 秒及 2 秒的精确触发边界，也覆盖了重复进度、人工停止和进程提前异常退出。

2.3 的录制测试 12 项全部通过。`record-smoke` 和 `record-backlog-smoke` 在两种协议上复验通过。Edge 回归沿用 2.2 的筛选命令，148 项通过，两项已确认的基线失败本轮排除。

### ES-02 退避重连

`edge-runtime record` 默认在首帧超时、断流和可识别的临时连接故障后重连。每轮等待在 **1、2、4、8、16、30 秒**基准的 **50%–100%** 区间抽取，达到 30 秒基准后沿用该上限。连续收到有效视频满 **30 秒**后，下一次故障从第一轮开始。诊断用的 `--single-attempt` 会在本次尝试结束后直接返回。

`recording_retry_wait` 记录来源摘要、尝试序号、脱敏原因、基准和实际安排的等待时长。`recording_backoff_reset` 记录稳定收流后的退避重置。源拒绝授权、本地存储和积压故障各有固定诊断，并结束本次采集。重连时上一录制进程已回收，新的尝试使用独立目录。保留的媒体继续计入本轮 64 MiB 临时预算，`--seconds` 也沿用累计视频时长。

退避时约每 100 毫秒检查停止请求和 Assignment 资格。`Ctrl+C` 或 `SIGTERM` 会取消本次会话的后续尝试。持锁 Runtime 的 `recording_allowed` 可供录制入口检查当前运行身份、取消命令、挂起和恢复阻塞状态。本阶段通过隔离账本验证该入口，FileStore 和 Outbox 接入对应 3.1。

下列台架命令在 RTSP 和 SRT 上分别验证断流重连、连续失败后递增、恢复后录像摘要、稳定重置及退避中停止。

```sh
bash services/edge-runtime/tests/es02_bench/bench.sh record-reconnect-smoke
```

Debian 13.8 台架中，两种协议的退避基准均按 1、2、1 秒变化。RTSP 安排的等待为 0.826、1.413、0.836 秒，SRT 为 0.839、1.087、0.918 秒。两者均在第三次尝试恢复，每次在新目录生成四段 10 秒录像，重连前的录像摘要保持一致。稳定收流后再次断流，退避回到首轮。在该轮等待期间发送 `SIGTERM` 后，两个会话均结束，所有旧录制进程均已回收。

录制测试 21 项通过，覆盖持续失败的 30 秒基准上限、抖动上下界、稳定收流 29 秒与 30 秒的差异，以及操作者和隔离账本的 Assignment 取消。隔离账本用例通过现有命令入口取消 Assignment，验证等待中的下一次尝试被取消。两种协议的限时录制复验通过。Edge 回归沿用 2.2 的筛选命令，157 项通过，两项已确认的基线失败本轮排除。

### ES-02 本地发布

使用 [隔离 Runtime 配置](#从干净检出验证) 和已认领的合成 Assignment，设置 `ASSIGNMENT_ID`、`RUN_ID`、`DEVICE_ID` 与 `EDGE_RECORD_SOURCE`，再从仓库根目录启动带发布的录制。入口会在整个会话持有 `EDGE_DATA_DIR` 的 Runtime 独占锁。

```sh
install -d -m 0700 var/es02-recordings
edge-runtime record --scratch-dir var/es02-recordings --seconds 14 \
  --assignment-id "$ASSIGNMENT_ID" --run-id "$RUN_ID" --device-id "$DEVICE_ID"
```

已封口且通过媒体校验的字节由同一 Runtime 串行送入 FileStore。暂存时及提交可用状态时都检查当前 Run 和 Assignment 资格。已失去资格的在途文件留作诊断，其拒绝状态会随账本恢复保留。成功提交后，`segment_sealed` 事件带有 `file_id`、`capture_id`、`event_id` 和 `sequence`，可核对 FileRecord、CaptureFact 与 Outbox 的关系。

账本的 FileRecord 载荷以本地封装保存摄像录制的 Run 约束、片段标识和发布拒绝标记，CaptureFact 与 Outbox 从该封装内取出既有契约载荷。带摄像暂存记录的账本使用支持该封装的 Edge Runtime 恢复。

下面的验证命令用两套合成账本跑两种协议，检查同目录互斥、发布后读取与独立解码，以及取消后拒绝新录制。它在本次台架运行目录保存逐段 JSONL 证据。

```sh
bash services/edge-runtime/tests/es02_bench/bench.sh record-publication-smoke
```

Debian 13.8 实测中，RTSP 发布 10.00 秒与 3.08 秒两段，SRT 发布 10.00 秒与 4.00 秒两段。四个文件均可通过 FileStore 引用并独立解码。文件 SHA-256 与录制证据一致，每段对应一条 CaptureFact 和一条 `capture.recorded` Outbox 事件，两个账本的录像事件序号均为 2、3。两种协议第二个同目录录制入口均被拒绝，取消合成 Assignment 后未新增文件或采集事件。

录制与发布测试 26 项通过。测试另在对象文件完成移动后、采集事实提交前触发取消和安全挂起，验证该片段无法引用，Runtime 重启后也无法重新发布。原已发布文件继续可读。Edge 回归沿用 2.2 的筛选命令，162 项通过，两项已确认的基线失败本轮排除。

### ES-02 片段身份与发布重试

每次录制尝试使用新 UUID 并将其保存在私有目录名中。片段的 `segment_id` 由该 UUID 和片段文件名生成。`capture_id` 由 Assignment 与 `segment_id` 固定派生，FileRecord 暂存事务同时保存这两个标识。断流后即使再次生成 `segment-000000.mp4`，它也会获得新的片段和采集标识。

使用录制日志中的 `segment_id` 和本地封口文件重试既有片段。`retry-segment` 使用同一数据目录的 Runtime 独占锁，并校验 MP4、字节数与 SHA-256。匹配时返回原来的 `capture_id`、`file_id`、`event_id` 和序号。未知片段或同一 ID 对应的媒体摘要不符时，入口报告诊断并保留已经发布的结果。引入 `segment_id` 前发布的片段继续使用已有的 FileStore 引用。

```sh
edge-runtime retry-segment --assignment-id "$ASSIGNMENT_ID" \
  --segment-id "$SEGMENT_ID" --file "$SEALED_MP4"
```

台架命令模拟断流后恢复，再用独立进程重试恢复前的片段，逐项核对发布前后的 FileRecord、CaptureFact、Outbox 和 Assignment 序号。

```sh
bash services/edge-runtime/tests/es02_bench/bench.sh record-identity-smoke
```

Debian 13.8 实测中，RTSP 和 SRT 的断流前首段序号均为 2，重连后的第一个 `segment-000000.mp4` 使用新标识，序号均为 3。独立进程重试旧段后，两个账本的 FileRecord、CaptureFact、Outbox 和 Assignment 记录逐项相同，已发布文件的 SHA-256 与原证据一致。

录制与发布测试 29 项通过，覆盖同一片段重复提交、相同字节的新片段、不同 Assignment、同标识的不同字节，以及对象文件移动后、采集事实提交前的中断恢复。Edge 回归沿用 2.2 的筛选命令，165 项通过，两项已确认的基线失败本轮排除。

### ES-02 RTSP 集成验收

2026-12-10 21:36:05 至 21:37:40（北京时间），在 Debian 13.8 amd64 来宾从本地验收快照 `dc9dc7f0800da17cc23dd4a4a194f2a2785b5987` 干净检出。离线安装该提交的 Edge 包，并核对锁定的 Python 依赖。运行入口如下。

```sh
bash services/edge-runtime/tests/es02_bench/bench.sh record-acceptance rtsp
```

| 场景 | 实测结果 |
| --- | --- |
| 正常录制 | 发布 10.00 秒与 2.80 秒两段，均通过 FileStore 读回及独立解码。采集事件序号为 2、3。 |
| 主动断流恢复 | 停流后 7.80 秒观察到断流与退避记录。恢复首段使用新标识和序号 3，独立进程重试原片段仍复用序号 2。 |
| 高码率超限 | 52,535,216 bit/s 合成源触发 `segment_too_large`，未封口文件停在 16,777,216 字节。账本保留原有 3 段及对应采集事实和 Outbox，读取摘要一致。 |

验收核对了各录制子进程的回收与台架端口释放。同一干净检出及安装包的录制测试 29 项通过，执行后 Git 工作区仍干净。本地 `var/es02-bench/task41-rtsp.log` 记录提交、环境及执行时间，`var/es02-bench/task41-rtsp-evidence/` 保留 JSONL、账本导出、异常输出及台架日志。

4.2 的验收覆盖 SRT 与 RTSP 的正常录制、断流恢复和 16 MiB 上限，并实际结束、重启 RTSP 推流进程。恢复后逐段核对已发布 MP4 的时长、帧率、摘要及账本关联。[双协议验收、账本证据与回归结论](../../openspec/changes/add-edge-camera-recording/verification.md)

## 试点合成成品 MP4 导入

先在 Edge 外手工对齐并拼接水上、水下视频。给已接单且正在执行的 Assignment 使用独立的成品 Camera Device。导入时由操作员提供一次生成并在重试时沿用的 `capture_id`。执行命令前确保当前进程能独占现有隔离账本。

```bash
edge-runtime import-mp4 --file "$composite_file" \
  --assignment-id "$assignment_id" --run-id "$run_id" \
  --device-id "$composite_device_id" --capture-id "$capture_id" \
  --max-bytes 33554432
```

`--max-bytes` 是每次导入显式设定的试点上限。上例为 32 MiB，代码的试验护栏为 2 GiB，没有本地长期配额或回放容量含义。入口检查常见 MP4 品牌、视频包和有效时长，以有界缓冲校验并落盘。一份成品登记一条采集及其对应 Outbox。相同采集身份与相同文件内容可重试，换内容会拒绝。通过 FileStore 校验的暂存文件可按既有恢复流程发布，尚未验证的中断写入保留诊断并等待核对。

源文件保留在原处。ES-02 的 16 MiB 录制分段上限及 ES-04／控制台的回放限制仍适用。Cloud 的 16 MiB 分片属于后续按需上传流程。

## 账本与恢复

- 数据根目录由当前用户独占，初始化、升级、启动和巡检都锁定目录对象。运行中遇到账本或目录对象替换会停止普通运行并给出脱敏诊断。隔离环境要求运行账号独占本地持久卷，具有同账号写权限或挂载权限的管理员应先停机再移动文件。SQLite 使用独立 schema、WAL、FULL 同步和外键。相同 Tenant/Site/Node 可继续使用原目录，凭据轮换不改变绑定。身份不匹配时使用正确配置恢复，保留原数据目录。
- 启动只核对 schema 和已持久状态。先看 readiness 和脱敏诊断，再在停止服务且持有锁时处理文件或数据库问题。升级通过 SQLite Backup API 保存一致快照，验证候选库后执行同卷原子切换。若切换前退出且 manifest 已准备，可用 `edge-runtime upgrade --retry-prepared` 在验证原库摘要后重新准备候选，原快照及前次记录保留。未知或不匹配的库交由操作者核对，禁止用空库覆盖。
- 命令页通过页尾和连续序号预检后，Inbox、效果和 Cursor 对每条命令原子提交。ACK 取本地连续 Cursor。超过固定水位的响应、错配作用域、非法信封、版本和序号都不能产生业务效果。Reconcile 的投影 revision 与已应用命令版本独立。
- 已接单事实、CaptureFact 或执行终态与原始 Outbox 同事务写入。每 Assignment 独立顺序和重试预算，只有匹配收据才能确认。普通断网或凭据失效暂停同步，已接单的确定性执行按本地检查点继续。Node SafetyHold 的每项原因分别持久记录，取消的终态须由同一执行身份的安全停止结果证明。
- Edge 通过唯一文件 ID 派生受控相对路径。暂存校验后同卷 no-replace rename，依次提交 `published` 和 `available`。后者与原采集事实、事件和分配序号同事务。未到 `available` 或仍有未解决文件问题时禁止业务引用。正常历史文件可按元数据快速核验，异常关闭、变化文件和未完成阶段使用完整 SHA-256。发现孤立文件、缺失、损坏或不确定归属时保留原证据，并用诊断检查恢复原因。
- 隔离 Python 接口可使用 `Runtime.release_hold(hold_id, actor, justification, verified=True)` 审计解除一项已验证原因。恢复记录通过 `Runtime.resolve(recovery_id, actor, justification, evidence)` 处理。隔离操作者复核后以 `RecoveryEvidence.checked(record, reference)` 绑定原诊断，独立子进程校验证据关联并受墙钟截止约束，账本连续性在提交前复核。超时或仍有其他原因时保持阻断。诊断 HTTP 保持只读。

Cloud 侧分页、正式投影和回执由 M4.3 实现，真实双端通信与 M3 审批上传链路由 M4.4 验收。生产用数据库、存储卷与备份保留、凭据管理、诊断配置及停用通知需要独立评审。

参考 [M4.1 契约](../../docs/contracts/cloud-edge-sync-v1.md) 和 [场馆 Profile](../../deploy/venue/README.md)。
