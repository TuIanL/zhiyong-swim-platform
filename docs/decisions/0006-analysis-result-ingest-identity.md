# ADR 0006｜分析结果接纳的服务身份

状态 **已批准**（负责人 TuIan，2026-12-11，项目对话决策卡）

Cloud 持有任务分派、结果接纳、发布版本及读取授权的权威。场馆执行节点持有运行事实。负责人已批准 [设计中的 Q1–Q4 均为 A](../../openspec/changes/archive/2026-12-10-define-analysis-result-ingest-identity/design.md#decision-signoff)。本 ADR 记录已选方案，行为以 [结果接纳规格](../../openspec/specs/analysis-result-ingest/spec.md) 为准。

| 决策 | 已选方案 |
| --- | --- |
| D1 / Q1=A | 唯一入口为分派执行方提交候选结果的 `submit_result`。禁止匿名提交、通用回调和 Webhook。 |
| D2 / Q2=A | 复用 `EdgeCredential`，检查有效期、撤销、凭据代次和节点状态。凭据绑定的 Tenant、Site、EdgeNode 须与 Cloud 分派记录一致。匿名、User 会话和失效凭据返回 401，越域或不存在的任务返回 404，同域其他节点返回 403。 |
| D3 | 提交绑定任务、运行及尝试次数、输入 ID 与 revision、Profile 和版本清单。以规范化结果摘要识别重放，返回原收据。首次接纳原子写入结果和收据、记录审计并推进任务与运行状态。同一运行的异内容提交返回 409，重新分析创建新任务。 |
| D4 | 接纳生成 `pending_review` 候选结果。独立授权的教练复核等操作控制发布，保持既有读权限。 |
| D5 / Q4=A | Mock 结果只在显式测试配置下接纳，保存 Mock 标识并永久禁止发布。 |
| D6 | 个人上传来源在 v1 保留本地结果，上行归属待 AG-M02 / PU-5 决策。 |
| D7 | 逻辑操作独立于传输。沿用 TLS 上的节点 Bearer 凭据，HTTP 绑定与同步扩展分别由 AG-M05、AG-M06 定义。 |
| D8 / Q3=A | Apply 交付契约、两份 Schema、样例、错误码登记与一致性测试。AG-M07 标记为已替换，AG-M05 实现 Cloud 结果写入时以鉴权矩阵测试替换本次路由守卫。 |

## 未决事项

- 生产上线前复审 mTLS 或请求签名的必要性。
- Cloud 侧执行方的服务身份、分派约束及写入机制另立 Change。
- 个人上传来源的归属与结果上行经 AG-M02 / PU-5 定稿。

[AnalysisGateway v1 结果接纳](../contracts/analysis-gateway-v1.md#结果接纳) · [云边同步 v1 权威表](../architecture/cloud-edge-sync-v1.md#authority)
