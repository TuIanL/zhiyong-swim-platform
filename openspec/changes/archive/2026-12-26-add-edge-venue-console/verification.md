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

## 任务 2.2 Edge 健康状态

2026-12-19（北京时间），在 WSL 1 Debian 13.8 amd64 的 Linux 文件系统中，由 `guest` 从 Git bundle 干净检出候选 `1005057392e99debf87062df41d4adb83f049bd2`。控制台模块树为 `e3d09044e72f1bfe79d6dc4006402e499cbe6b14`，未改动的 Edge 模块树为 `5766eca88014ee617dcc2641d4e48b07dfd41f44`，基线为 `main@640b4c4`。验证前后工作区均干净。使用 Node.js 22.24.0、npm 10.9.9、Python 3.13.5 和 Git 2.47.3。Edge 从同一检出的源码安装到独立 venv，按 `services/edge-runtime/requirements-dev.lock` 安装，`pip check` 通过。

在 `apps/venue-console/` 执行以下命令，使用新建的 `$work/npm-cache`。锁文件与 2.1 的 SHA-256 相同。17 项模块测试和 1 项 HTTP E2E 全过，0 失败、0 跳过。

```sh
npm ci --cache "$work/npm-cache" --no-fund --no-audit
npm run lint
npm run typecheck
npm run build
npm test
npm run test:e2e
```

| 验收项 | 实测结果 |
| --- | --- |
| 存活和未就绪 | 实际 `edge-runtime serve --port 0` 在无账本时 `/healthz` 为 `200`，`/readyz` 为 `503`。控制台状态接口返回 `200`，仅含 `alive=true`、`ready=false`、`state=recovery_required`、`sync=paused`。页面同时显示「存活」和「未就绪」。 |
| 连接失败 | 停止同一 Edge 进程，保留控制台原会话。状态接口返回 `503 runtime_unavailable`，页面显示连接失败，旧的存活、账本和同步值改为「未确认」。 |
| 无效响应与超时 | 回环 HTTP 夹具的非 JSON、坏 JSON、无效状态、状态码与 `ready` 矛盾、重定向和超限正文统一返回 `502 runtime_invalid_response`。读取超时返回 `504 runtime_timeout`，上游连接关闭。错误详情未进入响应。 |
| 本地就绪但同步暂停 | 在原端口重启实际 Runtime，使用隔离合成账本和原隔离身份。`/readyz` 变为 `200`，控制台返回 `alive=true`、`ready=true`、`state=ready`、`sync=paused`。 |
| 恢复后重新检查 | 从停服页面读取「重新检查」表单的 `GET /` 目标，使用原会话请求。新页面显示「存活」「就绪」「已暂停」，连接失败提示消失。通过 HTTP 验证页面更新，Chromium 播放整链由 4.1 验收。 |
| 访问与字段边界 | 未登录和跨源访问没有触发健康上游请求。已授权请求只访问 `/healthz` 和 `/readyz`，不转发浏览器的 Authorization 或 Cookie，响应去除诊断字段与标识。 |

真实联测中，控制台以 `VENUE_CONSOLE_EDGE_PORT=<实际回环端口>` 启动，Edge 全程使用 `EDGE_PROFILE=isolated`。WSL 1 的 `renameat2(RENAME_NOREPLACE)` 对正式初始化的发布步骤返回 `EINVAL`。验收脚本使用成功完成迁移和身份校验的暂存 SQLite 文件，另以只读方式复核账本与 `PRAGMA integrity_check`，仅为隔离测试布置账本后启动原有 Runtime。没有调整产品的发布或存储逻辑。

Windows 实施 worktree 的 `openspec validate add-edge-venue-console --strict`、`openspec validate --specs --strict` 和 `git diff --check` 全通过，主规格 9 通过、0 失败。TG 原回复链接继续待补。

## 任务 3.1 ES-04 录像目录

