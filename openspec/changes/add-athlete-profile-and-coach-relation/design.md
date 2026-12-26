# Design

## Context

已核对 origin/main `9daa850`（含 #25、#29）及尚未合并的 #28 `f4f6f95`（只读）。main 迁移至 20261220_0007，#28 增加 20261223_0008 并将迁移移到 src/swimplatform/migrations。Propose 无前置 PR。

|阶段|Apply 开始前及合并前核对|
|---|---|
|PR 1|可从 #28 分支叠加开发。等 #28 合并后将目标改到 main，重新核对 models.py、迁移链、openapi.json、tests/pg_support.py，按实际 head 定 down_revision 并顺延编号（预计 0009）方可合并。不等任务组 3|
|PR 2|可从 add-cloud-analysis-task-and-report 任务组 3 分支叠加开发。等该组及 PR 1 合并后转向 main，重新核对迁移 head、表清单和下表接口方可合并。本人播放是最后一项，计入完成条件|

### 本 Change 需要任务组 3 提供什么

|需要|#28 design 已写|尚未约定，PR 2 协调|
|---|---|---|
|按 analysis_task_id 取 ReportData、来源|有 getAnalysisReport，3.1–3.3、3.5|无可在本人授权后调用的内部查询约定，不以学员身份调用管理路由|
|当前发布状态|有整份发布、撤回、状态快照及 Mock 禁发，3.3–3.5|无同 capture 全部报告的事务内检查、与归属共锁或版本校验|
|任务对应的 session_id、capture_id|有任务绑定和列表过滤，创建代码已写入二者|无本人查询专用联查，需带 tenant/site 并核对唯一事实及来源|

**#25 正文核对** docs/contracts/analysis-gateway/v1/report-data.schema.json 引用 result.schema.json。可投影 metrics 的 metric_key、availability 和存在时的 value/unit/reason_code，diagnostics 的 diagnostic_key、rule_version、severity、confidence、review_state，quality_gate 的 status/checks 及 version_manifest 的公开版本字段。evidence 仅在有 start_ms/end_ms 时取时间，禁止泄露 media_ref_id、artifact_ref、annotation_ref、原始 input 或自由文本标识。来源查 version_manifest.provenance.kind。

该封闭 Schema 的 publication_state 固定为 unpublished，review_state 固定为 pending_review，没有 generated_at、发布时间、session_display 或指标中文显示名。不能用它判定已发布。任务组 3 须另供权威当前发布状态、时间和报告生成时间，显示文案按其实际渲染契约核对。本人 DTO 取正文白名单与外部生命周期信息，不回传相互矛盾的状态或补造字段，不改 v1。

analysis-report 尚未进入主规格，只列依赖，不写其 MODIFIED。

## Goals / Non-Goals

目标是用同课学员甲、学员乙验证管理员、教练、学员的边界。沿用 proposal 的全部排除项。班组和监护人留到试点后。公开材料仅用虚构称呼和 example.com 邮箱，禁止日志或错误回显姓名、备注。

## Decisions

### 已决定

|编号|负责人决定与边界|
|---|---|
|Q1 A|独立 athlete_id，可空绑定，无账号也能登记，Web 更换主键|
|Q2 A|显示名必填，性别、出生年份、水平、备注选填。只收年份，备注限 500 字且本人不可见|
|Q3 A|owner/admin 管档案、停用、重新启用、绑定和关系，有效教练仅改水平与备注|
|Q4 A|关系限定档案和参与资格，不改变 M2。**解除关系后，原教练仍能看到自己课上该学员的历史录像和报告。** 前提是仍具既有课权和所需媒体权限|
|Q5 A|独立 /api/v1/me，按归属读报告，不要求 SiteMembership，换馆保留本人历史|
|Q6 A|任一报告已发布时改派、清空、清空后再指定均 409，须全部撤回。仅从无归属和历史的首次指定例外，提交前提示将立即可读|
|Q7 A|试点必须支持本人短期在线播放，PR 2 最后一项，不能省略|
|Q8 B|「我的账号」复制 ID 交 owner，沿用 user_id，不增加邮箱查询|
|Q9 A|PR 1 档案、关系、参与、归属、场馆名单和矩阵。PR 2 本人读取、AG-M09 状态验证和播放。互锁归属见下文|
|Q10 A（方向）|下一个契约主版本考虑以 Cloud athlete_id 作为主体引用。当前归属只存 Cloud，快照不下发|
|Q11 A|仅对本人已发布报告录像签发播放例外，不开放下载，不授予 S-read、S-manage、A-read 或场馆访问|
|Q12 B|保持 v1 不透明语义和现有样例，不升主版本，AG-M09 保持 open|
|Q13 B|保留 test_media_authorization.py 既有断言和实现。athlete 有场馆授权时 list_sessions 返回 200 空页，无条目、无计数、next_cursor 为空。无场馆授权 404。详情、子资源、任务、报告一律 404|
|Q15 A|逐表累计登记。主规格 19 表，按需同步增至 20，main 26，#28 35，本项再加六表共 41|
|Q16 A|api.py 的 identity 对停用账号返回 401，已认证后的本人业务条件失败统一 404|

