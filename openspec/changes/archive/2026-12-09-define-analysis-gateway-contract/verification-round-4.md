# Verify 第四轮｜define-analysis-gateway-contract

> 说明：本报告提到 Mock 标记时一律使用全角括号（如 MOCK（AG-M03）），以免被仓库的 Mock 标记扫描误判。对抗探针和变异脚本只放在审查会话的临时目录 `/tmp/verify4/`，没有写入仓库。

- 审查对象：分支 `feat/define-analysis-gateway-contract`，修复提交 `a8b411b`（fix(contracts): address AnalysisGateway consumer review）
- 基线：第三轮 Verify 提交 `9199ebb`（[verification-round-3.md](verification-round-3.md)）
- 审查范围：`git diff 9199ebb..a8b411b`，共 27 个文件，+706/−25
- 审查依据：Mike 在 PR #12 中的对接方评审两项（M1 运行摘要与重试关联，M2 替换后测试夹具的标记保留）
- 审查者：Claude 独立会话。实施方 OpenAI Codex 不参与本轮。本轮只新增本报告，不修改其他文件，不 push，也不改 GitHub PR 或 Notion
- 环境：Python 3.13.18；全新 venv（`/tmp/verify4/venv`），按 `requirements-dev.lock` 安装并执行 `pip install -e . --no-deps`；jsonschema 4.26.0；OpenSpec CLI `@fission-ai/openspec@latest` = 2.3.0
- 审查日期：2026-12-09

## 结论：有条件通过

- Mike 提出的两项均已在契约、Schema、样例和根 pytest 中落实，对抗探针没有发现漏拦，见下文逐项判定。
- 没有严重问题。有 1 条警告（W1）：Spec Delta 中“已替换条目仍残留标记”场景仍是原表述，与新增的 `retained_test_paths` 例外矛盾。须在 Archive 前或 Archive 同步 Spec 时修正，这是本结论的条件。
- 有 4 条建议（R1–R4），不阻塞。
- 没有回归：22 份合法样例、39 份结构反例、2 份语义反例全部登记在 AG-M01 并通过测试；全量 pytest 为 349 passed / 92 skipped；改动都在允许路径内。

## M1、M2 逐项判定

| Mike 的问题 | 修复内容 | 对抗探针 | 判定 |
| --- | --- | --- | --- |
| M1：`succeeded` 任务是否一定能拿到成功运行摘要？重试时消费者如何关联运行与事件？ | `task.schema.json` 对 `succeeded` 要求 `latest_run` 为对象且 `state = succeeded`；`failed` 带摘要时须为 `failed`。`event.schema.json` 新增 `payload`（`analysis_run_id`、`attempt ≥ 1`，`run_finished` 另需终态 `state`，不允许额外字段），且 `payload` 只能出现在运行事件上。根 pytest 新增 `validate_event_history` 的重试检查和 `validate_task_run_history` 的摘要与事件关联检查。契约文档新增“重试与运行关联”一节：重试换新 `analysis_run_id`、`attempt + 1`，旧事件保留，消费者按 `analysis_run_id` 关联、用 `get_task` 的 `latest_run` 刷新，`get_result` 只返回成功任务 `latest_run` 对应的结果。样例改为两次尝试（第一次失败，第二次成功），新增 `task--failed-before-run.json` | Schema：`succeeded` 缺摘要、摘要为 `null`、摘要状态为 `running`/`failed`/`cancelled` 均拒绝；`failed` 带 `succeeded` 摘要拒绝；`failed` 在运行前缺摘要或为 `null` 接受。运行事件缺 `payload`、缺 ID、缺 `attempt`、`attempt` 为 0/−1/字符串/布尔、ID 非 UUID、`run_started` 带 `payload.state` 或顶层 `state`、`run_finished` 缺终态或终态为 `running`、`state_changed`/`progress` 带 `payload` 均拒绝。语义：首个 `attempt = 2`、`attempt` 回退、跳号、重试复用旧 ID、重复 `run_started`、上一运行未结束即重试、`run_finished` 无对应开始、对应已结束的旧运行、ID 未知、尝试号与开始不符、重复 `run_finished` 均拒绝。任务关联：成功摘要指向旧运行 ID 或 `attempt = 1`、运行后失败却省略摘要或为 `null`、摘要终态与最后 `run_finished` 不符、混入其他任务事件均拒绝；第二次运行失败后带匹配 `failed` 摘要的失败任务接受。结果的 `VersionManifest` 与成功任务 `latest_run` 一致（已有检查） | **关闭**。成功摘要必有且为成功；失败仅在运行前可省略；重试的关联键、尝试号规则和刷新路径都写入契约并有测试。纯事件序列层面的顺序约束仍有缺口，见 R2 |
| M2：Workbench 替换真实提供者后，测试目录里的 Mock 夹具能否保留标记而不让 CI 失败？ | `placeholders.schema.json` 新增可选 `retained_test_paths`，pattern 要求仓库相对、以 `/` 结尾、含独立 `tests/` 段、无 `.`/`..` 段。`check_mock_tracking` 对 `replaced` 条目只放行登记前缀（按 `Path.is_relative_to` 逐段匹配）、`openspec/changes/` 和登记说明。AG-M03 登记 `apps/personal-workbench/tests/`，退出条件、`placeholders.md`、D11 和 mock-register 同步 | Schema 拒绝：`tests/../src/`、`tests/./`、`./…`、`../tests/`、绝对路径、无尾斜杠、`tests_old/`、`tests-backup/`、`mytests/`、`tests.py/`、反斜杠、`C:/tests/`、`//`、尾随换行、`Tests/`、空格、`~`、重复项、非数组。扫描（模拟 AG-M03 为 `replaced`）：登记目录内 `.py`/`.ts` 夹具通过；`src/`、`tests_old/`、`tests-backup/`、`src/tests/`、`tests.py` 文件、其他 app 的 `tests/`、根 `tests/`、`openspec/specs/`、契约目录其他文档均报“已替换 ID 残留”；`openspec/changes/**` 与登记说明通过；条目无该键时测试目录同样失败 | **关闭**。规则与 Mike 的需求一致，路径技巧均被 Schema 或逐段匹配挡住。Spec Delta 尚未同步，见 W1；pattern 的宽松处见 R4 |