2026-12-19（北京时间），在 WSL 1 Debian 13.8 amd64 的 Linux 文件系统中，以 `guest` 从 Git bundle 干净检出候选 `6e770d31064c1dba3ec14198453a3a9817901c9f`。控制台模块树为 `6df6721985296c314684ca7836dd8cf27c4862ad`，Edge 模块树为 `5766eca88014ee617dcc2641d4e48b07dfd41f44`，基线 `main@640b4c4`。运行前后工作区均干净。使用 Node.js 22.24.0、npm 10.9.9 和 Python 3.13.5。Edge 从同一检出的源码安装到隔离 venv，使用 `services/edge-runtime/requirements-dev.lock`，`pip check` 通过。

在 `apps/venue-console/` 执行下列命令，`$work/npm-cache` 为本次新建的安装缓存。锁定安装 6 个包，锁文件 SHA-256 仍为 `eb7cc280ff2102c64cbfcb2272e4dc3526f5230de9aff2547bcd16506cd7c1e3`。24 项模块测试和 1 项 HTTP E2E 通过，0 失败、0 跳过。

```sh
npm ci --cache "$work/npm-cache" --no-fund --no-audit
npm run lint
npm run typecheck
npm run build
npm test
npm run test:e2e
```

实际 ES-04 以 `EDGE_PROFILE=isolated edge-runtime serve --local-media --port 0` 首次启动，控制台通过 `VENUE_CONSOLE_EDGE_PORT` 连接分配的回环端口。操作员登录密钥与媒体 Token 都是本次生成的合成值，经环境变量传给对应进程。保留同一个控制台会话，在原端口切换 ES-04 的媒体模式和 Token。

| 验收项 | 实测结果 |
| --- | --- |
| 分页和排序 | 实际 ES-04 返回 3 条合成发布记录，包含相同账本时间及小数秒。`limit=1` 读取三页，控制台每页顺序与游标和 ES-04 直接响应一致，保留设备、账本时间、预期字节数；3 个标识无重复，末页 `next_cursor=null`。模块测试也验证下一页链接及末页停止。 |
| 空列表 | 空账本返回 `200`、`items=[]` 和 `next_cursor=null`。控制台目录显示「暂无已发布录像」。 |
| 媒体关闭 | 实际 Edge 未传 `--local-media` 时固定目录路由返回 `404`，控制台返回 `503 media_unavailable`，目录提示媒体服务不可用。 |
| Token 失配 | 实际 Edge 返回 `401`，控制台返回 `502 media_unavailable`，无 `WWW-Authenticate`，原控制台会话仍可读取健康状态。 |
| 同源回放地址 | 三条记录的 `content_url` 都由 `file_id` 生成，解析后与控制台同源。模块测试验证恶意上游路径被舍弃，访问保留内容地址返回 `404` 且不触发上游内容访问。 |
| 请求与脱敏 | 模块测试验证匿名、跨源和无效分页的拒绝，默认 20 条，缺配置、连接失败和上游未就绪分流。目录代理只向固定上游发送服务端 Bearer，浏览器 Cookie、Authorization、上游诊断及凭据均不透传。 |

WSL 1 对 `renameat2(RENAME_NOREPLACE)` 返回 `EINVAL`。隔离台架使用 2.2 的账本夹具方式。合成文件先经过真实 FileStore 暂存校验，单进程夹具将暂存对象移入隔离对象目录，再由现有恢复检查和发布逻辑核对文件身份并提交 CaptureFact、FileRecord 和 Outbox。ES-04 的目录服务和 SQLite 查询使用未改动的产品代码。该夹具用于元数据验收，现场录制和流式播放按后续任务验证。

Windows 实施 worktree 的 `openspec validate add-edge-venue-console --strict`、`openspec validate --specs --strict` 和 `git diff --check` 均通过。主规格 9 通过、0 失败。TG 原回复链接继续待补。

## 任务 3.2 同源 MP4 回放

Edge Token 最短长度变更在 PR #23 合入 `main`，合并提交为 `49d7ab30bdb468c526ba4c11223acc23fe3a81be`。合并时分支包含最新 `main`，三项必需 CI 全部通过。使用已有本地有界并发分支，将该 `main` 合入后得到组合候选 `9fc0e32ab155d32f3812667f71bc90449852d562`，Edge 模块树为 `f84a57b4ac67011f563c12e9f0f79b4f04ca30d4`。 [PR #23](https://github.com/TuIanL/zhiyong-swim-platform/pull/23) · [TG 对 Token 变更的批准](https://github.com/TuIanL/zhiyong-swim-platform/pull/23#issuecomment-7877625204)

