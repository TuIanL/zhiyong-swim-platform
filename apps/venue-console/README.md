# Venue Console

ES-03 任务 1.2 提供独立的 TypeScript 场馆控制台入口。Mock 模式只使用合成状态，不需要启动 Edge Runtime，也不需要本地操作员凭据或媒体 Token。

## 在 Debian 13 安装并运行

安装 Node.js 22 或更新版本及 npm。本轮实测使用 Node.js 22.24.0 和 npm 10.9.9。以下命令在仓库根目录执行。

```sh
cd apps/venue-console
npm ci
npm run lint
npm run typecheck
npm run build
npm test
npm run test:e2e
VENUE_CONSOLE_PORT=8080 npm start
```

启动后访问 `http://127.0.0.1:8080/`。`GET /api/v1/console/mock-status` 返回合成健康数据。`VENUE_CONSOLE_PORT` 默认 `8080`，设为 `0` 时由系统分配端口，实际地址以启动输出为准。服务固定监听 `127.0.0.1`，请使用该地址访问。按 Ctrl+C 停止服务。

模块测试覆盖端口配置。HTTP E2E 启动编译后的独立进程，访问入口和 Mock 接口，并检查回环地址及非回环连接拒绝。操作员登录、真实 Runtime 健康代理、录像目录和浏览器播放按 [OpenSpec 任务清单](../../openspec/changes/add-edge-venue-console/tasks.md) 逐步接入。
