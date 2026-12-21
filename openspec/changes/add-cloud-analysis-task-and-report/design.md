# Design

## Context

- 本分支从 `origin/main` 的 `49d7ab30bdb468c526ba4c11223acc23fe3a81be` 建立。main 已有 AnalysisGateway v1 Schema、`freestyle.basic@1` 登记、结果接纳判定顺序 ①–⑨、EdgeCredential 服务身份、Session/Asset 访问谓词、M4 v1 同步协议和 `cloud-capture-media` 契约。
- PR #24 的只读参考分支 `codex/cloud-sync-inbox-pr2`（`66ec7737b718f8e21ce8cd2fa04f07789dc61534`）新增 `20261220_0007_sync_inbox`，其正常投影以 `sync_inbox.disposition=applied` 和 `kind=capture.recorded` 为准，携带 Tenant/Site/Session/Node、Device、`capture_id` 与时间；`conflict_recorded` 不代表可用采集。当前 main 尚未包含 PR #24。
- PR #25 的只读参考分支 `codex/freestyle-analysis-engine-pr2`（`972ab6ac970bb8c16b5d3c4148ea73bed26174f9`）的 ES-05 CLI 以 AnalysisGateway v1 snapshot/task/parameters 为输入，正式成功输出含完整 `AnalysisResult`。该分支没有本 Change 的代码依赖；只沿用已登记 AnalysisResult 形状和 `freestyle.basic@1`。
- **Apply 前置条件：PR #24 必须先合并。** Apply 开始前重新核对合并后 main 的 `models.py`、capture 投影、`placeholders.json` 和迁移链；本 Change 的迁移必须位于 `20261220_0007_sync_inbox` 之后，`down_revision` 以合并后的 main 为准。若 PR #24 合并前或合并时改了这些内容，先重新核对再开始 Apply。
- 这是 Propose 设计，不创建模型、迁移、路由、测试或共享契约文件。以下路由和结构为 Apply 口径，带 Q 的部分仍待负责人决定。

## Goals / Non-Goals

**Goals:**

- 用 Cloud Inbox 已正常接纳的采集事实作为创建任务的唯一来源；Cloud 生成不可变 snapshot 并固定 Profile 与 EdgeNode。
- 通过独立 Edge HTTP 绑定接收节点运行事实与结果，并使结果接纳严格执行主规格顺序、精确绑定、幂等和原子审计。
- 给后续 Web 提供有稳定 operationId、完整响应 Schema、现有权限口径和游标分页的查询接口。
- 从 Cloud 已接纳的 AnalysisResult 派生版本化 ReportData，并提供最小人工发布/撤回状态。

**Non-Goals:**

- 不改 Edge Worker、`services/analysis-engine`、姿态模型、M4 v1 白名单、采集事件模型或 PR #24 的实现。
- 不实现 Coach–Athlete 关系、Athlete 读取、Web 页面、PDF/HTML、对象存储发布或跨摄像头同步推断。
- 不以结果接纳或报告发布扩大现有 Session/Asset 读取权限。

## Decisions

### 暂定架构（待 Q1–Q9 决定）

```mermaid
flowchart LR
  U[Coach / Owner / Admin] -->|创建任务、查询、取消| C[Cloud AnalysisTask]
  C -->|校验 applied capture.recorded| I[Cloud Inbox 投影]
  C -->|EdgeCredential 拉取任务/取消| E[指定 EdgeNode]
  E -->|运行事件与 submit_result| C
  C -->|结果、收据、审计同事务| R[已接纳 AnalysisResult]
  R -->|确定性派生| D[ReportData JSON]
  U -->|整份报告复核发布/撤回| D
```

Cloud 是分派、接纳、报告发布和用户可见性的权威；Edge 是运行事实来源。Inbox 中存在采集记录只证明采集事实已被同步接纳，不把 `conflict_recorded`、设备自报时间或其他节点数据解释为可用结果。

### PR #24 采集投影与任务创建