组合复验在 WSL 1 Debian 13.8 amd64 的 Linux 文件系统中从 Git bundle 干净检出。Edge 由 Python 3.13.5 按模块锁文件装入独立 venv，`pip check` 通过。合成 MP4 使用 FFmpeg 7.1.6。先用安装后的 `edge-runtime` 跑短凭据等 4 项启动拒绝用例，包含 31 字符边界。再运行 `test_media.py`、`test_media_http.py`、`test_media_playback.py` 和 `test_media_verification.py`，32 项通过。使用 32 字符 Token 启动后目录可访问。两条慢媒体流占满名额时，六次 `/healthz` 和 `/readyz` 最慢 `0.001` 秒，额外媒体请求在 `0.001` 秒返回 `503 media_busy`。客户端断开后约 `4.997` 秒回收媒体槽位、请求线程和文件描述符，停服在 `0.217` 秒内结束。Runtime 与 SQLite、FileStore 的关闭顺序和并发约束见 Edge README 的「本机媒体并发与关闭顺序」。

控制台从独立 Git bundle 干净检出 `962a7a4da9b471528512471f4e9aa601a50720b5`，模块树 `6da373f49bb958f9ffc0e286f7097d129341af16`。Node.js 22.24.0、npm 10.9.9。执行 `npm ci --cache "$work/npm-cache" --no-fund --no-audit`、`npm run lint`、`npm run typecheck`、`npm run build`、`npm test` 和 `npm run test:e2e`，29 项模块测试及 1 项 HTTP E2E 全过。锁文件 SHA-256 为 `eb7cc280ff2102c64cbfcb2272e4dc3526f5230de9aff2547bcd16506cd7c1e3`。

实际联测启动上述两个候选的回环进程，Edge 使用 `edge-runtime serve --local-media --port 0`，控制台经 `VENUE_CONSOLE_EDGE_PORT` 使用同一个上游。由 FFmpeg 生成合成 H.264 MP4，附加标准 `free` box 后发布到隔离 Runtime，大小 15 MiB。真实 HTTP 联测 1 项通过，两个 Git 检出在测试前后均干净。

| 验收项 | 实测结果 |
| --- | --- |
| 同源播放与完整字节 | 目录按 `file_id` 提供同源地址，播放页包含原生 `<video>` 控件。完整 `200` 的 15,728,640 字节摘要与合成源一致，响应体经 FFmpeg 解码成功。 |
| 单区间与越界 | `bytes=31-511` 返回 `206`，`Content-Range` 为 `bytes 31-511/15728640`，481 字节逐字节一致。越界 `416` 保留 `Content-Range: bytes */15728640`。 |
| 错误与会话 | 未登录和跨源请求返回 `401`、`403`。未知 ID 为 `404`。修改合成录像末字节后，第一次读取返回 `409 recording_unavailable`，阻断后返回 `404`，既有 CaptureFact 与 Outbox 保持一致，Edge 留下 `file_unavailable` 恢复记录。Edge Token 失配 `401` 映射为控制台 `502 media_unavailable`，无认证挑战头，同一会话仍可读健康状态。 |
| 断开与背压 | 主动断开后 `5.010` 秒收回 Edge 文件描述符。慢客户端保持连接且不继续读，上游在 `5.012` 秒因写入背压释放文件，控制台中止已发送 `206` 的下游连接。处理慢流期间控制台健康状态仍返回 `200`。模块测试另覆盖 `200/206` 上游截断及浏览器断开取消上游。 |

WSL 1 对 `renameat2(RENAME_NOREPLACE)` 返回 `EINVAL`。本轮只对独占临时夹具的账本初始化和合成文件发布使用已有兼容层。安装后的 Runtime 服务进程和控制台均使用产品代码。4.1 仍需用 ES-02 RTSP 录像和 Debian Chromium 实测解码、拖动与退出。

## 任务 4.1 Debian Chromium 整链验收

