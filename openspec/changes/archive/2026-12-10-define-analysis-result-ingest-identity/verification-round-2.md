# 分析结果接纳身份约束 · 第二轮 Verify

## 结论

**通过。** 第一轮 B01、B02、W01、W02、W03、S01 均已在本 Change 的契约、Schema、守卫和交接范围内关闭。未发现新增阻断或应修项。两项判定细节可由 AG-M05 定稿，另有一处设计文字建议收敛。

复审对象为 `f3a53c2ed12756ffd48373e61daa685686e2107a`，复审差异为 `160c816..f3a53c2`，其中 `906ba1f` 是负责人所选 Q5–Q7 的规格修订。抓取后本地与远程分支一致，PR #14 为 Draft。OpenSpec 显示 23/23 项完成，第 7 节七项均已核对。[第一轮 Verify](verification.md) · [Apply 修复记录](../../../docs/verification/analysis-result-ingest-identity-apply.md#第一轮-verify-修复) · [PR #14](https://github.com/TuIanL/zhiyong-swim-platform/pull/14)

## 第一轮问题关闭情况

| 编号 | 状态 | 本轮独立证据 |
| --- | --- | --- |
| B01 | 已关闭 | 契约矩阵与修订规格的九步一致，按编号检查并在命中返回条件后结束。第 ⑥ 步先处理已接纳记录，第 ⑦ 步先于第 ⑧ 步处理尚未接纳的终态任务。成功后同摘要返回原收据，异摘要返回 `result_conflict`，终态与过期重叠返回 `invalid_state_transition`。三项均写入 AG-M05 鉴权矩阵退出条件。合成夹具校验成功任务、运行与收据关联，运行级判定由 AG-M05 实现和测试。 |
| B02 | 已关闭 | 收据 Schema 必填 `contract: "analysis-gateway"` 和整数 `contract_version: 1`，符合顶层文档规则。有效样例通过，缺版本与已发布状态反例各只触发声明的一个错误。额外构造的 8 个反例均被拒绝，包括缺契约名、错误版本、布尔或字符串版本与未知字段。缺版本反例已登记在 AG-M01 的 `example_files`。 |
| W01 | 已关闭 | 守卫递归检查 `Mount.routes`，拼接挂载、APIRouter 与叶子路径，检查 POST、PUT、PATCH。两个用例从进程内挂载两层子应用，分别把关键词放在叶子路径与挂载前缀。移除临时副本中的递归语句后，两例均因未发现预期路由而失败，恢复后两例均通过。 |
| W02 | 已关闭 | ADR 0005 逐字节对照基线只替换两处标记，签批和正文其余内容一致。一致性测试已删除特例，在临时夹具向 ADR 0005 所在路径恢复 AG-M07 机器标记会触发残留断言。全仓跟踪文件扫描显示实际匹配只在本 Change 的 proposal、design 和 tasks 中。 |
| W03 | 已关闭 | 契约把新增八码定义为接纳逻辑拒绝结果，传输错误信封由 AG-M05 定义，通用 Schema 和登记码保持与修复基线一致。AG-M05 退出条件已明确错误信封、兼容策略、`input_id` / `attempt` / 版本清单绑定错误映射和 404 隐藏行为。 |
| S01 | 已关闭（跟进已登记） | AG-M05 退出条件覆盖规范化字节规则、Cloud 重算、摘要不符的响应及跨端测试向量。AG-M06 退出条件指向同一规范化规则与测试向量。 |

范围核对以 `906ba1f..f3a53c2` 为实现差异。12 个文件均在第 7 节授权范围。第一轮 `verification.md` 在完整复审区间中相同。Cloud 源码和迁移、OpenAPI、Edge Runtime、前端、部署、CI、根依赖及主规格不在实现差异中。规格与设计变化全部来自前置的 `906ba1f`。

## 修复报告的两项待定事项

