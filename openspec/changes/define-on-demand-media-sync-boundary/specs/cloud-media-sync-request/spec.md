# 按需媒体同步请求

## Purpose

定义 Cloud 用户批准场馆原片按需同步的请求及其生命周期，按目标节点、设备和采集标识限定 Edge 准入，约束首次上传时的指纹锁定与后续核对，并保持媒体传输、同步投递及读权各自的边界。

## ADDED Requirements

### Requirement: A cloud user requests a specific venue capture

Cloud SHALL 只允许具当前 S-manage 的已认证用户为指定 Session 建立请求，记录发起用户、服务端时间及 `requested` 状态，固定已验证的 tenant/site/session、有效的目标 Node/Device、请求方声明的不透明 `capture_id` 和用途。Cloud MUST 验证 Node 与 Device 在该场馆有效，且 Device 属于目标 Node。用户创建请求的输入 MUST NOT 包含 SHA-256 或大小。客户端不得覆盖归属、主体或状态。

#### Scenario: A scoped user requests a declared capture

- **WHEN** 具当前 S-manage 的用户为其可管理的 Session 提交格式有效的 `capture_id`、同场馆有效的目标 Node 与其 Device 及合法用途
- **THEN** Cloud MUST 允许记录请求，即使未接收该采集的 Cloud Inbox 事实且用户未提供 SHA-256 或大小。若需新上传，请求的文件指纹保持未锁定。创建请求本身不得传输字节或创建 ready Asset

#### Scenario: Invalid target source or caller

- **WHEN** Session 越域，目标 Node/Device 不在该 Session 的场馆、失效或父节点不匹配，或调用者未登录或使用节点凭据
- **THEN** Cloud MUST 拒绝请求，不新增记录且不泄露越域资源

#### Scenario: Session management is required

- **WHEN** 当前具 S-manage 的用户和仅持 Session/Asset read-grant 的用户分别申请同步
- **THEN** Cloud MUST 按 S-manage 判断发起权限。仅有读取授权的用户 MUST 被拒绝

#### Scenario: Supported purposes

- **WHEN** 请求分别提交 `coach_review`、`analysis_rerun`、`export` 或未登记用途
- **THEN** Cloud MUST 接受符合其余条件的三种登记用途，拒绝其他值。媒体读取及导出仍按各自权限校验

### Requirement: Request deadlines and terminal states are authoritative

Cloud SHALL 从发起时刻起以服务端 UTC 设定 24 小时截止，并在校验时使用服务端 UTC。状态仅允许 `requested → fulfilled / expired / revoked`，达到截止的 `requested` 请求 MUST 失效。撤回须经 Cloud 用户授权。终态及首次终结时间 MUST 保留。新传输仅在 M3 验证最终提交时履约。

#### Scenario: No caller can extend the deadline

- **WHEN** 用户试图自定截止时间，或 Edge 在截止处及之后重试创建意图或补签
- **THEN** Cloud MUST 拒绝客户端覆盖时间与到期后的创建意图 POST 和补签。读取、重试、心跳和同步 ACK MUST NOT 续期

#### Scenario: Fixed initial deadline

- **WHEN** Cloud 新建合法请求
- **THEN** 请求截止 MUST 等于服务端发起时刻加 24 小时

#### Scenario: Revocation is terminal

- **WHEN** 有权用户撤回有效的 `requested` 请求，之后重复撤回或提交旧上传意图
- **THEN** Cloud MUST 保持首次撤回时间和 `revoked` 状态，拒绝旧意图，且不改写已有 Asset 身份与采集来源

### Requirement: Edge upload admission requires a matching request

Edge 创建上传意图 SHALL 提交 `media_sync_request_id`、`capture_id`、`device_id` 及既有 M3 声明。Cloud MUST 校验当前认证节点是有效请求指定的目标节点、设备和采集标识匹配、父 Session 与作用域一致。仅有效 `requested` 请求可建立新意图，原绑定结果的重放按资产规范处理。

#### Scenario: Target node matches the requested capture

- **WHEN** 目标节点为未取消的 Session 提交与有效请求的目标设备、采集标识匹配且声明有效的新意图
- **THEN** Cloud MUST 只建立一个待上传 Asset 和一个 UploadSession，并记录不可变采集来源

#### Scenario: Wrong request cannot open or replay an upload

- **WHEN** 请求不存在、越域、过期或已撤回，调用方是其他节点，或目标 Device 和 `capture_id` 任一不匹配
- **THEN** Cloud MUST 拒绝，且不得创建、返回或复活上传、签名或新的读取权限。旧幂等键不能跳过检查

#### Scenario: Requestless Edge route is rejected

- **WHEN** 切换后的旧版 Edge POST 缺少同步请求引用或采集 ID
- **THEN** Cloud MUST 拒绝该 POST，包括凭旧键重投的请求。授权的历史状态检查及终态清理仍走既有操作，开发和测试均使用同一上传准入

#### Scenario: Non-Edge upload compatibility

- **WHEN** 具 S-manage 的用户经现有 User 上传入口导入媒体，或 Edge 凭据尝试调用该入口
- **THEN** 用户 MUST 可按 M2/M3 原合同上传，无需同步请求。Edge 凭据 MUST 被 User 入口拒绝

