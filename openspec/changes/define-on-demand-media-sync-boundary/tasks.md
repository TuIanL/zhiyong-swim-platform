# 任务

以下为后续 Apply 的任务。Q1–Q6 未签认，相关验收条件按 [设计推荐](design.md#待负责人决定) 起草。基线测试定位取自 `main@2d1dfa3`。

## 1. 确认决策与契约

- [ ] 1.1 记录负责人对 Q1–Q6 的逐项选择，按签认校对设计、Delta、消费者兼容性和下列验收条件。完成条件为各依赖项可追溯至签认，且共享契约已由 Cloud 与受影响模块负责人评审。G4 可用性投影保留为开放问题。
- [ ] 1.2 定义 Cloud 创建、撤回和查询请求的 API 与 Edge 创建意图新增字段。在获准的 Apply 中同步媒体契约和生成 OpenAPI 快照。检查 User/Edge 身份边界、作用域与错误响应、DTO、消费者兼容性和旧调用方迁移说明（依赖 Q1、Q2、Q4、Q5、Q6）。
- [ ] 1.3 把请求和采集的最小交接字段、校验及结果约束交给 Outbox/Inbox 工作项，并补契约用例确认 v1 白名单与 ACK 无上传副作用。验收只检查接口约束和隔离夹具，实际命令投递与回报由 M4.3/M4.4 工作项实现。

## 2. 请求持久化与 Edge 上传门槛

- [ ] 2.1 为请求、终态、原始发起者、用途与复合归属增加持久化约束。迁移测试断言历史 Asset、UploadSession、grant、验证元数据和对象版本保留，缺可信来源时 `source_capture_id` 为空。
- [ ] 2.2 验证 Cloud 用户创建、撤回和查询时的授权、同域可信采集、声明指纹、用途与服务端截止。覆盖匿名、节点凭据、仅 read-grant、跨机构/场馆、无可信采集、用途非法、到期边界和重复撤回（依赖 Q1、Q2、Q6）。
- [ ] 2.3 为 Edge 意图强制校验请求引用、`capture_id`、节点/设备、父 Session、指纹、大小及有效期。覆盖请求缺失/不存在/越域/过期/撤回、同场馆其他节点、错设备/采集/哈希/大小、已取消 Session；验证拒绝后没有新增 Asset、UploadSession、provider 写入或新签名（旧客户端切换依赖 Q5）。
- [ ] 2.4 原子持久化请求绑定和 Asset 来源，复测同键同参、同键异参、有效请求换键并发重试、撤回后的重投及受控事务回滚。PostgreSQL 17 与 SQLite 均检查同一请求只绑定一对 ID，独立采集即使 SHA-256 相同仍保留各自身份；AnalysisGateway 快照引用变化须新 revision。
- [ ] 2.5 同采集新请求按已签认策略履约。若采纳 Q3 推荐，验收匹配 ready 对象直接复用、两个并发批准最多一个未终结传输、无跨采集/不匹配复用、失败或过期可发新请求，并检查原传输授权与历史记录无变化（依赖 Q3）。
- [ ] 2.6 按签认收口历史未终结 Edge 上传并验证新旧调用兼容。若采纳 Q4 推荐，复跑 User 直传及其 S-manage 验证，并确认 Edge 凭据不能走 User 入口。若 Q5 批准隔离开关，验证默认关闭和生产不能启用，先按 `placeholders.json` 登记 Mock 原因、标记、归属、跟进任务、替换目标与退出条件，再编写相关测试（依赖 Q4、Q5）。

## 3. M3 分片、整对象验证与并发

- [ ] 3.1 将同一请求的当前准入约束贯穿 Edge 准备、补签、确认和 Complete。验证截止后的拒绝、已签分片 TTL 上界、已确认分片对账和断点续传，沿用 M3 布局和 provider 回执的现有隔离存储测试（具体请求 TTL 依赖 Q6）。
- [ ] 3.2 使用隔离 RustFS 和合成 MP4 核对 M3 的 202、完整 MP4/SHA-256/大小验证、`completed/ready/fulfilled` 原子提交与失败安全清理。用 PostgreSQL 17 双连接覆盖撤回、过期及 Session 取消与最终提交的两种顺序，断言合法先提交者保留终态、没有死锁或遗留 pending Asset。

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

- [ ] 4.1 逐行复跑直接覆盖的基线测试，在已有测试文件内补齐鉴权、未签名路径及静态路由守卫；用隔离 RustFS 同步 Asset 验证播放和下载。按矩阵记录每项实际状态、断言和证据位置。
- [ ] 4.2 在本 Change 的 `verification.md` 登记上述七条矩阵的逐项结果、实际命令/退出状态、覆盖差异与跳过原因。附件或日志里的签名 URL、令牌和原片路径须脱敏。

## 5. 集成与验收

- [ ] 5.1 跑 Cloud SQLite、PostgreSQL 17、隔离存储及受影响的消费者契约回归。记录本地原件、同采集关联、M3 读权三项端到端观察，验证过程使用合成媒体。将实际环境、命令、结果和未验范围写入 `verification.md`。
- [ ] 5.2 执行本 Change 与主规格的 strict 校验及 `git diff --check`，在 `verification.md` 记录输出和提交基线供独立复核。
