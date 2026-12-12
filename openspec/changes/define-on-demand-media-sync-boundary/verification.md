# Apply 验证记录｜define-on-demand-media-sync-boundary

- Apply 实施：Codex（本机，至额度用完）＋ Claude（接手完成，2026-12-11）。本文件不是独立 Verify 报告；独立 Verify 须由另一个会话完成。
- 基线：Propose `56fbd52`（基于 main `2d1dfa3`）；实施分支 `claude/project-thread-p8jweu`。
- 正式 Apply 报告：[docs/verification/on-demand-media-sync-boundary-apply.md](../../../docs/verification/on-demand-media-sync-boundary-apply.md)。

## 1. Notion 卡验收矩阵（tasks 4）

| 卡片验收项 | 本次结果 | 证据 | 差距 |
| --- | --- | --- | --- |
| 1. 匿名拒绝 | 通过（SQLite） | `test_anonymous_requests_are_rejected`；新增 `test_anonymous_asset_detail_is_rejected_without_media_fields`：无凭据/伪造凭据访问 Asset 详情与两个签发端点均 401，响应不含媒体字段 | — |
| 2. 跨机构拒绝 | 部分 | `test_cross_tenant_and_cross_site_are_not_found`（详情 404） | 签发端点的跨机构替换用例未补；下一步在 `test_media_transfer_storage.py` 补，由实施方（Claude）在本 Change 内补 |
| 3. 非授权场馆拒绝 | 部分 | 同上错场馆路径；场馆访问撤销覆盖 grant | 签发端点的无场馆访问 Coach 用例未补；下一步在 `test_media_transfer_storage.py` 补，由实施方补 |
| 4. 猜测路径拒绝 | 部分 | 私有桶能力检查；新增静态路由守卫（应用无 StaticFiles/媒体路径挂载） | 未签名对象 URL 直接请求零字节的 RustFS 断言未补；下一步在 `test_media_transfer_storage.py` 补，由实施方补 |
| 5. 冒用 `video_id` 拒绝 | 部分 | `test_asset_grant_is_limited_to_that_asset`（详情 404）；新增 RustFS 用例中无 grant 教练对同步 Asset 两个签发端点 404 | 持 A 资产 grant 换成 B 资产签发的用例未补；下一步在 `test_media_transfer_storage.py` 补，由实施方补 |
| 6. 合法 Range 播放 | 通过（CI「Isolated media transfer (RustFS)」@ ea71459 success） | 既有 RustFS 用例；`test_sync_request_reuses_ready_edge_asset` 对同步 Asset 播放 `Range: bytes=0-63` 断言 206/64 字节 | — |
| 7. 不走公开静态路径 | 通过（SQLite 本地；CI test、PostgreSQL 17 @ ea71459 success） | 新增 `test_media_storage_is_not_mounted_as_public_static_route`；签名响应 `private, no-store` 既有用例 | — |

## 2. 按需同步门槛覆盖（tasks 2–3）

`services/cloud/tests/test_media_sync_requests.py`（17 项含参数化，SQLite 本地全过；PostgreSQL 由 CI 执行）：

- 创建：S-manage（Owner、会话创建教练）可发起；仅 read-grant 403；匿名/节点凭据 401；非法用途 422；请求体带指纹/状态/截止 422；目标设备不属目标节点 404；设备停用 409；截止为服务端时间 +24 小时；创建不产生上传或 Asset。
- Edge 门槛：旧请求体 422；请求不存在 404；采集不符 409 `sync_request_mismatch`；同场馆非目标节点 404；拒绝后无 Asset/UploadSession。
- 指纹锁定：首个意图锁定 SHA-256/大小；同参换键复用同一对；异指纹/异大小 409 且不覆盖。
- 终态：撤回幂等保留首次终结时间；撤回后意图 409；截止时刻即失效并物化为 expired；已过期不能改为 revoked；撤回已绑定请求使未完成上传与 Asset 失败。
- 同采集：同时只允许一个未终结传输（409 `capture_upload_in_progress`）；失败后新请求可重新上传且旧绑定不变；不同采集不复用。
- 取消 Session：拒绝新同步意图与新请求。
- 读取权：请求与上传不授予无 grant 用户 Asset 详情或请求读取。
- 迁移：0005 在存在同步请求时拒绝降级并保持版本；0004 列入已发布迁移摘要。
- RustFS（CI）：真实 M3 校验后请求 fulfilled；同采集新请求直接复用 ready Asset 并采用已验证指纹；无 grant 教练签发 404；Range 206。

复核后补充（独立 Verify B2/M4）：

- 3.1 异指纹：`test_resign_refuses_when_locked_fingerprint_drifts`（SQLite/PG 共享，直接改库制造请求与 UploadSession 指纹不一致，补签 409 `sync_request_mismatch`，上传仍 uploading、请求仍 requested）；`test_sync_complete_refuses_when_locked_fingerprint_drifts`（RustFS，已确认分片后 Complete 与补签均 409，不产生完成作业）。SHA-256 与大小各一组。
- 2.4 并发：`test_postgresql_media_sync.py::test_concurrent_sync_intents_lock_one_fingerprint`，四个并发请求分两种模式（同键同参；换键且异 SHA-256 交替），断言只有一对 UploadSession/Asset、请求锁定的指纹与胜出上传一致。
- 3.2 竞态：`test_sync_finalize_races_preserve_serial_terminal_state`，撤回、Session 取消各与最终提交在两个 backend 上按两种顺序对撞（监控连接确认锁等待），断言先提交者终态保留、没有遗留 pending Asset；`test_sync_deadline_and_finalize_order` 以顺序执行覆盖请求截止与最终提交的两种先后（截止不是并发写入方，故未做双连接对撞）。
- 结果以本次推送的 CI 为准（见 Apply 报告）。

仍未覆盖：2.4 的「事务中途失败回滚不可见」专项断言；迁移保留历史数据的逐项断言（2.1）。

## 3. 云边交接（tasks 1.3）

交接给 Outbox/Inbox 工作项的最小字段：`media_sync_request_id`、tenant/site/session、`target_edge_node_id`、`target_device_id`、`capture_id`、`purpose`、`expires_at`、状态与履约 `asset_id`。约束：Cloud 保持请求权威；迟到/重放的交接须重新经 Cloud 准入；同步 v1 白名单不新增批准对象、原片、上传令牌或签名 URL；ACK 与 `capture.recorded` 不创建意图、不授予读取权。引用：`docs/contracts/cloud-edge-sync-v1.md` 的 D2（#event-envelope）、D3（#delivery）、Q5 B（#approved-media）。本次未修改同步契约文件。

## 4. 检查命令

记录于 Apply 报告。