| 待定事项 | 复核判断与登记 |
| --- | --- |
| 第 ④、⑤ 步内同时命中多种拒绝 | 可交由 AG-M05。跨步骤的安全判定与三项重叠场景已确定，同一步内均须拒绝。具体错误码优先级已记录于 Apply 报告第 62 行，AG-M05 退出条件只概括错误信封与兼容策略，尚未逐项列出同一步内的多错优先级测试。建议见 R2-S01。 |
| 其余绑定字段的报错与判定位置 | 可交由 AG-M05。规格已要求以分派记录校验绑定，同摘要取回原收据以绑定一致为前提。AG-M05 退出条件已明确 `input_id`、`attempt` 和版本清单错误映射，也登记了摘要校验及传输信封。具体检查位置与重放前置条件还需落为验收场景。建议见 R2-S02。 |

## 新问题清单

### 阻断

无。

### 应修

无。

### 建议

- **R2-S01 · 将同一步内的错误优先级纳入验收。** 位置 `docs/verification/analysis-result-ingest-identity-apply.md:62`、`docs/contracts/analysis-gateway/v1/placeholders.json:135`。当前报告已记载待定项。无明确优先级时，多错请求可能得到不同逻辑码。建议在 AG-M05 绑定规格和退出测试中列出第 ④ 步多错与第 ⑤ 步双不符场景，明确各自的唯一响应。
- **R2-S02 · 为重放前的绑定失败增加验收场景。** 位置 `specs/analysis-result-ingest/spec.md:37、59–61、77`、`docs/contracts/analysis-gateway/v1/placeholders.json:135`。现有登记包含字段错误映射。实现仍需决定检查位置，确保已接纳记录的存在不会跳过绑定校验。建议在 AG-M05 加入已接纳运行携带原摘要但 `input_id`、`attempt` 或版本清单不符的场景，断言拒绝且无新增写入。
- **R2-S03 · 限定设计中取回原收据的表述。** 位置 `design.md:72–81`。新增顺序段落与正式规格一致，但“总能拿回原收据”单独阅读时容易忽略当前凭据仍须有效、分派与绑定仍须一致等条件。建议在后续设计引用中明确前置校验通过后才按摘要返回，并以契约的九步表为准。

## 实际命令与结果

Pytest 使用 `git archive f3a53c2` 导出的独立快照，Git 树标识为 `e6bef8a490c3e55302111ebfb187e271a46c9a8a`。使用 Python 3.13.13 从锁文件安装依赖，并可编辑安装该快照。定向与全量分别设置 `PYTEST_ADDOPTS='-o addopts= -p no:cacheprovider'` 和 `PYTEST_ADDOPTS='-p no:cacheprovider -rs'`，用于显示通过和跳过明细。

| 命令 | 本轮实际输出 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-result-ingest-identity --strict` | `Change 'define-analysis-result-ingest-identity' is valid`，退出码 0 |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | `Totals: 8 passed, 0 failed (8 items)`，退出码 0 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py services/cloud/tests/test_analysis_result_ingest_guard.py -q` | `161 passed, 1 warning in 0.57s`，0 跳过 |
| `python -m pytest` | `371 passed, 92 skipped, 203 warnings in 32.00s`，0 失败。跳过 76 项 PostgreSQL、16 项隔离 RustFS。 |
| `python -m pytest <临时守卫副本> -q -k detects_mounted` | 移除递归后 `2 failed, 1 deselected in 2.86s`，退出码 1。恢复后 `2 passed, 1 deselected in 0.81s`，退出码 0。两次核对中原守卫字节相同。 |
| `git diff --check`、`git diff --check 160c816..f3a53c2`、`git diff --check 906ba1f..f3a53c2` | 均无输出，退出码 0 |

独立检查另外核对了矩阵九步的顺序和响应、AG-M05 / AG-M06 的退出条件、收据字段约束、反例登记和 ADR 标记移除范围。临时探测均在工作树外完成。
