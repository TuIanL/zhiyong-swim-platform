# Apply 验证记录｜define-on-demand-media-sync-boundary

- Apply 实施：Codex（本机，至额度用完）＋ Claude（接手完成，2026-12-11）。本文件保留 Apply 历史，独立 Verify 后的处理见正式报告第四节。
- 基线：Propose `56fbd52`（基于 main `2d1dfa3`）；实施分支 `claude/project-thread-p8jweu`。
- 正式 Apply 报告：[docs/verification/on-demand-media-sync-boundary-apply.md](../../../docs/verification/on-demand-media-sync-boundary-apply.md)。

## 1. 剩余验证补齐（2026-12-13）

TuIan 已同意先补验证。本轮基线为 `codex/on-demand-media-sync-verify@b5916c6`，含 PR #16（`671c143`）。仅记录本轮工作区证据，不归档、不合并、不更新 Notion。1.1 仍待 Mike 评审签认，G4 仍开放。历史 Apply 结果见下文，不能替代本轮 CI。推送后 [CI run 49115379838](https://github.com/TuIanL/zhiyong-swim-platform/actions/runs/49115379838)（提交 `3a1e587`）的 test、PostgreSQL 17 validation、Isolated media transfer (RustFS) 三项 job 均 success，原先标「待 CI」的各项已据此更新（Claude 复核，2026-12-13）。

### 4.1 / 4.2 七项验收矩阵

测试名均在 `services/cloud/tests/` 下。表中「双库」指 SQLite 和 PostgreSQL 17 完整入口的共享用例。「两个端点」指播放和下载 URL 签发。鉴权测试使用带已验证版本的 ready Asset 和记录 HEAD / 签名调用的假存储。真实存储相关断言由 CI 的 RustFS job 执行并通过。

| 验收项 | 本轮状态 | 基线复跑与增量证据 | 断言与范围 |
| --- | --- | --- | --- |
| 1 匿名拒绝 | 双库通过 | `test_anonymous_requests_are_rejected`、`test_expired_auth_is_rejected_before_head_or_sign`、`test_anonymous_asset_detail_is_rejected_without_media_fields`、`test_anonymous_ready_reads_never_touch_storage` | 保留 Session 和过期身份基线。补 ready 详情与两个端点，无凭据或伪造凭据均 401，无媒体字段、HEAD、签名或跳转。 |
| 2 跨机构 | 双库通过 | `test_cross_tenant_and_cross_site_are_not_found`、`test_cross_tenant_ready_reads_hide_existence` | 外机构身份访问原路径、替换机构、把外部 Asset ID 填入自己的机构和场馆。详情和两个端点均 404，逐路径与随机不存在 ID 比较响应正文完全一致，无 HEAD 或签名。 |
| 3 非授权场馆 | 双库通过 | 同上跨场馆基线、`test_site_access_and_membership_loss_override_unexpired_grants`、`test_site_loss_blocks_ready_reads` | 同机构 Coach 失去场馆访问后，有无旧 Asset grant 均不能获取详情或签发，均 404，无 HEAD 或签名。旧 grant 撤场馆访问前可读。 |
| 4 猜测路径 | App 双库通过，真实对象 CI 通过 | `test_guessed_app_paths_return_only_errors`、`test_media_storage_is_not_mounted_as_public_static_route`。RustFS 的 `test_real_provider_private_bucket_and_browser_cors`、`test_sync_request_reuses_ready_edge_asset` 内的 `assert_private_paths`（CI） | App 猜测文件、静态及对象路径只返回 404 JSON。真实对象去除签名，分别请求默认版本和精确版本，要求 401/403，空正文或 XML 错误，无视频内容、Content-Range 或 Location，禁跟随跳转。零媒体字节允许错误正文。 |
| 5 冒用 asset_id | 双库通过 | `test_asset_grant_is_limited_to_that_asset`、`test_asset_grant_cannot_sign_ready_sibling` | 同一 Session 内两项 ready 资产，持 A 的 grant 可签两种 URL，换成 B 后详情和两个端点均 404，无额外 HEAD 或签名。 |
| 6 合法 Range 和下载 | CI 通过 | `test_rustfs_full_upload_resume_complete_private_range_and_cleanup`、`test_sync_request_reuses_ready_edge_asset` | 保留 User 基线和同步 Owner 播放。同步请求发起人获 grant 后，两种签名均绑定精确版本，Range 0–63 返回 206 和正确的前 64 字节，下载返回 200、attachment 和完整合成内容。 |
| 7 无公开静态路径 | 路由守卫双库通过，存储侧 CI 通过 | `test_media_storage_is_not_mounted_as_public_static_route`、`test_guessed_app_paths_return_only_errors` 和第 4、6 行的 RustFS 用例 | 路由递归排查 StaticFiles 与媒体目录挂载。私有桶、实际签发的 private, no-store、SigV4 有效期不超过 300 秒和未签名访问由 CI 的 RustFS job 实测。 |

