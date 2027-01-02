# Design

## Context

- 本分支从 `origin/main` 的 `49d7ab30bdb468c526ba4c11223acc23fe3a81be` 建立。main 已有 AnalysisGateway v1 Schema、`freestyle.basic@1` 登记、结果接纳判定顺序 ①–⑨、EdgeCredential 服务身份、Session/Asset 访问谓词和 M4 v1 云边同步协议。
- PR #24 的只读参考分支 `codex/cloud-sync-inbox-pr2`（`66ec7737b718f8e21ce8cd2fa04f07789dc61534`）提供 `capture.recorded` 的正常接纳投影。该投影携带 Tenant/Site/Session/Node、Device、`capture_id` 与时间；只有 `disposition=applied` 的事实可用，`conflict_recorded` 不可作为采集来源。Apply 必须等 PR #24 合并。
- PR #25 的只读参考分支 `codex/freestyle-analysis-engine-pr2`（`972ab6ac970bb8c16b5d3c4148ea73bed26174f9`）的 ES-05 CLI 输入为 AnalysisGateway v1 snapshot/task/parameters，成功输出完整 `AnalysisResult`。本 Change 对 PR #25 无代码依赖，只沿用已登记 AnalysisResult 形状与 `freestyle.basic@1`。
- Apply 开始前重新核对 PR #24 合并后 main 的 `models.py`、capture 投影、`placeholders.json` 和迁移链；本 Change 的迁移必须位于 `20261220_0007_sync_inbox` 之后，`down_revision` 以合并后的 main 为准。若 PR #24 合并前或合并时有改动，重新核对后再开始 Apply。
- 本 Change 的 Propose 只改 OpenSpec 文档；不写模型、迁移、路由、测试、OpenAPI 或共享契约文件。

## Goals / Non-Goals

**Goals:**

- 从已接纳的 `capture.recorded` 事实创建不可变输入快照与绑定 Profile/EdgeNode 的 AnalysisTask。
- 由 EdgeCredential 登记本地采集媒体描述、拉取任务/取消、上报运行事实并提交结果；Cloud 统一持久化、接纳和审计。
- 为后续 Web 提供稳定 operationId、完整 Schema、现有资源授权和可续取事件。
- 从已接纳结果派生完整可渲染的 ReportData JSON，并提供整份报告发布/撤回。
- 为后续 Web Change 留下用 ReportData 打印导出 PDF 的明确口径。

**Non-Goals:**

- 不改 Edge Worker、`services/analysis-engine`、姿态模型、M4 v1 白名单、PR #24 采集投影或其他采集模型。
- 不在 Cloud 落盘或对象存储保存 PDF，不增加 PDF 签名下载/清理边界；打印导出属于后续 Web Change。
- 不实现 Coach–Athlete 关系、Athlete 读取、Web 页面、Cloud PDF 渲染或跨摄像头同步推断。
- 不让结果接纳或发布状态扩大 Session/Asset 读取权限。

## Decisions

### 已决定事项与待确认事项

负责人 TuIan 于 2026-12-21 批准 Q1–Q5、Q7–Q11；决定选项与保留的替代方案如下。Q6 已由 Mike 确认选 A。

#### Q1 Edge 与 Cloud 传输（已决定，2026-12-21）

- **A（已决定）**：本 Change 定义独立 Edge HTTP 绑定 `/api/v1/edge/analysis/...`，EdgeCredential 鉴权，不扩展云边同步 v1 白名单；AG-M06 保持 open。
- **B（保留选项）**：升级云边同步协议以承载分析下发/上行，并关闭 AG-M06。
- Edge 断网时将请求和幂等键写入本地持久队列，网络恢复后有界退避重试。Cloud 只保证幂等，不承诺离线期间能远程取消或事实一定已上传。

#### Q2 摘要字节规则（已决定，2026-12-21）

