# Explore｜统一分析引擎契约（AnalysisGateway）

## 结论摘要

- 仓库中尚无任何分析实体或接口：Cloud 没有 AnalysisTask / AnalysisResult / Report 模型、迁移或路由；Edge Runtime 只有确定性 `Worker` 协议；Personal Workbench 只有 README。
- 已有三处文档把“统一分析契约”列为前置依赖：[Monorepo 工程组织](../../../../docs/engineering/monorepo.md)（Venue Capture 与 Personal Upload 经统一分析任务、结果和报告接口交互）、[云边同步 v1 权威表](../../../../docs/architecture/cloud-edge-sync-v1.md#authority)（分析执行与报告结果“另议”）、[领域模型](../../../../docs/architecture/cloud-domain-model.md)（AnalysisTask 等“待流水线提案”）。
- 下游消费者已排队：Mike 的 ES-05（本地任务运行时与 Worker 生命周期，使用 MockAnalysisWorker）以及 ES-09 的 PU-2（Personal Source Adapter、MockAnalysisGateway、AnalysisTask 创建与状态映射）和 PU-3（结果、历史、重新分析与版本对比）。它们只需要**版本化的数据形状与语义**即可用 Mock 独立开发，不需要 Cloud 实现。
- 首版业务范围（泳姿、机位、指标、诊断规则）尚未冻结。契约因此只固定“骨架”（输入快照、任务生命周期、版本清单、结果信封、错误与扩展机制），把具体分析内容放进可登记的 Analysis Profile 与命名空间化的指标键中。
- 建议本 Change 采用“文档 + 机器可读 Schema + 样例 + 契约一致性测试”的交付，不触碰 Cloud 数据库、API、迁移或 Edge/Workbench 代码。

## 1. Git 与 OpenSpec 基线

- 基线 `main@2a3d1e19934afcc42902e98524c8bc51565f60a8`（PR #9 合并，M4.2 已归档）。
- 活跃 Change 为 0；主规格 7 份：`cloud-identity`、`cloud-edge-registry`、`cloud-training-session`、`cloud-media-asset`、`cloud-media-authorization`、`cloud-media-transfer`、`edge-runtime-persistence`。
- 本分支 `docs/define-analysis-gateway-contract` 只新增本 Change 目录。

## 2. 现有代码与文档中的相关事实

| 位置 | 现状 | 对本契约的含义 |
| --- | --- | --- |
| `services/cloud/src/swimplatform/models.py` | 19 张表，无分析相关表；`VideoAsset.origin ∈ {edge, manual, derived}`，状态 `pending_upload/ready/failed`，强制 Tenant/Site/Session 复合归属 | 场馆来源可直接用 Asset ID + SHA-256 引用；个人上传不能硬塞进现有 Asset（Session/Site 必填） |
| `services/edge-runtime/src/edge_runtime/adapters.py` | `Worker.step(run_id, position, stop)` + `WorkerCheckpoint`；`DeterministicWorker` | ES-05 的分析 Worker 需要一个与之配合的“任务规格 → 进度 → 结果”数据契约，检查点语义由 Edge 自有 |
| [cloud-edge-sync-v1 权威表](../../../../docs/architecture/cloud-edge-sync-v1.md#authority) | 分析执行：Cloud 分派方固定 `analysis_task_id` 与输入 ID/revision，执行方持有运行/失败/成功事实；报告结果：Cloud 持有接纳、发布版本和读权 | 本契约必须沿用这两条已批准边界，且不扩展 M4 v1 事件白名单 |
| [云边同步 v1 契约 R2/S2.2](../../../../docs/contracts/cloud-edge-sync-v1.md) | v1 事件写入分析结果或报告字段一律拒绝 | 结果上行走未来独立通道/版本，不在 M4 v1 信封中夹带 |
| Notion「06｜AI 分析引擎与报告流水线设计」（草稿） | 分析任务固定 video/session/athlete/tenant/site、input_type/ref/revision、pipeline、pose/metrics/diagnostics/report schema 与 model 版本；severity 与 confidence 分离；低置信度进入复核 | 版本清单与诊断字段直接继承；athlete 等业务字段在业务模型未定前不进核心必填 |
| Notion「Personal Upload & Analysis Workbench」（已批准） | 双入口同下游；`venue_capture` / `personal_upload` 为概念命名；禁止伪造 Tenant/Site/Session/Camera；多视频不得自动视为多机位；Mock 结果必须标记 | 来源用判别联合；个人来源归属用不透明引用并标注待审批；多媒体显式配对与同步状态；结果携带来源标记 |
| `configs/public_pose_baseline.json` | RTMO-l / COCO-17 / Body7 为已确认的公开姿态默认，未接入产品 | 只作为版本清单中 `pose_schema` 的一个可登记取值示例，不写成首版必选 |

## 3. 消费者与提供者

| 角色 | 模块 / 负责人 | 需要从契约获得 |
| --- | --- | --- |
| 契约所有者 / 未来提供者 | 统一分析引擎、Cloud（TuIan） | 单一权威 Schema、版本与兼容规则 |
| 场馆消费者 | Edge Runtime ES-05（Mike） | 任务规格、输入快照（场馆来源）、运行/进度/终态语义、结果信封、Mock 夹具 |
| 个人消费者 | Personal Workbench PU-2/PU-3（Mike） | 个人来源输入快照、任务提交/查询/取消、结果与历史/重跑语义、Mock 夹具 |
| 未来结果接纳方 | Cloud（另开 Change） | 结果信封与来源标记；服务身份另由「P0｜建立新版分析结果入口的服务身份约束」决定 |

## 4. 候选方案

| 方案 | 内容 | 评价 |
| --- | --- | --- |
| A 纯文档契约（同 M4.1，`skip_specs`） | 仅 Markdown 契约 | 两个消费者需要机器可读 Schema 才能做契约测试；不够 |
| **B 文档 + JSON Schema + 样例 + 一致性测试（推荐）** | 契约文档、`docs/contracts/analysis-gateway/v1/*.schema.json`、合法/非法样例、根级 pytest 一致性检查 | 消费者可直接用 Schema 校验 Mock；不碰 Cloud DB/API；在现有 Cloud `test` Job 中运行，不改 Ruleset |
| C 直接实现 Cloud AnalysisTask API | 表、迁移、路由 | 业务范围、个人归属、服务身份均未定，过早；也违背“先冻结契约再并行” |

## 5. 必须保持开放的问题（不在本 Change 内决定）

1. 首版泳姿、机位、指标、诊断规则与报告结构。
2. 个人上传资源的正式归属模型（个人账户/工作区）及隐私、保留、未成年人政策（PU-5）。
3. 分析在 Edge 还是 Cloud 执行的部署选择，以及 AnalysisTask 下发如何扩展云边同步（需要新版同步协议）。
4. 结果接纳的服务身份与发布流程。
5. HTTP 绑定（路由、鉴权头、分页）与 Cloud 持久化模型。

## 6. 与 ES / PU 任务的映射

| 任务 | 本契约提供 | 仍归其自身 |
| --- | --- | --- |
| ES-05 | AnalysisJobSpec、AnalysisRun 状态与错误码、AnalysisResult 信封、场馆来源输入快照样例 | 本地队列、Worker 生命周期、检查点、重启恢复、GPU 调度 |
| PU-2 | 个人来源输入快照、Gateway 逻辑操作、状态映射、Mock 一致性夹具 | 上传 API、文件校验、LocalStorageAdapter、Mock 实现 |
| PU-3 | 结果信封（指标可用性、诊断置信度、证据引用、Mock 标记）、重跑与历史语义 | 页面、可视化、版本对比交互 |
| PU-4 | 真实 Gateway 必须满足同一 Schema | 实际接入（待真实提供者存在） |
