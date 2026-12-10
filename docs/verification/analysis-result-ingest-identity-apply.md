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
