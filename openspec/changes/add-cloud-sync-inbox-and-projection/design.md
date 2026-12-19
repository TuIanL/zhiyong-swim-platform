# Design

## Context

基线为 main 8097170。以 [D2–D4、错误和矩阵](../../../docs/contracts/cloud-edge-sync-v1.md)、[锁图与 D6](../../../docs/architecture/cloud-edge-sync-v1.md)、ADR 0004 为依据。M4.2 负责本地持久接收、业务接单、执行和 Outbox。Cloud 负责权威任务与可核验收据。ADR 0006 的结果入口另有分派与授权规则。

## Goals / Non-Goals

用约五个工作日交付可由协议客户端独立验收的 Cloud 端。只处理合成 capture_demo，主线为正式指派 → 离线事实 → 重联补投 → 对账。原片留场馆，人工批准和 M3 独立。真实适配器、现场安全通知、执行器、媒体自动搬运、分析与报告不在本次。无新增占位，测试客户端直接请求真实 Cloud，不模拟生产业务成功。

## Decisions

以下是已签认契约的实现建议，文末 Q 均未批准。

### 控制与持久化

用户前缀为 `/api/v1/tenants/{tenant_id}/sites/{site_id}/training-tasks`。POST 集合只收 session_id、edge_node_id、work_kind，POST `/{task_id}/cancel` 只收正整数 expected_task_version。两者必带 Idempotency-Key。每次先查当前 User、可见归属和 Owner/Admin，再按 Tenant、Site、User、operation、键摘要找成功收据，比较含路径目标的规范化参数摘要。先复用原结果再评估新写入，唯一冲突整笔回滚后重新鉴权判读。读 grant 不授予控制权。

| 逻辑记录 | 约束和提交边界 |
| --- | --- |
| Task、Assignment | 复合外键贯穿 Tenant/Site/Session/Task 与同域 Node。按域与 Session 唯一、按任务唯一，终态不释放。分配 v1，取消 v2。projection_revision 从 1 开始，仅实际投影变化时增加 |
| 节点流、命令、控制收据 | 每节点一行 head/acked，锁内加一，唯一节点序号及命令事件 ID。禁用非事务自增分配流号。控制写、不可变信封、收据和计数一次提交 |
| 分配流、Inbox | next_edge_seq 从 1 开始。event_id 主键及域、节点、分配、序号联合唯一。保存完整规范化指纹、事件类型、命令版本、received_at、原处置与最小审计。接单及执行终态各限一次，冲突同样占位 |
| 采集投影 | 只引用 applied 的采集，按 Tenant/Site/Node/Assignment/capture_id 唯一，关联来源 Device，保留可选时间。相同文件哈希不合并。冲突证据留在 Inbox |

### Mike 对接表

以 services/edge-runtime/src/edge_runtime/adapters.py 的 CloudAdapter 为界。HTTPS 节点 Bearer，每请求关联本地 request_id、scope、credential_generation，响应回填这些本地关联，不往 v1 追加字段。下表 HTTP 前缀为 `/api/v1/edge/sync`。

| 调用 | Cloud 线路 | 成功语义 |
| --- | --- | --- |
| binding() | 本地读取受控绑定，无 HTTP 路由 | ((tenant,site,node),generation) 或 None。代次变化重新认证，服务端独立查绑定 |
| commands(request,after,through) | GET /commands?after=N，续页带 &through=H | commands、through、next_after。首读固定头 H，每页最多 50，新增留下一轮 |
| ack(request,through) | POST /command-acks，仅传 through | acked_through 取已确认与本次最大值，不超过头，不接单 |
| send(request,envelope) | POST /events，原信封单个 JSON 对象 | 提交后 200，event_id、assignment_id、sequence、disposition、可选 code |
| reconcile(request,assignment_id) | GET /reconcile?assignment_id=… | command_head、acked_through 及 assignment_id、next_edge_seq、task_version、projection_revision、status。服务端允许省略查询参数仅查节点 |

重连按本地游标追平、补 ACK、逐分配重投、读一致快照。高水位不能证明开工或代替收据。S1 要求请求关联、当前及信封三域、两 ID、序号和合法处置全部匹配才确认一项。丢响应重发原信封。R5 单流永久错误留证，不阻断其他流。沿用 P01–P10，含 429 的 Retry-After 与 P09 正常 15 秒对账预算，不新增重试策略。

### 消费顺序与竞争