- **A（已决定）**：RFC 8785 JSON Canonicalization Scheme（JCS）→ UTF-8 → SHA-256。
- **B（保留选项）**：自定义 `sort_keys` + 紧凑分隔符 + `ensure_ascii=False`。
- JCS 只用于完整 `AnalysisResult` 的 `result_digest`，不包含外层 submission envelope。数值按 JCS 的 IEEE-754 binary64/ECMAScript 规则序列化；拒绝 NaN/Infinity 和不能无歧义表示的值；整数保持 JSON number、范围限于 ±(2^53−1)，不转字符串；浮点采用 JCS 最短往返格式，`-0` 规范化为 `0`。Unicode 不做 NFC 等额外规范化，对象键按 UTF-16 code unit 排序，字符串按 JCS 规则转义后编码为 UTF-8，拒绝孤立 surrogate。跨端向量保存原 JSON、精确规范化字节和 SHA-256，至少覆盖浮点、整数、中文及嵌套 `extensions`。PR #25 的本地 `context_sha256` 是另一种本机绑定，不使用此结果摘要规则。

#### Q3 创建者与自动建任务（分别记录，均已决定，2026-12-21）

- **Q3a 创建者：A（已决定）**——本机构 Owner/Admin 与对该 Session 具当前 S-manage 的 Coach 可创建。保留选项 B：任何对 Session 具 S-read 的 Coach 可创建。
- **Q3b 是否自动建：A（已决定）**——不因 Inbox 接纳自动建任务，教练手动触发，一次创建一条 capture 的任务。保留选项 B：采集接纳后自动建任务。批量创建 API 不进本 Change，Web 可逐条调用。

#### Q4 报告形态（按 D4 已决定，2026-12-21）

- **已决定**：ReportData JSON 是唯一权威报告内容；试点时由后续 Web Change 提供浏览器打印/另存 PDF。保留替代方案：Cloud 同时生成 PDF/HTML 并存对象存储；本 Change 不采用。
- D4 的 Web 打印内容只来自已读取的 ReportData 和用户有权看到的 Session 信息。Mock 报告 PDF 每页显示“Mock / 非真实分析”和登记 ID；未发布报告显示“未发布 / 待复核”。PDF 不是独立存档，不提供额外读取权限。
- 后续 Web Change 使用打印样式表和浏览器打印/另存为 PDF，预估约 0.5 天；不进入本 Change 的 PR 1/PR 2。本 Change 的 ReportData Schema 提供排版所需字段，Web 无须再查其他接口。
- 若试点前浏览器打印效果不达标，备选是由单独小 Change 实现 Cloud 按需 PDF 渲染接口，不落存储；需中文字体与渲染依赖，预估 1–2 天，留作试点后评估，不在本 Change 实施。

#### Q5 报告发布流程（已决定，2026-12-21）

- **A（已决定）**：具当前 Session 管理权限的 Coach 对整份真实报告发布/撤回，记录复核人和服务端时间。单条诊断复核、Athlete 可见范围留在关系 Change。
- **B（保留选项）**：只生成 `pending_review` 报告，不做发布。

#### Q6 拼接画面采集身份（[Mike / Tr-Div 于 2026-12-24 已确认选 A](https://github.com/TuIanL/zhiyong-swim-platform/pull/28#issuecomment-8039418101)）

- **A（Mike 已确认）**：拼接输出登记为独立虚拟 Device，并有一条已正常接纳的 `capture.recorded`；AnalysisInputSnapshot 只引用这一条采集。
- **B（保留选项）**：沿用主机位 Device/`capture_id`，拼接仅为文件内容。
- **C（保留选项）**：水上/水下分别保留 capture，再另建有关联的拼接 capture。
- Cloud 不自行配对双机或改采集模型。Mike 已确认上述 Edge 侧事实。

#### Q7 PR 切分（已决定，2026-12-21）

- **A（已决定）**：PR 1 完成任务创建、媒体描述登记、Edge 绑定、运行事件、结果接纳与鉴权矩阵，满足 AG-M05 退出条件后关闭；PR 2 完成 ReportData Schema、报告派生、发布、只读查询与 OpenAPI，满足 AG-M08 退出条件后关闭。
- **B（保留选项）**：一个 PR 一次交付任务/结果接纳、ReportData、发布和查询。
- 两个 PR 均须等 PR #24 合并后基于更新 main 开始。AG-M06 和 AG-M09 保持 open。

#### Q8 本地媒体描述来源（已决定选项 C，2026-12-21）

