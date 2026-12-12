# 提案

**阶段** Propose。TuIan 于 2026-12-11 批准本次 Propose 修订与 Q1–Q6。基线为 `origin/main@2d1dfa3`。

## Why

首版于 2026-12-10 确认原件留场馆、云端按需同步。现有 Edge 节点只要匹配机构、场馆、设备及未取消的 Session 即可发起原片上传。上传意图缺少本次上传由谁请求、用于何处的记录，也没有将云端资产绑定到 `capture_id`，供 AnalysisGateway 和后续 Cloud Inbox 对照。

[Notion｜P0 建立新版媒体上传、绑定与下载授权边界](https://app.notion.com/p/410f602574aa811094bec51f53fe50e3)

## What Changes

- Cloud 记录具 S-manage 的用户发起的 `MediaSyncRequest`，固定机构、场馆、Session、目标 Node/Device、请求方声明的 `capture_id`、用途和 24 小时截止，并追踪 `requested → fulfilled / expired / revoked`。Cloud Inbox 接纳采集事实前，准入以目标节点、设备及采集标识匹配为边界。
- **BREAKING**：Edge 上传意图增加同步请求引用及 `capture_id`。目标 Edge 首次创建意图时声明 SHA-256 与大小，Cloud 在同一事务锁定。缺请求、过期、撤回、来源/采集不匹配或后续指纹不匹配时拒绝相应操作。切换时间和历史意图收口方式与 Mike 确认。
- 新建 Edge Asset 持久化采集来源。同一合法请求重放复用原 Asset 与上传意图。同一采集、来源和作用域的新请求复用已有 ready Asset 及其已验证指纹。M3 仍负责私有对象存储、分片、续传、整对象验证以及原子提交 `completed/ready`。
- 播放和下载继续按现行 Session/Asset read-grant 与短时签名 URL 授权。把卡片的七条验收要求逐项追溯到现有测试，在 Apply 的验证文档记录覆盖、补测及实际结果。
- 首版仅覆盖自由泳，杆式水上和水下双摄预先拼成一路侧视原片。同步对象是已明确绑定的单个原片。

## Capabilities

### New Capabilities

- `cloud-media-sync-request`：云端按需同步请求的发起、状态、上传准入及云边接口约束。

### Modified Capabilities

- `cloud-identity`：批准业务表由19张增至20张（新增 `media_sync_requests`），并补按需同步 revision 的降级守卫。Apply 阶段发现 Propose 遗漏此 Delta 后补入。
- `cloud-media-asset`：采集来源、请求唯一绑定与既有上传意图重放条件。
- `cloud-media-transfer`：按需请求对 Edge 分片能力和 M3 最终提交的附加授权边界。
- `cloud-training-session`：父 Session 状态与上传请求的组合条件及并发锁序。

## Impact

| 消费者 | 后续 Apply 涉及的契约与兼容性 |
| --- | --- |
| Cloud 媒体服务 | 请求资源、API 输入、持久化和事务门槛。历史 Asset 和已验证对象保留既有标识、来源和读权，旧记录不凭猜测回填采集。 |
| Edge Runtime（Mike） | 创建意图时提交请求引用和采集 ID。采用新请求体，切换前处理未终结旧意图。跨模块契约由负责人及受影响模块负责人评审。 |
| AnalysisGateway | 按原采集标识关联来源和已验证 Asset。既有输入快照不可变更，仍沿用新 revision 规则。 |
| 云边同步 Outbox/Inbox | 仅约定将来交接的最小字段、认证和重放边界。M4 v1 白名单继续生效。 |
| 媒体读取方 | 沿用既有资产路径与播放、下载签发。既有 User 直传继续走 S-manage。 |

本 Change 的实施范围止于 Cloud 媒体边界与消费者契约。命令下行、上行投递和 M4.3/M4.4 实现归 Outbox/Inbox 卡。UI、关键帧、图表、打印、PDF、删除、保留期限、监护人同意、已签名 URL 即时撤权和 Mike 负责的 venue-console 本地播放授权均由各自工作项负责。Q1–Q6 已获批准。G4 可用性投影仍是开放问题。见 [设计](design.md#decision-signoff)。