在现有 Debian 13.8 amd64 QEMU 虚拟机的 ext4 文件系统中，从两个 Git bundle 干净检出。控制台候选 `cf09d69e9c4b0756f7478929306127455905fefe`，模块树 `6da373f49bb958f9ffc0e286f7097d129341af16`。Edge 使用含已合入 Token 改动及本地有界并发的候选 `9fc0e32ab155d32f3812667f71bc90449852d562`，模块树 `f84a57b4ac67011f563c12e9f0f79b4f04ca30d4`。验证前后两个检出均干净。使用 Debian Chromium 156.0.8078.159、Node.js 22.24.0、npm 10.9.9、Python 3.13.5、FFmpeg 7.1.6 和 MediaMTX v1.22.1。

在已核对 Edge 锁定版本的 venv 中，用 `python -m pip install --no-index --no-build-isolation --no-deps --target "$work/edge-package" "$work/edge-build/services/edge-runtime"` 安装候选。沿用 `services/edge-runtime/tests/es02_bench/bench.sh`，依次执行 `check`、`fixture`、`serve`、`publish`，再运行 `python services/edge-runtime/tests/es02_bench/publication_smoke.py rtsp rtsp://127.0.0.1:18554/es02 "$work/fixtures"`。录像由真实 `edge_runtime.cli record` 录制、封口并发布，录像进程、合成推流及 MediaMTX 均在播放前退出。ext4 上的原子发布使用产品代码。

控制台执行 `npm ci --cache "$work/npm-cache" --no-fund --no-audit` 和 `npm run build`，锁文件摘要是 `eb7cc280ff2102c64cbfcb2272e4dc3526f5230de9aff2547bcd16506cd7c1e3`。验收以原录像数据目录运行 `python -m edge_runtime.cli serve --local-media --port 0`，控制台以 `node dist/server.js` 启动，通过环境变量连接同一回环端口。使用 `chromium --headless=new --remote-debugging-address=127.0.0.1 --remote-debugging-port=0` 和临时独立配置，以 DevTools Protocol 驱动实际 Chromium 页面、原生播放器鼠标操作和 HTTP 请求检查。操作密钥和 Token 为临时合成值，由环境变量注入。

| 合成文件 | 时长 | 体积 | SHA-256 | Capture / Outbox 序号 |
| --- | ---: | ---: | --- | --- |
| `c2568cba-9dac-480a-bd0a-cb9ecb01243a` | 10.00 秒 | 2,322,567 字节 | `00e8d876043fff730925f205da9de232abbffc6fc5c09d3a11f2f5fcb4940329` | `10ead50f-ab85-5efd-95e4-0a263ac04fc4` / `2` |
| `9af73fb4-9b8d-4fe6-a7cf-a3bfb20f4b8b` | 2.08 秒 | 496,498 字节 | `46534ee5a55b461029729409ce7875e6b06d5f36cc5888e2087ba4b2e601484e` | `a4fccca1-f2a2-5661-8861-79195a7037b0` / `3` |

`ffprobe` 独立复核两段均为 H.264、640×360、25 fps。两段均由账本目录找到，FileRecord 的采集标识、字节数和摘要与原文件、CaptureFact 和发布输出对应；CaptureFact 指向的两条 `capture.recorded` Outbox 消息与原发布输出的事件 ID、序号和负载相符。

| Chromium 验收项 | 实测结果 |
| --- | --- |
| 登录、健康和目录 | 从登录表单登录成功，健康状态为 `alive=true`、`ready=true`、`state=ready`、`sync=paused`。页面列出同一账本的两条录像，播放链接均同源。 |
| 原生播放和拖动 | 两段 `<video>` 均解码并推进时间。诊断采样分别已有 4 帧和 12 帧成功解码。向右拖动 Chromium 原生进度条，分别由 `2.114` 秒跳到 `7.248` 秒、由 `0.367` 秒跳到 `1.508` 秒并完成 seek。两个内容地址均观察到 `206` 和有效的 `Content-Range`。 |
| 退出后拒绝 | 点击退出后回到登录表单。Chromium 发起的健康、目录和内容请求都返回 `401`；以退出前会话再请求 `Range` 也返回 `401`。 |
| 独立故障夹具 | 在独立账本发布一份合成录像后改变末字节，保留文件长度与修改时间。Chromium 播放首次返回 `409`，界面显示「录像无法播放」，再次请求 Range 返回 `404`。故障响应没有发送媒体，文件保留，账本新增未解决的 `file_unavailable`，该夹具的 FileRecord、CaptureFact 和 Outbox 保持一致。 |
| 原账本复核 | 以只读 SQLite 事务比较验收前后全量行，2 条 FileRecord、2 条 CaptureFact、4 条 Outbox 完全一致。两个原始对象 SHA-256 一致。原账本快照摘要为 `a8dc39f5592a9ee77571420d52ef3539599d3d978d5f237c34f485b25cb2a3d2`。 |