## 新发现

### 严重

无。

### 警告

- **W1 Spec Delta 与 M2 实现矛盾。** `specs/analysis-gateway-contract/spec.md` 的场景“已替换条目仍残留标记”仍写“仓库中仍出现该 ID 的 `MOCK(...)` 标记 → 测试 MUST 失败”，没有 `retained_test_paths` 例外（OpenSpec Change 历史的例外也一直只在 D11 中）。实施方的 Apply 报告已注明“当前 Spec Delta 的残留场景仍为原表述”。Archive 会把该场景同步进主规格，届时主规格将与契约文档、D11 和测试不一致。建议在场景中加入“登记的测试目录、OpenSpec Change 历史和登记说明除外”，并重跑 strict 校验。

### 建议

- **R1 若干新规则缺回归保护。** 在副本中逐项删除新检查，下列 5 项删除后契约测试仍全部通过（139 passed）：运行事件必须带 `payload`（`then.required`）；重试不得复用 `analysis_run_id`（含重复 `run_started`）；上一运行结束后才能重试；`run_finished` 必须结束进行中的运行（重复 `run_finished`）；未开始运行的任务不能带 `latest_run`。当前行为正确（探针已确认），只是缺少反例。其余 14 项删除后都有对应测试失败，见下表。
- **R2 纯事件序列的顺序约束未检查。** `validate_event_history` 接受：`run_started` 早于任务进入 `running`；终态 `state_changed` 之后再出现 `run_started`；最后一次运行未结束任务即 `succeeded`；最后 `run_finished` 为 `failed` 而任务 `state_changed` 为 `succeeded`（或相反）。配上任务快照后，最后一项会被摘要状态检查拦下，其余不会。契约文档也未明确运行事件只在任务 `running` 期间出现、任务终态须与最后运行终态一致。建议在文档与检查中补上。
- **R3 取消任务在运行后的摘要要求不一致。** 契约只写“取消任务携带最近运行对象时，其状态须为 `cancelled`”，即运行开始后取消仍可省略摘要；而 `validate_task_run_history` 对任何已开始运行的任务都要求摘要。建议明确 `cancelled` 在运行开始后是否必须带摘要（与 `failed` 对齐较自然）。
- **R4 `retained_test_paths` 的 pattern 偏宽。** 接受 `tests/.../`、`tests/..x/` 这类合法但可疑的段名，接受空数组，也不限制前缀属于条目负责的模块（例如 AG-M03 可登记根 `tests/` 或 `services/cloud/tests/`）。目前只靠评审把关，风险低。可考虑在登记说明中写明前缀须位于条目负责模块内。

## 变异测试（回归保护）

每项在仓库副本 `/tmp/verify4/mut/` 中单独删除，跑契约测试文件：

