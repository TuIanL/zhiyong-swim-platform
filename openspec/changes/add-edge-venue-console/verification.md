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

## 任务 2.1 本机会话与授权边界

2026-12-19（北京时间），在独立 WSL 1 Debian 13.8 amd64 来宾中，以 `guest` 从本地 Git bundle 克隆实测候选 `cfb4ad4be2163ec59504f2b58ef3e5d8e47b9051`。模块树为 `42b6284131ddad928c3402518ac48a428aaf5f71`，仍基于远端 `main@640b4c4`，Node.js 22.24.0、npm 10.9.9、Git 2.47.3。验收前后 Git 工作区均干净。使用新缓存执行 `npm ci --cache "$work/npm-cache" --no-fund --no-audit`，安装 6 个包，锁文件 SHA-256 与 1.2 一致。

在 `apps/venue-console/` 执行 `npm run lint`、`npm run typecheck`、`npm run build`、`npm test` 和 `npm run test:e2e`，全部退出 0。模块测试 11 通过，HTTP E2E 1 通过，0 失败、0 跳过。

| 验收项 | 实测结果 |
| --- | --- |
| 登录与只读会话 | 无 Cookie、无效 Cookie 和错误密钥返回 `401`。有效密钥返回 `204`，Cookie 包含 `Path=/`、`HttpOnly`、`SameSite=Strict` 和 `Max-Age=1800`，且无 `Domain`。成功后合成状态返回 `200`，写入请求未开放。 |
| 到期、替换及退出 | 用可控单调时钟驱动真实 HTTP 路由。1,799,999 ms 仍可读，1,800,000 ms 返回 `401`，读取没有延长期限。重新登录替换旧 Cookie，独立服务实例拒绝旧 Cookie。退出返回 `204`、清除 Cookie，旧 Cookie 返回 `401`。 |
| Host 与 Origin | `localhost` 返回 `400`。缺失、`null` 或端口不符的登录 Origin 被拒绝，跨源退出返回 `403`，原会话仍有效。模拟带 Cookie 的浏览器媒体请求被 Fetch Metadata 拒绝，检查到 CORP `same-origin` 与禁止嵌入的 CSP。 |
| 登录限流 | 5 次凭据失败后返回 `429` 和 `Retry-After: 30`。验证第二组等待 60 秒、最多 300 秒、等待期满、成功后重置及无失败 15 分钟重置。非法 JSON、超长请求和错误类型只有固定的 `400`、`413` 或 `415`。 |
| 泄漏与上游隔离 | E2E 以随机合成操作密钥和 Edge Token 启动子进程，通过构建产物、HTTP 页面和脚本、成功与错误响应头及正文、URL、stdout/stderr 和 Linux `/proc/<pid>/cmdline` 检查。会话标识只出现在授权的 Cookie 交换中。隔离 Mock Edge 探针收到 0 次 TCP 连接，包含拒绝请求。 |

使用临时操作密钥从环境执行 `VENUE_CONSOLE_PORT=0 npm start`，实际监听 `127.0.0.1:63618`，宿主机 `netstat.exe -ano -p TCP` 对该端口只记录一条回环监听。独立请求得到登录页 `200`、匿名读取 `401`、登录 `204`、已授权读取 `200`、退出 `204`、旧 Cookie `401`。E2E 对来宾可见的非回环 IPv4 连接尝试全部失败，手动停服后回环端口关闭。

在 Windows worktree 运行 `openspec validate add-edge-venue-console --strict`、`openspec validate --specs --strict` 和 Git diff 检查，变更与 9 份主规格全部通过。真实 Runtime 接入和 Chromium 播放整链验收分别由后续任务覆盖。TG 原回复链接继续待补。
