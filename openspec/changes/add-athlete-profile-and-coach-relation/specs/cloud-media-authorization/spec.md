# 本人播放签发范围（依赖 Q5、Q7、Q11，延期时不归档此项）

## MODIFIED Requirements

### Requirement: Current asset authorization governs access signing

既有 Asset 路由的播放与下载 URL 签发 SHALL 复用 M2 当前成员、Site 和 A-read 判定，不得只检查 Site 访问或另设平行 ACL。仅 ready 且精确已验证对象可用时才可签发；不存在/不可见 MUST 返回 404，可见但非 ready MUST 返回 409。Owner/Admin 保持本 Tenant 范围，Coach 需有效资源路径，Athlete 和 Edge 不获得上述资源路径。仅当 Q5、Q7、Q11 获批，独立本人报告播放 SHALL 按 cloud-athlete-self-read 的 A3 签发，不授予 S-read、S-manage 或 A-read，亦不开放下载。

#### Scenario: Asset-only grant allows direct signing
- **WHEN** Coach 只有某 ready Asset 的有效 read grant 而无父 Session 读取权
- **THEN** 该 Asset 的直接播放/下载签发 MUST 成功，父 Session 详情、列表及兄弟 Asset MUST 仍返回 404

#### Scenario: Site membership alone and cross tenant access
- **WHEN** 同场馆无该 Asset 权限的 Coach、其他机构管理员、匿名或 Edge 请求播放/下载签发
- **THEN** 前两者 MUST 返回 404，身份无效者 MUST 返回 401；签发不得暴露对象位置或资源字段

#### Scenario: Non-ready or missing physical object
- **WHEN** 可见 Asset 尚非 ready，或 ready 的绑定版本无法确认存在
- **THEN** 前者 MUST 返回 409 asset_not_ready，后者 MUST 返回可诊断的 503 media_unavailable 且不返回 URL，不得改签同 key 的最新对象