- **C（已决定）**：EdgeCredential 先登记与一条 `applied capture.recorded` 对应的不可变本地媒体描述；Cloud 从描述创建 `edge_local_file` snapshot。建议路由为 `PUT /api/v1/edge/analysis/captures/{capture_id}/media-descriptor`，operationId 为 `registerEdgeCaptureMediaDescriptor`。
- **A（保留选项，不采用）**：要求匹配 ready VideoAsset。PR #24 的 VideoAsset 字段不足以填 AnalysisInputSnapshot 必需的 codec、duration、frame rate、width、height；而且按需同步会先把本地原片上传 Cloud，超出原片默认留在 Edge 的边界。
- **B（保留选项，不采用）**：扩展 `capture.recorded`/Inbox 投影传完整媒体元数据，需回改 PR #24 或同步协议。
- 描述由 Edge 对本地不可变文件探测，字段为 SHA-256、size_bytes、container、video_codec、duration_ms、frame_rate、width、height。Cloud 只接受凭据 Node 与 capture 归属一致且对应事实已 `applied` 的登记；`media_ref_kind=edge_local_file`、`media_ref_id=capture_id`。无描述时创建任务返回现有错误 `input_unavailable`。同内容重放返回原登记，不同内容返回 409 `idempotency_conflict`。

#### Q9 run_finished 成功与 submit_result 顺序（已决定选项 B，2026-12-21）

- **B（已决定）**：成功路径中 Edge 在 run 仍为 `running` 时提交结果；Cloud 在第 ⑨ 步事务内写入结果、收据、审计，将 Run/Task 推进到 `succeeded`，并追加 `run_finished(state=succeeded)` 与 `state_changed(succeeded)`。Edge 只单独上报 failed/cancelled 的 `run_finished`。
- 若 Edge 在接纳后再次上报 succeeded `run_finished`，与已接纳 run 完全一致则幂等返回 Cloud 已追加的原事件；不一致返回 409 `stale_run`。保留选项 A：先由 Edge 报成功结束、再提交结果；它会让第 ⑧ 步把已结束的 Run 判为 `stale_run`，除非修改主规格，故不采用。

#### Q10 第 ⑥ 步前完整绑定预检错误码（已决定 Q10=A，2026-12-21）

- **A（已决定）**：第 ⑤ 步比较 `input_id`/`input_revision`（不符为 409 `input_revision_mismatch`）及 Profile（不符为 409 `profile_mismatch`）；第 ⑥ 步前核对运行归属、attempt 与 VersionManifest（不符为 409 `stale_run`）。所有拒绝无新增写入。
- **B（保留选项）**：新增专用绑定错误码；需要改 AnalysisGateway 登记/契约，超出本 Change 当前允许范围，必须另行批准。
- 为满足 AG-M05，沿用现有错误码和契约。上述输入与运行绑定 409 在 `details.extensions` 中使用 `zhiyong.binding_mismatch`，按下表首个不符项仅返回 `input_id`、`input_revision`、`analysis_run_id`、`attempt` 或 `version_manifest`。不回显实际值或期望值，忽略扩展不影响核心语义。Profile 单独沿用 `profile_mismatch`。

第 ⑥ 步前完整绑定预检明细如下。预检比较请求 envelope、结果中的绑定字段 与 Cloud 已固定的任务/运行事实；任何拒绝都不得新增结果、收据、审计、事件或状态写入。

| 检查项 | 所在步骤 | 错误码（已决定 Q10=A） | 是否写入 |
| --- | --- | --- | --- |
| `input_id` 与已固定输入引用一致 | ⑤ | 409 `input_revision_mismatch` | 否 |
| `input_revision` 与已固定 revision 一致 | ⑤ | 409 `input_revision_mismatch` | 否 |
| Profile 与任务分派值一致 | ⑤ | 409 `profile_mismatch` | 否 |
| `analysis_run_id` 属于当前任务并匹配已接纳运行（节点已在③校验） | ⑥ 前运行绑定预检 | 409 `stale_run` | 否 |
| `attempt` 与已接纳运行记录一致 | ⑥ 前运行绑定预检 | 409 `stale_run` | 否 |
| 完整 VersionManifest 与已接纳运行记录一致 | ⑥ 前运行绑定预检 | 409 `stale_run` | 否 |

第 ⑥ 步找到已接纳结果后才按契约判定同/异摘要重放；①–③ 的身份、范围、分派校验优先。重放预检不得提前执行⑧的最新运行与 running 判定，未接纳时仍按⑦、⑧顺序判断。

#### Q11 试点期运行失败处理（已决定 Q11=A，2026-12-21）

