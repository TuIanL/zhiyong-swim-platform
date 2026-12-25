# Design

## Context

核对 origin/main `1285556` 和只读 #28 `31b14f9`，与背景提交一致。main 至 20261220_0007，#28 增加 20261223_0008 且迁移移入 src/swimplatform/migrations。其任务创建从 SyncInbox 查 applied 事实，报告仍在规划中。前端 Mock 只作迁移参考。

|阶段（依赖 Q9）|Apply 开始前重新核对|
|---|---|
|Propose|现在可做，无 PR 前置。#25 无代码依赖，若已合并仅复核契约目录与 placeholders.json|
|PR 1|等 #28 合并，避免 models.py、迁移链、openapi.json、tests/pg_support.py 批准表清单冲突。按合并后 main 实际 head 定 down_revision 并顺延编号，预计 0009。不等任务组 3|
|PR 2|等 PR 1 及 add-cloud-analysis-task-and-report 任务组 3 合并，核对以下真实接口，再启用学员读取|

### 本 Change 需要任务组 3 提供什么

|需要|#28 design 已写|尚未约定，PR 2 协调|
|---|---|---|
|按 analysis_task_id 取 ReportData、来源|有 getAnalysisReport，3.1–3.3、3.5|无可在本人授权后调用的内部查询约定，不以学员身份调用管理路由|
|当前发布状态|有整份发布、撤回、状态快照及 Mock 禁发，3.3–3.5|无同 capture 全部报告的事务内检查、与归属共锁或版本校验|
|任务对应的 session_id、capture_id|有任务绑定和列表过滤，创建代码已写入二者|无本人查询专用联查，需带 tenant/site 并核对唯一事实及来源|

analysis-report 尚未进入主规格，只列依赖，不写其 MODIFIED。

## Goals / Non-Goals

目标是用同课学员甲、学员乙验证管理员、教练、学员的边界。沿用 proposal 的全部排除项。班组和监护人留到试点后。公开材料仅用虚构称呼和 example.com 邮箱，禁止日志或错误回显姓名、备注。

## Decisions

以下均按推荐推演，**待负责人决定**。Delta 和任务引用 Q 编号，未获批前不视作授权。

|问题|选项、推荐及代价|
|---|---|
|Q1 档案与账号|推荐 A 独立 athlete_id，可空绑定，未注册的低龄学员也能登记，Web 要换主键。B 用已注册 user_id 作主键，省改动但无账号不能登记|
|Q2 字段|推荐 A 显示名必填，性别、出生年份、水平、备注选填，符合页面，增加隐私校验。只收年份，备注限 500 字且本人不可见。B 仅显示名和水平，信息少但页面须裁减|
|Q3 谁管理|推荐 A owner/admin 管档案、停用、绑定和关系，有效教练仅改水平与备注，现场需管理员。B 教练可创建，须同事务自关联、限定本机构、处理重试和同名消歧，禁止代绑、改派及接管已有档案|
|Q4 关系是否授予课权|推荐 A 仅限档案和新增参与资格，保留 M2。**解除后原教练仍能看到自己课上该学员的历史录像和报告**（仍满足既有权限时），请判断是否满足「教练仅能查看被授权学员」。B 可跨教练看关联学员，解除后自己课也隐藏该人，须重做课内逐人过滤和 grant 规则|
|Q5 读取入口|推荐 A 独立 /api/v1/me，另建安全投影，按归属读报告，不要求 SiteMembership，换馆保留历史，仍不能访问场馆资源。B 按 #28 给 S-read 加 athlete，开发少但泄露同课数据。另可要求场馆授权，撤权会丢历史视图|
|Q6 已发布时改派|推荐 A 先全部撤回，否则 409，增加复核和事务成本。B 直接改，已发布报告立即转给新学员，存在误披露风险|
|Q7 本人录像|推荐 A 按产品需求 01 第 2 节提供独立短期播放，增加对象核验、签发、媒体隔离测试和播放器联调，画面可能含旁人。B 试点只看报告，若影响 1 月初交付独立延后 PR 2 最后一项|
|Q8 添加成员|推荐 B「我的账号」复制 ID 交 owner，沿用 user_id，无后端改动但多一步。A 仅 owner 按完整邮箱精确添加，禁模糊查询。任意用户可自建机构成为 owner，直接添加后可从名单枚举账号和显示名，须按账号/IP/邮箱限流、统一响应和时序、异步邀请，接受前名单不得泄露是否存在|
|Q9 切分|推荐 A 分上表两批，PR 1 档案、关系、名单、归属、场馆授权名单和矩阵，PR 2 本人报告、发布互锁、AG-M09 和可选播放，需过渡保护。B 合并实施，减少过渡但全部等任务组 3|
|Q10 AG-M09|推荐 A 新语义下 subject_refs 若出现仅为 Cloud athlete_id 引用数组，场馆快照仍省略，归属只存 Cloud，需版本评审。B 创建时下发 ID，快照不可变且重跑复用，改派后过期并向 Edge 暴露标识|
|Q11 播放与主规格冲突|Current asset authorization governs access signing 明禁新增 Athlete 路径，Three resource capabilities 与 Explicit site scope 也限制资源访问。推荐 A 仅为报告派生播放明确签发例外，需共同批准，保留场馆、Session、Asset 接口限制。B 原文不动，延后播放|
|Q12 v1 兼容|analysis-gateway-contract 禁止同主版本改变语义，现有个人及场馆有效样例含 subject-1。推荐 A 保留 v1 不透明引用，新主版本承接 Q10，双版本有维护成本。B 暂缓语义变更，AG-M09 保持 open|
|Q13 既有集合状态码|main 的 list_sessions 经 site_access 后按谓词过滤，有场馆权的 athlete 可得 200 空页。推荐 A 按验收要求现有资源集合也统一 404，须同步旧测试和客户端。B 保留空页，仅详情和子资源 404，需调整验收|
|Q14 采集唯一性|sync_inbox 只保证 assignment_id + capture_id 唯一，#28 创建按课查单行。推荐 A 按完整课域解析，歧义拒绝，个别数据须核实。B API 增加 event_id 并贯穿任务绑定，影响共享接口|
|Q15 批准表差异|主规格 19 表、未归档按需同步 20 表、main 测试 26 表、#28 测试 35 表。推荐 A 逐表复核后累计登记，增加归档协调。B 先由上游分别补齐再重建本 Delta，会延后归档|
|Q16 停用账号的状态码|本人条件失败要求 404，但 api.py 的 identity 将停用账号按无效凭证返回 401。推荐 A 保留认证层 401，已认证后业务拒绝统一 404，验收须区分两层。B 本人入口把停用账号单独转为 404，偏离统一认证并可能暴露账号状态|