| 删除的检查 | 结果 | 失败的用例 |
| --- | --- | --- |
| `succeeded` 要求 `latest_run` 对象 | 2 failed | `task--succeeded-with-null-latest-run`、`task--succeeded-without-latest-run` |
| `failed` 的 `latest_run.state` 约束 | 1 failed | `task--failed-with-succeeded-latest-run` |
| `payload.required`（ID、尝试号） | 2 failed | `event--run-finished-without-attempt`、`event--run-started-without-run-id` |
| `attempt.minimum` | 1 failed | `test_run_event_payload_constraints[run_started-attempt-0-minimum]` |
| `run_finished` 要求 `payload.state` | 1 failed | `event--run-finished-without-terminal-state` |
| 运行事件要求 `payload` | **0 failed** | 无（R1） |
| `attempt` 逐次加 1 | 1 failed | `event--attempt-regression` |
| 重试不得复用运行 ID | **0 failed** | 无（R1） |
| 上一运行结束后才能重试 | **0 failed** | 无（R1） |
| `run_finished` 须有对应开始 | 1 failed | `event--finish-without-start` |
| `run_finished` 须结束进行中的运行 | **0 failed** | 无（R1） |
| 结束与开始的 ID、尝试号一致 | 1 failed | `test_run_finish_must_match_start_attempt` |
| 已开始运行必须带摘要 | 1 failed | `test_failed_after_run_cannot_omit_summary` |
| 摘要与最近运行事件一致 | 3 failed | `test_task_summary_must_match_retry_events[*]` |
| 未开始运行不能带摘要 | **0 failed** | 无（R1） |
| `retained_test_paths` pattern | 4 failed | `test_retained_mock_path_requires_relative_tests_directory[*]` |
| 已替换条目一律放行 | 4 failed | 原残留反例及 `test_replaced_mock_rejects_paths_outside_registered_directory[*]` |
| 逐段匹配改为字符串前缀匹配 | 1 failed | `…outside_registered_directory[tests-backup]` |
| 忽略 `retained_test_paths` | 1 failed | `test_replaced_mock_allows_registered_test_directory` |

## 范围与 D11 核查

- 改动文件都在 `docs/contracts/`、`docs/verification/analysis-gateway-contract-apply.md`（实施方 Apply 报告，前几轮已由实施方维护）、`openspec/changes/define-analysis-gateway-contract/`（design、mock-register、tasks）和 `services/cloud/tests/test_analysis_gateway_contract.py`。没有触及 `services/cloud/src`、迁移、`openapi.json`、`services/edge-runtime/`、`apps/`、`deploy/`、`.github/`、`openspec/specs/`、`verification*.md` 或 `verification-evidence/`。
- 新增的 8 份反例、3 份合法样例和改名的 `event--09-state-changed.json` 都已登记在 AG-M01 的 `example_files`；示例目录中没有未登记文件，登记表中没有失效路径。
- 新增 ASCII 标记 4 处：契约说明 1 处（MOCK（AG-M01） 示例）和契约测试 3 处，均为已登记的 AG-M01。仓库中出现的 ID 为 AG-M01 至 AG-M09，全部登记且为 `open`。
- `git diff --check 9199ebb..HEAD` 无输出。

## 复跑命令与结果

| 命令 | 实际结果 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 npx --yes @fission-ai/openspec@latest validate define-analysis-gateway-contract --strict` | `Change 'define-analysis-gateway-contract' is valid`，rc=0（CLI 2.3.0） |
| `OPENSPEC_TELEMETRY=0 npx --yes @fission-ai/openspec@latest validate --specs --strict` | `Totals: 7 passed, 0 failed (7 items)`，rc=0 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py -q` | rc=0；加 `-o addopts=` 时输出 `139 passed`（第三轮为 109） |
| `python -m pytest -q`（全量，全新 venv，`-o addopts=`） | `349 passed, 92 skipped, 203 warnings in 48.47s`，rc=0。跳过项为 PostgreSQL 与隔离 RustFS 场景，与第三轮相同；新增 30 项都在契约测试中 |
| `git diff --check 9199ebb..HEAD` | 无输出，rc=0 |
| `/tmp/verify4/probe_m1.py`、`probe_m2.py` | 见“M1、M2 逐项判定” |
| `/tmp/verify4/mutate.py` | 见“变异测试” |

`pip install -e .` 生成的 git 忽略目录 `services/cloud/src/swim_platform_cloud.egg-info/` 已在审查后删除。写完本报告后重跑契约测试文件，结果不变。

## Archive 前置条件

1. 处理 W1：同步 Spec Delta 的残留场景并重跑 strict 校验。
2. Mike（`Tr-Div`）在 PR #12 确认对接方评审通过（M1、M2 是否满足其消费需求）。
3. ADR 0005 从“待批准”改为已批准。
4. Archive 时把 Spec Delta 同步到 `openspec/specs/analysis-gateway-contract/`，并修正指向 `openspec/changes/define-analysis-gateway-contract/` 的相对链接（第三轮 S4，本报告同样受影响）。
5. 建议（不阻塞）：R1–R4，以及前几轮遗留的 N3–N8、S1–S6、R1–R2，可放入后续 Change。

## 未验证项

- 提供者语义（幂等、取消竞态、事件重放、重试调度）：仍待后续实现 Change 验证。
- 修复提交的 GitHub CI check-runs：本轮按要求没有访问 GitHub。
- Notion 跟进卡：没有访问。
