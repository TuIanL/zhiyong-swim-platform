# 采集事实准入

## MODIFIED Requirements

### Requirement: A cloud user requests a specific venue capture

Cloud SHALL 只允许具当前 S-manage 的已认证用户为指定 Session 建立请求，记录发起用户、服务端时间及 `requested` 状态，固定已验证的 tenant/site/session、有效的目标 Node/Device、请求方声明的不透明 `capture_id` 和用途。Cloud MUST 验证 Node 与 Device 在该场馆有效，且 Device 属于目标 Node。用户创建请求的输入 MUST NOT 包含 SHA-256 或大小。客户端不得覆盖归属、主体或状态。Cloud MUST 核对同 Tenant、Site、Session、Node、Device 和 capture_id 的 capture.recorded 正常投影及 applied 收据。

#### Scenario: A scoped user requests a declared capture

- **WHEN** 具当前 S-manage 的用户为其可管理的 Session 提交格式有效的 `capture_id`、同场馆有效的目标 Node 与其 Device 及合法用途，且存在六项匹配的正常接纳采集事实
- **THEN** Cloud MUST 允许记录请求，即使用户未提供 SHA-256 或大小。若需新上传，请求的文件指纹保持未锁定。创建请求本身不得传输字节或创建 ready Asset

#### Scenario: Invalid target source or caller

- **WHEN** Session 越域，目标 Node/Device 不在该 Session 的场馆、失效或父节点不匹配，或调用者未登录或使用节点凭据
- **THEN** Cloud MUST 拒绝请求，不新增记录且不泄露越域资源

#### Scenario: Session management is required

- **WHEN** 当前具 S-manage 的用户和仅持 Session/Asset read-grant 的用户分别申请同步
- **THEN** Cloud MUST 按 S-manage 判断发起权限。仅有读取授权的用户 MUST 被拒绝

#### Scenario: Supported purposes

- **WHEN** 请求分别提交 `coach_review`、`analysis_rerun`、`export` 或未登记用途
- **THEN** Cloud MUST 接受符合其余条件的三种登记用途，拒绝其他值。媒体读取及导出仍按各自权限校验

#### Scenario: 缺失或冲突事实不得放行 R2、R8、W3.1

- **WHEN** 缺少正常采集、任一归属或标识不符，或仅有 conflict_recorded 收据
- **THEN** Cloud MUST 拒绝创建，统一返回 HTTP 404 和 `detail.code=capture_not_found`，不泄露异域信息，不产生请求、上传、签名或资产
