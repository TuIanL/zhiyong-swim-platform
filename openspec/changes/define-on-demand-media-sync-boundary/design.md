# 设计

## Context

[提案](proposal.md)以 `main@2d1dfa3` 为基线。M2 校验用户/节点身份与 Session、设备归属。M3 处理传输、整对象验证与读取 URL 签发。`POST /api/v1/edge/sessions/{session_id}/upload-sessions` 目前根据节点、设备、Session 及幂等记录接收请求，`EdgeUploadIntentCreate` 无同步请求引用和 `capture_id`。M4.4 既有人工批准样例使用获授权的 User 上传合成 MP4，批准记录位于测试取证中。M4 v1 的 `capture.recorded` 携带采集和设备标识，未提供原片 SHA-256 与长度。

[媒体契约](../../../docs/contracts/cloud-capture-media.md) · [媒体领域](../../../docs/architecture/cloud-capture-media-domain.md) · [同步 v1 人工批准](../../../docs/contracts/cloud-edge-sync-v1.md#approved-media) · [ADR 0003](../../../docs/decisions/0003-capture-media-domain-contracts.md) · [ADR 0004](../../../docs/decisions/0004-cloud-edge-sync-v1.md) · [ADR 0006](../../../docs/decisions/0006-analysis-result-ingest-identity.md)

## Goals / Non-Goals

Cloud 持有上传准入和履约状态，Edge 持有原片和本地采集事实。请求将一次经授权的上传固定到具体采集及文件指纹。既有播放、下载和分析输入各按本身的授权与版本规则处理。命令和事实的送达机制由 Outbox/Inbox 工作项定义，完整范围见 [提案](proposal.md)。

## 待负责人决定

下表 Q1–Q6 对应 Explore 的 P1–P6。TuIan 授权本次 Propose。下表选择均待负责人决定，Delta 与任务中的 Q 引用表示条件草案。

| 问题 | 选项 | 推荐及理由 |
| --- | --- | --- |
| Q1 谁可以发起同步请求 | A 当前具 S-manage 的本机构 Owner/Admin 或仍有场馆访问权的 Session 创建教练。B 仅本机构 Owner/Admin。C 另设独立的同步请求权限。 | **A**。复用已有会话管理边界。仅有 Session/Asset read-grant 的用户不能发起。 |
| Q2 首版用途 | A 封闭枚举 `coach_review`、`analysis_rerun`、`export`。B 只开放 `coach_review`。C 使用受长度限制的自由文本。 | **A**。三类用途可分开审计。用途只说明传输目的，读取及导出操作仍需各自的权限。 |
| Q3 同一采集多次请求 | A 已有同采集、同已验证指纹的 ready Asset 时履约复用。已失败/过期可发新请求。B 每次批准均允许重新上传，保留各自 Asset。 | **A**。节省带宽，在独立请求审计中保留各自用途。 |
| Q4 非 Edge 用户直传 | A 保留既有 User 直传入口与 S-manage 检查，按需门槛只约束 Edge。B 禁止该版本 User 直传，单独设计人工导入。 | **A**。普通人工导入仍走 M2/M3。兼容性评审须核对 Edge 客户端未持有或借用 User 凭据。 |
| Q5 无请求的 Edge 上传 | A 新版对无请求 POST 拒绝并切换请求体，切换前收口旧的未终结意图。隔离测试默认使用真实请求夹具。B 在 A 基础上仅增隔离开发/测试临时开关。 | **A**。统一云侧准入。若批准 B，按仓库规则分配未使用的 `AG-Mnn`，使用对应的 `MOCK(AG-Mnn)` 标记并在权威登记表写入原因、归属、跟进任务、替换目标与退出条件。开关须默认关闭、在生产配置拒绝启用，退出条件为夹具切至正式请求并删除开关与活动标记。 [Mock 登记约定](../../../docs/contracts/analysis-gateway-v1.md#mock-与占位) · [登记说明](../../../docs/contracts/analysis-gateway/v1/placeholders.md) |
| Q6 请求有效期 | A 由 Cloud 固定 24 小时。B 固定 1 小时。C 固定 7 天。 | **A**。对齐 M2 上传意图默认 24 小时，兼顾场馆短暂离线。M2 的最长 7 天是上传意图基线，单独评估是否需要同等窗口。截止时间从发起计，由服务端 UTC 写入，读取、重试和投递均不续期。 |

## Decisions

### 请求和来源

请求由云端用户操作创建，区分创建者和实际传输的 Edge 发起节点。请求记录保存 `media_sync_request_id`、`requested_by_user_id`、`created_at`、`expires_at`、状态和终态时间，再固定以下绑定。

| 数据 | 来源及约束 |
| --- | --- |
| tenant / site / session | 由服务端从已校验父 Session 推导，创建后不可写。 |
| `capture_id` 与来源 Node、Device | 用它们定位同一场馆采集。Cloud 核对可信采集来源及 Registry 归属，用现有来源证据固定 Node 与 Device。仅凭客户端填写的 ID 无法建立归属。 |
| `expected_sha256` 和 `expected_size_bytes` | 获授权用户请求指定的文件指纹，字段按 M3 声明规则及新意图大小上限校验。最终可信指纹由 M3 验证实际字节得出。v1 同步事实只提供采集来历。 |
| `purpose` | 必填且创建后不变，允许值待 Q2 确认。 |
| 结果引用 | 履约记录关联同域 `asset_id`。发生新传输时同一请求最多绑定一个 UploadSession 和 Asset。撤回、过期与履约历史可追溯，审计使用资源 ID、发起主体、用途和终结原因。 |

采用一条独立 Cloud 请求记录，使审批状态可审计且可撤回。将批准字段只放进 UploadSession 会让上传准入依赖意图已经创建。可信采集来源可复用正常已接纳的 `capture.recorded` 事实，冲突收据不能建立来源。在 Outbox/Inbox 交付前，Cloud 契约验证用隔离夹具建立可信关系。缺少可信关系时拒绝建立绑定。G4 的列表或可用性投影有单独的产品决策。

### 准入、重放和状态

1. 用户创建请求时重认证并核查租户、场馆、会话和当前请求权限（Q1）。撤回同样走经授权的 Cloud 操作。客户端提交的归属、创建者、状态或时间字段不能覆盖服务端数据。
2. Edge 按原入口提交 `media_sync_request_id`、`capture_id`、`device_id`、M3 声明和采集元数据。Cloud 从节点身份和路径确定作用域，匹配已登记来源和请求中的采集、SHA-256、大小。请求 ID 只作为不透明引用，Edge 始终须持当前有效的原节点凭据。
3. 缺字段或格式非法返回 422，请求不存在或越域返回 404，请求在当前作用域可见但已过期、撤回或绑定冲突返回 409。既有同键异参仍报 `idempotency_conflict`，且不得返回原资源。通过当前身份、作用域及请求约束后，才可返回已存在的意图。父 Session 未取消时，即便换幂等键，绑定相同且有效的重放也只复用同一对记录。取消后仅原键同参可返回历史终态，新键按既有规则拒绝。对已 fulfilled 的同请求，在自身截止前允许精确重放原结果。到期后意图 POST 拒绝，合规的历史查询仍按 M2/M3 授权处理。
4. 新建时要求仍为 `requested`、当前设备有效且 Session 未取消。Cloud 在父 Session 串行边界内原子建立请求绑定、Asset、UploadSession 和幂等记录。若同一请求绑定的意图已失败，则只允许读取同一历史，重新传输须按 Q3 的决议使用新请求和新键。
5. 完整对象校验成功时，将 `fulfilled` 与 UploadSession.completed、Asset.ready 同事务提交。仍为 `requested` 的请求在服务端截止（`now >= expires_at`）时转 `expired`，或经有权用户撤回为 `revoked`。三种终态均不可逆。现有 Session 取消规则关闭未完成上传。即使请求还可查询，也无法为 cancelled Session 开启新意图。
6. 依赖 Q3 推荐。如果同一采集已有相同指纹的 ready Asset，新的已授权请求记录独立用途并通过该 Asset 履约。事务内核对同一 tenant/site/session/capture 与来源以及已验证 SHA-256/大小，不向新的请求转移已有 UploadSession 的操作权。同一采集已有进行中传输时，第二个请求不能建立并行传输。已有尝试失败或过期后，可由有权用户发新请求。跨采集相同指纹仍各保留独立身份。

### 传输和读取

分片准备、补签、确认、Complete 接受和 worker 最终提交复用 M3，并在需要产生新的传输能力或最终状态时复核请求、节点凭据、设备及父 Session。取分片 URL 到期时间的最小值时纳入请求截止，沿用 M3 自身的签发上限、分片布局、provider 回执和验证规则。对象验证在事务外执行，最终提交重新加锁并检查状态。撤回或过期先提交时禁止 ready，沿用 M3 配对失败与清理。验证先提交时保留已完成历史。对已签发的 URL 仍以各自有效期为准。

涉及已有上传的操作沿用无锁发现父键、锁后重读。锁的相对次序是 Session → MediaSyncRequest（涉及请求时）→ UploadSession，Registry 和 M3 的现有顺序约束继续适用。验证最终提交、撤回、过期、父 Session 取消须在 PostgreSQL 17 上验证两种提交顺序。

请求、请求结果、ACK 和用途都不会授予读取权限。播放/下载签发继续按 A-read 与当前 User 身份检查，只签 ready Asset 的精确已验证对象。AnalysisGateway 的 `venue_capture` 可按已校验的相同来源 `capture_id` 对照 `edge_local_file` 与 `cloud_video_asset`。已有输入快照不可变，媒体引用变化须新建 `input_revision`。读取方各走自身授权。 [AnalysisGateway v1 输入契约](../../../docs/contracts/analysis-gateway-v1.md#输入与-profile)

### 云边交接边界

未来 Outbox/Inbox 消费者需要可核验的请求引用、作用域、来源、采集标识、预期哈希与大小、用途、截止与最小履约结果。Cloud 保持请求状态权威，Edge 只按其已认证节点范围取得和使用交接信息。迟到命令或重投必须重新走 Cloud 准入，投递收据只证明投递结果。`capture.recorded` 和 ACK 本身不创建意图、授予读取权或推进履约。

M4 v1 白名单维持原有约束，批准对象、原片、上传令牌、签名 URL 和本地文件路径不得通过该同步面传递。未来如何下行与回报、事件版本、投递排序和水位由 Outbox/Inbox 卡评审。本次 Apply 的跨模块交付仅为接口约束及契约验证。人工批准的合成 MP4 路径仍是 M4.4 的测试证据。

## Risks / Trade-offs

- 有效期可能在断网或校验期间用尽。服务端 UTC 截止与原 M3 续传边界共同生效，现场仍保有原片。Q6 取舍待批准。
- 旧调用方缺新增字段。以 Q5 签认为切换依据，在真实 Edge 兼容性检查和未终结意图区分处理完成后启用约束。
- 同指纹不代表同一次独立采集。复用需核对来源和整对象验证结果，防止内容指纹成为逻辑身份或扩大授权。
- 云端已有采集事实不证明场馆文件当前仍存在。请求失败可保留审计和本地处置线索，可用性投影留待产品决策。

## Migration Plan

Apply 前确认 Q1–Q6 及 Cloud/Edge 消费者契约。持久化扩展保留历史 Asset/UploadSession 的 ID、状态、授权、验证结果及对象引用。历史或非场馆来源无法可靠确定 `capture_id` 的记录保留空值。新约束作用于有明确来源的 Edge 同步上传。按 Q5 推荐，部署切换前用既有流程清点并收口未终结的历史 Edge 意图，切换后无请求的 Edge POST 拒绝。历史终态的查询、中止幂等和清理继续按既有鉴权和生命周期处理。Q4 推荐保留 User 直传 DTO 和行为。

若切换出现问题，暂停新 Edge 传输，保留已有请求、Asset、原件及审计。修复时继续保持已批准请求的准入门槛。覆盖旧版本兼容、既有历史查询路径和上游调用方的验证计划见 [tasks.md](tasks.md)。

## Open Questions

- **G4 场馆原片只读可用性投影（待负责人决定）**。选项包括延后曝光，或仅向获授权用户投影最小可用状态并定义失效、错误、隐私和离线语义。Cloud 目前没有该可用性保证。是否需要投影以及由哪个工作项交付均待产品确认。本提案以已知可信采集身份定义请求，未将可用性投影列作前置。