1. 有界读取实际 UTF-8 字节，超过 8192 返回 413。按 D2 检查重复键、严格类型、白名单及方向。当前凭据推导域，核实 Session、Task、Assignment、来源设备，锁后重验。拒绝前不透出历史。
2. 对完整信封作紧凑 UTF-8 排序 JSON SHA-256。UUID 小写连字符，时区转 Z、最多六位小数去尾零，缺省省略、拒绝 null，设备原文不转写。先匹配已消费身份和位置，再查连续性与因果。重放读取原收据，禁止按新状态重算。
3. 同分配已消费 accepted 才能支撑采集与唯一 finished。取消后的合法事实也消费并保存因果、来源、实际 outcome 或停止命令关联。W3 双冲突对外仅 task_cancelled，内部顺序固定。Inbox、收据、流位置及投影或审计同事务。故障全回滚，提交后才答复。
4. 统一 detail.code/message。401 edge_unauthorized、404 not_found、413 event_too_large、422 validation_error、409 event_conflict/sequence_gap/recovery_required 均不推进，仅同域上行缺口附 expected_sequence。凭据截止用锁后新鲜 UTC。复用 Registry 有效代次、撤销和激活检查。同步跨节点隐藏为 404，ADR 0006 同域错分派节点的 403 只用于结果入口。凭据更换不改变流主键。

### 与按需媒体的锁序

0005 已引入 media_sync_requests。media.py 的 lock_session_upload 先锁请求再锁上传，但 Edge 意图重放约 903 行先锁身份、928 行再取上传。Apply 需消掉反向依赖，不能仅把新 Task 锁附到旧路径。

- 无锁初查只发现受限父键。统一按 Session → media_sync_requests → UploadSession → Asset → MediaObject → 相关 jobs/parts/cleanup → Task → Assignment → Node → Credential → Device → 节点流/分配流及收据。只取涉及行，同层按主键升序，先锁齐本层再下降。首次请求以父锁保护不存在的子行。纯节点 ACK/Registry 操作不得回取父锁。对账用一致快照，锁后重新检查身份、期限、请求绑定与状态。对象 I/O 在事务外。
- 父取消先收口活动上传及 pending 资产，再取消 assigned/accepted 并写唯一命令，整笔提交。已完成或失败任务、已发布资产保留。拒绝取消后的新请求和意图，历史重放仍查当前准入。单独取消任务不撤回请求、不终结上传。M3 发布仍须检查请求、来源、指纹、有效期及当前权限，成功同提交 fulfilled/completed/ready。
- 依赖 Q1 批准，create_media_sync_request 在父锁下查同域 Session 分配的正常采集和原收据，校验 Node、Device、capture_id 与当前有效来源。缺失、越域、错来源或仅有冲突收据时建议统一返回 HTTP 404、`detail.code=capture_not_found`，不透露其他来源是否存在。保留 S-manage、用途、首次意图锁定摘要和大小、已有资产复用及读权门槛。

## Risks / Trade-offs

**BREAKING（Q1）** 单独取消任务后，离线补投的采集只得到 conflict_recorded。即使父 Session 仍有效、原片仍留在场馆，这些采集也不能发起按需同步。取消前已正常接纳的采集仍按现有授权和状态检查。

父锁会串行化同一 Session 的写入。PG17 用两条以上独立连接和屏障交换先提交方，在同一资源运行 API 与 worker，设置有界等待，40P01、锁或测试超时直接失败，禁止重试掩盖。记录最终行数、命令、版本、水位及审计。SQLite 只证兼容。验收从正式 User 分配入口和节点 HTTP 构造状态，禁止直接插入 Inbox、任务投影或采集事实。

## Migration Plan

在 0005 之后按实际 head 增量建表和约束，旧 Session 保持无任务，既有请求不补造事实。先部署存储与控制，再开放事件和对账，依赖 Q1 的请求校验最后切换，提前通知调用方先投事实。出现异常先停新增写入，保留日志和收据供重放，非空拒绝破坏性降级。旧版若会绕过请求核验则暂停创建入口至修复。

### 实施与归档门槛

任务组 1（PR 1）不依赖 Q5、Q6、Q7，可先 Apply。Q1 批准后，2.5 代码可随 PR 2 合入。Q5 只限制 M4.3 Archive，因 MODIFIED 需要主规格 cloud-media-sync-request 已存在。归档前先归档 define-on-demand-media-sync-boundary，其 1.1 仍待 Mike 评审签认。前置归档时在 S2 补记「同一采集只允许一个未完成传输」由应用层串行化保障，无数据库层兜底，并核对四个原场景。