### 2.1 迁移和持久化

- `test_media_sync_migration.py` 的 `test_sqlite_sync_upgrade_preserves_verified_history`、`test_postgresql_sync_upgrade_preserves_verified_history` 在 0004 写入已完成的历史 Edge 上传，升级到 0005 后逐表逐列比较 Asset、UploadSession、MediaObject、两种 read-grant、幂等记录。核对来源、原始时间、状态、SHA-256、大小、类型、验证时间、对象引用和版本，新增的 source_capture_id 为 NULL，请求表为空。
- `test_postgresql_sync_downgrade_refuses_history` 分开构造只有请求、只有采集来源的库，分别检查拒绝信息、分类计数、原数据及 0005 版本。SQLite 复跑 `test_downgrade_refuses_while_sync_requests_exist`。
- `test_sync_persistence_constraints` 直接写库验证状态与终态时间配对、履约须有资产、期限和终结顺序、用途、原始发起者非空及用户外键、跨机构和场馆的 Session 与 Node/Device、同场馆错节点、资产与上传复合外键、上传唯一绑定、意图摘要、非 Edge 来源禁填采集 ID。未绑定可双空，单填任一项、无资产填双值、绑定后缺项、短摘要、大写或零大小均被 `ck_media_sync_fingerprint` 拒绝。PG 按约束名核对，SQLite 外键按错误类别核对。
- **S2 负责人决定暂不加数据库层防改（2026-12-16）**。首次锁定后不可改按 API 验证，见 2.4。0005 没有阻止直接 SQL 改写合法成对指纹的触发器或索引，`ck_media_sync_fingerprint` 只约束成对与格式，现有漂移用例也可直接改库。负责人决定暂不增加数据库层防改，这是有意取舍：首次锁定在父 Session 串行边界内同事务完成，之后重放、补签和 Complete 只比对已锁定值，不符即拒绝，双库用例均通过。今后如出现绕过应用直接写库的路径，再评估触发器等数据库层约束。本轮未修改或新增迁移。

### 2.4 首个意图事务与重放