创建操作按 Inbox 投影的同一组归属键核对：Tenant、Site、Session、EdgeNode、Device 和 `capture_id`。只消费对应分配下 `capture.recorded` 且 `disposition=applied` 的事实；所有归属均由数据库投影及请求路径交叉核验。EdgeNode 固定为该事实的 Node，不接受客户端指定执行节点。Q6 仍须 Mike 确认拼接画面的单条 capture/device 身份。

任务创建为一条 capture 一项任务；首版不做批量写入 API。请求只接受登记的 Profile 引用（试点口径为 `freestyle.basic@1`），Cloud 生成 `input_id`/`input_revision`，并通过 `Idempotency-Key` 对同主体、作用域和请求内容执行 AnalysisGateway `submit` 的同键同参重放/同键异参冲突语义。默认不由 Inbox 接纳事件自动建任务，由有权限用户显式触发（Q3）。

**Q8 是发现的输入快照数据缺口。** PR #24 的 capture 投影没有 AnalysisInputSnapshot 所需的媒体引用、摘要、大小、容器、编码、时长、帧率和尺寸。建议仅在存在与该 `capture.recorded` 的完整归属匹配、已验证且 ready 的 VideoAsset 时，由 Cloud 用其验证元数据建立一条 `edge_local_file` 媒体描述，并将 `media_ref_id` 绑定到该 Asset；Edge 仍按同一 capture 身份解析其本地不可变文件。无精确匹配时返回 `input_unavailable`，不得从捕获时间猜测媒体、SHA 或尺寸。这个映射要在 Apply 前确认，不能靠扩展同步白名单绕过。

### 分层持久化与状态

Apply 预计新增不可变输入快照、AnalysisTask、AnalysisRun、AnalysisEvent、AnalysisResult、结果收据/审计和 ReportData/发布状态的数据记录。任务、结果、报告都按 Tenant/Site/Session 和采集来源保留关联键；查询不从客户端的 tenant/site 声明推导授权。结果行保存完整接纳文档和规范化摘要，收据保持 AnalysisGateway v1 顶层形状，报告内容与审核/发布状态分开保存。

任务创建写出 `accepted` 后进入 `queued`；Edge 的 `run_started` 开始一个新 run，重试使用新 `analysis_run_id` 和递增 `attempt`，历史 run 与事件保留。事件序号由 Cloud 在任务锁内连续分配，事件 HTTP 请求携带持久化的幂等键；同键同载荷返回原事件，同键异载荷冲突。`run_started` 请求的 HTTP 外层同时携带该 run 的 VersionManifest，Cloud 将其固定到 run 并在 AnalysisEvent 的 v1 Schema 外层传输，不改写 `AnalysisEvent` 核心字段。进度事件必须关联当前 run；列表以 `after_sequence` 返回连续事件。

用户取消只登记请求，Edge 拉取后确认。运行中的取消由对应 `run_finished(state=cancelled)` 证明；尚未运行的排队任务由 Edge 的取消确认操作证明。Edge 若在取消请求前已经完成成功运行，则按 Q9 确认的顺序提交结果；Cloud 不因用户请求提前写 `cancelled`。

`submit_result` 只走 EdgeCredential 路由，Cloud 按 `analysis-result-ingest` ①–⑨ 逐步短路；除锁定/事务实现外不得把多个步骤并行判定。第 ④ 步子优先级按契约表顺序固定为 `validation_failed` → `mock_result_rejected` → `source_not_ingestible`；第 ⑤ 步输入引用（input_id/revision）不符优先于 Profile 不符。第 ⑥ 步重放先比完整绑定，再比较已接纳摘要。绑定映射为：input_id/revision 错误 → 409 `input_revision_mismatch`；Profile 错误 → 409 `profile_mismatch`；run/attempt/VersionManifest 与 Cloud run 不符 → 409 `stale_run`；有效结构下 JCS 重算摘要不符 → 422 `validation_failed`。首接纳事务同时写 AnalysisResult、收据、审计和相应状态，不留下部分成功。