### Q5 对 #28 的替代说明

S-read 以整节课为单位，经 A-read 还可读课内所有录像。学员甲参加同一课就能看到学员乙的任务、报告和录像。下表取代 #28「Edge HTTP 绑定与 User HTTP 绑定」中的扩展说明，本次不编辑上游文件。

|待同步原句或位置|建议替换|
|---|---|
|「Athlete 本人读取的扩展点是现有共享 Session 级 S-read 谓词构造器」|扩展点为独立本人查询服务|
|「教练—学员关系 Change 在该构造器加上匹配学员本人及关系有效性的 role=athlete 分支，分析任务/报告路由继续复用 S-read」|原路由继续 S-read，云资产按需叠加 A-read，学员始终拒绝。本人报告另查绑定、归属和发布|
|任务 3.5「Athlete 本人读取扩展点保留在现有 Session read predicate 构造器」及风险段「学员关系分支另行 Change」|同步改为独立本人入口，关系不授予课权|
|specs/analysis-report/spec.md「撤权与 Athlete 隔离」中「Athlete 尚无教练—学员关系授权」|Athlete 通过本路由一律拒绝，本人读取另走独立入口。保留教练撤权断言|
|任务 3.7 保持 AG-M09 open 且不改退出条件|#28 内仍成立，与 Q12 B 一致。本 Change 实施时另更新退出条件，档案合并后仍 open，原因是 v1 语义未变|

### 数据与并发

|拟增表|约束与写法|
|---|---|
|athlete_profiles、athlete_binding_history|机构内 athlete_id，非空 (tenant_id,user_id) 唯一。管理员绑定有效本机构 athlete，解绑置空，换绑原子校验新账号，冲突 409 不抢占。相同目标无操作。每次变化追加旧/新 user_id、操作者、服务端时间，换绑后新账号能看该档案历史，旧账号立即失效|
|coach_athlete_relations|按机构、教练 user_id、athlete_id 建 ended_at IS NULL 部分唯一索引。记录起止时间及各自操作者。锁成员再锁档案，重复建立或解除不改原记录，重建开新行|
|session_participants|以机构、场馆、课、档案约束归属，泳道可空。TrainingSession 新增内部 roster_version 默认 0，不开放 PATCH。名单和归属共用版本，锁课后比较 expected_version，不同返回 409 并重新读取，改变才递增。整组原子替换，停用者可原样保留，禁止移除仍有归属者|
|capture_ownerships、capture_ownership_history|当前表按同课 capture 唯一，引用 applied 事件 event_id 和参与行，移除受 RESTRICT。历史独立追加原/新 athlete_id（含空）、操作者、时间、事件和版本，不依赖可删除的参与行。清空只删当前映射|

共六表。使用复合外键约束同机构、同课，历史引用稳定 User/档案并限制级联删除。TenantMembership 随父级 CASCADE，历史不得挂其级联。变更角色或移除成员时同事务先结束相关教练关系或解除学员绑定并记操作者，再改删成员；重入不恢复。停用同样结束关系和解绑，保留原 athlete_id、参与及归属历史。仅管理员可幂等重新启用，只恢复档案，须另行重建关系和绑定。每请求复查当前成员、账号、角色与档案状态。

名单读按 S-read，仅给参与 ID、泳道和归属 ID，姓名仅从可见档案解析。写按 S-manage，教练新增须有效关系，归属目标须是有效参与者，教练指派也查目标关系。仅从同步事实验证 tenant/site/session/capture、kind=capture.recorded、disposition=applied，冲突行不可用。无正常行返回 404，原片不必上云。