- 双库 `test_first_sync_intent_rollback_and_retry` 在真实幂等写入和 flush 后回读绑定与指纹，再于提交前注入异常。新会话确认请求仍 requested，双指纹、绑定和意图摘要全空，Asset、UploadSession、对象、作业均无新增，幂等总数不变，provider 零调用。同键重试和重放只留下一个绑定、一组指纹及一条新增幂等记录。
- `test_edge_intent_records_source_and_replays` 和 `test_first_intent_locks_fingerprint_and_replays_same_pair` 覆盖同键同参、同键异参 409 idempotency_conflict 且不含原 ID、换键同参复用、换键改 SHA-256 或大小 409 且原指纹和 ID 不变。`test_revoking_bound_request_fails_open_upload` 验证撤回后原键重投 409 sync_request_inactive。
- `test_distinct_keys_concurrently_pin_one_pair` 通过屏障同时发起两个请求，同值均 201，异值为一个 201 和一个 409，核对胜方双指纹与唯一一对 ID。另复跑 PG 四请求 `test_concurrent_sync_intents_lock_one_fingerprint`。同摘要独立采集见 `test_same_capture_allows_only_one_open_transfer`（同设备）和 `test_identical_bytes_from_two_devices_keep_distinct_capture_identity`（不同设备）。
- **Cloud 尚未实现 AnalysisGateway 输入快照，本项无法在本 Change 验证**。执行 `git grep -inE 'analysis.?gateway|input_revision|input_snapshot|edge_local_file|cloud_video_asset' -- services/cloud/src` 退出 1，零匹配。离线契约能检查 revision 字段，不能证明运行时媒体引用变更必建新 revision。负责人 2026-12-16 决定将这一条移交 AG-M05（Cloud AnalysisTask 实施 Change）验收，登记在 [Notion｜替换 AnalysisGateway Mock 与占位项（AG-M 登记表）](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde)，2.4 据此勾选。

### 2.6 切换与兼容性

按 1.4，当前只有开发和测试环境，无真实场馆。切换前未完成的无绑定 Edge 上传在部署后作废。

- `test_media_sync_cutover.py` 直接写入旧 Edge 来源、上传和旧请求体的幂等摘要。`test_legacy_edge_upload_rejects_transfer_retains_read_abort` 在准备对象前后都验证旧键及新键旧体 POST 422，不返回原资源。补签、确认、列分片、Complete 均 409 sync_request_required，零 provider 调用、无完成作业，查询和中止可用，终态仍可查历史分片。`test_legacy_edge_worker_fails_pair` 分 initialize、complete、finalize 检查上传与资产均 failed/upload_failed，对象进入 delete_pending，无 ready 引用。
- `test_edge_credential_cannot_use_user_upload` 验证节点凭据被 User 入口拒绝且零新增。复跑 `test_edge_intent_requires_matching_request`、`test_intent_creates_asset_and_upload_session_together`、`test_session_grant_covers_existing_and_future_assets_but_not_manage`、`test_intent_replay_still_requires_current_user_resource_permission` 和 `test_frozen_layout_survives_reconfiguration_for_user_and_edge`。有效同步请求签发和重载后沿用布局有双库假存储证据，真实断点续传 `test_rustfs_user_and_edge_resume_original_layout_after_config_reload` 在 CI 的 RustFS job 通过。

### 发现并修复的缺陷

切换专项首次执行 `"$PY" -m pytest services/cloud/tests/test_media_sync_cutover.py --tb=short` 退出 1，5 通过、1 失败、0 跳过。未准备对象时 `test_legacy_edge_upload_rejects_transfer_retains_read_abort[False]` 的 GET /parts 实际 200，预期 409。`media_transfer.py::_list_parts` 原先在无对象时先返回空列表。按 Q5 将已有 Edge 同步检查移至该提前返回前，保留终态历史查询、User 路径和远端对账后复核。修复后专项和完整入口见下。

### 5.1 消费者和端到端范围

- `git grep -inE 'upload-sessions|media-sync' -- services/edge-runtime` 及追加 `apps` 的查询均退出 1，跟踪文件无匹配。未发现现有 Edge Runtime 或应用直接调用这些路径。Mike 负责的 Edge Runtime 未改动、未运行其测试。Cloud 媒体读取、User 直传、Edge API、OpenAPI 和 AnalysisGateway 离线契约由本轮回归覆盖。Outbox/Inbox 实际投递不在本 Change 内。
- 三项观察均在 RustFS 的 `test_sync_request_reuses_ready_edge_asset`，**CI 通过**（run 49115379838）。① 上传完成后重读作为场馆原件的合成 MP4，逐字节比较并核对 Cloud 已验证 SHA-256 和大小。仅模拟本地原件，未运行场馆文件系统。② 核对 Asset.source_capture_id、请求 capture_id、第二请求直接履约复用同一 ready Asset，仍只有一个 UploadSession。③ 非 Session 创建者以 Admin 发起，履约后降为有场馆访问权的 Coach 以去除隐含读权，两端点须返回 404，Owner 授予 Asset read-grant 后才可播放、下载。请求和履约本身不授予读权。

