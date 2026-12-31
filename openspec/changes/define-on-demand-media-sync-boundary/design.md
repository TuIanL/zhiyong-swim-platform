# 设计

## Context

[提案](proposal.md)以 `main@2d1dfa3` 为基线。M2 校验用户/节点身份与 Session、设备归属。M3 处理传输、整对象验证与读取 URL 签发。`POST /api/v1/edge/sessions/{session_id}/upload-sessions` 目前根据节点、设备、Session 及幂等记录接收请求，`EdgeUploadIntentCreate` 无同步请求引用和 `capture_id`。M4.4 既有人工批准样例使用获授权的 User 上传合成 MP4，批准记录位于测试取证中。M4 v1 契约的 `capture.recorded` 携带采集和设备标识。基线 Cloud 源码尚未实现该事件接收，M4.3 Cloud Inbox 尚未落地。

[媒体契约](../../../docs/contracts/cloud-capture-media.md) · [媒体领域](../../../docs/architecture/cloud-capture-media-domain.md) · [同步 v1 人工批准](../../../docs/contracts/cloud-edge-sync-v1.md#approved-media) · [ADR 0003](../../../docs/decisions/0003-capture-media-domain-contracts.md) · [ADR 0004](../../../docs/decisions/0004-cloud-edge-sync-v1.md) · [ADR 0006](../../../docs/decisions/0006-analysis-result-ingest-identity.md)

## Goals / Non-Goals

Cloud 持有上传准入和履约状态，Edge 持有原片和本地采集事实。用户请求绑定目标节点、设备和所声明的采集 ID。目标 Edge 首次创建上传意图时声明文件指纹，Cloud 在同一事务锁定指纹。既有播放、下载和分析输入各按本身的授权与版本规则处理。命令和事实的送达机制由 Outbox/Inbox 工作项定义，完整范围见 [提案](proposal.md)。

Edge 通过独立 HTTP 接口 `GET /api/v1/edge/media-sync-requests` 只读轮询本节点待上传或可续传的请求，不认领、不物化过期、不改变云边同步 v1 白名单，上传准入仍由原创建流程校验。

<a name="decision-signoff"></a>

## 负责人决定（2026-12-11 TuIan 批准）

Q1–Q6 对应 Explore 的 P1–P6，全部采纳 A。下表已纳入独立复核后批准的 V1、V2 修订。

| 编号 | 已批准决定 |
| --- | --- |
| Q1 | 当前具 S-manage 的本机构 Owner/Admin，或仍有场馆访问权的 Session 创建教练，可以发起请求。仅有 Session/Asset read-grant 的用户无发起权。 |
| Q2 | 首版用途为 `coach_review`、`analysis_rerun`、`export`。用途用于审计，读权仍按 M2/M3 校验。 |
| Q3 | 同一采集、目标来源和作用域已有 ready Asset 时复用。复用采用该 Asset 的已验证 SHA-256 与大小。失败或过期后可发新请求。 |
| Q4 | 保留既有非 Edge 的 User 直传和 S-manage 检查。 |
| Q5 | 切换后拒绝无请求的 Edge 上传意图。开发、测试和生产均执行同一门槛，隔离测试开关未获批准。 |
| Q6 | Cloud 从发起时刻起按服务端 UTC 固定 24 小时。与 M2 上传意图默认值对齐，读取、重试和投递均不续期。 |

## Decisions

### 请求和来源

请求由云端用户操作创建，区分创建者和实际传输的 Edge 发起节点。请求记录保存 `media_sync_request_id`、`requested_by_user_id`、`created_at`、`expires_at`、状态和终态时间。业务字段按下表绑定。

| 数据 | 来源及约束 |
| --- | --- |
| tenant / site / session | 由服务端从已校验父 Session 推导，创建后不可写。 |
| `capture_id` 与目标 Node、Device | `capture_id` 是请求方声明的不透明标识。创建时校验其格式、Session/场馆归属及目标 Node、Device 均在该场馆并有效，且 Device 属于目标 Node。实际上传必须由目标节点以匹配的 `capture_id` 和 `device_id` 发起。 |
| `expected_sha256` 和 `expected_size_bytes` | Cloud 用户创建请求时不传。需要新上传时，由目标 Edge 在首次创建意图时声明，Cloud 按 M3 校验输入并与 UploadSession 同事务锁定。若直接复用既有 ready Asset，采用该 Asset 的已验证值。新传输的可信指纹由 M3 校验实际字节得出。 |
| `purpose` | 必填且创建后不变，允许 `coach_review`、`analysis_rerun`、`export`。 |
| 结果引用 | 履约记录关联同域 `asset_id`。发生新传输时同一请求最多绑定一个 UploadSession 和 Asset。撤回、过期与履约历史可追溯，审计使用资源 ID、发起主体、用途和终结原因。 |

采用独立的 Cloud 请求记录，使审批状态可在创建 UploadSession 前审计和撤回。首版创建请求时不查询采集事实，也不据 `capture_id` 推断原片存在。M4.3 的替换计划见风险与 [Apply 任务 1.5](tasks.md#1-确认决策与契约)。

### 准入、重放和状态

1. 用户创建请求时重认证并核查 S-manage、Session/场馆作用域和当前目标 Node/Device 的有效性及归属。撤回同样走经授权的 Cloud 操作。客户端提交的归属、创建者、状态或时间字段不能覆盖服务端数据。
2. Edge 按原入口提交 `media_sync_request_id`、`capture_id`、`device_id`、M3 声明和采集元数据。Cloud 从节点身份和路径确定作用域，核对目标 Node、Device、所声明的采集 ID 和父 Session。Edge 始终须持当前有效的目标节点凭据。已锁定指纹的请求必须同时比对声明 SHA-256 与大小。
3. 缺字段或格式非法返回 422，请求不存在或越域返回 404，请求在当前作用域可见但已过期、撤回或绑定冲突返回 409。既有同键异参仍报 `idempotency_conflict`，且不得返回原资源。通过当前身份、作用域及请求约束后，才可返回已存在的意图。父 Session 未取消时，即便换幂等键，绑定相同且有效的重放也只复用同一对记录。取消后仅原键同参可返回历史终态，新键按既有规则拒绝。对已 fulfilled 的同请求，在自身截止前允许精确重放原结果。到期后意图 POST 拒绝，合规的历史查询仍按 M2/M3 授权处理。
4. 没有可复用的 ready Asset 时才新建意图，并要求请求仍为 `requested`、当前设备有效且 Session 未取消。Cloud 在父 Session 串行边界内同事务锁定首个 Edge 意图的 SHA-256 和大小，并写入请求绑定、Asset、UploadSession 和幂等记录。事务失败不保留单独的指纹；并发异值不能覆盖已提交的指纹。已绑定的传输失败后，新传输使用新请求和新键。
5. 完整对象校验成功时，将 `fulfilled` 与 UploadSession.completed、Asset.ready 同事务提交。仍为 `requested` 的请求在服务端截止（`now >= expires_at`）时转 `expired`，或经有权用户撤回为 `revoked`。三种终态均不可逆。现有 Session 取消规则关闭未完成上传。即使请求还可查询，也无法为 cancelled Session 开启新意图。
6. 在新请求创建或有效请求尝试开启传输时，若已有同一 tenant/site/session、同一 `capture_id` 且来源 Node/Device 相同的 ready Asset，请求记录独立用途并直接通过该 Asset 履约。指纹取自该 Asset 的已验证 SHA-256 与大小，创建者无需提交预期指纹。复用只返回本请求的 Asset 履约引用，原 UploadSession 的操作权不转移。同一作用域、来源和采集已有未终结传输时，第二个请求不能建立并行传输。复用判定与新意图准入同在父 Session 串行边界内核对。失败或过期后可新发请求。独立采集即使指纹相同仍保留独立身份。

### 传输和读取

分片准备、补签、确认、Complete 接受和 worker 最终提交复用 M3，并复核请求、节点凭据、设备及父 Session。Cloud 依据绑定的 UploadSession 核对其持久声明与请求已锁定的 SHA-256 和大小，两者不符时拒绝。分片与 Complete 请求体继续使用 M3 字段，Cloud 从持久记录读取指纹。取分片 URL 到期时间的最小值时纳入请求截止，沿用 M3 自身的签发上限、分片布局、provider 回执和验证规则。对象验证在事务外执行，最终提交重新加锁并检查状态。撤回或过期先提交时禁止 ready，沿用 M3 配对失败与清理。验证先提交时保留已完成历史。对已签发的 URL 仍以各自有效期为准。

涉及已有上传的操作沿用无锁发现父键、锁后重读。锁的相对次序是 Session → MediaSyncRequest（涉及请求时）→ UploadSession，Registry 和 M3 的现有顺序约束继续适用。验证最终提交、撤回、过期、父 Session 取消须在 PostgreSQL 17 上验证两种提交顺序。

请求、请求结果、ACK 和用途都不会授予读取权限。播放/下载签发继续按 A-read 与当前 User 身份检查，只签 ready Asset 的精确已验证对象。AnalysisGateway 的 `venue_capture` 可按已校验的相同来源 `capture_id` 对照 `edge_local_file` 与 `cloud_video_asset`。已有输入快照不可变，媒体引用变化须新建 `input_revision`。读取方各走自身授权。 [AnalysisGateway v1 输入契约](../../../docs/contracts/analysis-gateway-v1.md#输入与-profile)

### 云边交接边界

未来 Outbox/Inbox 消费者需要可核验的请求引用、作用域、目标 Node/Device、采集标识、用途、截止与最小履约结果。下行请求建立时尚未锁定 SHA-256 与大小，文件声明在 M3 上传意图入口提交。Cloud 保持请求状态权威，Edge 只按其已认证节点范围取得和使用交接信息。迟到命令或重投必须重新走 Cloud 准入，投递收据只证明投递结果。`capture.recorded` 和 ACK 本身不创建意图、授予读取权或推进履约。

M4 v1 白名单维持原有约束，批准对象、原片、上传令牌、签名 URL 和本地文件路径不得通过该同步面传递。未来如何下行与回报、事件版本、投递排序和水位由 Outbox/Inbox 卡评审。本次 Apply 的跨模块交付仅为接口约束及契约验证。人工批准的合成 MP4 路径仍是 M4.4 的测试证据。

## Risks / Trade-offs

- 有效期可能在断网或校验期间用尽。服务端 24 小时截止与原 M3 续传边界共同生效，现场仍保有原片。
- 旧调用方缺新增字段。与 Edge Runtime 负责人 Mike 确认切换时间和旧意图收口方式，兼容性检查通过后切换。
- 同指纹不代表同一次独立采集。复用需核对来源和整对象验证结果，防止内容指纹成为逻辑身份或扩大授权。
- Cloud Inbox 尚未接收 `capture.recorded`。首版创建时只核对 Session 与目标 Node/Device 的归属和有效性，能否完成上传由目标节点提交的采集标识和设备匹配决定。即便文件通过 M3，Cloud 也只能确认实际字节与已锁定的指纹相符，不能据此独立证明原始采集事实或本地当前可用性。Apply 时把「请求时核对采集事实存在」按仓库 Mock 规则登记，归属 TuIan，替换目标为 M4.3 Cloud Inbox 正常接纳的同域、同来源 `capture.recorded`。退出条件见 [任务 1.5](tasks.md#1-确认决策与契约)。 [Mock 登记约定](../../../docs/contracts/analysis-gateway-v1.md#mock-与占位) · [Notion｜P1 建立云边 Outbox/Inbox 事件同步](https://app.notion.com/p/410f602574aa8181a19ae87e25b62b4d)

## Migration Plan

Apply 前按已签认的 Q1–Q6 核对 Cloud/Edge 消费者契约。持久化扩展保留历史 Asset/UploadSession 的 ID、状态、授权、验证结果及对象引用。历史或非场馆来源无法可靠确定 `capture_id` 的记录保留空值。新约束作用于有明确来源的 Edge 同步上传。部署切换前按与 Mike 确认的方案清点并收口未终结的历史 Edge 意图，切换后无请求的 Edge POST 拒绝。历史终态的查询、中止幂等和清理继续按既有鉴权和生命周期处理。保留 User 直传 DTO 和行为。

若切换出现问题，暂停新 Edge 传输，保留已有请求、Asset、原件及审计。修复时继续保持已批准请求的准入门槛。覆盖旧版本兼容、既有历史查询路径和上游调用方的验证计划见 [tasks.md](tasks.md)。

## Open Questions

- **G4 场馆原片只读可用性投影（待负责人决定）**。选项包括延后曝光，或仅向获授权用户投影最小可用状态并定义失效、错误、隐私和离线语义。Cloud 目前没有该可用性保证。是否需要投影以及由哪个工作项交付均待产品确认。请求按已授权 Session、目标来源和声明的采集 ID 建立，可用性投影无需先行交付。