### Q5 对 #28 的替代说明

S-read 以整节课为单位，经 A-read 还可读课内所有录像。学员甲参加同一课就能看到学员乙的任务、报告和录像。若选 A，下表取代 #28「Edge HTTP 绑定与 User HTTP 绑定」中的扩展说明，本次不编辑上游文件。

|待同步原句或位置|建议替换|
|---|---|
|「Athlete 本人读取的扩展点是现有共享 Session 级 S-read 谓词构造器」|扩展点为独立本人查询服务|
|「教练—学员关系 Change 在该构造器加上匹配学员本人及关系有效性的 role=athlete 分支，分析任务/报告路由继续复用 S-read」|原路由继续 S-read，云资产按需叠加 A-read，学员始终拒绝。本人报告另查绑定、归属和发布|
|任务 3.5「Athlete 本人读取扩展点保留在现有 Session read predicate 构造器」及风险段「学员关系分支另行 Change」|同步改为独立本人入口，关系不授予课权|

### 数据与并发（Q1–Q6、Q14）

|拟增表|约束与写法|
|---|---|
|athlete_profiles、athlete_binding_history|机构内 athlete_id，非空 (tenant_id,user_id) 唯一。管理员绑定有效本机构 athlete，解绑置空，换绑原子校验新账号，冲突 409 不抢占。相同目标无操作。每次变化追加旧/新 user_id、操作者、服务端时间，换绑后新账号能看该档案历史，旧账号立即失效|
|coach_athlete_relations|按机构、教练 user_id、athlete_id 建 ended_at IS NULL 部分唯一索引。记录起止时间及各自操作者。锁成员再锁档案，重复建立或解除不改原记录，重建开新行|
|session_participants|以机构、场馆、课、档案约束归属，泳道可空。TrainingSession 新增内部 roster_version 默认 0，不开放 PATCH。名单和归属共用版本，锁课后比较 expected_version，不同返回 409 并重新读取，改变才递增。整组原子替换，停用者可原样保留，禁止移除仍有归属者|
|capture_ownerships、capture_ownership_history|当前表按同课 capture 唯一，引用 applied 事件 event_id 和参与行，移除受 RESTRICT。历史独立追加原/新 athlete_id（含空）、操作者、时间、事件和版本，不依赖可删除的参与行。清空只删当前映射|

共六表。使用复合外键约束同机构、同课，历史引用稳定 User/档案并限制级联删除。TenantMembership 随父级 CASCADE，历史不得挂其级联。变更角色或移除成员时同事务先结束相关教练关系或解除学员绑定并记操作者，再改删成员；重入不恢复。停用同样结束关系和解绑，保留参与及归属历史。每请求复查当前成员、账号、角色与档案状态。

