# 任务

以下为后续 Apply 的任务，依据 [2026-12-11 TuIan 批准的决定](design.md#decision-signoff) 与 V1、V2 修订。基线测试定位取自 `main@2d1dfa3`。

## 1. 确认决策与契约

- [ ] 1.1 按已批准的 Q1–Q6、V1、V2 复核 Cloud 与 Edge 消费者契约、兼容性和验收条件，记录云边模块负责人评审结论。G4 可用性投影保留为开放问题。
- [x] 1.2 定义 Cloud 创建、撤回和查询请求的 API 与 Edge 创建意图新增字段。Apply 时同步 `docs/contracts/cloud-capture-media.md` 并生成 `docs/contracts/openapi.json`。验证 User 请求 DTO 无 SHA-256/大小字段、Edge 首次意图继续声明这两个字段，以及 User/Edge 身份、作用域、错误响应和旧调用方兼容性。
- [x] 1.3 将本 Change [设计的「云边交接边界」](design.md#云边交接边界)交给 Outbox/Inbox 工作项。对照 `docs/contracts/cloud-edge-sync-v1.md` 的 [D2 v1 信封、流与负载](../../../docs/contracts/cloud-edge-sync-v1.md#event-envelope)、[D3 事务、传输与 ACK](../../../docs/contracts/cloud-edge-sync-v1.md#delivery)及 [Q5 B 人工批准的上传路径](../../../docs/contracts/cloud-edge-sync-v1.md#approved-media)。沿用现有章节作为引用，验收白名单、ACK 与上传权限分离及交接字段。实际投递与回报由 M4.3/M4.4 工作项实施。
- [x] 1.4 与 Edge Runtime 负责人 Mike 确认 Q5 切换时间和历史未终结意图的收口方式，记录切换条件、旧意图处理及兼容测试结果。切换后开发、测试与生产均拒绝无请求的 Edge 上传意图。
  - 进展（2026-12-12）：负责人说明目前只有开发、测试环境，没有真实场馆，不存在生产存量上传；当前实现令存量未终结 Edge 意图在部署后失败，可直接沿用。2026-12-12 负责人决定不单独发消息，改为在 Notion 给 Mike 建提醒卡（[提醒 Mike｜Edge 上传原片须附带按需同步请求](https://app.notion.com/p/434f602574aa81c7aa33d9ea78119c7d)）；切换时间即 PR #16 合并时间，由负责人决定。已通过 Notion 通知，Mike 的确认在该卡上回复。
- [x] 1.5 Apply 时按 [Mock 与占位规则](../../../docs/contracts/analysis-gateway-v1.md#mock-与占位)为「请求时核对采集事实存在」分配下一个未用 `AG-Mnn`，在 [`docs/contracts/analysis-gateway/v1/placeholders.json`](../../../docs/contracts/analysis-gateway/v1/placeholders.json)登记并在实施处加同 ID 的 MOCK 标记。原因是 Cloud Inbox 尚未接收采集事实。替换目标为 M4.3 Cloud Inbox 接纳的 `capture.recorded`，归属 TuIan，跟进为 [Notion｜P1 建立云边 Outbox/Inbox 事件同步](https://app.notion.com/p/410f602574aa8181a19ae87e25b62b4d)。退出条件为同域、同 Session、同 Node/Device、同采集标识的正常接纳事实成为创建校验依据，缺失、越域、错来源和冲突收据均不能通过，契约测试通过后移除活动标记并将登记标为 `replaced`。本项在 Apply 的完成条件为登记、标记与登记校验通过，替换由跟进项完成。

## 2. 请求持久化与 Edge 上传门槛

- [x] 2.1 为请求、终态、原始发起者、用途与复合归属增加持久化约束。验证未绑定上传的请求允许指纹为空，首次锁定后两项指纹字段成对且不可改。迁移测试断言历史 Asset、UploadSession、grant、验证元数据和对象版本保留，无法确认绑定的历史 `source_capture_id` 为空。
- [x] 2.2 验证 Cloud 用户创建、撤回和查询时的授权、合法用途与服务端 24 小时截止。覆盖匿名、节点凭据、仅 read-grant、跨机构/场馆、非有效目标 Node/Device、设备与目标节点不符、非法用途、到期边界和重复撤回。验证无需用户提交指纹，也无需已接纳的采集事实即可创建，创建请求本身不产生上传。
- [x] 2.3 为 Edge 意图强制校验请求引用、`capture_id`、当前目标节点/设备、父 Session、有效期和声明指纹。覆盖请求缺失/不存在/越域/过期/撤回、同场馆非目标节点、错设备/采集、首次非法 SHA-256 或大小、重放异指纹以及已取消 Session。验证拒绝后没有新增 Asset、UploadSession、provider 写入或新签名。
- [x] 2.4 同事务锁定首个意图声明的 SHA-256 与大小，并写入请求绑定、Asset 来源、UploadSession 及幂等记录。在 PostgreSQL 17 与 SQLite 验证同键同参、同键异参、换键并发同值/异值、撤回后重投及事务中途失败。断言最多一对 ID 和一组已锁定指纹，事务回滚时均不可见。独立采集即使 SHA-256 相同仍各有身份，AnalysisGateway 快照引用变化须新 revision。
  - 进展（2026-12-16）：Cloud 事务部分已在 SQLite 与 PostgreSQL 17 通过，证据见 [verification.md](verification.md)。最后一条「AnalysisGateway 快照引用变化须新 revision」因 Cloud 尚无 AnalysisGateway 输入快照运行时，本 Change 无法验证。负责人 2026-12-16 决定移交 AG-M05（Cloud AnalysisTask 实施 Change）验收，已登记在 [Notion｜替换 AnalysisGateway Mock 与占位项（AG-M 登记表）](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde)，据此勾选。
- [x] 2.5 验收同采集、同来源 Node/Device、同作用域的请求直接复用 ready Asset，以该 Asset 的已验证 SHA-256 与大小履约，无需用户提供指纹。覆盖错来源或错作用域不复用、两个并发批准最多一个未终结传输、失败或过期允许发新请求，并核对原传输授权与历史记录无变化。
- [x] 2.6 按任务 1.4 确认的方案收口历史未终结 Edge 上传。验证切换后无请求的 Edge POST 及凭旧键的重投均拒绝，正常签发和续传使用有效请求。复跑 User 直传与 S-manage 验证，确认 Edge 凭据不能走 User 入口。

- [x] 2.7 验证 Edge 只读待上传列表的节点隔离、凭据、终态过滤、续传、排序、封闭字段及无写入行为，同步 HTTP 契约并在 SQLite 与 PostgreSQL 17 回归。新增 `test_media_sync_requests.py::test_pending_*` 12 例在两库均通过。SQLite 全量 526 通过、200 跳过、1 项安装检查失败，补装项目后单独重跑该项通过。PostgreSQL 17 全量 519 通过、208 跳过，临时容器已清理。生命周期用例模拟存储与 ffprobe。

## 3. M3 分片、整对象验证与并发

- [x] 3.1 将同一请求的当前准入约束贯穿 Edge 准备、补签、确认和 Complete。验证补签和 Complete 在读取持久声明后，因 SHA-256 或大小与已锁定值不符而被拒绝。继续验证 24 小时请求截止、已签分片 TTL 上界、已确认分片对账和断点续传，沿用 M3 请求体、布局及 provider 回执的隔离存储测试。
- [x] 3.2 使用隔离 RustFS 和合成 MP4 核对 M3 的 202、完整 MP4/SHA-256/大小验证、`completed/ready/fulfilled` 原子提交与失败安全清理。用 PostgreSQL 17 双连接覆盖撤回、过期及 Session 取消与最终提交的两种顺序，断言合法先提交者保留终态、没有死锁或遗留 pending Asset。

## 4. Notion 卡验收矩阵

[Notion｜P0 建立新版媒体上传、绑定与下载授权边界](https://app.notion.com/p/410f602574aa811094bec51f53fe50e3)

下列是基线测试静态核对。签发接口的负向用例使用已 ready 的合成媒体，避免只因对象未 ready 而拒绝。

| 卡片验收项 | 现有测试及已覆盖断言 | Apply 验收断言 |
| --- | --- | --- |
| 1. 匿名拒绝 | [`test_anonymous_requests_are_rejected`](../../../services/cloud/tests/test_media_authorization.py#L437) 对 Session 详情/列表断言 401。[过期身份签发测试](../../../services/cloud/tests/test_media_access_url_remediation.py#L200) 断言下载 401，且无 HEAD 或签名。 | 补无凭据访问 ready Asset 详情及两个 URL 签发端点的拒绝断言，确保无媒体字段、对象访问或签名。 |
| 2. 跨机构拒绝 | [`test_cross_tenant_and_cross_site_are_not_found`](../../../services/cloud/tests/test_media_authorization.py#L373) 对跨机构 Session 与 Asset 详情断言 404。 | 扩展至两个 URL 签发端点，同时替换路径机构或将他机构 Asset ID 填入本机构路径，确认无签名和资源存在性泄露。 |
| 3. 非授权场馆拒绝 | [同机构错场馆路径](../../../services/cloud/tests/test_media_authorization.py#L389) 的 Session/Asset 详情为 404。[场馆授权撤销测试](../../../services/cloud/tests/test_media_authorization.py#L221) 覆盖有效 read-grant 无法越过场馆访问撤销。 | 扩展到同机构但无目标场馆访问的 Coach，验证详情和两个签发端点仍拒绝，旧 read-grant 不能恢复权限。 |
| 4. 猜测路径拒绝 | [私有桶与浏览器 CORS 测试](../../../services/cloud/tests/test_media_transfer_storage.py#L450) 核查 RustFS 私有桶能力，未直接请求猜测的 App 或对象路径。 | 对已存在的合成媒体验证猜测 App 路径和未签名对象路径均返回拒绝且零字节，无可跟随至媒体的跳转。 |
| 5. 冒用 `video_id` 拒绝 | [`test_asset_grant_is_limited_to_that_asset`](../../../services/cloud/tests/test_media_authorization.py#L118) 验证同 Session 下只有指定 Asset 的详情可读，替换兄弟 Asset ID 为 404。 | 用合法资产的 A-read 身份替换成另一 ready 资产的 `asset_id`（卡片称 `video_id`），验证两个签发端点重新查授权并拒绝。 |
| 6. 合法 Range 播放 | [RustFS 播放与下载实测](../../../services/cloud/tests/test_media_transfer_storage.py#L168) 验证授权后签发 HTTP 200、下载带 attachment，播放请求 `Range: bytes=0-63` 返回 206 与 64 字节。 | 原用例复跑，并用本 Change 产生的合法同步 Asset 验证 Range 保持 206 与正确字节，授权下载使用签名 URL。 |
| 7. 不走公开静态路径 | [签发和 Range 实测](../../../services/cloud/tests/test_media_transfer_storage.py#L168) 走 M3 签名响应并验证 `private, no-store`，[私有桶检测](../../../services/cloud/tests/test_media_transfer_storage.py#L450) 验证存储侧配置。未对 App 静态路由声明做守卫。 | 加路由/配置守卫确保媒体存储路径未挂公开静态路由，验证真实播放与下载只使用经授权的短时签名路径。 |

- [x] 4.1 逐行复跑直接覆盖的基线测试，在已有测试文件内补齐鉴权、未签名路径及静态路由守卫；用隔离 RustFS 同步 Asset 验证播放和下载。按矩阵记录每项实际状态、断言和证据位置。
- [x] 4.2 在本 Change 的 `verification.md` 登记上述七条矩阵的逐项结果、实际命令/退出状态、覆盖差异与跳过原因。附件或日志里的签名 URL、令牌和原片路径须脱敏。

## 5. 集成与验收

- [x] 5.1 跑 Cloud SQLite、PostgreSQL 17、隔离存储及受影响的消费者契约回归。记录本地原件、同采集关联、M3 读权三项端到端观察，验证过程使用合成媒体。将实际环境、命令、结果和未验范围写入 `verification.md`。
- [x] 5.2 执行本 Change 与主规格的 strict 校验及 `git diff --check`，在 `verification.md` 记录输出和提交基线供独立复核。