### Edge HTTP 绑定与 User HTTP 绑定

Q1 建议新建 `/api/v1/edge/analysis/...`，使用 TLS 与现有 EdgeCredential，不扩展 `/api/v1/edge/sync` 的 v1 白名单。Edge 断网时将请求和幂等键写入本地持久队列，网络恢复后按有界指数退避重试；Cloud 只承诺同幂等键同载荷可安全重放，不承诺离线期间可远程取消或本地事实一定已上传。

| 调用方 | 方法与路径（Propose 建议） | 稳定 operationId | 行为与成功响应 |
| --- | --- | --- | --- |
| EdgeCredential | `GET /api/v1/edge/analysis/assignments` | `pollEdgeAnalysisAssignments` | 只返回当前凭据 Node 的 queued tasks、快照、Profile 及未确认取消请求 |
| EdgeCredential | `POST /api/v1/edge/analysis/tasks/{analysis_task_id}/events` | `appendEdgeAnalysisEvent` | 接收 `run_started` / `progress` / `run_finished`；Cloud 返回 canonical event/sequence 与当前 task |
| EdgeCredential | `POST /api/v1/edge/analysis/tasks/{analysis_task_id}/cancel-ack` | `confirmEdgeAnalysisCancellation` | 只确认尚未开工任务停止；运行中使用关联 run 的 `run_finished(cancelled)` |
| EdgeCredential | `POST /api/v1/edge/analysis/tasks/{analysis_task_id}/result` | `submitEdgeAnalysisResult` | 调用逻辑 `submit_result`，成功返回原 AnalysisResultReceipt |
| User | `POST /api/v1/tenants/{tenant_id}/sites/{site_id}/training-sessions/{session_id}/analysis-tasks` | `createAnalysisTask` | 创建一个 capture 的任务；`Idempotency-Key` 必填 |
| User | `GET /api/v1/tenants/{tenant_id}/sites/{site_id}/training-sessions/{session_id}/analysis-tasks` | `listSessionAnalysisTasks` | 按 Session 列任务，可按 `capture_id` 过滤，沿用 cursor / next_cursor |
| User | `GET /api/v1/analysis-tasks/{analysis_task_id}` | `getAnalysisTask` | 返回当前 AnalysisTask、latest_run 与来源摘要 |
| User | `GET /api/v1/analysis-tasks/{analysis_task_id}/events?after_sequence=…` | `listAnalysisTaskEvents` | 返回序号大于 after_sequence 的事件及续取水位 |
| User | `GET /api/v1/analysis-tasks/{analysis_task_id}/result` | `getAnalysisResult` | 仅返回成功 latest_run 已接纳结果 |
| User | `GET /api/v1/analysis-tasks/{analysis_task_id}/report` | `getAnalysisReport` | 返回 ReportData 与独立发布状态 |
| User | `POST /api/v1/analysis-tasks/{analysis_task_id}/cancel` | `requestAnalysisTaskCancellation` | 记录待 Edge 确认的取消请求 |
| User | `POST /api/v1/analysis-tasks/{analysis_task_id}/report/publish` | `publishAnalysisReport` | 记录整份报告发布、复核人和服务端时间 |
| User | `POST /api/v1/analysis-tasks/{analysis_task_id}/report/withdraw` | `withdrawAnalysisReport` | 记录整份报告撤回和操作者/服务端时间 |

Apply 必须在 `docs/contracts/openapi.json` 为每个实际路由登记唯一且稳定的 operationId、请求/响应/错误信封的完整 Schema 和安全要求。任务/报告 User 路由走 Bearer 会话；Edge 路由只走 EdgeCredential。结果读取要求当前 S-read + A-read；报告沿用同一来源权限。S-read 谓词扩展 Athlete 的唯一预留点是 `media_access.py` 现有 Session read predicate 构造器，以及基于它的 A-read 构造器增加“当前 Athlete 与 Session/Asset 所属学员关系有效”的分支；本 Change 不新增该分支，也不改 grant 模型。