## Open Questions

### 双摄拼接的来源与同步

试点同一 Node 下水上、水下两台 Device 各发 capture.recorded，各带自己的 device_id 和不同的 capture_id，现有分配内唯一键可容纳两条事实。同步拼接的合成视频无法归于单台 Device，v1 白名单也没有合成产物事件。如何表示合成来源和发起按需同步，待 Mike 侧拼接方案确定后另案处理。

### 决定签认（2026-12-18）

TuIan 已批准 Q1–Q6 的推荐方案，Q7 选 A。Q7 由 PR 2 任务 2.8 实施。下文保留签认前的选项记录。

### 待负责人决定

以下编号仅用于本 Change，不覆盖 ADR 0004 的同号签认。

- **Q1** AG-M10 同步替换或独立跟进？推荐并入，接纳证据和拒绝测试可共用。推荐新增 404 capture_not_found，作为 docs/contracts/cloud-capture-media.md 错误表的增量补充，待负责人批准。若分离，保留 MOCK(AG-M10) 与活动登记，不宣称已退出。
- **Q2** 一个 Change 两个 PR，或下行、上行各一个 Change？推荐前者。先交控制和日志，再交 Inbox 与媒体校验，采集冲突依赖同一任务终态。第二片完成前不开放试点。
- **Q3** 全量提前、按 D6 分阶段或进一步缩减？推荐按 D6。M4.3 保留全部 Cloud 定向矩阵，尤其 R3/R6、L1–L4、UTC 截止和跨锁到期。35 天整卷模拟、真双端掉线与 M1–M7 交 M4.4，依赖真实适配器。试点后仅考虑额外高扇出长稳压测，已有双向屏障覆盖提交顺序。不得后移正确性断言。
- **Q4** 为 AnalysisTask/AG-M06 先加扩展位，或另案评审？推荐仅记录此问题，不预留字段或事件，保持 v1 严格白名单。
- **Q5** main 已合入按需代码，但 define-on-demand-media-sync-boundary 仍未归档，其 cloud-media-sync-request 首场景明确允许无 Inbox 创建。可先归档前置规格再应用本 MODIFIED，或协调前案修订后重做 Delta。推荐前者，保持历史可追踪。若到 M4.3 归档前 Mike 仍未签认，另一备选是由负责人决定是否参照前案 2.4 的移交做法，记录「负责人决定、评审意见转后续」后归档前置 Change。该备选尚未批准。
- **Q6** D2 规定采集业务键唯一，但对新 ID、下一连续号复用同一 capture_id 未单列错误。可按重复业务事实拒绝 422，或明确为 409 完整性冲突。推荐 422 validation_error。services/edge-runtime/src/edge_runtime/runtime.py 第 694–716 行已按 (assignment_id, capture_id) 去重，相同输入复用原事件与序号，异参记录诊断。正常重投不会产生新 ID，出现此情况应按 Edge 缺陷或数据损坏处理。422 不消费序号，按 R5 暂停该分配流待人工诊断。409 event_conflict 保留给事件身份或位置碰撞，使用 conflict_recorded 则需要 v1 尚未定义的新 code。待签认前仅断言不重复投影。负责人批准并授权修改契约后，Apply 时在同步契约错误表补充这一规则，告知 Mike 该 422 会暂停对应分配流。

- **Q7** Cloud 用户如何查看训练进度与可选采集？
  - **A（推荐）** M4.3 增加按 Session 的只读 User 入口，例如 GET /api/v1/tenants/{tenant_id}/sites/{site_id}/training-sessions/{session_id}/training-task。展示 status、task_version、projection_revision、分配与节点、终态时间、冲突摘要，以及仅含 applied 采集的 capture_id、device_id 与可选时间。沿用 S-read，越域 404，发起同步仍须 S-manage。隐藏其他节点数据、Inbox 原文、指纹和冲突证据细节。该入口超出 D4 已定义的两个 POST，须负责人批准后在 Apply 同步契约与 OpenAPI。
  - **B** 留给后续管理端或前端 Change。M4.3 对试点第 3 条的 assigned → accepted → completed 和按需同步只能通过协议客户端或数据库观测。Q1 收紧后，用户将没有正式入口获取可用 capture_id。