OpenSpec 变更及主规格在实施工作树执行 strict 校验。控制台和 Edge 全量回归的最终复跑属于 4.2。

## 任务 4.2 Debian 回归与回退验收

在 Debian 13.8 amd64 QEMU 的 ext4 上分别用 Git bundle 新克隆，验收前后均检查 `git status --porcelain --untracked-files=all`。远端基线 `main@49d7ab30bdb468c526ba4c11223acc23fe3a81be`，控制台与场馆运行说明候选 `568e5cd863e9638519b57f6aedd87857b7f99289`。控制台模块树 `6da373f49bb958f9ffc0e286f7097d129341af16`。PR 检出的 Edge 树 `be251d55523ac10f311ac62f0887169a41cd5a03`，独立有界并发候选 `9fc0e32ab155d32f3812667f71bc90449852d562` 的 Edge 树 `f84a57b4ac67011f563c12e9f0f79b4f04ca30d4`。两个候选均包含当时最新 `main`。

工具版本为 Node.js 22.24.0、npm 10.9.9、Python 3.13.5、Chromium 156.0.8078.159、FFmpeg 7.1.6 与 OpenSpec 2.1.1。

在 `apps/venue-console` 使用临时 npm 缓存执行 `npm ci --cache "$work/npm-cache" --no-fund --no-audit`，按原锁文件安装。锁文件 SHA-256 为 `eb7cc280ff2102c64cbfcb2272e4dc3526f5230de9aff2547bcd16506cd7c1e3`。

```sh
npm run lint
npm run typecheck
npm run build
npm test
npm run test:e2e
```

lint、类型检查和构建均通过。模块测试 29 项，HTTP E2E 1 项，均无失败或跳过。

在两个 Edge 检出分别核对模块锁定依赖与 `pip check`。从对应检出构建并安装到各自独立目录，确认 `edge_runtime` 从安装包导入。对两个检查目录都以 `python -m pytest -q -ra -p no:cacheprovider -o junit_family=xunit1 --basetemp "$work/$candidate-pytest" --junitxml "$work/$candidate-edge.xml" services/edge-runtime/tests` 运行全套测试。

| Edge 被测版本 | 通过 | 失败 | 跳过 | 用时 |
| --- | ---: | ---: | ---: | ---: |
| PR #22 携带的已合入 Edge 基线 | 201 | 0 | 0 | 434.69 秒 |
| 独立媒体有界并发候选 `9fc0e32` | 202 | 0 | 0 | 416.77 秒 |

在 Debian 上运行 `openspec validate add-edge-venue-console --strict`、`openspec validate --changes --strict`、`openspec validate --specs --strict`。ES-03 变更有效，6 项变更与 9 项主规格通过。全仓检查报告一条既有 Cloud 变更的归档提示，`add-cloud-sync-inbox-and-projection` 的 `cloud-media-sync-request` 目标主规格尚未建立。该提示没有导致 strict 失败。

### Chromium 与账本复验

沿用 4.1 的 ES-02 `bench.sh` 和 `publication_smoke.py`，用有界并发候选再次实际发布两段 H.264 RTSP 录像，时长 10.00 秒和 2.52 秒，大小 2,322,567 和 598,331 字节。启动回放前，确认录制进程、推流和 MediaMTX 已退出。