名单读按 S-read，仅给参与 ID、泳道和归属 ID，姓名仅从可见档案解析。写按 S-manage，教练新增须有效关系，归属目标须是有效参与者，教练指派也查目标关系。仅从同步事实验证 tenant/site/session/capture、kind=capture.recorded、disposition=applied，冲突行不可用。无唯一正常行拒绝，后续出现歧义停止本人披露。原片不必上云。

**发布竞态（Q6）** PR 1 无发布依赖，不开放任何本人入口。任务组 3 若先上线，部署前冻结归属写入（含首次和清空），直到 PR 2 互锁上线；若已先合并则 PR 1 上线即冻结。切换前核查已有发布与归属，无法确认则先撤回再复核。PR 2 对发布、撤回、名单和归属写统一按 Session → 涉及成员及档案（按 ID）→ 归属 → 同采集任务与报告（按任务 ID）加锁，缺行也有课锁。PG 用 FOR UPDATE，SQLite 写事务先 BEGIN IMMEDIATE。锁后重鉴权、重读版本与状态，整笔提交。发布提交复核所见 roster_version，改派先赢则旧发布 409 须重审，发布先赢则任一已发布阻断首次指派、改派或清空，全部撤回才允许。发布端新增版本前置条件须和任务组 3、Web 同步评审。回退先关本人入口并冻结归属写，再回退服务。

### 接口提案（Q1–Q7、Q11、Q13）

均以 /api/v1 为根。T=/tenants/{tenant_id}，P=T/athletes/{athlete_id}，S=T/sites/{site_id}，C=S/training-sessions/{session_id}，M=/me，R=M/reports/{analysis_task_id}。管指 owner/admin，教指有有效关系的 coach，本指当前绑定的 athlete。所有行共同失败为身份无效 401、不可见 404、格式错误 422，表中列额外失败。按 Q16 区分身份失效与业务拒绝，本人业务条件不满足统一 404。可读但写权限不足 403。

|方法|路径|operationId|谁能调|成功|额外失败|Mock|
|---|---|---|---|---|---|---|
|GET|T/athletes|listAthletes|管、coach|200 档案页|—|WEB-M06|
|POST|T/athletes|createAthlete|管|201 档案|403|WEB-M06|
|GET|P|getAthlete|管、教|200 档案|—|WEB-M06|
|PATCH|P|updateAthlete|管、教限字段|200 档案|403/409|WEB-M06|
|POST|P/deactivate|deactivateAthlete|管|204|403|WEB-M06|
|PUT|P/account|setAthleteAccount|管|204|403/409|WEB-M06|
|PUT|P/coaches/{coach_user_id}|linkCoachAthlete|管|204|403/409|WEB-M06|
|DELETE|P/coaches/{coach_user_id}|unlinkCoachAthlete|管|204|403|WEB-M06|
|GET|C/participants|listSessionParticipants|S-read|200 名单|—|WEB-M06|
|PUT|C/participants|setSessionParticipants|S-manage|200 名单|403/409|WEB-M06|
|PUT|C/captures/{capture_id}/athlete|setCaptureAthlete|S-manage|200 名单|403/409|WEB-M06|
|GET|S/members|listSiteMembers|管|200 成员页|403|WEB-M10|
|GET|M/training-records|listMyTrainingRecords|本|200 摘要页|—|WEB-M07|
|GET|M/training-records/{athlete_id}/{session_id}|getMyTrainingRecord|本|200 摘要|—|WEB-M07|
|GET|R|getMyReport|本|200 报告视图|—|WEB-M07|
|POST|R/playback|issueMyReportPlayback|本|200 播放状态|503|WEB-M07|

现有 #28 发布操作 publishAnalysisReport 在 PR 2 另加必填 expected_version，成功结构沿用任务组 3，版本不符 409，无新增 Mock。各行 Apply 时登记 openapi.json 唯一 operationId、Bearer、路径 UUID、查询、封闭请求/响应、无体 204 和全部错误 Schema（沿用 detail.code/message 及框架校验结构，过滤输入值）。无下述入参时无请求体。列表先过滤后分页，limit 默认 20、1–100，cursor 绑定主体、作用域、筛选及排序版本，返回 items、next_cursor，无 total。聚合顺序按 created_at 与 ID 倒序，主体及授权变动时重查。本人入口必填 tenant_id 查询参数，跨机构分别取页。

