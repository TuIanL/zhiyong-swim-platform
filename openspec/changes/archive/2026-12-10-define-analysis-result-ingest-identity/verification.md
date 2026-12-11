# 分析结果接纳身份约束 Verify

## 结论

**不通过。** 有 2 项阻断、3 项应修和 1 项建议。首次接纳后的重放规则给同一请求指定了相斥的响应，独立收据的 Schema 也与 v1 顶层版本规则冲突。两项均需在本 Change 的契约定稿前由负责人确认并修订。

复审基线为 `db6c77924886f8c18e17de09ccf51f000eb50adf`，对象为 Apply 提交 `14d464dc2b85875eabcccde047fa9abb7b3de7da`。抓取后本地分支与远程一致。逐项核对规划材料、完整提交差异和仓库现行主规格，并重新运行测试。GitHub 核实 PR #14 为 Draft、已请求 `Tr-Div` 评审。[Apply 报告](../../../docs/verification/analysis-result-ingest-identity-apply.md) · [PR #14](https://github.com/TuIanL/zhiyong-swim-platform/pull/14)

| 维度 | 复审结果 |
| --- | --- |
| 完整性 | OpenSpec 和任务表均为 16/16 勾选。2.2、4.2、4.3 的交付物存在，但分别有版本规则、路由守卫、历史标记例外问题。其余条目的产物和校验证据已核对。 |
| 正确性 | 6 条新增 Requirement、18 个 Scenario 均已对照。当前运行级检查限于路由守卫。身份拒绝、分派校验、原子接纳、发布限制和传输绑定属于后续实现，运行级用例不适用于本轮。 |
| 一致性 | Q1–Q4 均为 A，范围符合授权。沿用 Draft 2020-12 与现有内容样例、登记和测试机制。发现两处契约矛盾，以及通用错误信封和既有 Mock 规则的衔接问题。 |

## Requirement 与 Scenario 核对

| Requirement | Scenario 与本轮证据 |
| --- | --- |
| 结果只能经执行方上行入口进入 Cloud | **匿名提交、用户会话提交**均有 401 `edge_unauthorized` 和无写入约定。**实现前无写入路由**已检查真实 Cloud 应用，61 个顶层路由未触发守卫。顶层 POST、PUT、PATCH 反例均触发，挂载子应用用例见 W01。 |
| 场馆执行方以分派节点身份提交 | **凭据失效、越域任务、同场馆其他节点**分别有 401、404、403 的拒绝约定。契约列出凭据代次、撤销、到期、节点状态及 Tenant/Site/EdgeNode 分派绑定。 |
| 提交绑定运行、输入版本与 Profile | **过期运行、输入版本不符、Profile 不符**均列出拒绝码。**结果不合法**通过嵌套 `result.schema.json` 验证，缺清单或非法嵌套值被拒绝。结构 Schema 无法确认分派归属或字段之间的语义一致性，由 Cloud 实施核验。 |
| 结果提交幂等且接纳后不可覆盖 | **相同内容重放、同一运行不同内容、终态任务、原子接纳**均有文档约定。有效样例将任务、运行、尝试次数、提交摘要和收据关联起来，无法给出同一已接纳运行的唯一重放结果，见 B01。 |
| 接纳的结果只是待复核候选 | **接纳后读取权限不变**的状态部分由收据的 `pending_review` 常量与 `published` 反例验证。既有读授权保持、独立复核、禁止公开链接和派生媒体均已写入契约。 |
| Mock 结果与个人来源受限 | **生产配置拒绝 Mock、测试配置下的 Mock 不可发布、个人来源上行**均有文档约定。提交和收据的合成样例保留 Mock 来源。环境控制、不可发布和个人来源校验须由实际接纳和发布流程验证。 |

## 范围、任务与登记

