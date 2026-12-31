# Venue Console

ES-03 提供独立的 TypeScript 场馆控制台入口，以本机只读操作员会话查看当前 Edge Runtime 健康状态。服务固定监听 `127.0.0.1`。本轮 Debian 13.8 实测使用 Node.js 22.24.0 与 npm 10.9.9。

## 安装、测试与启动

在仓库根目录执行以下命令。为隔离台架准备临时操作密钥，启动时输入一次，再用同一密钥登录本机控制台。

```sh
cd apps/venue-console
npm ci
npm run lint
npm run typecheck
npm run build
npm test
npm run test:e2e
read -rsp '本机操作密钥：' VENUE_CONSOLE_OPERATOR_KEY; printf '\n'
export VENUE_CONSOLE_OPERATOR_KEY
VENUE_CONSOLE_PORT=8080 npm start
```

访问 `http://127.0.0.1:8080/`。`VENUE_CONSOLE_PORT` 默认 `8080`，设为 `0` 时以启动输出为准。使用 `127.0.0.1` 作为唯一规范主机名，`localhost` 返回 `400`。按 Ctrl+C 停止服务，随后可从当前 shell 清理临时密钥 `unset VENUE_CONSOLE_OPERATOR_KEY`。

## 操作员会话

- 登录和退出使用 `POST` 与 `DELETE /api/v1/console/session`，要求 `Origin` 与控制台地址精确匹配。登录请求为长度有界的 JSON。健康接口 `GET /api/v1/console/status` 只接受有效的只读会话。受保护 GET 拒绝跨源浏览器上下文。
- 同一服务进程保留一个活动会话。重新登录替换旧会话，读取不会续期。30 分钟绝对到期、退出或重启使会话失效。Cookie 仅限当前主机，使用 `Path=/`、`HttpOnly`、`SameSite=Strict`。响应使用 `Cache-Control: no-store`，限制跨源读取与页面嵌入。
- 浏览器的 Cookie 按主机和路径匹配，不按端口隔离。同一浏览器配置中，发往 `127.0.0.1` 其他端口的请求也可能携带会话 Cookie。不要把同主机的端口当作会话隔离边界。
- 登录密钥采用固定长度摘要并作常量时间比较。单个本机登录计数器每 5 次凭据失败锁定一次。初始等待 30 秒，后续每组翻倍至 300 秒上限，等待期间返回 `429` 和 `Retry-After`。成功登录或 15 分钟没有新的失败会重置计数。

## 凭据配置与轮换

| 凭据 | 配置职责 |
| --- | --- |
| `VENUE_CONSOLE_OPERATOR_KEY` | 控制台从服务进程环境读取，由操作员在本机登录页输入。需 32–128 个可见 ASCII 字符，建议用 32 个随机字节生成十六进制值。缺失或不合法时启动失败。 |
| `EDGE_LOCAL_MEDIA_TOKEN` | Edge 媒体服务的 Bearer 凭据。Edge 与控制台均要求已配置的 Token 至少 32 字符。启用录像目录和回放时，在两端的服务端环境配置同一个值。缺省或留空时控制台可正常启动并查看健康状态，录像目录和回放不可用。 |

两种凭据独立生成。配置值相同时控制台拒绝启动。通过进程环境注入，部署工具可从权限为 `0600` 的文件加载环境变量。部署命令行、日志、错误响应和前端产物都不应带凭据。轮换媒体 Token 时，先停止控制台，更新 Edge 与控制台的环境配置，再启动 Edge、启动控制台并验收一次同机回放。轮换操作员密钥后重启控制台，重新登录。

## Edge 健康状态

先按 [Edge Runtime 本机启动说明](../../services/edge-runtime/README.md) 启动 Edge，使用同一个回环端口启动控制台。例如 Edge 使用 `127.0.0.1:8765` 时，在已设置操作密钥的控制台目录运行：

```sh
VENUE_CONSOLE_EDGE_PORT=8765 VENUE_CONSOLE_PORT=8080 npm start
```

未配置 `VENUE_CONSOLE_EDGE_PORT` 时进入 Mock 模式。配置值须为 1–65535，主机固定为 `127.0.0.1`。健康读取只请求 `/healthz` 和 `/readyz`，共用 1 秒预算，单份响应限制为 32 KiB。两条请求均使用独立连接，无浏览器 Cookie 或媒体 Token，响应只投影 `alive`、`ready`、`state` 和 `sync`。

| 条件 | 控制台显示与接口 |
| --- | --- |
| Runtime 存活，账本未就绪 | 显示存活和未就绪。Edge 合法的 `/readyz` 503 仍形成控制台 `200` 状态，标记 `ready=false`。 |
| 本地就绪，云同步暂停 | 同时显示账本就绪和云同步已暂停。 |
| 连接失败 | 状态为未确认，接口返回 `503 runtime_unavailable`。 |
| 上游响应无效或超时 | 状态为未确认，接口分别返回 `502 runtime_invalid_response` 或 `504 runtime_timeout`。 |

登录后点击「重新检查」会重新获取两项状态，恢复后显示新值。

## ES-04 录像目录

在同一 Edge 上设置媒体 Token 后，以 `edge-runtime serve --local-media --port 8765` 启动。控制台使用同一 Token 和 `VENUE_CONSOLE_EDGE_PORT=8765`。登录后从健康页打开「录像目录」。目录显示 `file_id`、设备、账本时间和预期字节数，按上游顺序分页。

`GET /api/v1/console/recordings` 默认每页 20 条，允许 1–50 条。继续读取时把返回的 `next_cursor` 原样作为下一次的 `cursor`，末页返回 `null`。条目中的 `content_url` 由控制台依据 `file_id` 构造为同源路径。

- 成功空页显示「暂无已发布录像」。未配置 Token、上游关闭或连接失败时显示「媒体服务不可用」。Token 失配也显示同一提示，控制台登录会话继续有效。
- 无效分页返回 `400 invalid_recording_query`。`502 media_unavailable` 表示上游凭据失配，`503 media_unavailable` 覆盖关闭、缺配置或连接失败。媒体并发或连接处理名额已满返回 `503 media_busy`，目录提示稍后重试。`503 runtime_not_ready` 表示 Edge 未就绪。上游格式无效和超时分别返回 `502 invalid_recording_response` 和 `504 media_unavailable`。

## 回放

在目录选择「播放录像」，用浏览器原生 MP4 控件播放或拖动。播放器只访问同源 `GET /api/v1/console/recordings/{file_id}/content`，并沿用当前只读会话。Edge 继续负责完整性检查、16 MiB 单段上限和单区间计算。控制台以带背压的流转发，等待上游响应头最多 5 秒，随后转发预算为 12 秒。浏览器断开时关闭上游请求，已发出 `200/206` 后遇到截断则关闭浏览器连接。

播放器无法播放时提示返回目录重试。接口用 `404` 和 `409` 区分录像不可查与完整性校验失败，`416` 保留原始字节总数。上游 Token 失配返回 `502 media_unavailable`，本机会话仍有效。媒体并发已满返回 `503 media_busy`，未就绪返回 `503 runtime_not_ready`，连接失败返回 `503 media_unavailable`。

接入与台架验收见 [OpenSpec 任务清单](../../openspec/changes/archive/2026-12-26-add-edge-venue-console/tasks.md)。
