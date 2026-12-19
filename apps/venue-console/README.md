# Venue Console

ES-03 提供独立的 TypeScript 场馆控制台入口。当前使用合成健康状态和本机只读操作员会话，服务固定监听 `127.0.0.1`。本轮 Debian 13.8 实测使用 Node.js 22.24.0 与 npm 10.9.9。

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

- 登录和退出使用 `POST` 与 `DELETE /api/v1/console/session`，要求 `Origin` 与控制台地址精确匹配。登录请求为长度有界的 JSON。只读会话才能读取 `GET /api/v1/console/mock-status`。受保护 GET 拒绝跨源浏览器上下文。
- 同一服务进程保留一个活动会话。重新登录替换旧会话，读取不会续期。30 分钟绝对到期、退出或重启使会话失效。Cookie 仅限当前主机，使用 `Path=/`、`HttpOnly`、`SameSite=Strict`。响应使用 `Cache-Control: no-store`，限制跨源读取与页面嵌入。
- 登录密钥采用固定长度摘要并作常量时间比较。单个本机登录计数器每 5 次凭据失败锁定一次。初始等待 30 秒，后续每组翻倍至 300 秒上限，等待期间返回 `429` 和 `Retry-After`。成功登录或 15 分钟没有新的失败会重置计数。

## 凭据配置与轮换

| 凭据 | 配置职责 |
| --- | --- |
| `VENUE_CONSOLE_OPERATOR_KEY` | 控制台从服务进程环境读取，由操作员在本机登录页输入。需 32–128 个可见 ASCII 字符，建议用 32 个随机字节生成十六进制值。缺失或不合法时启动失败。 |
| `EDGE_LOCAL_MEDIA_TOKEN` | Edge 回放服务的 Bearer 凭据。接入真实 Runtime 后由 Edge 和控制台服务端分别从部署环境读取同一个值。Mock 模式无需配置该项。 |

两种凭据独立生成。通过进程环境注入，部署工具可从权限为 `0600` 的文件加载环境变量。部署命令行、日志、错误响应和前端产物都不应带凭据。轮换媒体 Token 时，先停止控制台，更新 Edge 与控制台的环境配置，再启动 Edge、启动控制台并验收一次同机回放。轮换操作员密钥后重启控制台，重新登录。

真实 Runtime 健康代理、录像目录和浏览器回放见 [OpenSpec 任务清单](../../openspec/changes/add-edge-venue-console/tasks.md)。