`publication_smoke.py` 结束时主动撤销录制任务。首次启动 Edge 后协调线程补写预期的 `training_task.finished`（序号 4），原两条 FileRecord、两条 CaptureFact 和三条已有 Outbox 未变。确认任务已完结后重新取只读账本快照，再执行 Chromium 及故障复验。

Chromium 登录后看到两条目录记录，健康状态为本地就绪并同步暂停。两段均产生有效 `206` 且成功解码，原生拖动分别从 `1.599` 秒跳到 `7.248` 秒、从 `0.363` 秒跳到 `1.827` 秒。退出后健康、目录、回放和旧 Cookie 的 Range 请求均返回 `401`。独立故障夹具仍返回 `409` 后 `404`，无媒体字节，恢复记录为 `file_unavailable`。完成所有请求后，对照原账本的两条 FileRecord、两条 CaptureFact、四条 Outbox 和两个对象摘要，均与任务完结后的基线一致。账本快照 SHA-256 为 `91d1836973f5ccdc5cbbdfbb781e7535f2d5a79b15e3f8d1fdf9305a90c189c6`。

### 开发启动与回退

用独立隔离账本复核 [场馆启动与回退说明](../../../../deploy/venue/README.md)。从 PR 候选安装的 Edge 执行 `serve --local-media`，控制台执行 `npm start`，均分配临时回环端口。登录查到录像，经控制台请求 32 字节获 `206`。仅停止控制台后，其回环端口拒绝连接，Edge `/readyz` 仍为 `200`，直连同一录像 Range 仍为 `206`。使用原数据目录重新运行 Edge `serve`，去掉 `--local-media` 后仍就绪，目录返回 `404`。停服后 `edge-runtime verify-files` 退出码为 `0`，原 FileRecord、CaptureFact、Outbox 和录像 SHA-256 与启动前一致。以带清单和证据的最终提交再次在 Debian 检出复核 strict 和代码树一致性。

## 独立 Verify 修复录像目录繁忙映射

独立 Verify 在 `21b3462` 发现，Edge 已就绪时，目录把 `503 media_busy` 错误映射为 `runtime_not_ready`。修复后，目录与回放共用同一分类，`media_busy` 和 `server_busy` 均映射为 `503 media_busy`。目录显示「媒体服务繁忙，请稍后重试」，Edge 未就绪仍返回 `503 runtime_not_ready`。回归覆盖 API、目录页、不透传上游错误详情和原会话重试。

控制台候选 `1f9567714736421b3802e482a393f32a7a51ca46`，模块树 `a016df822f0b5046ba4e5ca2e321d79a4eed943e`，基线 `main@49d7ab30bdb468c526ba4c11223acc23fe3a81be`。在 Debian 13.8 WSL 的干净检出用 Node.js 22.24.0 和 npm 10.9.9 执行 `npm ci`、`npm run lint`、`npm run typecheck`、`npm run build`、`npm test` 和 `npm run test:e2e`。30 项模块测试和 1 项 HTTP E2E 全过，0 失败、0 跳过。

在 Debian 13.8 QEMU ext4 上再次干净检出同一候选，用已安装的独立 Edge 有界并发候选 `9fc0e32ab155d32f3812667f71bc90449852d562` 启动 `serve --local-media`。用隔离账本发布一个 15 MiB 的合成 MP4，启动控制台，通过只读会话请求页面和 API。

| 场景 | 实测 |
| --- | --- |
| 两条慢媒体连接占满 Edge 媒体名额 | Edge 与控制台目录均返回 `503 media_busy`，健康仍为 `ready=true`，目录显示繁忙提示。断开测试连接并释放文件引用后，原控制台会话重试目录返回 `200`。 |
| Edge 使用未初始化的独立数据目录 | Edge 目录返回 `503 recordings_unavailable`，控制台目录返回 `503 runtime_not_ready` 并显示未就绪，健康为 `ready=false`。 |

Debian 原生台架的 `openspec validate add-edge-venue-console --strict`、`openspec validate --specs --strict` 均通过，主规格 9 项通过。两套检出保持干净。Edge 有界并发候选仍需独立 PR、TG 审核与必需 CI，合入后再组合复验。最短 Token 依赖已由 PR #23 合入。

