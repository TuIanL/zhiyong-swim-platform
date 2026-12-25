# Venue 部署 Profile

Mike 维护。场馆部署包含 [Edge Runtime](../../services/edge-runtime/README.md) 和 [Venue Console](../../apps/venue-console/README.md)。当前切片用于 Debian 13 同一主机的开发台架，两个服务均监听 `127.0.0.1`。局域网部署另行评审。

## 开发台架启动

1. 在 Debian 13 按 [Edge Runtime 安装说明](../../services/edge-runtime/README.md#从干净检出验证) 安装 Edge 并激活虚拟环境。使用隔离的 Tenant、Site、Node、绑定注册表和数据目录。已有 ES-02 录像时，先结束录制，使用发布录像时的配置和数据目录启动回放。
2. 在 Edge 服务环境加载 `EDGE_LOCAL_MEDIA_TOKEN`，用 `edge-runtime serve --local-media --port 8765` 启动。确认 `http://127.0.0.1:8765/readyz` 返回 `200`。Token 需至少 32 字符，通过环境或权限为 `0600` 的配置文件加载。
3. 在控制台服务环境加载相同的 `EDGE_LOCAL_MEDIA_TOKEN` 和独立的 `VENUE_CONSOLE_OPERATOR_KEY`。在 `apps/venue-console` 下运行 `npm ci`、`npm run build`，然后运行 `VENUE_CONSOLE_EDGE_PORT=8765 VENUE_CONSOLE_PORT=8080 npm start`。浏览器打开 `http://127.0.0.1:8080/`，登录后核对健康状态和录像目录。

## 回退控制台

1. 停止控制台进程，禁用其启动配置，并清除控制台配置中的操作密钥与媒体 Token。只回退控制台时，Edge 可以继续以原配置提供同机维护接口。
2. 如需同时关闭本机媒体，先停止 Edge，再以相同数据目录与绑定配置运行 `edge-runtime serve --port 8765`。确认 `/readyz` 返回 `200`、录像目录返回 `404`。
3. 回退沿用原数据目录、账本及已发布录像。需要独立复核时，停服后运行 `edge-runtime verify-files`，再按需恢复 Edge 服务。

两端凭据配置与轮换见 [控制台说明](../../apps/venue-console/README.md#凭据配置与轮换)。
