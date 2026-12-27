# ES-03 任务 1.1 接口与本地授权评审

请项目负责人 TG（`TuIanL`）与 Edge Runtime／Venue Console 负责人 Mike 确认下方三项决定及两个接入前事项。Mike 已于 2026-12-14 确认决定 1–3，据 2026-12-16 交接转贴，TG 基于 `main@b5916c6` 有条件批准决定 1–3，允许 1.2 先用 Mock 推进。TG 已在 PR #22 正式确认三条边界。 [正式评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/22#pullrequestreview-6455708101)

## 提供方基线

本材料已对照 `main` 提交 `b5916c624f86dfd6b7008ddf18187567ff5772c9` 的 Edge CLI 与录像服务。TG 已批准 ES-04 的回环、显式启用和 Bearer 保护，范围为同机台架客户端。控制台接入的接口版本、会话与权限在本次评审。 [ES-04 实现 PR](https://github.com/TuIanL/zhiyong-swim-platform/pull/17) · [TG 的意见](https://github.com/TuIanL/zhiyong-swim-platform/pull/17#issuecomment-7667903183) · [主规格与归档 PR](https://github.com/TuIanL/zhiyong-swim-platform/pull/18)

## 决定 1　接口版本与兼容边界

建议在 Venue Console 的同源服务下使用 `/api/v1/console/`。服务读取运维配置的一个本机 Edge Runtime，按固定路径和经校验的 `file_id` 构造上游请求。上游可以兼容增加字段，现有必需字段或状态语义变更需重新评审。实施时从包含 ES-04 的最新 `main` 验证已有 ES-02 录像的兼容性。

| 浏览器到控制台 | 已合并的 Edge Runtime 接口 | 需保持的行为 |
| --- | --- | --- |
| `GET /api/v1/console/status` | `GET /healthz`，`GET /readyz` | 仅投影 `alive`、`ready`、`state`、`sync`。`/readyz` 未就绪返回 `503`。界面分别显示未就绪、连接失败和本地就绪但云同步 `paused`。 |
| `GET /api/v1/console/recordings` | `GET /v1/local/recordings` | `limit` 默认 20，范围 1–50。把 `cursor` 作为不透明值转发，沿用上游顺序和末页 `next_cursor=null`。按 `file_id` 构造同源回放链接，显示设备、账本时间、预期大小。 |
| `GET /api/v1/console/recordings/{file_id}/content` | `GET /v1/local/recordings/{file_id}/content` | 保留 `200`、`206`、`416` 和对应媒体、长度与范围响应头。有背压地流式转发，客户端断开时取消上游请求。文件引用、16 MiB 上限、SHA-256 和故障记录仍由 Edge 执行。 |
| `POST /api/v1/console/session`，`DELETE /api/v1/console/session` | 控制台服务独立管理 | 建立和撤销浏览器会话，要求精确同源。 |

未登录或会话无效时返回 `401`，全程在控制台判定。有效会话下遇到上游媒体关闭或凭据失配，界面显示媒体服务不可用。单条录像不可用时显示受控错误，越界沿用 `416`。浏览器响应只包含允许字段及脱敏错误。逐件 `/verification` 由 ES-04 提供，首个界面验收聚焦目录和播放。

## 决定 2　本机操作员会话

- 控制台和 Runtime 均绑定 `127.0.0.1`。控制台验证本机 `Host`，登录和退出要求 `Origin` 精确匹配控制台地址。媒体请求拒绝跨源浏览器上下文，响应约束跨源资源加载和页面嵌入。
- 首版为一个本机只读操作员角色。登录密钥与 Edge 媒体 Token 独立配置。建议采用服务端管理的随机会话标识，绝对有效期 30 分钟，退出和服务重启后失效。浏览器使用仅当前主机的 `HttpOnly`、`SameSite=Strict` Cookie。登录失败限流，受保护响应使用 `Cache-Control: no-store`。
- Edge 媒体 Token 仅由控制台服务端保管，并作为上游 `Authorization: Bearer` 请求头使用。缺少操作员密钥时，控制台拒绝启动。媒体 Token 缺省或留空时，控制台仍可启动，登录后可查看健康状态。录像目录和回放返回 `503 media_unavailable`，控制台不向 Edge 发起媒体请求。验收检查浏览器请求和响应、前端构建产物及日志内均无 Edge Token。

## 决定 3　读权限与数据归属

会话只能读取当前配置的 Runtime 的健康、录像目录及内容。媒体可用性按照 Runtime 的 Tenant/Site/Node 绑定、FileStore 与恢复阻断判定。控制台以 `file_id` 经 HTTP 读取，账本、录像和恢复诊断归 Runtime 负责。局域网、TLS、多角色身份及原片上云各自单独评审。后续上云须先有匹配的按需同步请求，创建上传意图时携带 `media_sync_request_id` 和 `capture_id`。 [PR #16 契约 §3.1](https://github.com/TuIanL/zhiyong-swim-platform/blob/671c1439c3bd3514bf8197d810cda44971b7a784/docs/contracts/cloud-capture-media.md#31-按需同步请求门槛)

## TG 提出的接入前事项

| 已核对的现状 | 建议与验收时点 |
| --- | --- |
| ES-04 启动校验接受合法字符集内的短 Token | 建议控制台为两类凭据设至少 32 字符的配置下限，分别生成高熵值。若提高 Runtime 自身的最低长度，单独评审提供方的兼容性及已有短值的轮换。 |
| 单线程 `HTTPServer` 中，一次媒体发送有约 10 秒预算，健康请求与媒体请求排队 | 建议真实回放接入前独立评审 Edge 有界并发，保留健康请求处理能力。1.2 先验证项目入口，接入真实 Runtime 回放前用同机验收覆盖播放期间健康响应、并发上限、断开及退出后资源释放。 |

## 确认与验收

| 评审人 | 待确认内容 | 结论 |
| --- | --- | --- |
| TG（项目负责人） | 批准决定 1–3 的接口版本、同机会话及读权限，确认凭据强度和有界并发的处理时点。 | 有条件批准（2026-12-16 交接转贴），TG 已在 PR #22 正式确认三条边界。 [正式评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/22#pullrequestreview-6455708101) |
| Mike（Edge Runtime／Venue Console 负责人） | 确认决定 1–3 的接口版本、本机会话和只读权限边界。 | 已确认（2026-12-14） |

1.1 已依据 TG 在 #22 的正式评审关闭。实施基线 `640b4c44f9bfd4d5a08144edf6f51f0c40fce034` 与评审基线 `b5916c6` 之间的 `services/edge-runtime/` 无差异。真实回放接入前，先合入独立的 Runtime 媒体 Token 最短 32 字符变更，再验收媒体有界并发、健康检查 ≤1 秒、超限 503、断开和退出后释放线程及文件引用，并记录 Runtime、SQLite 和 FileStore 的线程安全。1.2 在干净 Debian 13 检出验证锁定依赖安装、lint、类型检查、构建、测试入口和 `127.0.0.1` 回环启动。登录和代理的功能验收沿用后续任务。 [任务清单](tasks.md)
