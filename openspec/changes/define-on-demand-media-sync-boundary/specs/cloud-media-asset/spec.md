# 媒体资产 Delta

## MODIFIED Requirements

### Requirement: Asset scope and source pairing

Asset 的 tenant_id、site_id、session_id MUST 由已校验的父 Session 决定且创建后不可改；origin 为 edge 时节点与设备来源 MUST 同时存在且属于该场馆与认证节点，manual 时二者 MUST 为空，derived 时 MUST 存在同租户/场馆/会话的父 Asset。

按需同步产生的新 Edge Asset 另 MUST 保存与请求及目标节点上传意图一致的 `source_capture_id`，与同域 Session/Node/Device 一起固定且创建后不可修改。历史或非场馆来源记录没有经核对的绑定时保留空值。

#### Scenario: Edge source must match credential

- **WHEN** 节点凭据为 A 节点，请求声明属于 B 节点的 device_id，或该 device 已 disabled
- **THEN** 服务 MUST 返回 404 或 409 且不创建任何 Asset 或 UploadSession

#### Scenario: Manual capture has no device

- **WHEN** 具 S-manage 的用户为某 Session 创建人工上传意图
- **THEN** 服务 MUST 写入 origin=manual、source_edge_node_id 与 source_device_id 为空、created_by_user_id 为当前用户

#### Scenario: Scope is not client-writable

- **WHEN** 请求试图指定 tenant_id、site_id、session_id、origin、created_at 或 received_at
- **THEN** 服务 MUST 返回 422 且不创建记录

#### Scenario: No public derived creation path

- **WHEN** 任何调用者尝试在请求中指定 origin=derived 或 derived_from_asset_id，或寻找公开的派生创建操作
- **THEN** 服务 MUST 返回 422 或不存在该操作，派生资产 MUST NOT 经公开接口产生

#### Scenario: Cross-session derived reference is rejected

- **WHEN** 存储层收到一条 derived 记录，其父 Asset 属于另一 Session 或另一机构
- **THEN** 数据库 MUST 以复合外键拒绝该写入，MUST NOT 出现跨 Session 或跨机构的派生链

#### Scenario: A synchronized asset keeps capture provenance

- **WHEN** 匹配请求的 Edge 意图创建 Asset，之后读取同次采集的已验证资产或定位 AnalysisGateway 的场馆输入
- **THEN** Cloud MUST 保留精确的来源采集 ID，并可用已匹配的采集标识和同域来源关联该输入。客户端不能改写或以相同摘要将资产绑定至其他采集

### Requirement: Existing intent replay precedes new intent state checks

上传意图重试 SHALL 在重新确认当前身份、资源权限与主体作用域后检查既有幂等记录。同主体/作用域/键且摘要相同时 MUST 返回原 Asset/UploadSession 的当前状态；不同摘要 MUST 返回 409 idempotency_conflict。只有不存在记录的新请求才应用 cancelled 禁止新建等状态约束，User 与 Edge MUST 一致。

按需 Edge 路径返回幂等结果前 MUST 核对请求引用、采集和同域来源、声明与已锁定指纹、当前截止及撤回状态。已有绑定的同请求只可在截止前精确重放。原 Session 取消场景的 Edge 调用须满足这些当前准入约束。取消后不接受新键。

#### Scenario: Cancelled session returns original terminal pair
- **WHEN** 原主体成功创建意图后 Session 被取消，再以同键同参重试
- **THEN** 服务 MUST 返回 201 与原两个 ID 的 failed/session_cancelled 当前终态，不创建新记录、不复活、不覆盖原因或首次时间

#### Scenario: New key and conflicting key after cancellation
- **WHEN** 有权原主体在 cancelled Session 上用新键，或用原键不同摘要提交
- **THEN** 新键 MUST 返回 409 state_conflict，原键异参 MUST 返回 409 idempotency_conflict，两者均无新增记录

#### Scenario: Replay cannot bypass current authorization
- **WHEN** 用户已失去当前成员/场馆/资源管理权限，或 Edge 凭据已过期/撤销，再重放原键
- **THEN** 服务 MUST 按当前身份与可见性拒绝访问，不得从幂等缓存返回越权资源或签名 URL

#### Scenario: A request replays its single transfer with a different key

- **WHEN** 父 Session 未取消时，同一有效请求在同一节点以相同参数并发创建或之后换键重试
- **THEN** Cloud MUST 只返回同一 Asset 和 UploadSession，不产生第二个传输。请求绑定、已锁定 SHA-256 或大小不一致，或同键异参 MUST 被拒绝

#### Scenario: Request expiry or revocation wins over an Edge replay

- **WHEN** Edge 身份仍有效，但原请求已撤回或已达到截止
- **THEN** Cloud MUST 拒绝创建意图 POST 的重放，不能改变原 Asset、UploadSession 或返回签名信息
