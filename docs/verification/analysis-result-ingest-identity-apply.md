# 分析结果接纳身份 Apply 验证报告

Apply 基于 `claude/project-thread-j4m642` 的 `db6c77924886f8c18e17de09ccf51f000eb50adf`，按已授权的 Q1–Q4 方案实施。[负责人选择](../../openspec/changes/define-analysis-result-ingest-identity/design.md#decision-signoff) · [实施任务](../../openspec/changes/define-analysis-result-ingest-identity/tasks.md)

## 交付

- 结果提交引用既有 `AnalysisResult` Schema。提交和收据拒绝未知字段，摘要固定为 64 位小写十六进制，v1 收据状态固定为 `pending_review`。同一 Mock 运行的两个有效样例和六个反例均登记到 AG-M01。
- 错误码在 `profiles.json` 尾部追加八项。AG-M07 标为 `replaced`。AG-M05 的退出条件要求未来 Cloud 实施满足结果接纳规格，并以鉴权矩阵测试替换当前路由守卫。
- 已批准的 ADR 0005 保留历史原文。Mock 扫描只将该文件中的 AG-M07 标记视为历史记录，活动契约中的原标记已移除。
- Cloud 守卫检查真实 FastAPI 路由表。当前阶段验证的是契约、占位登记与写入路由限制。鉴权、持久化与传输绑定分别由 AG-M05 和 AG-M06 实现。[结果接纳契约](../contracts/analysis-gateway-v1.md#结果接纳) · [ADR 0006](../decisions/0006-analysis-result-ingest-identity.md)

## 命令与实际结果

| 命令 | 输出摘要 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-result-ingest-identity --strict` | `Change 'define-analysis-result-ingest-identity' is valid`。1 个 Change 通过，0 个跳过 |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | `Totals: 8 passed, 0 failed (8 items)`。0 个跳过 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py services/cloud/tests/test_analysis_result_ingest_guard.py -q` | `157 passed, 1 warning in 0.37s`。0 个跳过 |
| `python -m pytest` | `367 passed, 92 skipped, 203 warnings in 30.87s` |
| `git diff --check` 与 `git diff --cached --check` | 无输出，退出码 0 |

- 在改动前以当时远程 `main` 的 `47c2e9f394e25d7da0044279b9e968b310eb2073` 构造 FastAPI 应用。输出为 `main 47c2e9f: 61 routes, 0 prohibited routes`，断言通过。
- 原克隆中有 iCloud 占位文件。Pytest 使用从同一 Git HEAD 检出的隔离副本，复制本次待提交的测试及契约改动，Python 3.13.13 与依赖锁文件一致。定向复跑通过 `PYTEST_ADDOPTS='-o addopts='` 显示完整计数。全量首跑的安装验证因测试环境缺少可编辑安装而失败（1 失败、366 通过、92 跳过）。执行 `uv pip install --no-deps -e .` 后按原命令重跑通过。
- 全量使用根 pytest 的默认 SQLite 配置。92 项跳过来自现有的 PostgreSQL 专用用例和隔离 RustFS 用例。警告来自 Starlette 的 AnyIO 接口与 SQLAlchemy 的 SQLite datetime 适配器。
- 新增仓库相对链接与目标锚点已校验。GitHub 返回 PR #14 的评审请求已包含 Mike（`Tr-Div`），PR 为 Draft。[GitHub PR #14](https://github.com/TuIanL/zhiyong-swim-platform/pull/14)

## 待负责人决定

1. **运行状态与重放的判定顺序。** 首次接纳会将运行推进为 `succeeded`。规格同时要求非 `running` 返回 `stale_run`、已接纳的同摘要重放返回原收据，以及同运行异摘要返回 `result_conflict`。AG-M05 需要明确同一已接纳运行落入多条规则时的优先级，以及终态拒绝与过期运行同时成立时的错误选择。
2. **跨端摘要计算。** 规格尚未约定 JSON 规范化的精确字节规则，也未定义摘要与请求结果不一致时的响应。样例采用排序键、紧凑分隔符的 UTF-8 JSON 生成可复算摘要。该样例约定供本轮测试使用。AG-M05 / AG-M06 仍需定稿跨端计算与 Cloud 核验规则。
3. **未细化的错误映射。** 规格要求核对 `input_id`、`attempt` 和版本绑定，但未为这些字段的冲突单独指定错误码。新增八项仅登记于 `profiles.json`，现有通用错误 Schema 仍只接受既有枚举。AG-M05 定义 HTTP 绑定时需明确这些冲突与新错误码的响应信封。

## 第一轮 Verify 修复

修复基线为 `906ba1f20e8d7b4c08e127c9f621fb69da3bf64f`。按负责人批准的 Q5–Q7 实施第 7 节，处理 [第一轮独立复审](../../openspec/changes/define-analysis-result-ingest-identity/verification.md) 的 B01、B02、W01、W02、W03、S01。

### 改动

- **B01** · 结果接纳矩阵按九步排列。已接纳记录先于终态与过期运行判断。Mock 夹具校验成功任务、运行、提交和版本化收据的对应关系。AG-M05 的鉴权矩阵须覆盖成功后同摘要、成功后异摘要及终态与过期重叠。
- **B02** · 独立收据要求 `contract: "analysis-gateway"` 与整数 `contract_version: 1`。更新有效收据与已发布状态反例。新增缺少版本的反例并登记到 AG-M01。单独复算确认两个收据反例各仅触发声明的一条 Schema 错误。另有内存用例检查缺少契约名。
- **W01** · 守卫递归处理挂载子应用，以完整路径检查叶子路由。两组进程内用例通过 APIRouter 注册写路由，分别覆盖子路由与挂载前缀包含关键词。
- **W02** · ADR 0005 的两个 AG-M07 机器标记改为历史引用，测试移除特例。活动文件扫描通过。
- **W03** · 结果接纳章节明确八个新码的逻辑层含义。AG-M05 退出条件包括传输错误信封及兼容策略、`input_id`、`attempt` 与版本清单不匹配的错误映射、404 隐藏行为。通用错误 Schema 继续使用现有枚举。
- **S01** · AG-M05 退出条件包括规范化摘要字节、Cloud 重算、摘要不符的响应与跨端测试向量。AG-M06 验收引用同一规则和向量。

### 重跑命令与实际结果

Pytest 在 `git archive 906ba1f` 加本轮改动的隔离副本运行。使用 Python 3.13.13，按锁文件安装依赖，随后以可编辑模式安装同一副本。定向测试使用 `PYTEST_ADDOPTS='-o addopts= -p no:cacheprovider'` 显示计数。全量使用 `PYTEST_ADDOPTS='-p no:cacheprovider -rs'` 显示跳过原因。

| 命令 | 实际输出摘要 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-result-ingest-identity --strict` | `Change 'define-analysis-result-ingest-identity' is valid`，1 个 Change 通过，0 跳过 |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | `Totals: 8 passed, 0 failed (8 items)`，0 跳过 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py services/cloud/tests/test_analysis_result_ingest_guard.py -q` | `161 passed, 1 warning in 0.61s`，0 跳过 |
| `python -m pytest` | `371 passed, 92 skipped, 203 warnings in 36.40s`。跳过 76 个 PostgreSQL 和 16 个隔离 RustFS 用例 |
| `git diff --check` 与 `git diff --cached --check` | 无输出，退出码 0 |

改动处的仓库相对链接通过核对。复核时 GitHub 显示 PR #14 仍为 Draft，现有评审请求包含 `Tr-Div`。[PR #14](https://github.com/TuIanL/zhiyong-swim-platform/pull/14)

### 待负责人决定

- 修订后的规格已明确跨步骤的先后次序。第 ④ 步中 Schema、Mock 配置、来源限制同时不符时分别对应不同的 422 逻辑码，第 ⑤ 步中 revision 与 Profile 同时不符时也有两个逻辑码。步骤内部的错误选择仍需由 AG-M05 绑定规格明确。
- 第 ⑤ 步明列 revision 与 Profile。其余绑定字段的错误映射及判定顺序，包括 `input_id`、`attempt` 和版本清单，与摘要规范化和传输错误信封一起纳入 AG-M05 退出验收。AG-M06 复用同一摘要规则和测试向量。

## 归档

目标分支快进至第二轮复审提交 `6809469d1140e74eb8d58706d6ea2569e95faca5` 后，执行 `git merge --no-edit origin/main`。合并无冲突，合并提交为 `d7500ca56e45b47b76ef6285b1ace5d9a795e66b`，合入的 main 为 `bae4080f96d2a034445a344e3099b41732318157`。

归档前已将 R2-S01、R2-S02 写入 AG-M05 验收，并在设计中按 R2-S03 明确重投前置条件。执行 `OPENSPEC_TELEMETRY=0 openspec archive define-analysis-result-ingest-identity --yes`，CLI 报告 `Task status: ✓ Complete`、`Totals: + 7, ~ 0, - 0, → 0` 和 `Specs updated successfully.`，实际归档目录前缀为 `2026-12-10`。主规格包含 7 条需求和 22 个场景。[归档摘要](../../openspec/changes/archive/2026-12-10-define-analysis-result-ingest-identity/archive-summary.md) · [结果接纳主规格](../../openspec/specs/analysis-result-ingest/spec.md)

归档后为主规格补写用途，需求和场景正文逐条与归档规格一致。活动契约与架构文档、ADR 0006 改用当前主规格或归档决策链接。两轮 Verify 的文件内容与移动前逐字节一致。

### 归档后重跑

Pytest 使用归档暂存树 `1458223114e018c08409ecc49f287025b4f6b899` 导出的隔离副本。使用 Python 3.13.13，按锁文件安装依赖并以可编辑模式安装 Cloud 包。设置 `PYTEST_ADDOPTS='-p no:cacheprovider -rs'` 显示跳过项。

| 命令 | 实际结果 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | `Totals: 9 passed, 0 failed (9 items)`，0 跳过 |
| `OPENSPEC_TELEMETRY=0 openspec validate --all --strict` | `Totals: 10 passed, 0 failed (10 items)`，0 跳过 |
| `python -m pytest` | `371 passed, 92 skipped, 203 warnings in 32.39s`，0 失败。跳过 76 个 PostgreSQL 用例和 16 个隔离 RustFS 用例 |
| `git diff --check` 与 `git diff --cached --check` | 均无输出，退出码 0 |