## TG 评审整改复验

任务 1.1 已回填 TG 在 #22 对原候选 `b9db5db` 的三项边界确认。此次评审另要求修复会话失效后的活跃媒体流，并加上 Node 22 的控制台 CI。 [TG 正式评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/22#pullrequestreview-6455708101)

每个控制台会话持有独立的中止信号。退出、替换或达到 30 分钟绝对有效期会撤销对应会话，并中止该会话的上游 HTTP 请求及活跃下游媒体响应。绝对有效期由服务端定时触发。退出前的 Cookie 继续由既有只读权限校验拒绝。仓库工作流增加独立的 Venue Console Node 22 作业，执行锁定安装、lint、类型检查、构建、模块测试和 HTTP E2E。

在干净的 Debian 13.8 WSL 检出，基于 `main@9cce1fd` 验证候选 `a554b834689712434e82fc546438b9e01689a3f7`，控制台树 `b5259057c8444375bfff12e2d9bcaaf6504158a2`。Node.js 22.24.0、npm 10.9.9。执行 `npm ci`、`npm run lint`、`npm run typecheck`、`npm run build`、`npm test` 和 `npm run test:e2e`，33 项模块测试和 1 项 HTTP E2E 通过。新增三条回归覆盖退出、替换和无后续请求时的绝对到期，均观察到旧响应截断、上游连接关闭和旧 Cookie 被拒绝。会话替换用例还确认，旧 Cookie 请求退出时，新会话的流继续完整传输。绝对到期用例使用受控时钟，媒体上游为独立回环夹具。

真实 Runtime 组合验收待 Edge PR #26 合入后在 Debian 新 `main` 上进行，覆盖连续 Range、Chromium 暂停超过 12 秒后恢复及定位。会话整改和共享 CI 需 TG 对本轮提交复审。

## #26 合入后的 Debian 13 真实回放组合验收

本地验收提交 `28aa92562f4842bafcbe7fd8aa8350da4fce2900` 同时包含 #22 远端整改提交 `e95132cf3d2f2681e9fd68dc61134b5b5ee267c8` 和已合入 #26 的 `main@86b21efdad55af7ec13249174ea91ed9211f6db0`。控制台模块树 `b5259057c8444375bfff12e2d9bcaaf6504158a2`，Edge 模块树 `35f126caa97d8784732bcb11deedbfde5540f464`，分别与 #22 整改提交及合入后的 `main` 一致。 [TG 整改复审](https://github.com/TuIanL/zhiyong-swim-platform/pull/22#pullrequestreview-6470664262) · [组合验收授权](https://github.com/TuIanL/zhiyong-swim-platform/pull/22#issuecomment-7972444539)

在既有 Debian 13.8 amd64 QEMU 台架的 ext4 干净检出运行。Python 3.13.5、FFmpeg 7.1.6、MediaMTX v1.22.1、Node.js 22.24.0、npm 10.9.9、Chromium 156.0.8078.159。核对锁定依赖并安装本次检出的 Edge。控制台执行 `npm ci --cache "$cache" --prefer-offline --no-fund --no-audit` 和 `npm run build`，实际包锁 SHA-256 为 `eb7cc280ff2102c64cbfcb2272e4dc3526f5230de9aff2547bcd16506cd7c1e3`。`openspec validate add-edge-venue-console --strict` 和 `openspec validate --specs --strict` 均通过，主规格 9 项。

使用 `services/edge-runtime/tests/es02_bench/bench.sh` 的 `check`、`fixture`、`serve`、`publish` 入口，运行 `python services/edge-runtime/tests/es02_bench/publication_smoke.py rtsp rtsp://127.0.0.1:18554/es02 "$work/fixtures"`。两段录像由实际 RTSP 输入录制并发布。开始验收前，已停止录制和推流、等待录制任务完结并获取只读账本快照。以原数据目录启动 `python -m edge_runtime.cli serve --local-media --port 0`，控制台以 `node dist/server.js` 接入匹配的回环端口。通过 Chromium DevTools Protocol 驱动实际浏览器 `<video>`，使用原生时间轴鼠标拖动。测试凭据经环境传入进程。