## 2. 历史 Apply 的按需同步门槛覆盖（tasks 2–3）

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

当时未覆盖，本轮补测见上文：2.4 的「事务中途失败回滚不可见」专项断言；迁移保留历史数据的逐项断言（2.1）。

## 3. 云边交接（tasks 1.3）

交接给 Outbox/Inbox 工作项的最小字段：`media_sync_request_id`、tenant/site/session、`target_edge_node_id`、`target_device_id`、`capture_id`、`purpose`、`expires_at`、状态与履约 `asset_id`。约束：Cloud 保持请求权威；迟到/重放的交接须重新经 Cloud 准入；同步 v1 白名单不新增批准对象、原片、上传令牌或签名 URL；ACK 与 `capture.recorded` 不创建意图、不授予读取权。引用：`docs/contracts/cloud-edge-sync-v1.md` 的 D2（#event-envelope）、D3（#delivery）、Q5 B（#approved-media）。本次未修改同步契约文件。

## 4. 本轮检查命令与环境（2026-12-13）

仓库根目录运行，macOS arm64，Python 3.13.13，Docker Desktop 服务端 29.8.0，OpenSpec 1.16.0。用指定的项目外虚拟环境，未使用 iCloud 内的 .venv。下表的 `T=services/cloud/tests`，`PY=/private/tmp/claude-502/s/102322444200/scratchpad/venv-py313/bin/python`。计数依次为通过 / 失败 / 跳过，专项与全量有重叠，不累加。

