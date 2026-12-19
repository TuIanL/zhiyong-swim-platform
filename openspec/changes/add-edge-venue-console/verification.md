# ES-03 任务 1.2 验收

2026-12-19（北京时间），在独立 WSL 1 Debian 13.8（trixie，amd64）来宾的 Linux 文件系统中，由 `guest` 从本地 Git bundle 两次克隆同一候选。两次安装前均没有 `node_modules` 和 `dist`，验证前后 `git status --porcelain --untracked-files=all` 均为空。每次 `npm ci` 都使用新建的独立缓存。

- 开发基线 `640b4c44f9bfd4d5a08144edf6f51f0c40fce034`
- 实测候选 `cf70a3c656f3d9f87a0dd8a2f17ad10dc27c63b0`
- 实测模块树 `a397484cc1d2adbdf58f7d651d640cb49183a3f4`
- `package-lock.json` SHA-256 为 `eb7cc280ff2102c64cbfcb2272e4dc3526f5230de9aff2547bcd16506cd7c1e3`
- Git 2.47.3，Node.js 22.24.0，npm 10.9.9。Debian 软件包自带的 Node 在该 WSL 1 环境出现 `Exec format error`，实际使用了通过官方 `SHASUMS256.txt` 校验的 Linux x64 发行包。

## 安装和测试

在干净检出执行以下命令。`$test_root` 是每次运行单独创建的临时目录。

```sh
git status --porcelain --untracked-files=all
cd apps/venue-console
sha256sum package-lock.json
npm ci --cache "$test_root/npm-cache" --no-fund --no-audit
npm run lint
npm run typecheck
npm run build
npm test
npm run test:e2e
```

| 校验 | 两轮结果 |
| --- | --- |
| 锁定依赖安装 | `npm ci` 各安装 6 个包，退出码 0，锁文件无变化。 |
| lint、类型检查、构建 | 均退出 0，lint 检查 4 个源文件和测试文件。 |
| 模块测试 | 3 通过、0 失败、0 跳过，覆盖默认端口、合法边界和无效输入。 |
| HTTP E2E | 1 通过、0 失败、0 跳过，验证独立进程首页、合成状态、录像路径 `404`、非规范 `Host` 的 `400` 和非回环连接拒绝。 |

## 回环启动

用 `VENUE_CONSOLE_PORT=0 npm start` 启动独立进程，实际分配 `65265` 和 `63655`。两次对 `127.0.0.1` 请求首页和 `/api/v1/console/mock-status` 均返回 `200`，状态字段为 `alive=true`、`ready=true`、`state=ready`、`sync=paused`。分别用 `curl --noproxy '*' --connect-timeout 1 --max-time 2` 请求当时网卡的三个非回环 IPv4，全部无法连接。停止服务后，对回环端口的连接同样被拒绝。

来宾的 `ss -H -ltn` 未能返回监听条目。第二轮用宿主机 `netstat.exe -ano -p TCP` 独立复核该端口，唯一监听条目为 `TCP 127.0.0.1:63655 LISTENING`。

在 Windows 实施 worktree 执行 `openspec validate add-edge-venue-console --strict`、`openspec validate --specs --strict` 和 `git diff --check`，全部通过，主规格 9 通过、0 失败。

本轮覆盖 Mock 项目入口和 HTTP 冒烟。浏览器播放、真实 Runtime、Edge 全量回归和现场部署按 2.x–4.x 验收。1.1 的 TG 原回复链接待补。 [任务清单](tasks.md) · [接口评审](interface-review.md)
