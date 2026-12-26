# ES-03 场馆本地控制台首个切片

## Why

ES-02 把采集源录成可引用的 MP4，ES-04 提供本机录像目录和回放，但现场操作者仍需用命令行查健康状态和打开录像。ES-03 先把这条链路接进场馆控制台，作为后来接入设备、任务与运维页面的基础。

## What Changes

- 在 `apps/venue-console/` 交付可独立启动的本机只读控制台。现场操作员使用独立凭据登录，通过浏览器读取当前 Edge 的运行状态。
- 提供服务健康和录像两类视图。区分 Runtime 可用性与云同步状态，提供稳定分页、录像空态及本机 MP4 播放和拖动。
- 通过同源控制台服务访问已有 Edge HTTP 接口。浏览器使用本地会话访问控制台，Edge 媒体凭据只由控制台服务持有。
- 为 Debian 13 场馆开发环境补充模块级启动、构建、测试及合成录像验收说明。局域网远程访问、设备管理、任务操作和原片上传安排在后续切片。

## Capabilities

### New Capabilities

- `edge-venue-console` — 同机操作者的只读会话、Edge 健康展示、录像目录与浏览器回放。

### Modified Capabilities

## Impact

- 实施范围为 `apps/venue-console/` 和与首个可运行切片配套的 `deploy/venue/` 说明。模块维护独立依赖、锁文件与测试入口。
- Venue Console 消费 Edge Runtime 现有 `/healthz`、`/readyz` 及 ES-04 `/v1/local/recordings`、`/v1/local/recordings/{file_id}/content`，按现有提供方行为实现。跨模块接口及本地权限边界在 Apply 前由相关负责人评审。
- 评审基线为已合入 ES-04 的 `main` 提交 `b5916c624f86dfd6b7008ddf18187567ff5772c9`。任务 1.1 的三条边界已获 TG 有条件批准，1.2 可先使用 Mock。TG 已在 PR #22 正式确认三条边界。 [正式评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/22#pullrequestreview-6455708101) [接口与本地授权评审](interface-review.md) [ES-04 PR #17](https://github.com/TuIanL/zhiyong-swim-platform/pull/17) · [Notion ES-03](https://app.notion.com/p/ES-03-Edge-Station-41ef602574aa81679385dc114d5d6c6e)