传输错误保持单一 JSON envelope：稳定 `code`、脱敏 `message`、`retryable` 与可选受限 `details.extensions`；将逻辑错误映射到登记的 HTTP 状态和错误码。未知扩展不影响核心语义；客户端遇到未知错误码按失败处理，不推断成功；网络错误和明确可重试 5xx 用原幂等键重试，4xx 需修正请求或权限后再试。不得在错误内容中返回媒体路径、对象键、凭据或个人信息。

### ReportData 与发布

Q4 建议只存结构化 JSON。新增 `ReportData v1` Schema 和正反样例放 `docs/contracts/analysis-gateway/v1/`，报告由已接纳的 AnalysisResult 派生，而不读取/导入 Edge `report_data_ref` 指向的本地文件。内容包括任务/run/attempt/input/Profile/来源绑定、指标和 availability/reason、quality gate、诊断与原 review_state、证据时间范围、VersionManifest 和结果摘要。派生不重算或改善模型指标；审核/发布人和时间作为独立生命周期字段保存，保持报告内容可重复验证。

Q5 建议教练（沿用当前 S-manage，含现有管理角色）对整份真实报告发布或撤回，状态变更记录操作者与服务端时间；单条诊断复核、Athlete 可见范围和公共链接留后续 Change。报告是业务视图，不生成 PDF/HTML。`MOCK(AG-M01)` 测试结果可按主规格在隔离测试配置中接纳，但派生报告始终保留 `provenance.kind=mock`、显示“Mock / 非真实分析”与登记 ID，并永久拒绝发布。Apply 复核主线与 PR #24 上的 `placeholders.json` 后再登记：当前两者都到 AG-M13，若实现引入新的占位/Mock，先分配届时下一个未用 ID（当前候选 AG-M14），填写原因、替换方案、退出条件与负责任务；本设计不引入新的 Mock 实现，因此当前不预留活动 AG-M14。AG-M04 的 Edge Mock Worker 在本 Change 外。

### 待负责人决定

以下均为未决项；推荐仅供评审，不构成已批准决定。对应 Delta/tasks 暂按推荐编写并标出依赖。

#### Q1 Edge 与 Cloud 传输方式（待负责人决定）

- **A**：本 Change 定义独立 Edge HTTP 绑定，如上表 `/api/v1/edge/analysis/...`；EdgeCredential 鉴权，不动同步 v1 白名单，AG-M06 保持 open 至试点后。
- **B**：升级云边同步协议承载分析下发/上行并关闭 AG-M06。
- **推荐 A**：试点场馆有外网；B 要重签同步契约并要求 Mike 改 Outbox/Inbox，超出一周切片。
- 无论选项，Edge 离线时保留原请求和幂等键，恢复网络后有界退避重试；Cloud 只保证幂等，不声明离线任务一定已取消或送达。调用映射见上表。

#### Q2 摘要规范化字节规则（待负责人决定）

- **A**：RFC 8785 JCS 后 UTF-8 编码，再 SHA-256。
- **B**：自定义 `sort_keys` + 紧凑分隔符 + `ensure_ascii=False`。
- **推荐 A**：跨语言有标准实现，浮点数格式有明确规则。
- 若 A 获批：数字按 JCS 的 IEEE-754 binary64/ECMAScript 规则序列化；拒绝 NaN/Infinity 与不能无歧义表示的数，整数使用 JSON number 且限制在 ±(2^53−1)，不转字符串；浮点采用 JCS 最短往返格式，`-0` 序列化为 `0`。Unicode 不做 NFC 等规范化，对象键按 UTF-16 code unit 排序，字符串按 JCS 转义后以 UTF-8 编码，拒绝孤立 surrogate。向量至少覆盖浮点、整数、中文和嵌套 `extensions`，同时保存期望规范化字节与摘要。该摘要规则只用于 `result_digest`；PR #25 本地 `context_sha256` 是不同层的本机绑定。

