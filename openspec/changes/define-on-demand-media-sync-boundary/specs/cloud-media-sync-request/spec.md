# 按需媒体同步请求

## Purpose

定义 Cloud 用户批准场馆原片按需同步的请求记录及其生命周期，约束 Edge 创建上传意图须匹配具体采集与文件指纹，并保持媒体传输、同步投递和读取授权各自的边界。

## ADDED Requirements

### Requirement: A cloud user requests a specific venue capture

Cloud SHALL 只允许当前具同步请求权限的已认证用户为指定 Session 建立 `MediaSyncRequest`，记录发起用户、服务端时间及 `requested` 状态。请求 MUST 固定已验证的 tenant/site/session、`capture_id`、来源 Node/Device、预期 SHA-256、正整数字节数及用途。客户端 MUST NOT 覆盖所属范围、主体与状态。

#### Scenario: A scoped user requests a known capture

- **WHEN** 已授权云端用户提交与可信采集来源匹配的采集 ID、有效声明指纹及用途
- **THEN** Cloud MUST 创建一条绑定记录并保留请求者与用途。创建请求 MUST NOT 自行发起字节传输或生成 ready Asset

#### Scenario: Unknown or foreign source

- **WHEN** 请求携带不存在、归属未验证或属于另一机构、场馆、Session 的采集标识，或请求主体为未登录用户或节点
- **THEN** Cloud MUST 拒绝请求，不新增记录且不泄露越域资源

#### Scenario: Session management is required under Q1

- **WHEN** Q1 采纳推荐，当前具 S-manage 的用户或仅持有效 Session/Asset read-grant 的用户分别请求同步
- **THEN** Cloud MUST 按 S-manage 判断发起权限。只有读取授权的用户 MUST 被拒绝

#### Scenario: Supported purposes under Q2

- **WHEN** Q2 采纳推荐，请求分别提交 `coach_review`、`analysis_rerun`、`export` 或未登记用途
- **THEN** Cloud MUST 接受符合其余条件的已登记用途并拒绝未知用途。所有用途 MUST 遵守相同的媒体读取权限

### Requirement: Request deadlines and terminal states are authoritative

Cloud SHALL 使用服务端 UTC 写入并判断请求截止时间。请求状态仅允许 `requested → fulfilled / expired / revoked`，到达截止时间的 `requested` 请求 MUST 失效，撤回须经 Cloud 用户授权。终态及首次终结时间 MUST 保留。正常新传输只在 M3 验证最终提交时履约。

#### Scenario: No caller can extend the deadline

- **WHEN** 用户试图自定截止时间，或 Edge 在截止处及之后重试或补签
- **THEN** Cloud MUST 拒绝客户端覆盖时间，拒绝到期后的创建意图 POST 与补签。读取、重试、心跳和同步 ACK MUST NOT 续期

#### Scenario: Fixed initial deadline under Q6

- **WHEN** Q6 采纳推荐，Cloud 新建合法请求
- **THEN** 请求截止 MUST 等于服务端发起时刻加 24 小时

#### Scenario: Revocation is terminal

- **WHEN** 有权用户撤回仍处于有效期内的 `requested` 请求，之后重复撤回或提交旧上传意图
- **THEN** Cloud MUST 保持首次撤回时间与 `revoked` 状态，拒绝旧意图，且不重写已存在 Asset 身份与采集来源

### Requirement: Edge upload admission requires a matching request

Edge 创建上传意图 SHALL 提交 `media_sync_request_id` 与 `capture_id`，并沿用现有 M2/M3 输入和节点认证。Cloud MUST 核对当前节点及设备、父 Session、请求状态与截止、采集 ID、SHA-256 和大小。意图只能为有效 `requested` 创建，有效请求现有结果的重放按资产规范处理。

#### Scenario: Registered node matches the requested capture

- **WHEN** 有效的登记节点为未取消 Session 提交与有效请求、指定设备及全部声明匹配的新意图
- **THEN** Cloud MUST 只为该请求建立一个待上传 Asset 与一个 UploadSession，并记录不可变采集来源

#### Scenario: Wrong request cannot open or replay an upload

- **WHEN** 请求不存在、越域、过期、已撤回，调用方是其他同场馆节点，或来源设备、采集 ID、哈希或大小不匹配
- **THEN** Cloud MUST 拒绝，且不得创建、返回或复活上传、签名或新的读取权限。同幂等键不能跳过检查

#### Scenario: Requestless Edge route under Q5

- **WHEN** Q5 采纳推荐并完成消费者切换，旧版 Edge POST 缺少同步请求引用或采集 ID
- **THEN** Cloud MUST 拒绝该 POST，包括凭旧键重投的请求。授权的历史状态检查及终态清理仍走既有操作

#### Scenario: Non-Edge upload compatibility under Q4

- **WHEN** Q4 采纳推荐，具 S-manage 的用户经现有 User 上传入口导入媒体，或 Edge 凭据尝试调用该入口
- **THEN** 用户 MUST 可按 M2/M3 原合同上传，无需同步请求。Edge 凭据 MUST 被 User 入口拒绝

### Requirement: Repeated requests can reuse verified media under Q3

依赖 Q3 采纳推荐。Cloud SHALL 为同一已核验采集复用其来源、指纹和作用域匹配的 ready Asset，且保留每次请求的发起与用途记录。失败或过期的请求和传输历史 MUST 保留，后续重新尝试须有新请求。

#### Scenario: Ready capture satisfies a later request

- **WHEN** Q3 采纳推荐，新获准请求指向已有 ready Asset 的同一采集，且来源、作用域、已验证 SHA-256 及大小均匹配
- **THEN** 请求 MUST 以现有 Asset 履约。Cloud MUST NOT 开新上传意图、转移原 UploadSession 的操作权或放宽读取权限

#### Scenario: Failure or expiry permits a new request

- **WHEN** Q3 采纳推荐，上次请求已过期或其已绑定上传已终结失败，现有权用户对同一采集重新请求
- **THEN** Cloud MUST 允许新请求沿当前准入条件处理，重新传输使用新键且记录新的上传意图和 Asset。旧绑定和终态 MUST 保持

#### Scenario: Concurrent approvals do not upload the same capture twice

- **WHEN** Q3 采纳推荐，两个合法请求同时试图为同一采集发起传输
- **THEN** Cloud MUST 仅允许一个未终结传输。已有匹配且 ready 的结果可供另一有效请求履约，不得仅按相同哈希复用另一独立采集

### Requirement: Synchronization events do not grant media access

云边交接 SHALL 绑定目标节点、请求和已校验采集作用域。Cloud SHALL 保留请求权威并对迟到或重放的交接执行当前准入。同步 v1 MUST 继续只接收已列入白名单的有界元数据，禁止新增批准对象、原片、上传令牌或签名 URL。

#### Scenario: Recorded capture and ACK leave the original at the venue

- **WHEN** 场馆上报合法 `capture.recorded` 并收到同步 ACK，或重放该上报
- **THEN** Cloud MUST 仅按同步契约记录采集事实与收据，不能据此建立同步请求、上传意图、ready Asset 或读取授权。Edge MUST 保留本地原件

#### Scenario: A request or its receipt cannot read media

- **WHEN** 调用者只持请求引用、用途、投递回执或履约标识，且不具目标资产当前的读取权限
- **THEN** 媒体读取入口 MUST 拒绝签发播放或下载 URL。完成上传也不得变更现有 Session/Asset grant 或触发本地原件删除