| 录像 | 时长 | 大小 | SHA-256 |
| --- | ---: | ---: | --- |
| `dd30bcff-b61e-4124-ad23-0b1c3d46f1a1` | 10.00 秒 | 2,322,567 字节 | `2692a0c19fed681deb5f08e991712eb630e6a5e9d68b20572386f13fca788923` |
| `e119748d-beb9-407e-956a-bb4c0b70f843` | 2.96 秒 | 699,423 字节 | `e502924da6ab91a9ff3227da254e93030ffb624e39cdf3a1289f1831f0f6d9a9` |

- 连续 Range 请求。已登录 HTTP 客户端对每段录像依次读取 6 个区间，包含前向、返回前部与文件尾部，共 12 次 `206`。每段响应均为 1,024 字节，`Content-Range`、长度和内容逐字节匹配原文件。
- Chromium 长暂停恢复。10 秒录像在 `1.2177` 秒处暂停，等待 `14.016` 秒，进度保持 `1.2177` 秒。继续播放推进到 `1.5217` 秒并新增 7 帧已解码画面，再通过原生时间轴拖动到 `7.2483` 秒。另一段也可从 `0.4117` 秒定位到 `2.1455` 秒。两段都观察到有效 `206`。退出后健康、目录、内容和旧 Cookie 的 Range 请求均返回 `401`。
- 独立损坏录像夹具验证首次播放返回 `409`，后续返回 `404`，媒体正文发送量为 0，产生 `file_unavailable` 恢复记录。两段原 RTSP 录像的 SHA-256 保持一致，原账本 2 条 FileRecord、2 条 CaptureFact 和 4 条 Outbox 与验收前快照相同，快照摘要 `657bff5aa3cd7a16064764798a7388af609b577d383e2f4cf7e12780598173e2`。

在同一组合候选下运行 Edge 的 `test_media_playback.py` 与临时回归夹具 `test_console_live.py`，使用 `python -m pytest -q -ra -s -p no:cacheprovider -k 'saturates_only_media or releases_stream or test_installed_console'`。4 项通过，7 项按选择条件排除。控制台 `node --test test/playback.test.mjs` 8 项通过，包含退出、会话替换、绝对到期及取消上游的回归。

| 资源检查 | 实测 |
| --- | --- |
| Edge 两路慢流占满媒体名额 | 健康检查最慢 `0.007` 秒，超限 `0.006` 秒返回 `503 media_busy`，断开后 `0.014` 秒回收，停服 `0.325` 秒退出。 |
| 已安装控制台与已合入 Edge 的真实流 | 独立 15 MiB 合成 MP4 的完整正文 SHA-256 匹配，验证 `200/206/416`。客户端断开后 `0.026` 秒释放 Edge 文件描述符。慢客户端产生背压时，下游收到截断，Edge 于 `5.340` 秒释放文件描述符，健康状态仍可读取。 |
| 播放中退出 | 真实流已发送 `206` 后退出，控制台中断下游，`0.041` 秒释放 Edge 文件描述符。旧 Cookie 返回 `401`，新会话可以请求预期 Range。 |

浏览器暂停实测使用原生播放器的正常缓冲行为。主动施加背压和验证连接截断使用独立真实 HTTP 流夹具。此次复验为回环、合成录像和本地账户，范围为组合验收所需的播放与传输回归。

## PR 合并记录

最终候选 `8610edfd1545382d0adbbc88ee34cd90664d8896` 的必需 CI 与 Venue Console Node 22 作业通过。TG 在最终评审中批准该提交，并补测一段 16,027,391 字节的 30 秒合成录像，确认部分缓冲时暂停约 16 秒造成原请求中断，恢复后 Chromium 自动发起新 Range 并播至结尾。TG 合并 PR #22 后，主分支提交为 `12855565ed563eecce6607d9824e7c5b38aea00f`。 [最终评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/22#pullrequestreview-6504557413) · [CI 检查](https://github.com/TuIanL/zhiyong-swim-platform/pull/22/checks) · [合并提交](https://github.com/TuIanL/zhiyong-swim-platform/commit/12855565ed563eecce6607d9824e7c5b38aea00f)
