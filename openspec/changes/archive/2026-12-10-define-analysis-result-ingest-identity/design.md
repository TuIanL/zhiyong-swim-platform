# Design

## Context

见 [Proposal](proposal.md)。行为边界以 [Spec Delta](specs/analysis-result-ingest/spec.md) 为准。

现状（main `1f909dd`）：

- Cloud 只有两类调用身份：User Bearer 会话（`api.py` 的 `identity`）和 Edge 节点 Bearer（`edge_registry.py` 的 `get_edge_identity`，前缀 `swim_edge_`，绑定 Tenant/Site/EdgeNode，按 `credential_generation` 轮换、可撤销、有到期时间）。两者互斥，见[云边同步 v1 权威表](../../../docs/architecture/cloud-edge-sync-v1.md#authority)“节点与权限”行。
- Cloud 没有任何分析任务或结果写入路由；AnalysisGateway v1 只定义了传输无关的逻辑操作和 DTO，`get_result` 只读。HTTP 绑定与持久化登记为 `MOCK(AG-M05)`，同步通道为 `MOCK(AG-M06)`，服务身份为 `MOCK(AG-M07)`。
- 权威分工已定：Cloud 持有分派、结果接纳、发布版本和读权；执行方持有运行、失败与成功事实。
- 首版范围（2026-12-10 负责人确认）：原件留场馆、云端按需同步；AI 预标注 + 人工确认、教练复核后发布。

旧原型审计 F-02：`POST result` 不校验调用者。本设计不照搬旧接口。

## Goals / Non-Goals

**Goals**

- 在 Cloud 实现结果写入之前，固定“谁能交、交给谁、交什么、重复怎么办”的门槛，并让它可被测试。
- 不新增密钥类型，沿用已验证的节点凭据生命周期。
- 让 AG-M05 的 Cloud 实施 Change 有可直接对照的验收清单。

**Non-Goals**

- Cloud 表、迁移、路由；同步通道；Cloud 侧执行方；mTLS / 请求签名；个人来源上行；发布与复核流程本身。

<a name="decision-signoff"></a>

## 负责人决策

记录日期 **2026-12-10（Asia/Shanghai）**。批准来源：负责人在项目对话的决策卡中逐项选择，Q1–Q4 均采纳建议 A。Apply 仍需负责人单独授权。

| 编号 | 问题 | 选项 | 建议 | 批准 |
| --- | --- | --- | --- | --- |
| Q1 | 是否保留结果入口 | A 只保留执行方上行候选结果入口，不设通用回调；B 不保留任何外部入口，只允许 Cloud 内部流水线写结果；C 暂不决定，只禁止匿名 | **A** | **A**（已批准） |
| Q2 | 场馆执行方用什么身份 | A 复用 `EdgeCredential` 节点身份，并要求与分派节点一致；B 新增独立的“分析执行凭据”（单独签发、轮换、作用域） | **A** | **A**（已批准） |
| Q3 | 本 Change 的 Apply 范围 | A 约束 + Schema + 样例 + 一致性/守卫测试，AG-M07 改 `replaced`，实现并入 AG-M05；B 同时实现 Cloud 结果写入路由与持久化 | **A** | **A**（已批准） |
| Q4 | Mock 结果能否进入 Cloud | A 仅显式测试配置下可接纳，永不可发布；B 任何环境都拒绝，Mock 只在 Edge / Workbench 本地闭环 | **A** | **A**（已批准） |

2026-12-10（Asia/Shanghai）第一轮 Verify 后追加，负责人在决策卡中选择：

| 编号 | 问题 | 选项 | 已批准选择 |
| --- | --- | --- | --- |
| Q5 | B01 重复提交的判定顺序 | A 先查该运行已接纳记录，再查终态与过期；B 先查运行状态 | **A** |
| Q6 | B02 结果收据是否为独立顶层文档 | A 是，补 `contract` 与 `contract_version: 1`；B 否，作为内层 DTO | **A** |
| Q7 | W02 ADR 0005 中旧 `MOCK(AG-M07)` 标记 | A 改为普通引用并去掉测试特例；B 允许已批 ADR 保留历史标记 | **A** |

## Decisions

### D1 入口形态（Q1）

建议 A。原件留场馆，分析在 Edge 执行时结果必须上行，B 会直接堵死首版链路；C 会让 AG-M05 实施时再次面对同样的问题。A 只开放一种入口：已分派任务的执行方提交候选结果。不提供按 URL 回调、Webhook、或由第三方推送的通用结果接口。Cloud 侧未来若自己执行分析，走进程内写入，不暴露外部入口（另立 Change）。

### D2 调用身份（Q2）

建议 A。`EdgeCredential` 已有到期、撤销、按代轮换和节点停用的检查，并已在同步与 M3 上传路径验证。作用域缺口用“分派绑定”补上：Cloud 只接纳其分派记录中固定的执行节点提交的结果，其他同场馆节点同样拒绝。B 更细，但现在没有第二类执行方，新增密钥类型会带来签发、轮换和存储的额外实现；当 Cloud 侧执行方或第三方引擎出现时再评估。

拒绝规则：

| 条件 | 响应 | 副作用 |
| --- | --- | --- |
| 无凭据、凭据过期/撤销/旧代、节点停用 | 401 `edge_unauthorized` | 无 |
| User 会话或其他非 Edge 凭据 | 401 `edge_unauthorized` | 无 |
| 任务不存在，或不在凭据绑定的 Tenant/Site 内 | 404（隐藏存在性） | 无 |
| 任务在范围内但分派给其他节点 | 403 `executor_mismatch` | 无 |

### D3 绑定、版本与重放

提交必须携带：`analysis_task_id`、`analysis_run_id`、`attempt`、`input_id`、`input_revision`、`analysis_profile`、`result_digest`（规范化结果 SHA-256）及完整 `AnalysisResult`（含 `VersionManifest`）。Cloud 以自己的分派记录为准逐项比对，请求里的值只是声明。

| 条件 | 响应 | 副作用 |
| --- | --- | --- |
| 运行不是该任务当前的最新运行，或运行已非 `running` | 409 `stale_run` | 无 |
| `input_revision` 或 Profile 与分派时固定值不一致 | 409 `input_revision_mismatch` / `profile_mismatch` | 无 |
| 同一运行、同一 `result_digest` 重放 | 200，返回原收据 | 无新写入 |
| 同一运行、不同 `result_digest` | 409 `result_conflict` | 原结果不变 |
| 任务已 `cancelled` / `failed` | 409 `invalid_state_transition` | 不写结果 |
| 结果 Schema 不合法或缺 `VersionManifest` | 422 `validation_failed` | 无 |

判定顺序（Verify B01，负责人 2026-12-10 选择“先查已接纳记录”）：凭据 → 范围 → 分派节点 → Schema/Mock/来源 → 输入 revision 与 Profile 绑定 → 该运行已接纳记录（同摘要 200 原收据，异摘要 409 `result_conflict`）→ 任务终态 → 过期运行 → 接纳。命中第一条即返回。Edge 可用原摘要重投已接纳的运行，在凭据、分派与绑定校验均通过的前提下取回原收据。具体判定以 AnalysisGateway v1 契约“结果接纳”节的九步表为准。

成功接纳时，同一事务内写入结果、把运行与任务推进到 `succeeded`、记录收据与审计。结果一旦接纳不可修改；重新分析只能新建任务（沿用 v1 重跑规则）。

### D4 接纳不等于发布

接纳后结果状态为 `pending_review`。发布（`published`）由教练复核等独立授权完成，不在本入口内。入口不授予读权限、不生成公开链接、不创建派生媒体。

### D5 Mock 结果（Q4）

建议 A。`provenance.kind = mock` 或 Profile 为 `mock.synthetic` 时，只有 Cloud 显式开启测试配置才接纳，并以 Mock 标识保存，任何时候不能进入 `published`。生产配置下返回 422 `mock_result_rejected`。这样 Cloud 侧链路可以用 Mock 端到端测试，又不会把 Mock 混进真实数据。

### D6 个人来源

`source.kind = personal_upload` 的结果在 v1 不经此入口上行，返回 422 `source_not_ingestible`。个人工作台结果留在本地，待 AG-M02 / PU-5 定稿后另议。

### D7 传输

`submit_result` 是传输无关的逻辑操作。HTTP 路径、是否走同步事件流由 AG-M05 / AG-M06 决定，但必须满足本规格。TLS 上的 Bearer 与同步 v1 一致；mTLS 或请求签名列入生产前复审，不在本 Change 内。

### D8 交付形态（Q3）

建议 A：

| 产物 | 路径（Apply 时创建或修改） |
| --- | --- |
| 契约章节 | `docs/contracts/analysis-gateway-v1.md`“结果接纳”节 |
| Schema | `docs/contracts/analysis-gateway/v1/result-submission.schema.json`、`result-receipt.schema.json` |
| 错误码 | `profiles.json` 的 `error_codes` 追加 `edge_unauthorized`、`executor_mismatch`、`stale_run`、`input_revision_mismatch`、`profile_mismatch`、`result_conflict`、`mock_result_rejected`、`source_not_ingestible` |
| 样例 | `examples/valid/`、`examples/invalid/` 对应文件 |
| ADR | `docs/decisions/0006-analysis-result-ingest-identity.md`（待批准） |
| 测试 | 一致性测试；Cloud 无结果写入路由守卫测试（带 `MOCK(AG-M05)`） |
| 登记表 | AG-M07 `replaced`；AG-M05 退出条件追加“满足 `analysis-result-ingest` 规格” |

B 需要 Cloud AnalysisTask 表和迁移，等于提前做 AG-M05，且与分派、同步设计耦合，不宜塞进安全约束卡。

## Risks / Trade-offs

- 复用节点凭据意味着节点被攻破即可为其被分派的任务伪造结果；分派绑定把影响限定在该节点自己的任务，且结果需复核才发布。
- 只有 Schema 和守卫测试，真正的鉴权要到 AG-M05 才落地；守卫测试保证在此之前 Cloud 不会悄悄出现未受约束的结果写入路由。
- 新增错误码只做追加，不破坏 v1 消费者。

## Migration / Rollback

纯新增文档、Schema 与测试，无数据迁移。回滚即撤销本 Change 的提交，并把 AG-M07 恢复为 `open`。
