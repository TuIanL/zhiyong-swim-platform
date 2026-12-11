# 媒体传输 Delta

## MODIFIED Requirements

### Requirement: Completion authority is current at publication

完整对象验证最终提交 SHALL 重查发起用户当前成员/Site/S-manage及接受complete的身份有效性，或原节点/Device状态及接受凭据有效性。若在最终提交前失权，系统 MUST 以upload_failed配对失败并登记清理，不能因请求曾被接受而发布ready；已先成功完成的历史对象仍按当前A-read控制访问。

按需 Edge 传输的最终提交还 MUST 检查同一绑定请求仍为有效的 `requested`，且 UploadSession 的声明 SHA-256 与大小等于请求已锁定值。请求先到期、撤回或指纹不符时 MUST 按既有 M3 失败、审计和清理规则收口，保留先提交的终态。验证先成功时 MUST 在同一事务提交请求 `fulfilled`、上传 `completed` 与资产 `ready`。

#### Scenario: Authority is lost while bytes are verified
- **WHEN** completing期间用户失去成员/角色/Site权限、接受身份到期/撤销，或节点/来源设备停用
- **THEN** 最终提交 MUST 不产生ready，上传和Asset MUST 配对failed/upload_failed并留安全审计，原来源与采集时间不得改写

#### Scenario: Earlier successful completion is immutable
- **WHEN** completed/ready已先成功提交，之后主体权限或凭据失效
- **THEN** 历史终态和验证引用 MUST 保留，后续公开操作按当前身份/授权拒绝，不得把历史ready回退为failed

#### Scenario: Request expiry or revocation races final commit

- **WHEN** 有效请求已进入 `completing`，在事务外进行整对象验证时，请求到期或被撤回
- **THEN** 请求失效先发生时 MUST 禁止提交 ready 和 fulfilled，沿用 M3 的终结和清理。最终验证先成功提交时 MUST 保留三个已提交的终态，后续访问继续检查当前 A-read

### Requirement: Bounded multipart layout and part credentials

新建意图的最大对象大小 MUST 为2 GiB，固定分片大小 MUST 为16 MiB；服务 SHALL 根据声明总大小固定分片布局，编号从1连续覆盖对象，除末片外大小固定，末片按剩余字节确定。每次最多签发100个 part URL，单个 Part URL TTL MUST 不超过300秒且不得超过上传剩余期限或签发者身份有效期。访问 URL 默认60秒且硬上限300秒。范围与数量还 MUST 满足 provider 限制。分片 URL MUST 仅允许目标上传的指定 part 动作，不能合并、读取或删除对象，也不能延长 UploadSession；M2历史意图保留原有24小时默认/7天上限。

按需 Edge 分片 URL 的到期 MUST 同时不晚于同步请求截止。新增传输能力前，Cloud MUST 核对当前请求、同一 UploadSession 绑定，并用持久化的声明值核对已锁定的 SHA-256 与大小。分片和 Complete 沿用既有 M3 输入。

#### Scenario: Invalid part request
- **WHEN** 请求含重复、零、负数、越界编号，过多编号或不符合布局的大小
- **THEN** 服务 MUST 返回 422 且不签发任何 URL；合法批次可乱序上传，最终合并顺序仍按编号

#### Scenario: Bounded signing and expired identity
- **WHEN** 原发起主体申请有效分片 URL，之后身份撤销或会话过期
- **THEN** 签名到期时间 MUST 不超过配置上限、该上传 expires_at 和签发时身份有效期的最小值；后续申请 MUST 重认证并拒绝失效身份，已签 URL 不能使终态上传重新可完成

#### Scenario: An upload cannot acquire new transfer authority after request loss

- **WHEN** 请求已撤回、到期或其绑定不合法，原节点尝试准备传输、补签分片、确认分片或提交新的 Complete
- **THEN** Cloud MUST 拒绝产生新增传输能力或新的完成作业。已签 URL 仍遵从原有效期，且不得绕过最终准入；授权的历史查询与终态清理继续遵循 M3

#### Scenario: Re-signing and completion require the pinned fingerprint

- **WHEN** 请求仍有效，但绑定上传意图的声明 SHA-256 或大小与请求已锁定值不一致，原节点申请补签或提交 Complete
- **THEN** Cloud MUST 拒绝操作，不签发分片 URL、不接受新完成作业、不覆盖已锁定值