- 完整差异共 20 个文件，全部在 Apply 授权清单内。Cloud 源码、迁移、OpenAPI 快照、Edge Runtime、前端、部署、CI、主规格、根依赖和锁文件，以及本 Change 的 proposal、design、spec 均无改动。
- 2.1–2.4、3.1–3.2、4.1 的对应产物均存在。提交明确引用现有结果 Schema。两份 Schema 拒绝未知字段，摘要限制为 64 位小写十六进制，收据只接受 `pending_review`。新增错误码正好八项，原列表顺序和值均保留。有效样例与六个单因素反例按预期校验，样例摘要可复算。2.2 的版本规则偏差见 B02。
- AG-M07 为 `replaced`，跟进 URL 指向指定 P0 卡。活动契约已清理旧标记。剩余精确匹配限于 ADR 0005 与 OpenSpec 规划材料，ADR 例外见 W02。八个合成样例均已加入 AG-M01 的 `example_files`。AG-M05 仍为 `open`，退出条件追加本规格及以鉴权矩阵替换守卫的要求，守卫文件首行有对应 AG-M05 标记。
- 5.1–5.3 的契约章节、ADR 和权威表链接均可定位。ADR 0006 为“待批准”，覆盖 D1–D8、Q1–Q4 和三项未决事项。新增业务文档为简体中文，签批日期与设计记录一致。云边权威表仅在“分析执行”行末追加链接。新增 16 个仓库相对链接及其中 6 个锚点均可解析，3 个外部链接通过格式检查。
- 6.1–6.3 的严格校验、两轮 pytest、差异和评审请求已重查。默认全量测试的跳过项及独立探测结果见下。

## 问题清单

### 阻断

- **B01 · 首次成功后，重放判断与运行状态判断冲突。** 位置 `specs/analysis-result-ingest/spec.md:39–41、59–73` 和 `docs/contracts/analysis-gateway-v1.md:100–108`。首次成功将运行置为 `succeeded`。随后同节点同运行同摘要的请求同时满足 409 `stale_run` 和 200 原收据的条件，异摘要又同时满足两个不同的 409 错误码。终态任务与过期运行的规则也可重叠。建议由负责人明确互斥条件和判定顺序。在鉴权和绑定校验后，先对已接纳记录判同摘要重放或异摘要冲突，为首次接纳单列终态和运行状态顺序。补充成功后重放、异摘要和终态重叠场景。
- **B02 · 独立收据的版本字段与 v1 顶层规则互斥。** 位置 `openspec/specs/analysis-gateway-contract/spec.md:9–19`、`docs/contracts/analysis-gateway-v1.md:108、131`、`docs/contracts/analysis-gateway/v1/result-receipt.schema.json:33–42` 和 `tasks.md:18`。现行主规格要求每个顶层文档携带 `contract` 和整数 `contract_version`。本 Change 将收据作为独立 Schema 与样例交付，补入这两个字段会触发 `additionalProperties`。建议明确收据的契约层级。独立收据应在负责人确认后同步任务、Schema、样例和版本用例。若收据仅是内层 DTO，应明确外层版本信封和绑定方式，并使文档与示例反映这一边界。

### 应修

- **W01 · 路由守卫未检查挂载子应用。** 位置 `services/cloud/tests/test_analysis_result_ingest_guard.py:10–15` 和 `specs/analysis-result-ingest/spec.md:15–17`。内存反例通过挂载子应用注册两种路径，路径关键词分别位于子路由和挂载前缀。本地 TestClient 的 POST 均返回 200，现有守卫均通过。原因是外层 `Mount` 没有叶子路由的方法，守卫只遍历 `app.routes` 一层。建议递归检查挂载路由及拼接后的完整路径，或由负责人给出可执行约束禁止该类挂载。补带挂载的负向用例。实际 Apply 应用未发现这类结果写路由。
- **W02 · ADR 0005 硬编码豁免越出既有 Mock 规则。** 位置 `services/cloud/tests/test_analysis_gateway_contract.py:565–574`、`docs/decisions/0005-analysis-gateway-contract.md:18、23` 和 `openspec/specs/analysis-gateway-contract/spec.md:169–175`。保留签批历史有依据，且豁免确实只匹配该文件与 AG-M07。现行规格明确允许 OpenSpec 历史、登记说明和登记测试路径，未包含普通 ADR。该例外使规则要求失败的情况通过，4.3 的测试通过不足以证明主规格合规。建议按授权将 ADR 的两个机器标记改为保留历史语义的普通 AG-M07 引用，并移除特殊分支。若负责人决定允许签批 ADR 保留机器标记，应先在契约与登记规则中明示批准条件，再调整门禁并补负向测试。
- **W03 · 接纳拒绝码与现有独立错误格式的关系未写清。** 位置 `docs/contracts/analysis-gateway-v1.md:87–120`、`docs/contracts/analysis-gateway/v1/common.schema.json:115、301` 和 `docs/contracts/analysis-gateway/v1/profiles.json:39–47`。契约规定独立错误文档使用通用 Schema，接纳矩阵却引用该 Schema 不接受的八个新码。独立校验确认八个均被拒绝。建议当前 Change 在“结果接纳”节写清这些码是逻辑拒绝结果，传输错误信封仍由绑定 Change 定义。将信封 Schema、`input_id`、`attempt`、清单绑定失败的映射与 404 隐藏行为列入 AG-M05 退出验收，明确共享 Schema 的兼容策略。