**Q14 已撤销。** models.py 中 training_tasks.uq_task_session 保证同机构、场馆、课只有一个训练任务，assignment_id 非空且唯一。sync_inbox 复合外键同时绑定机构、场馆、节点、课、任务与分配，uq_inbox_capture 限定 (assignment_id, capture_id) 唯一。因此同课 capture_id 已唯一。以后若放开一课多次分配，须重新评估。

**上线与回退。** PR 1 正常写归属，任何合并顺序下均不开放本人读取。PR 1 Apply 时若任务组 3 已在 main，互锁任务 2.2 移入 PR 1，否则在 PR 2 与本人入口同批上线。开发测试环境中，互锁前已发布的报告一律在本人入口开放前撤回后重新发布。回退先关本人入口与新签发，再回退服务，保留归属写入。重新开放前对缺少互锁期间发布的报告重走撤回、发布。

**发布竞态。** 发布、撤回、名单和归属写统一按 Session → 涉及成员及档案（按 ID）→ 归属及其历史 → 同采集任务与报告（按任务 ID）加锁，缺行也有课锁。PG 用 FOR UPDATE，SQLite 写事务先 BEGIN IMMEDIATE。锁后重鉴权、重读版本、历史与发布状态。发布提交复核所见 roster_version，归属先变更则旧版本发布 409。发布先提交时，仅无当前归属且从无归属历史的首次指定可成功，因为未从别人名下转走，符合 A2 的学员随即可读。已有归属的改派、清空及曾清空后的再指定均 409，须全部撤回再操作。任一归属变化与历史、版本同事务提交。

### 接口契约（新增 17 条，PR 1 共 13 条，PR 2 共 4 条）

均以 /api/v1 为根。T=/tenants/{tenant_id}，P=T/athletes/{athlete_id}，S=T/sites/{site_id}，C=S/training-sessions/{session_id}，M=/me，R=M/reports/{analysis_task_id}。管指 owner/admin，教指有有效关系的 coach，本指当前绑定的 athlete。所有行共同失败为身份无效 401、不可见 404、格式错误 422，表中列额外失败。按 Q16 区分身份失效与业务拒绝，本人业务条件不满足统一 404。可读但写权限不足 403。

|方法|路径|operationId|谁能调|成功|额外失败|Mock|
|---|---|---|---|---|---|---|
|GET|T/athletes|listAthletes|管、coach|200 档案页|—|WEB-M06|
|POST|T/athletes|createAthlete|管|201 档案|403|WEB-M06|
|GET|P|getAthlete|管、教|200 档案|—|WEB-M06|
|PATCH|P|updateAthlete|管、教限字段|200 档案|403/409|WEB-M06|
|POST|P/deactivate|deactivateAthlete|管|204|403|WEB-M06|
|POST|P/activate|activateAthlete|管|204|403|WEB-M06|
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
|M06 新建、停用、重新启用、绑定|新增四路。创建传 Q2 字段，显示名去空白后 1–100 字，gender 为 male/female，birth_year 为 1900 至当年整数，level 最多 50 字，可选项可空。停用和重新启用无体，重新启用幂等 204，仅恢复档案并提示另行绑定和建关系。绑定传必填可空 user_id|
|M06 关系 PUT、DELETE|只替换路径中的学员主键，教练仍用账号 ID，均无体|
|M06 参与 GET、PUT 和新增归属 PUT|路径沿用课前缀。数组改 {version,items}，每项 athlete_id、lane（空或 1–99）、capture_ids[]，移除 athlete_user_id、device_id、单 capture_id。整组写 {expected_version,items:[{athlete_id,lane}]}，重复拒绝。归属单写 {expected_version,athlete_id}，空值清除。无档案权限（关系已解除或只有 Session grant）显示「学员（无查看权限）」，不展示 UUID。对当前未指定的录像，提交前统一提示「首次指定后，该学员将立即可读已发布报告」。服务端依据历史判断是否首次，无须向前端披露历史|
|M10 名单|沿用 auth.ts 的 S/members，Member[] 改页，项仅 user_id、display_name、role。另给 managers_have_implicit_access=true，UI 标明管理员即使未列出也有权|
|M07 记录列表和新增详情|原跨机构数组改机构页，详情带本人档案避免同课共用地址。区别于 Mock 只取 completed，按参与取摘要，不依赖是否已有报告。仅 athlete_id、session_id、本人泳道、site_name、site_timezone、status、created_at、started_at 和 reports[]（本人已发布真实任务 ID、capture_id、generated_at、published 状态）。按场馆时区显示「训练课」加 started_at，未开课用 created_at。不返回整份 Session/Site、自由标题、同课人数或任务总数|
|M07 报告|路径保留并加机构参数。裸 ReportData 改 {subject:{athlete_id,display_name},report}。从 subject.display_name 取代 session_display.athlete_display_name。report 从确定性正文白名单投影本人指标、诊断、可用证据时间、质量与版本，发布信息另取任务组 3，排除自由课名、旁人标识与内部引用。管理端如需姓名同样在外层按当前归属和档案可见性附带，否则置空。姓名和 athlete_id 均不写入 ReportData，改派不改分析结果|
|M07 新增播放|无体。仅本人当前真实已发布任务，按完整域、来源节点、设备和 source_capture_id 唯一匹配 ready 已验证对象。未上云或未 ready 返回 {status:no_video}（无视频），绑定版本无法核验返回 503。可用返回 status、url、expires_at，不给下载或同步入口|