- **A（已决定）** 试点期 Cloud 收窄契约“如需重试”的可选能力，不修改契约。每个任务最多一次运行，`attempt=1`。收到有效 `run_finished(failed)` 后保留失败运行与错误，任务立即进入 failed。此后任何 `run_started`（含原启动请求重发）均返回 409 `invalid_state_transition`，不追加事件。再次分析用 `rerun_of_task_id` 创建新任务，从 attempt 1 开始。样例 06 的失败可接收，接着按样例 07–08 继续同任务第二次运行会被拒绝，符合试点预期。
- **B（保留选项）** 失败运行结束后任务保持 running，不追加状态事件。Edge 可用新 `analysis_run_id` 和 attempt+1 发 `run_started`，任务状态未变，不再追加 `state_changed(running)`。也可扩展 `reportEdgeAnalysisTaskFailure`，无运行时仍报 `input_unavailable`，已有结束的失败运行时确认最终失败，沿用该运行的 error，再追加 `state_changed(failed)`。两种策略下取消均由 Edge 确认停止。

### PR #24 采集投影、媒体登记与任务创建

任务创建只核对 Inbox 中同一组 Tenant/Site/Session/EdgeNode/Device/`capture_id` 归属，消费 `capture.recorded` 且 `disposition=applied` 的事实。EdgeNode 固定为 capture 事实的 Node，客户端不能指定执行方。Q6 的虚拟 Device 与单条 capture 已由 Mike 确认。

EdgeCredential 媒体描述操作先验证该 capture 属于当前凭据 Node、Device 与路径 Session/Site 匹配，并已正常接纳。描述不可变；同内容重放返回原记录，异内容冲突。快照媒体元数据只来自此登记；没有描述返回 `input_unavailable`。Cloud 不读取 Edge 文件、不猜尺寸，也不要求上传 Cloud VideoAsset。当前分析 profile 只接收 `freestyle.basic@1`，媒体 role 为 `stitched_side`，单路对齐状态为 `single_media`。

任务创建按一条 capture 一项任务，由用户手动触发。`createAnalysisTask` 接受可选 `rerun_of_task_id`；目标必须属于同一 Session 和 capture。每次重跑创建新 Task 和新幂等键，保留原任务/运行/结果。若输入快照内容完全相同，推荐复用同一不可变 `(input_id,input_revision)`；只有快照内容确实变化才创建新 revision，二者都在新 Task 记录中明确引用。

### 分层持久化、状态与事件顺序

Apply 预计新增 AnalysisInputSnapshot、AnalysisTask、AnalysisRun、AnalysisEvent、AnalysisResult、收据/审计和 ReportData/发布状态记录。任务、结果与报告按 Tenant/Site/Session/capture 关联；授权从 User 当前会话及资源谓词计算，不从客户端 tenant/site 声明推导。

每次任务状态转换都由 Cloud 在同一事务追加 `state_changed`：创建任务的序列为 `state_changed(accepted)` 后 `state_changed(queued)`；首次启动使 queued 转为 running 时，同一事务先追加 `state_changed(running)`（样例 03），再追加 `run_started`（样例 04）；结果接纳时先追加 Cloud 的 `run_finished(succeeded)`，再追加 `state_changed(succeeded)`；Edge 运行失败/取消时先追加对应 `run_finished(failed|cancelled)`，再追加 `state_changed(failed|cancelled)`；无 run 的 queued 取消确认只追加 `state_changed(cancelled)`。所有 Cloud/Edge 事件共用一个从 1 开始、无缺口的任务级 sequence。

Cloud 在任务锁内分配事件序号；Edge 事件 HTTP 请求带持久化幂等键，除 Q11 规定的失败后启动请求外，同键同载荷返回原事件、同键异载荷冲突。`run_started` HTTP envelope 带 VersionManifest，Cloud 固定到 Run；AnalysisEvent v1 核心 Schema 不变。成功路径的 `submit_result` 必须在 Run 仍为 `running` 时执行；第 ⑨ 步写结果/收据/审计并转移 Run/Task，同时生成成功 run_finished 和 state_changed。`list_events(after_sequence)` 只返回后续连续序号，Web 可仅凭事件流还原状态。