#### Q3 谁能创建及是否自动建任务（待负责人决定）

- **A**：Owner/Admin 与对 Session 有 S-manage 的 Coach 可建；采集接纳时不自动建，用户手动触发，一条请求建一个任务。
- **B**：任何对 Session 有 S-read 的 Coach 可建；采集接纳时自动建任务。
- **推荐 A**：限制重复任务和无意执行；Owner/Admin 不要求显式 SiteMembership，Coach 复用实时 S-manage 谓词。批量创建暂不纳入本 Change，可由 Web 逐采集调用。

#### Q4 报告形态（待负责人决定）

- **A**：只出结构化 ReportData JSON，由后续 Web 渲染。
- **B**：同时生成 PDF/HTML 文件并存入对象存储。
- **推荐 A**：足够完成试点验收，避免新增存储、渲染和下载边界；PDF 留试点后。

#### Q5 报告发布流程（待负责人决定）

- **A**：本 Change 做最小复核发布；有权限的 Coach 对整份报告发布/撤回，记录复核人和时间。单条诊断复核及 Athlete 可见留后续关系 Change。
- **B**：本 Change 只产生 `pending_review` 报告，不做发布。
- **推荐 A**：试点验收需要可见的已发布状态；读取仍受当前 S-read/A-read 控制，不提前授予 Athlete 权限。

#### Q6 拼接画面的采集标识（待负责人决定，需 Mike 确认）

- **A**：Edge 把拼接输出登记为单独虚拟 Device 与单条 `capture.recorded`。
- **B**：沿用主机位 Device/capture_id，拼接仅是文件内容。
- **C**：水上和水下分别保留 capture，再另建一个有关联的拼接 capture。
- **推荐**：AnalysisInputSnapshot 只引用一条已正常接纳的 `capture.recorded`，其 Device 和 capture_id 以 Mike 确认的 Edge 事实为准；Cloud 不自行配对双机、不改采集模型。

#### Q7 一个 Change 拆两个 PR（待负责人决定）

- **A**：PR 1 完成任务创建、Edge 绑定、运行事件、结果接纳与鉴权矩阵，逐项关闭 AG-M05；PR 2 完成 ReportData Schema、报告派生、发布、只读查询与 `openapi.json`，满足 AG-M08 退出条件后关闭 AG-M08。
- **B**：一个 PR 一次交付任务/结果接纳、ReportData、发布和查询。
- **推荐 A**：把核心结果接纳先独立评审，报告与消费接口随后叠加；两个 PR 均等 PR #24 合并后基于更新 main 开始。

#### Q8 AnalysisInputSnapshot 媒体描述的权威来源（待负责人决定）

- **A**：要求 capture 与一条精确匹配、整对象已验证且 ready 的 VideoAsset；媒体元数据来自 Cloud 的已验证字段，Edge 以相同 capture 身份解析本地文件。没有匹配资产时不建任务。
- **B**：扩展 `capture.recorded`/Inbox 投影以携带完整媒体引用与元数据，需回改 PR #24 或同步协议。
- **C**：新增 EdgeCredential 媒体描述登记操作，先由 Edge 提交并被 Cloud 固定后再建任务。
- **推荐 A**：复用 Cloud 已验证来源，不扩大 PR #24 白名单或另立未审核媒体信任路径；Apply 必须确认现有 `VideoAsset.source_capture_id`、Node/Device 绑定与本地 capture 映射足以支撑。Q8 影响规格和任务，不可作为普通实现细节延后。

#### Q9 run_finished 成功与 submit_result 的状态顺序（待负责人决定）