### 试点播放链路

原片默认留场馆。Web 在报告复核发布处对未上云录像提示教练「该录像尚未上云」。具 S-manage 的教练或管理员通过现有 POST C/media-sync-requests 指定节点、设备及 capture，Cloud 的 media.py 校验正常接纳事实。学员不得发起同步，未上云仅见 no_video，发布不自动上传。

**Edge 试点依赖。** main 的 services/edge-runtime 具备本地录制和播放，未找到消费按需上传请求、分片上传并完成 Cloud 确认的真实链路。其 README 将真实双端通信与审批上传交给 M4.4 验收。该链路由 Edge 交付，本 Change 不实现，单测签发不能替代端到端验收。

**待核对文件一致性。** #28 设计将水上水下拼接输出登记为独立虚拟 Device 的单条采集，任务快照引用 edge_local_file / stitched_side。学员实际播放同域同采集关联的云端 ready 对象。source_capture_id 只证明关联，无法单独证明上传的是分析所用同一文件。试点联调须核对节点、虚拟设备、采集、分析媒体描述与上云验证对象的 SHA-256 和字节数，记录结果，不能把单机位原片当作已核实的拼接文件。

## Risks / Trade-offs

本人请求每次重查有效账号、本机构 athlete、未停用本人绑定和参与，报告及播放另查当前归属、真实来源和当前发布。摘要可为空报告数组，未发布、撤回、Mock 与无报告不可区分。禁共享缓存。签发仅精确对象，默认 60 秒，正 TTL 不超过 300 秒、配置与身份/授权剩余期限，private/no-store，不落日志或幂等缓存。画面可能拍到旁人。撤回后已签发地址在到期前仍可能有效，撤权阻止新签发，不能阻止录屏。

### 归档与共享契约

先归档 define-on-demand-media-sync-boundary，再对齐任务控制、同步收件箱和 #28 增量，最后归档本项。逐次从最新主规格重取两条完整要求，合并场景并按 revision 核对迁移、模型、批准表和反射结果，不用旧全文覆盖新场景。当前 Delta 按 #28 的 35 表加六表推演，任务组 3 若再加表须经批准重算。保留历史版本计数。

### 现有占位处理表

|占位|任务|替换完成条件|
|---|---|---|
|AG-M09|2.4，合并后告知 Mike|v1 仍是不透明引用，本次仅更新退出条件并验证 open。下一个契约主版本再处理主体语义|
|WEB-M06|1.7，Claude|真实档案、关系、名单及多录像归属联调和越权用例通过，移除假数据和抛错分支|
|WEB-M07|2.5，Claude|本人记录、报告、发布撤回与播放联调通过后移除模拟读取|
|WEB-M10|1.7，Claude|真实显式成员页与隐式管理权限提示联调通过，移除模拟名单|

当前 Cloud 创建快照不填 subject_refs，授权不看快照。实施 PR 在共享契约中只改 placeholders.json 的 AG-M09.exit_criteria，将「业务档案模型 Change 合并」改为「下一个契约主版本明确主体引用语义，完成兼容迁移与受影响消费者验证」。未来再协调 Mike 等消费者，确定兼容窗口、同步 Schema、样例和服务副本、验证历史重跑，满足新条件后才清理标记和关闭。不计划新增占位。确需新增先查最新 placeholders.json，按「Mock 与占位」分配下一个未用 AG-Mnn，登记原因、替换方案、退出条件、归属和跟进任务后才使用。