| 命令 | 退出码 | 计数与说明 |
| --- | --- | --- |
| `"$PY" -m pytest` | 0 | 405 / 0 / 106。跳过 87 项 PG 专属和 19 项隔离存储。203 条弃用警告来自 Starlette/AnyIO 和 SQLite datetime 适配器。 |
| `"$PY" scripts/test-postgresql.py` | 0 | 327 / 0 / 184。共享 240、PG 专属 87 全部通过，跳过 SQLite 专属 165、隔离存储 19。1 条 Starlette/AnyIO 弃用警告。 |
| `"$PY" -m pytest $T/test_media_sync_requests.py::test_cloud_openapi_snapshot $T/test_analysis_gateway_contract.py $T/test_analysis_result_ingest_guard.py` | 0 | 162 / 0 / 0。新增快照测试将应用生成的完整 OpenAPI 与仓库 JSON 比较。 |
| `"$PY" -m pytest $T/test_media_authorization.py $T/test_media_access_url_remediation.py $T/test_media_sync_requests.py $T/test_media_sync_cutover.py $T/test_media_sync_migration.py $T/test_media_edge_intent.py $T/test_media_foundation.py $T/test_media_layout_remediation.py --tb=short` | 0 | 107 / 0 / 3。含修复后的切换专项和矩阵共享基线，跳过 3 项 PG 迁移用例。 |
| `"$PY" -m pytest --collect-only $T/test_media_transfer_storage.py` | 0 | 收集 19，未执行。 |
| `"$PY" -m pytest $T/test_media_transfer_storage.py` | 0 | 0 / 0 / 19。无隔离环境，按既有 storage 标记跳过；真实存储结果见下方 CI。 |
| `OPENSPEC_TELEMETRY=0 /opt/homebrew/bin/openspec validate define-on-demand-media-sync-boundary --strict` | 0 | 1 / 0 / 0 |
| `OPENSPEC_TELEMETRY=0 /opt/homebrew/bin/openspec validate --specs --strict` | 0 | 9 / 0 / 0 |
| `git diff --check` | 0 | 无输出，不适用用例计数。 |
| Claude 复核：同一环境独立复跑 `"$PY" -m pytest` | 0 | 405 / 0 / 106，与第一行一致；另逐项解析 `var/postgresql-junit.xml`，本轮新增的 PG 与共享用例在 PostgreSQL 17 上全部通过。 |
| GitHub CI [run 49115379838](https://github.com/TuIanL/zhiyong-swim-platform/actions/runs/49115379838) `test`（push，提交 `3a1e587`） | success | ubuntu-latest、Python 3.13，`python -m pytest`。 |
| 同一 run 的 `PostgreSQL 17 validation` | success | `python scripts/test-postgresql.py`，同一镜像 digest 的 linux/amd64 平台。 |
| 同一 run 的 `Isolated media transfer (RustFS)` | success | ubuntu-24.04、ffmpeg 7:6.1.1-3ubuntu5，`python scripts/test-rustfs.py`。该入口设置 `SWIM_MEDIA_ENVIRONMENT=isolated-test`，conftest 在此环境不跳过 storage 用例，入口以 pytest 退出码为准，因此 19 项 storage 用例均已执行且无失败。逐项 JUnit 和证据 JSON 在该 run 的附件 `rustfs-media-evidence` 中，下载需登录 GitHub，本记录未逐项下载核对。 |

PostgreSQL 17.11 镜像为 `postgres:17.11@sha256:ff87138949ad9a46f32ff23bd6852b52ce024a13dffe9b4087be98292cdd3b4f`。完整入口运行标识 `a65eee2795cd5e68`，核对 `var/postgresql-junit.xml` 的 511 项与 `var/postgresql-validation-summary.json`，错误及失败均为零，结果 passed，清理 removed。仅使用本轮可销毁实例。

**任务勾选**。2026-12-13 勾选 2.1、2.6、4.1、4.2、5.1，2026-12-16 按负责人决定勾选 2.4（见第 5 节）。2.1 按现有数据库约束与 API 防改验收，负责人决定不加数据库层防改（见上文 S2）。2.6、4.1、4.2、5.1 的真实存储部分依据 CI run 49115379838。2.4 的 Cloud 事务部分双库通过，「AnalysisGateway 快照引用变化须新 revision」移交 AG-M05 验收。1.1 不变，待 Mike 评审签认。

**RustFS**。本机未运行 `"$PY" scripts/test-rustfs.py`，无退出码。应用要求版本行以 `ffprobe version 6.1.1` 开头，本机 Homebrew 为 8.1.2。ffprobe 资源限制按 Linux 设计，固定 linux/amd64 的 RustFS 镜像在 Apple Silicon 上只能模拟运行。没有更改版本钉、资源限制、校验或新增跳过条件。真实存储结果以 GitHub CI 为准：run 49115379838 的 **Isolated media transfer (RustFS)** job success（ubuntu-24.04，固定 ffmpeg 7:6.1.1-3ubuntu5）。未记录签名 URL、令牌或原片路径。

## 5. 负责人决定（2026-12-16）

TuIan 2026-12-16 同意按建议处理 PR #19 的遗留项。本次只更新任务单与验证记录，未改代码、测试或迁移，未归档、未合并。

- **2.4 勾选**。Cloud 事务部分已在 SQLite 与 PostgreSQL 17 通过（见第 1 节「2.4 首个意图事务与重放」）。「AnalysisGateway 快照引用变化须新 revision」因 Cloud 尚无输入快照运行时，移交 AG-M05（Cloud AnalysisTask 实施 Change）验收，由 Claude 登记在 [Notion｜替换 AnalysisGateway Mock 与占位项（AG-M 登记表）](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde) 的 2026-12-16 小节。
- **S2 有意不加数据库层防改**。理由和现状见第 1 节「2.1 迁移和持久化」，未新增触发器或迁移。
- **G4 继续开放**。场馆原片只读可用性投影仍是开放问题，不挡合并；是否需要投影、由哪个工作项交付仍待产品确认，见 [design.md 的 Open Questions](design.md#open-questions)。
- **1.1 未勾**。仍待 Mike 作为 Edge Runtime 负责人评审签认。