- **A**：Edge 先报 `run_finished(state=succeeded)`；Cloud 将 AnalysisRun 标记 succeeded，但 AnalysisTask 保持 running 等待 `submit_result`。主规格第 ⑧ 步的 running 判定解释为任务仍 running 且该 run 是 latest；第 ⑨ 步原子接纳后任务完成 succeeded。
- **B**：Edge 在成功 run 仍 running 时先提交结果，Cloud 接纳后完成 Task/Run；成功 `run_finished` 由 Cloud 在接纳事务中派生，Edge 只单独上报 failed/cancelled 的 `run_finished`。
- **推荐 A**：保留 Edge 上报每个 run 的 `run_finished` 事实，并使 `submit_result` 继续按主规格第 ⑧ 步校验 Task 的 running 状态和 latest-run 绑定。负责人需确认“running”的判定对象，避免与主规格或 v1 Event/Task Schema 发生语义冲突；若不采纳 A，Apply 前同步调整 Delta 和任务验收，不能自行改契约语义。

#### 其他发现的契约冲突

若 Apply 前发现 AnalysisGateway 契约、`analysis-result-ingest` 主规格、PR #24 合并后的 main 或 PR #25 已合入内容之间仍有冲突，先记录为新增 Q 并由负责人决定；不得用实现推断或静默重写契约语义。

## Risks / Trade-offs

- [PR #24 未合并或投影/迁移改动] → 禁止启动 Apply；合并后重新核对 `0007`、`models.py`、Inbox 语义和 placeholders，再把迁移接到实际主线。
- [采集事实没有 snapshot 所需媒体元数据] → 受 Q8 控制；未决定并建立精确来源规则前不得生成不完整快照或猜测 SHA/尺寸。
- [Edge 离线导致事件与结果延迟] → Edge 本地持久化请求/幂等键并有界重试；Cloud 不承诺断网期间远程停机或最终送达。
- [多拒绝条件产生不稳定响应] → 对第 ④/⑤ 步明确子优先级并为同时成立用例断言唯一错误码，所有拒绝路径断言无新增写入。
- [Mock 报告被误当真实结果] → 沿用登记来源与标记，Mock 报告只读且永久不能发布。
- [将报告发布误当成授权] → 发布状态不创建 grant、不提供公开链接；每次读取重新运行 S-read/A-read。

## Migration Plan

1. **PR 1（依赖 Q7）**：PR #24 合并后重新核对 migration head 和 capture projection；落地任务、快照、run/event、Edge HTTP binding、取消、`submit_result`、审计及完整鉴权矩阵，按 AG-M05 退出清单验收并在 Apply 中把 AG-M05 标为 replaced。
2. **PR 2（依赖 Q7）**：基于 PR 1 的结果接纳实现，落地 ReportData Schema/正反样例、确定性派生、发布/撤回、只读查询和 OpenAPI；满足 AG-M08 的 Schema 登记及样例退出条件后标为 replaced。
3. 迁移只在合并 PR #24 后追加，生产或含任务数据的数据库不得通过降级丢弃历史；兼容应用回滚要保留新表和已接纳记录，后续前滚修复。
4. PR 1/2 都不得关闭 AG-M06（本次不承载同步 v1 分析事件）或 AG-M09（教练—学员档案关系尚未交付）。

## Verification Gates for Apply

- 将 AG-M05 的退出条件逐项转成鉴权矩阵/契约断言：契约一致性；矩阵替换旧路由守卫；成功后同摘要重放、异摘要、终态与过期重叠；第 ④ 步多拒绝唯一响应；第 ⑤ 步 revision/Profile 双错唯一响应；错误信封和兼容策略；404 隐藏任务；`input_id`、attempt、VersionManifest 错误映射；已接纳运行携原摘要但绑定错误时无新增写入；Cloud 重算摘要不符的响应；精确字节规则与跨端向量。
- 报告 Schema 要有至少一个通过样例和多个针对必填字段、绑定、版本及 Mock 禁发的失败样例；相同 AnalysisResult+Schema 版本派生内容完全一致。
- 查询 OpenAPI 对每条 route 具有唯一 operationId、完整请求/响应 Schema 和认证声明；Session/采集分页延续现有 cursor，事件续取严格使用 `after_sequence`。