### 建议

- **S01 · 按共享测试向量定稿摘要语义。** 位置 `specs/analysis-result-ingest/spec.md:55–61` 和 `services/cloud/tests/test_analysis_gateway_contract.py:223–225`。当前样例字节可复算，结构 Schema 只检查格式。跨端序列化差异仍可能使同一结果算出不同摘要。建议将规范化字节、Cloud 重算校验和摘要不符响应登记到 AG-M05 的实施验收。AG-M06 的同步扩展应引用同一规则和测试向量，包括键顺序、数值表示、非 ASCII 文本与重复键处理。

## Apply 报告三项待定的判断

| 待定项 | 判断与登记位置 |
| --- | --- |
| 1. 运行状态与重放顺序 | **本 Change 现在修。** B01 涉及规范承诺的可实现性。由负责人定稿规格、设计决策与契约矩阵，再把优先级场景纳入 AG-M05 鉴权和状态测试。 |
| 2. 跨端摘要计算 | **合理留给 AG-M05 / AG-M06。** 本轮只交付格式与样例。先在 AG-M05 退出条件登记摘要规则、Cloud 重算、失败码和兼容向量，再在 AG-M06 同步扩展及验收中引用同一向量。生产绑定需在这些约定落实后启用。 |
| 3. 未细化的错误映射 | **本 Change 说明逻辑码与现有错误格式的边界，具体映射留给 AG-M05。** W03 的文档歧义现在消除。AG-M05 的 HTTP 绑定规格及退出条件登记错误信封、兼容性、分派和版本字段冲突的映射，并写入鉴权及响应 Schema 测试。 |

## 实际执行与结果

Pytest 基于 `git archive 14d464d` 导出的独立临时快照运行，树标识为 `e1fa47e27bd5e1b5b0fc19b4a41a6397f7a06bad`。使用 Python 3.13.13，从锁文件安装依赖，再以可编辑方式安装同一快照。路由反例仅注册在进程内的 FastAPI 应用中。

| 实际命令 | 输出 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-result-ingest-identity --strict` | `Change 'define-analysis-result-ingest-identity' is valid`，退出码 0 |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | `Totals: 8 passed, 0 failed (8 items)`，退出码 0 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py services/cloud/tests/test_analysis_result_ingest_guard.py -q` | `157 passed, 1 warning in 0.57s`，0 跳过。环境额外设 `PYTEST_ADDOPTS='-o addopts= -p no:cacheprovider'` 以显示计数。 |
| `python -m pytest` | `367 passed, 92 skipped, 203 warnings in 33.99s`，0 失败。环境额外设 `PYTEST_ADDOPTS='-p no:cacheprovider -rs'`。跳过 76 个 PostgreSQL、16 个隔离 RustFS 用例。 |
| `git diff --check` 与 `git diff --check db6c779..14d464d` | 均无输出，退出码 0 |

独立结构检查验证 2 个有效样例、6 个提交内反例及 75 个新增内存反例。另确认收据拒绝所加版本字段，独立错误 Schema 拒绝 8 个新增登记码。结构可接受类型正确但语义不一致的绑定值或摘要，实际 Cloud 校验留待 AG-M05。路由检查中 3 个顶层写入反例触发断言，2 个对照路由通过，2 个挂载反例漏检。Mock 检查重现了 ADR 0005 的定点豁免，并确认其他位置或 ID 仍会触发残留断言。