Edge 在 run 开始前发现输入不可用（本地文件缺失或摘要不符）时调用 `reportEdgeAnalysisTaskFailure`，报告已有契约错误 `input_unavailable`。Cloud 仅接受仍未开始任何 Run 的 Task，写入脱敏 error、`failed` 状态和 `state_changed(failed)`；不虚构 run 或 run_finished。

用户取消只登记请求；Edge 拉取后确认。运行中的取消由匹配 Node/run/attempt 的 `run_finished(cancelled)` 确认；尚未运行的 queued 任务由取消确认操作确认，Cloud 只追加 `state_changed(cancelled)`。若结果已先成功接纳，取消保持幂等并返回 `succeeded`。

### Edge HTTP 绑定与 User HTTP 绑定

| 调用方 | 方法与路径（Propose 建议） | operationId | 行为与成功响应 |
| --- | --- | --- | --- |
| EdgeCredential | `GET /api/v1/edge/analysis/assignments` | `pollEdgeAnalysisAssignments` | 仅当前 Node 的 queued tasks、快照、Profile 与待确认取消请求 |
| EdgeCredential | `PUT /api/v1/edge/analysis/captures/{capture_id}/media-descriptor` | `registerEdgeCaptureMediaDescriptor` | 登记不可变本地媒体元数据；首次 201，等内容重放 200 |
| EdgeCredential | `POST /api/v1/edge/analysis/tasks/{analysis_task_id}/events` | `appendEdgeAnalysisEvent` | 上报 run_started/progress/failed/cancelled run_finished；Cloud 返回 canonical event/sequence 与 task |
| EdgeCredential | `POST /api/v1/edge/analysis/tasks/{analysis_task_id}/cancel-ack` | `confirmEdgeAnalysisCancellation` | 确认尚未开工任务停止；运行中通过 run_finished(cancelled) 确认 |
| EdgeCredential | `POST /api/v1/edge/analysis/tasks/{analysis_task_id}/failures` | `reportEdgeAnalysisTaskFailure` | Run 尚未启动时报告 `input_unavailable`，写 failed 与 state_changed |
| EdgeCredential | `POST /api/v1/edge/analysis/tasks/{analysis_task_id}/result` | `submitEdgeAnalysisResult` | 逻辑 `submit_result`；成功返回原 AnalysisResultReceipt |
| User | `POST /api/v1/tenants/{tenant_id}/sites/{site_id}/training-sessions/{session_id}/analysis-tasks` | `createAnalysisTask` | 创建一个 capture 任务；Idempotency-Key 必填；允许可选 rerun_of_task_id |
| User | `GET /api/v1/tenants/{tenant_id}/sites/{site_id}/training-sessions/{session_id}/analysis-tasks` | `listSessionAnalysisTasks` | Session 任务列表，可按 capture_id 过滤，使用 cursor/next_cursor |
| User | `GET /api/v1/tenants/{tenant_id}/sites/{site_id}/analysis-tasks/{analysis_task_id}` | `getAnalysisTask` | 当前 Task、latest_run 与来源摘要 |
| User | `GET /api/v1/tenants/{tenant_id}/sites/{site_id}/analysis-tasks/{analysis_task_id}/events?after_sequence=…` | `listAnalysisTaskEvents` | 返回 after_sequence 后的事件及续取水位 |
| User | `GET /api/v1/tenants/{tenant_id}/sites/{site_id}/analysis-tasks/{analysis_task_id}/result` | `getAnalysisResult` | 仅返回成功 latest_run 已接纳结果 |
| User | `GET /api/v1/tenants/{tenant_id}/sites/{site_id}/analysis-tasks/{analysis_task_id}/report` | `getAnalysisReport` | ReportData JSON 与发布状态快照 |
| User | `POST /api/v1/tenants/{tenant_id}/sites/{site_id}/analysis-tasks/{analysis_task_id}/cancel` | `requestAnalysisTaskCancellation` | 登记待 Edge 确认的取消请求 |
| User | `POST /api/v1/tenants/{tenant_id}/sites/{site_id}/analysis-tasks/{analysis_task_id}/report/publish` | `publishAnalysisReport` | 发布整份真实报告，记录复核人和服务端时间 |
| User | `POST /api/v1/tenants/{tenant_id}/sites/{site_id}/analysis-tasks/{analysis_task_id}/report/withdraw` | `withdrawAnalysisReport` | 撤回整份报告，记录操作者和服务端时间 |

