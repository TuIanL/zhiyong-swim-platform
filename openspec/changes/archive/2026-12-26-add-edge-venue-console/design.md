# ES-03 本地管理控制台设计

## Context

`apps/venue-console/` 目前仅有模块说明。Edge Runtime 已提供 `/healthz` 和 `/readyz`，后者在未就绪时返回 `503`，且本地 `ready` 可以与 `sync=paused` 同时成立。ES-04 的目录和内容接口仅在 `edge-runtime serve --local-media` 显式启用后可用，服务监听 `127.0.0.1`，由 `EDGE_LOCAL_MEDIA_TOKEN` 保护。 [ES-04 回放规格](https://github.com/TuIanL/zhiyong-swim-platform/blob/ea4b92103a204a0cb4f06c75c72d59c73ffcd2c6/openspec/changes/add-edge-local-media-playback/specs/edge-local-media-playback/spec.md)

## Goals / Non-Goals

- 本切片验收链路为 Debian 13 同机操作员登录、查看健康、查看目录、播放并拖动已有录像。以合成录像和隔离 Runtime 验证。
- 局域网访问、TLS 与场馆身份映射、设备管理、任务与 Worker 页面、目录内逐件核验入口、原片上云和保留策略由各自后续切片定义。

## Decisions

### 1. 浏览器与控制台同源

Venue Console 使用独立 TypeScript 项目，在 `apps/venue-console/` 管理运行时、锁文件和脚本。本切片的服务显式绑定 `127.0.0.1`，同时提供静态界面及版本化 `/api/v1/console/` 路由。固定上游为运维配置的 `127.0.0.1` Runtime 端口，使用允许列表构造上游路径。浏览器传入的 `file_id` 先验证为 UUID，分页字段按 ES-04 契约校验，目录中的媒体地址重写为同源路径。通过 HTTP 消费 Edge API，账本和本地文件仍由 Runtime 独占。

### 2. 一个本地只读操作角色

控制台启动须配置有效的本地操作员密钥。配置 Runtime 媒体 Bearer 凭据时，控制台校验 Bearer 格式和 32 字符下限，并拒绝与操作员密钥相同的配置。媒体凭据缺省或留空时，控制台仍可启动，登录后可查看健康状态，录像目录与回放返回 `503 media_unavailable`。独立操作密钥仅用于登录，成功后签发不可预测的短期会话标识，浏览器使用 `HttpOnly`、`SameSite=Strict`、仅当前主机且 `Path=/` 的 Cookie。会话由服务端管理，首版提议绝对有效期 30 分钟，退出或服务重启后失效。登录失败采用有界限流，日志只记录必要的状态信息。

在路由入口检查本机 `Host`，登录和退出要求精确匹配的 `Origin`。浏览器媒体请求接受同源上下文，拒绝跨源 Fetch Metadata，媒体响应设置 `Cross-Origin-Resource-Policy: same-origin`。界面禁止外部嵌入，受保护响应禁用缓存，控制台服务端才构造发往 Runtime 的授权头。部署说明把此模式限定为可信同机 Debian 台架。首次局域网部署单独评审身份、授权和 TLS。

2.1 的规范地址为 `http://127.0.0.1:<port>`，`localhost` 拒绝。Mock 会话在内存中只保留一份，新登录替换旧会话。登录和退出必须携带精确同源 `Origin`，受保护的 GET 拒绝非同源 Fetch Metadata。每累计五次无效密钥等待 30 秒，之后每组退避翻倍，最多 300 秒。成功登录或满 15 分钟没有失败时重置。登录请求体限 1 KiB，操作密钥以固定长度摘要作常量时间比较。Mock 模式在启动时也校验已配置的媒体凭据，但不向 Runtime 发起请求。健康样例仅在会话通过后返回。

### 3. 版本化读接口与状态映射

| 控制台入口 | 数据来源与行为 |
| --- | --- |
| `POST /api/v1/console/session`，`DELETE /api/v1/console/session` | 建立或撤销控制台会话，退出清除 Cookie。 |
| `GET /api/v1/console/status` | 从 `/healthz` 和 `/readyz` 投影存活、就绪、同步状态。只投影 `alive`、`ready`、`state`、`sync`。上游响应使用共享 1 秒预算和 32 KiB 单份限制。合法 `/readyz` 503 对应控制台 `200` 和 `ready=false`。连接失败、无效响应和超时分别返回脱敏的 `503 runtime_unavailable`、`502 runtime_invalid_response` 和 `504 runtime_timeout`。界面从同一健康读取逻辑渲染，失败时清除旧值，重新检查读取新值。 |
| `GET /api/v1/console/recordings` | 转发上游 `limit` 和 `cursor` 约束，提供 `file_id`、设备标识、账本时间、预期大小和同源回放地址。界面沿原顺序加载下一页，空页与错误分开呈现。 |
| `GET /api/v1/console/recordings/{file_id}/content` | 通过 ES-04 固定内容路径流式回放，保留上游完整与单区间响应。 |

未登录在控制台返回 `401`。上游媒体路由关闭或媒体凭据不匹配时，目录界面显示媒体服务不可用，同机登录会话照常有效。单条录像不可用时显示受控错误并允许返回目录。Runtime 的 `ready`、`not_ready` 与连接失败分开呈现。本地就绪时同步暂停仍能回放。

目录读取使用独立的 2 秒预算，单份响应限制为 64 KiB。控制台将 `cursor` 视为不透明值，默认 `limit=20`，透传 1–50。浏览器只收到允许的目录字段和按验证过的 `file_id` 构造的同源 `content_url`。目录按 ES-04 顺序呈现，末页不再给出下一页入口。

| Edge 或控制台条件 | 控制台映射 | 验收阶段 |
| --- | --- | --- |
| 目录 200，含空 `items` | `200`，空目录单独呈现 | 3.1 |
| 目录 400 或本地分页无效 | `400 invalid_recording_query` | 3.1 |
| Edge 401，媒体 Token 失配 | `502 media_unavailable`，保留控制台会话 | 3.1 目录，3.2 回放 |
| 固定目录路由 404，媒体服务关闭；缺少目录凭据；连接失败 | `503 media_unavailable` | 3.1 |
| Edge 503，Runtime 未就绪 | `503 runtime_not_ready` | 3.1 目录，3.2 回放 |
| 目录响应无效或超时 | `502 invalid_recording_response` 或 `504 media_unavailable` | 3.1 |
| 录像内容 409，大小或摘要完整性校验失败 | 单条录像不可用 | 3.2 |
| 录像内容 404 或 416 | 保留内容语义，416 保留 `Content-Range: bytes */size` | 3.2 |
| 录像内容连接失败或等待超时 | `503 media_unavailable` 或 `504 media_unavailable` | 3.2 |
| 录像目录或内容上游返回 `503 media_busy` 或 `503 server_busy` | `503 media_busy`，目录提示稍后重试 | 3.1 目录，3.2 回放 |
| 录像内容响应的 MP4 长度或范围无效 | `502 media_unavailable` | 3.2 |

目录生成回放的同源地址。3.2 在独立 Edge Token 最短长度 PR 合入、媒体有界并发验收通过后再接入内容流。

### 4. 复用 ES-04 的完整文件校验和 Range

浏览器使用原生 MP4 播放控件。服务端传递浏览器提交的 `Range`，由 ES-04 处理单区间校验及越界。对 `200`、`206` 和 `416` 保留相应的 `Content-Type`、`Content-Length`、`Content-Range` 与 `Accept-Ranges`。使用有背压的流和有界缓冲，关闭下游连接时中止上游请求。健康与目录请求设有限时，媒体等待响应头与发送阶段分别设定超时，覆盖 ES-04 的读取和发送预算。ES-04 负责 16 MiB 上限、摘要检查、不可用录像的恢复诊断与原始字节保留。

回放等待上游响应头最多 5 秒，发头后的流转发预算为 12 秒。成功响应只转发允许的媒体头，`416` 使用固定错误正文并保留 `Content-Range`。浏览器连接关闭后中止上游。上游在 `200/206` 头发出后中断时，控制台关闭下游连接，让浏览器检测正文截断。

## Risks / Trade-offs

- ES-04 已合入 `main`，消费者依赖其回环契约。已对照 PR #17 合并提交中的路径、分页、鉴权与 Range 响应。Mike 已确认本地会话和权限范围。TG 有条件批准三条边界，允许 1.2 先使用 Mock。TG 已在 PR #22 正式确认三条边界。 [正式评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/22#pullrequestreview-6455708101) [接口与本地授权评审](interface-review.md)
- Runtime 未就绪与云端暂停属于不同状态。验收分别制造连接失败、未就绪及本地就绪但云同步暂停，核对控制台的状态和可用操作。
- 浏览器随编解码能力不同，播放效果需要在目标环境实测。Debian 13 E2E 记录 Chromium 实际版本，使用 ES-02 发布的合成 H.264 MP4 验证解码和拖动。

## Migration Plan

部署时保持现有隔离 Runtime 和旧录像数据目录，先结束录制并显式启用媒体接口，再以自己的配置启动控制台。浏览器仅访问场馆机的控制台地址。回退时停止控制台并移除其启动配置，原有 Runtime 与同机媒体维护命令可继续使用。