### Requirement: The first upload pins the declared file fingerprint

首个获准 Edge 意图的 `expected_sha256` 与 `expected_size_bytes` SHALL 与请求绑定和上传意图在同一事务写入并锁定。后续重放、补签和 Complete MUST 与已锁定值相符，异值拒绝且不得覆盖。文件实际指纹只由 M3 整对象校验确认。

#### Scenario: Admission and fingerprint pinning are atomic

- **WHEN** 有效请求的首次 Edge 意图通过准入并声明合法 SHA-256 和大小，或初始事务中途失败
- **THEN** Cloud MUST 将指纹及 UploadSession、Asset 绑定全部提交或一并回滚。并发异值只能有一组成功绑定

#### Scenario: An Edge replay cannot change the declared file

- **WHEN** 同请求重放时声明的 SHA-256 或大小与已锁定值不同
- **THEN** Cloud MUST 拒绝重放并保留原指纹和绑定，不颁发新签名或创建新上传

### Requirement: Repeated requests reuse verified media

Cloud SHALL 为同一 tenant/site/session、同一 `capture_id` 且同一来源 Node/Device 复用已有 ready Asset，采用其已验证 SHA-256 与大小，并独立记录每次请求的发起及用途。失败或过期的历史 MUST 保留，重新传输须有新请求。

#### Scenario: Ready capture satisfies a later request

- **WHEN** 新获准请求与 ready Asset 的采集标识、来源及作用域一致
- **THEN** 请求 MUST 使用该 Asset 的已验证 SHA-256、大小及资产引用履约。Cloud MUST NOT 建立新上传意图、转移原 UploadSession 的操作权或放宽读权

#### Scenario: Failure or expiry permits a new request

- **WHEN** 上次请求已过期或其绑定上传已终结失败，当前有权用户为同一采集再次请求
- **THEN** Cloud MUST 允许新请求按当前准入处理。重新传输使用新键并建立新的资产、上传意图和指纹绑定，旧绑定与终态保持原样

#### Scenario: Concurrent approvals do not upload the same capture twice

- **WHEN** 两个合法请求同时试图为同一作用域和同一来源的同一采集发起传输
- **THEN** Cloud MUST 仅允许一个未终结传输。其 ready 结果可供另一有效请求履约，独立采集的 Asset 即使哈希相同也不得复用

### Requirement: Synchronization events do not grant media access

云边交接 SHALL 绑定目标节点、请求和采集作用域。Cloud SHALL 保留请求权威并对迟到或重放的交接执行当前准入。M4 v1 MUST 继续只接受已列入白名单的有界元数据，禁止传递批准对象、原片、上传令牌或签名 URL。

#### Scenario: Recorded capture and ACK leave the original at the venue

- **WHEN** 后续 Cloud Inbox 接纳合法 `capture.recorded`、返回同步 ACK，或场馆重放该事件
- **THEN** Cloud MUST 仅按同步契约记录事实与收据，不能据此建立同步请求、上传意图、ready Asset 或读取授权。Edge MUST 保留本地原件

#### Scenario: A request or its receipt cannot read media

- **WHEN** 调用者只持请求引用、用途、投递回执或履约标识，且不具目标资产当前读取权限
- **THEN** 媒体读取入口 MUST 拒绝签发播放或下载 URL。完成上传也不得变更现有 Session/Asset grant 或触发本地原件删除

### Requirement: Edge lists pending media sync requests without claiming them

Cloud SHALL 提供独立的 `GET /api/v1/edge/media-sync-requests`（`listEdgePendingMediaSyncRequests`），只接受节点 Bearer 凭据和可选的 `limit`（默认 50，1–100，越界返回 422）。结果按 `created_at`、`id` 升序，只有 `items` 和 `has_more`，每项仅含 `media_sync_request_id`、`session_id`、`capture_id`、`device_id`、`purpose`、`created_at`、`expires_at` 和可为 null 的 `upload_session_id`。云边同步 v1 白名单保持不变。

#### Scenario: Only the target node can discover the request

- **WHEN** Edge 查询待上传录像
- **THEN** Cloud MUST 仅按凭据返回同机构同场馆且目标为本节点的请求，拒绝指定作用域。凭据缺失、无效、过期、撤销、代次过旧、节点停用或使用用户会话时返回 401 `edge_unauthorized`

#### Scenario: Terminal or ineligible requests are omitted

- **WHEN** 请求已履约、撤回、到期，或绑定的上传已失败、中止、完成或到期
- **THEN** Cloud MUST 排除该请求。未绑定的请求仅在状态为 `requested`、未到期、训练课未取消且设备为 `active` 时返回，上传编号为 null

#### Scenario: A restarted node resumes the original upload

- **WHEN** 未到期的 `requested` 请求绑定了未到期的 `uploading` 或 `completing` 上传
- **THEN** Cloud MUST 返回原上传编号，供 Edge 核对已传分片及完成状态

#### Scenario: Polling has no side effects

- **WHEN** 节点重复查询且数据和有效期条件不变
- **THEN** Cloud MUST 返回相同结果及 `Cache-Control: private, no-store`，不加写锁、不认领、不写入过期状态，创建上传时仍须重新校验