Apply 在 `docs/contracts/openapi.json` 为每条 route 登记稳定唯一 operationId、完整请求/响应/错误 Schema 与认证声明。所有 User 详情操作使用 tenant/site 路径并对越域资源返回 404。任务、事件、结果、报告读取要求当前 S-read；若快照媒体类型为 `cloud_video_asset` 再叠加 A-read；`edge_local_file` 不要求也不隐含 Cloud Asset 授权。学员通过这些路由一律拒绝。本人读取由独立查询服务核对账号绑定、当前录像归属和报告发布状态，教练关系不授予课权。

### PR 2 的报告与录像归属

引擎的 `report-data.schema.json` 只描述 Edge 本地未发布正文。Cloud 从已接纳结果派生 `cloud-report.schema.json`，使用收据 accepted_at 固定生成时间。外层为 `{roster_version, subject, report}`。subject 随当前归属变化，档案不可见时姓名为空；学员标识和姓名均不进入报告。读取时在同一查询中组合名单版本、归属和发布状态。

发布请求必须携带教练复核时的 `expected_version`，取自 roster_version。撤回无需版本。两者与归属修改均先锁课，再按需锁成员、档案、归属及历史、按 ID 排序的任务及报告。学员档案 Change 2.2 的写入互锁由本 PR 实施。同一录像的重跑报告独立发布，存在任一已发布报告时，只有从未指定过学员且当前无归属才允许首次指定。重复提交同一归属无变化。改派、清空及清空后重指定须先撤回全部报告。

传输错误使用稳定 code、脱敏 message、retryable 与可选受限 `details.extensions`。未知扩展不改变核心语义，未知错误码按失败处理；网络错误/明确可重试 5xx 使用原幂等键重试，4xx 修正请求或权限后再试。错误中不得返回本地路径、对象键、凭据或个人信息。

### ReportData、发布与 PDF Web 口径

ReportData JSON 是唯一权威报告内容；从已接纳 AnalysisResult 确定性派生，不读取 Edge `report_data_ref` 本地正文、不在 Cloud 存储 PDF。Schema 至少有不可变结果内容和渲染/生命周期快照：任务/run/attempt/input/Profile/capture/Session 绑定、来源与结果摘要；指标 key、显示名、单位、availability/value/reason；质量门禁状态、检查项和可读说明；诊断 key、可读文本、severity/confidence/rule version/review_state；证据时间范围；完整 VersionManifest 与显示摘要；首次派生的 Cloud `generated_at`；当前 publication/review 状态快照和授权读取所需的最小 Session 显示信息。质量和诊断显示文本按版本化登记规则确定，不推断新的泳姿结论。

报告内容部分在结果摘要、输入快照与 Schema 版本不变时稳定。`generated_at` 在第一次派生时由 Cloud 写入并固定；发布/撤回只更新生命周期快照，不改写分析指标、诊断或证据。相同报告 revision 和同一生命周期快照读回 JSON 内容一致。每次查询重查 S-read/按媒体类型可选 A-read，PDF 导出不构成新权限。

Web 后续 Change 从一次已授权读取的 ReportData JSON 与用户有权看到的 Session 信息排版，使用浏览器打印/另存 PDF；不再查询其他接口才能完成报告排版。打印必须保留全部 ReportData 渲染字段，Mock 报告的每页印“Mock / 非真实分析”与登记 ID，未发布报告印“未发布 / 待复核”。PDF 不作为独立存档，不上载 Cloud、不生成签名下载、不改变报告发布状态。Cloud 按需渲染是单独 Change 的备选。

测试配置下接纳的 Mock 结果可派生 Mock 报告；沿用登记来源并保留 `provenance.kind=mock`、登记 ID 和显示标签，永久拒绝发布。当前 placeholders 主线与 PR #24 参考均到 AG-M13；本设计不引入新占位/Mock，因此不新增 AG-M14。Apply 前复核最新登记；若实现另引 Mock，先登记届时下一个未用 ID、原因、替换方案、退出条件和负责任务。AG-M04 的 Edge Worker Mock 不在此范围。

## Risks / Trade-offs