|与前端暂定契约逐项差异|拟用类型及接入方式|
|---|---|
|M06 列表、详情、修改|列表数组改页，详情和 PATCH 的 user_id 改 athlete_id。档案含 athlete_id、可空 user_id、active、Q2 五字段和 coaches[{user_id,display_name}]，替换 coach_user_ids，不调机构成员列表。PATCH 只传变更，教练越权整单拒绝|
|M06 新建、停用、绑定|新增三路。创建传 Q2 字段，显示名去空白后 1–100 字，gender 为 male/female，birth_year 为 1900 至当年整数，level 最多 50 字，可选项可空。停用无体，绑定传必填可空 user_id|
|M06 关系 PUT、DELETE|只替换路径中的学员主键，教练仍用账号 ID，均无体|
|M06 参与 GET、PUT 和新增归属 PUT|路径沿用课前缀。数组改 {version,items}，每项 athlete_id、lane（空或 1–99）、capture_ids[]，移除 athlete_user_id、device_id、单 capture_id。整组写 {expected_version,items:[{athlete_id,lane}]}，重复拒绝。归属单写 {expected_version,athlete_id}，空值清除|
|M10 名单|沿用 auth.ts 的 S/members，Member[] 改页，项仅 user_id、display_name、role。另给 managers_have_implicit_access=true，UI 标明管理员即使未列出也有权|
|M07 记录列表和新增详情|原跨机构数组改机构页，详情带本人档案避免同课共用地址。区别于 Mock 只取 completed，按参与取摘要，不依赖是否已有报告。仅 athlete_id、session_id、本人泳道、开始时间和 reports[]（本人已发布真实任务 ID、capture_id、generated_at、published 状态）。不返回整份 Session/Site、自由标题、同课人数或任务总数|
|M07 报告|路径保留并加机构参数。裸 ReportData 改 {subject:{athlete_id,display_name},report}。从 subject.display_name 取代 session_display.athlete_display_name。report 从确定性正文白名单投影本人指标、诊断、证据时间、质量、版本和发布时间信息，排除自由课名、旁人标识与内部引用。管理端如需姓名同样在外层按当前归属和档案可见性附带，否则置空。姓名和 athlete_id 均不写入 ReportData，改派不改分析结果|
|M07 新增播放|无体。仅本人当前真实已发布任务，按完整域、来源节点、设备和 source_capture_id 唯一匹配 ready 已验证对象。未上云或未 ready 返回 {status:no_video}（无视频），绑定版本无法核验返回 503。可用返回 status、url、expires_at，不给下载或同步入口|

## Risks / Trade-offs

本人请求每次重查有效账号、本机构 athlete、未停用本人绑定和参与，报告及播放另查当前归属、真实来源和当前发布。摘要可为空报告数组，未发布、撤回、Mock 与无报告不可区分。禁共享缓存。签发仅精确对象，默认 60 秒，正 TTL 不超过 300 秒、配置与身份/授权剩余期限，private/no-store，不落日志或幂等缓存。撤权只阻止新签发，已发地址到期前可能有效，不能阻止录屏或承诺旁人不入镜。

### 归档与共享契约

先归档 define-on-demand-media-sync-boundary，再对齐任务控制、同步收件箱和 #28 增量，最后归档本项。逐次从最新主规格重取两条完整要求，合并场景并按 revision 核对迁移、模型、批准表和反射结果，不用旧全文覆盖新场景。当前 Delta 按 #28 的 35 表加六表推演，任务组 3 若再加表须经批准重算。保留历史版本计数。

### 现有占位处理表

|占位|任务|替换完成条件|
|---|---|---|
|AG-M09|2.4，项目负责人与受影响方 Mike 评审|登记退出条件为「业务档案模型 Change 合并」。提案或单个实现 PR 不足，待范围合并且授权、版本和消费者验证完成才清活动标记并 replaced，否则 open|
|WEB-M06|1.7，Claude|真实档案、关系、名单及多录像归属联调和越权用例通过，移除假数据和抛错分支|
|WEB-M07|2.5，Claude|本人记录、报告及发布撤回联调通过，移除模拟读取；播放若延期隐藏入口|
|WEB-M10|1.7，Claude|真实显式成员页与隐式管理权限提示联调通过，移除模拟名单|

Q10/Q12 下与 Mike 约定兼容窗口，旧快照按原版本重跑，新版本验证引用，均不以引用授权。同步 docs/contracts/analysis-gateway/ 及 services/cloud/src/swimplatform/gateway_v1/ 对应副本、样例及消费者测试。不计划新增占位。确需新增先查最新 placeholders.json，按「Mock 与占位」分配下一个未用 AG-Mnn，登记原因、替换方案、退出条件、归属和跟进任务后才使用。