- [PR #24 未合并或 migration head/capture 投影变化] → Apply 暂停，合并后重新核对 `0007`、models、Inbox、placeholders，再以主线真实 head 接迁移。
- [Edge 描述和本地文件不一致] → descriptor 与 capture/node/device 绑定且不可变；Edge 按登记摘要校验文件，失败以 `input_unavailable` 在 run 启动前终结任务。
- [试点失败后须新建任务] 通过重跑引用追踪历史。试点后若需同任务重试，另开小 Change 切换到 B。B 下若 Edge 不再动作，任务可能长期停在 running，试点期间可人工发起取消，仍须 Edge 确认。
- [Edge 断网导致事件和结果延迟] → Edge 保留请求/幂等键并有界重试；Cloud 不承诺离线期间远程取消或最终送达。
- [跨语言摘要差异] → JCS 精确字节向量同时固定数值/Unicode 边界并由 Cloud 重算。
- [Mock 或未发布报告被当作正式报告] → Schema 提供来源/状态快照，未来 Web 每页打印 Mock 或未发布标记；导出不扩权。
- [Athlete 读取超出范围] → 本 Change 仅 owner/admin/coach 的现有 Session S-read；学员本人另走独立入口，关系不授予课权。

## Migration Plan

1. **PR 1（已决定的 Q7）**：等 PR #24 合并并核对迁移链；落地媒体描述、任务/快照/运行/事件/取消/运行前失败/结果接纳与完整鉴权矩阵，满足 AG-M05 退出条件后移除活动标记并登记 replaced。Q6 已由 Mike 在对应实现前确认。
2. **PR 2（已决定的 Q7）**：落地 ReportData Schema/正反样例、确定性派生、发布/撤回、只读查询与 OpenAPI；满足 AG-M08 退出条件后移除活动标记并登记 replaced。D4 的 PDF 由后续 Web Change 承接，不在 PR 2 实现。
3. 迁移只在 PR #24 合并后追加；含任务数据的数据库不得通过降级丢弃记录。应用回滚保留新表和已接纳结果，后续前滚修复。
4. PR 1/2 均保持 AG-M06 open（独立 Edge HTTP 方案未扩同步白名单）和 AG-M09 open（学员关系/本人读取不在范围）。

## Verification Gates for Apply

- AG-M05 逐项：契约一致性；以完整鉴权矩阵替换旧路由守卫；成功后同/异摘要重放；终态和过期重叠；第 ④ 步 Schema/Manifest → 摘要 → Mock → personal_upload 唯一错误；第 ⑤ 步 input 引用与 Profile 双错唯一结果；第 ⑥ 步前绑定检查与错误映射；匿名/User/失效凭据、越域 404、错 Node；错误 envelope/兼容；摘要 Cloud 重算失败无写；跨端 JCS 向量；无部分结果/收据/审计写入。
- Descriptor 覆盖已接纳/未接纳采集、同/异 Node、同内容重放与异内容冲突、无描述创建任务返回 `input_unavailable`。
- Event 流覆盖所有 state_changed 和 Edge run events 共用序号、首次启动先 state_changed(running) 后 run_started、成功先 run_finished(succeeded) 后 state_changed(succeeded)（样例 08/09 顺序）、失败或取消先结束运行再写对应终态、运行前失败，以及 after_sequence 无缺口还原状态。
- Q11=A 仅接受 attempt 1，失败后再启动返回 409 `invalid_state_transition`，样例 06–08 的同任务重试不能完成。新任务重跑从 1 开始，取消后也不可重启。Q10=A 逐项验证五种脱敏扩展、错误码和零写入。
- Q11 补充决定（2026-12-26）：TuIan 决定先在 Draft PR #28 实施[启动拒绝原因方案](https://github.com/TuIanL/zhiyong-swim-platform/pull/28#issuecomment-8082745966)，Mike 待确认。只有 `run_started` 的 409 `invalid_state_transition` 携带 `zhiyong.transition_reason`。在任务锁内，终态 failed、cancelled 优先于排队待取消，再判断 attempt。保留重放前和插入 Run 前两个拒绝点，让已启动后取消的原请求仍能重放。Edge 按网关契约检查当前状态，无法识别拒绝原因时先停止再尝试一次取消确认。
- ReportData Schema 有效/无效样例覆盖全部 Web 渲染字段；同一报告 revision 和 lifecycle snapshot 生成稳定 JSON；Mock/未发布标签满足后续 Web 打印要求。
- User OpenAPI 每个 route 有唯一稳定 operationId、完整 Schema 和安全声明；只读授权按 S-read 与可选 A-read 媒体类型组合验证。
