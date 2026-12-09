# AnalysisGateway v1 Apply 验证记录

- Change `define-analysis-gateway-contract`，实施分支 `feat/define-analysis-gateway-contract`。
- 实施基线是 `origin/docs/define-analysis-gateway-contract` 的 `79c639051467637337c7839578c528594aecc200`，基于 `main@2a3d1e19934afcc42902e98524c8bc51565f60a8`。[Propose Draft PR](https://github.com/TuIanL/zhiyong-swim-platform/pull/11)
- 实施 head [`8b95f1b3476d1ef8836b220f4a4df3ac1649b9d6`](https://github.com/TuIanL/zhiyong-swim-platform/commit/8b95f1b3476d1ef8836b220f4a4df3ac1649b9d6) 的 [Cloud Actions #198](https://github.com/TuIanL/zhiyong-swim-platform/actions/runs/48049930567) 覆盖三项现有检查。报告提交后对应的分支 head 与 Actions Run 见 [Draft PR #12](https://github.com/TuIanL/zhiyong-swim-platform/pull/12) 的描述。

## 修改文件

| 位置 | 交付内容 |
| --- | --- |
| [契约 v1](../contracts/analysis-gateway-v1.md)、[ADR 0005](../decisions/0005-analysis-gateway-contract.md)、[Monorepo](../engineering/monorepo.md) | 契约语义、安全边界、消费者及 CI 映射、决策草案 |
| [Schema 目录](../contracts/analysis-gateway/v1/) | `common`、`input-snapshot`、`submit-request`、`task`、`event`、`result`、`profiles`、`placeholders` 的 8 份 `*.schema.json` |
| [Profile 登记表](../contracts/analysis-gateway/v1/profiles.json)、[占位登记表](../contracts/analysis-gateway/v1/placeholders.json)、[登记说明](../contracts/analysis-gateway/v1/placeholders.md) | v1 开放枚举、Profile 参数 Schema、Mock/占位关联和维护流程 |
| [合法样例](../contracts/analysis-gateway/v1/examples/valid/) | 19 份，含 3 份输入快照、1 份提交、7 份任务、7 份事件及 1 份结果 |
| [非法样例](../contracts/analysis-gateway/v1/examples/invalid/) | 17 份，含 8 份输入快照、2 份提交、6 份结果及 1 份任务，文件名注明失败原因 |
| [契约一致性测试](../../services/cloud/tests/test_analysis_gateway_contract.py)、[pyproject.toml](../../pyproject.toml)、[requirements-dev.lock](../../requirements-dev.lock) | 离线校验、语义与 Mock 门禁，固定 dev 依赖 |
| [OpenSpec 任务](../../openspec/changes/archive/2026-12-09-define-analysis-gateway-contract/tasks.md)、本报告 | Apply 任务与验证证据 |

## 实现要点

- v1 文档使用 JSON Schema 2020-12 和本地 `$ref`。核心对象封闭，来源用 `kind` 判别，媒体按 ID 和 SHA-256 引用。多媒体的 `declared` / `verified` 对齐要求每段有角色和视角标签，并附对齐证据引用。
- 结果校验区分 `available`、`unavailable`、`blocked` 的值与原因字段；测试另外核对 Profile 参数、结果及运行来源、诊断复核阈值、事件序列、终态及重跑引用。
- `placeholders.json` 承接原登记的 AG-M01–AG-M09，状态均为 `open`。配置及 JSON 样例用 `example_files` 关联。合成 Profile 的复核阈值取 0.75，供测试夹具使用。仓库扫描检查未登记标记、开放项跟进信息、替换后的残留和路径，临时目录用例逐项注入违规。原登记表状态已一致，无需调整。
- 原锁缺少 `jsonschema`。dev 依赖固定为 `jsonschema==4.26.0`，并固定其依赖及用于 date-time 校验的 `rfc3339-validator==0.1.4`。`python -m pip check` 输出 `No broken requirements found.`。契约测试沿用根 pytest 的 Cloud `test` Job，现有 `sqlite` 标记使 PostgreSQL 矩阵排除此离线模块，RustFS Job 保持专属测试入口。

## 命令与结果

本地使用 Python 3.13.13、pytest 9.0.3、OpenSpec 1.16.0。依照 Cloud CI 的安装顺序安装锁定依赖和可编辑项目。全量测试设置 `PYTEST_ADDOPTS=-ra` 以列出跳过原因。

| 命令 | 实际输出与结果 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-gateway-contract --strict` | `Change 'define-analysis-gateway-contract' is valid`。1 通过，0 跳过 |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | `Totals: 7 passed, 0 failed (7 items)`。0 跳过 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py -q` | `................................................ [100%]`，退出码 0。48 通过，0 跳过 |
| `python -m pytest` | `258 passed, 92 skipped, 203 warnings in 56.24s`，退出码 0 |
| `git diff --check` 和 `git diff --cached --check` | 无输出，退出码 0 |
| Markdown 相对链接和锚点检查 | 42 个相对链接、5 个锚点有效。路径与锚点均有效 |

最终本地验证 0 失败。根 pytest 跳过 76 项 PostgreSQL 专属场景和 16 项隔离 RustFS 场景，本地 Docker daemon 未运行，专属矩阵由 Actions 执行。警告来自既有 Starlette 与 SQLite datetime adapter 弃用。

首次在临时干净检出运行全量测试时，缺少可编辑安装，`test_installed_package_finds_new_project_from_other_directory` 失败，汇总为 `1 failed, 257 passed, 92 skipped`。执行 `python -m pip install -e . --no-deps` 后复跑通过。主检出初次扫描阻塞于 Git 忽略的 `var/` 运行数据，终止该次进程并将根 `var/` 排除出源文件扫描后复跑通过。

## 已知限制与负责人决策

- Apply 验证 Schema、夹具和登记一致性。快照不可变、幂等重放、取消竞态、事件重放一致性、结果访问授权和扩展内容脱敏由未来提供者或消费者实现验证；Schema 无法判断任意自由文本中的个人信息。
- 待负责人决定首版泳姿、机位、指标、诊断和报告结构；PU-5 的个人归属与隐私政策；分析执行位置和云边同步扩展；结果接纳服务身份；Cloud HTTP 绑定、持久化与授权；业务档案模型。
- ADR 0005 待批准。ES-05、PU-2、PU-3 消费者评审见 Draft PR，独立 Verify 另行执行。

## Verify 修复

本轮以 `d16a753f111c6bbfdf1b09cd912ff5d6e4035db6` 为基线，完成 W1–W5，任务清单共 25/25。修复范围为契约 Schema 和样例、契约文档、根 pytest、任务清单及本报告。[独立 Verify 报告](../../openspec/changes/archive/2026-12-09-define-analysis-gateway-contract/verification.md) · [原始探针](../../openspec/changes/archive/2026-12-09-define-analysis-gateway-contract/verification-evidence/probes/)

### 修复与回归覆盖

新增 JSON 反例均位于 [examples/invalid](../contracts/analysis-gateway/v1/examples/invalid/)。

| 项目 | 改动 | 新增反例 |
| --- | --- | --- |
| W1 | 共用字符串规则拒绝 `://` 和常见绝对路径，覆盖指标字符串值、独立及内嵌错误消息，递归检查扩展对象与数组中的值。指标单位复用 token Schema | `result--value-url`、`result--value-path`、`result--value-windows-path`、`result--unit-url`、`result--extension-path`、`task--error-message-path`、`task--run-error-message-windows-path` |
| W2 | 个人来源的媒体禁止 `edge_local_file`，扩展任意层级的对象禁止四个场馆键。内存测试逐键检查数组内部路径 | `input-snapshot--personal-edge-media`、`input-snapshot--personal-extension-venue-id` |
| W3 | 正向夹具与内存反例共用语义检查，逐项断言失败原因 | 事件缺口、序号从 0 开始、终态后迁移、自指重跑、Mock Profile 配 engine 来源、低置信度自动确认、未登记指标键 |
| W4 | 检查时间范围 `end_ms >= start_ms`。Mock Profile 必须登记构建前缀，运行和结果按前缀检查。合成 Profile 登记 `mock-` | 时间范围倒置、运行及结果未使用 Mock 前缀，均为内存变体 |
| W5 | 任务和运行只有 `failed` 才能带 `error`，含 `cancelled` 在内的其他状态禁止 `error`。接受与排队阶段的 `latest_run` 缺省或为 `null`，终态带运行对象时要求状态一致 | `task--succeeded-with-error`、`task--cancelled-with-error`、`task--queued-with-run`、`task--terminal-run-state-mismatch`、`task--succeeded-run-with-error` |

共新增 14 份结构反例，19 份合法样例和 31 份非法样例均有 D11 登记。使用现有 AG-M01、AG-M02、AG-M08、AG-M09；9 个条目继续为 `open`。语义反例为内存变体，关联测试使用现有登记标记。

### 修复复跑

| 命令 | 实际输出与结果 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-gateway-contract --strict` | `Change 'define-analysis-gateway-contract' is valid`，1 通过、0 跳过 |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | `Totals: 7 passed, 0 failed (7 items)`，0 跳过 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py -q` | 进度达 `[100%]`，退出码 0。JUnit 记录 80 通过、0 失败、0 跳过 |
| `python -m pytest` | `290 passed, 92 skipped, 203 warnings in 32.04s`，退出码 0 |
| `git diff --check` 及 `git diff --cached --check` | 无输出，退出码 0 |
| `python -I "$change/verification-evidence/scripts/probe.py" docs/contracts/analysis-gateway/v1 "$out"` | 退出码 0，输出 48 条。下表的 9 个结构探针被拒绝，P11 和 P45 仍通过单独的 Schema 校验 |
| `python -I /tmp/swim_w_probe_saved.py` | 临时驱动只读原始探针 JSON，先运行同一 Schema，再调用 pytest 的 `validate_result_semantics`。12 个核对项全部拒绝，包括原脚本未生成的 P49 和由语义层拒绝的 P11、P45 |

`change` 指本 Change 目录，`out` 指新建的临时输出目录。补跑前后均读取了版本控制中的原始探针，保留 Verify 报告和证据。根 pytest 的 92 个跳过项为 76 项 PostgreSQL 和 16 项隔离 RustFS 场景。路径模式只识别常见形式，内容脱敏仍属于提供者职责。

### 探针前后对比

| 探针 | W 项 | d16a753 | 修复后 |
| --- | --- | --- | --- |
| P03 | W2 | 接受 | Schema 拒绝个人扩展中的场馆键 |
| P05 | W1 | 接受 | Schema 拒绝指标值中的 URL |
| P06 | W1 | 接受 | Schema 拒绝指标值中的绝对路径 |
| P07 | W1 | 接受 | Schema 拒绝单位中的 URL |
| P08 | W1 | 接受 | Schema 拒绝扩展字符串中的 URL 或路径 |
| P11（补充） | W4 | 接受 | 语义检查拒绝构建前缀不匹配 |
| P32 | W5 | 接受 | Schema 拒绝成功任务的 error |
| P34 | W1 | 接受 | Schema 拒绝错误消息中的绝对路径 |
| P35 | W5 | 接受 | Schema 拒绝与终态不一致的运行状态 |
| P36 | W5 | 接受 | Schema 拒绝排队任务含运行对象 |
| P45 | W4 | 接受 | 语义检查拒绝结束时间早于开始时间 |
| P49 | W2 | 接受 | Schema 拒绝个人来源的 Edge 媒体 |

修复提交和对应 CI 见 [Draft PR #12 的 Verify 修复](https://github.com/TuIanL/zhiyong-swim-platform/pull/12)。第二轮独立 Verify 待另一会话执行。

## 第二轮 Verify 修复

以 `73ec7c6342fc56ace817c2c5575f9237c8ed4be9` 为基线完成 N1、N2。OpenSpec 任务 27/27。[第二轮 Verify 报告](../../openspec/changes/archive/2026-12-09-define-analysis-gateway-contract/verification-round-2.md)

| 项目 | 改动与覆盖 |
| --- | --- |
| N1 | `common.schema.json` 的 `extension_value.propertyNames` 引用值使用的同一 `dto_text` 规则。通过对象和数组的既有递归应用于任意深度。新增 `result--extension-key-path.json` 与 `result--extension-key-url.json`，分别断言直接子对象的路径键和数组内对象的 URL 键被拒绝 |
| N2 | `metrics[].unit` 改用独立的 `unit_code`，限制大小写敏感的 UCUM 风格写法与 64 字符上限。现有成功结果样例使用 `{frame}`。新增 13 个合法和 14 个非法单位参数用例，覆盖乘积、指数、注释、百分号、无量纲、路径型字符串、空白及长度边界。契约文档列出常见游泳指标的单位写法，首版指标与单位清单仍待冻结 |

两份新增的 Mock 结果反例已登记至 AG-M01 和 AG-M08 的 `example_files`。52 份 JSON 样例均有登记，9 个登记项保持 `open`。

### 验证结果

| 命令 | 实际输出与结果 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-gateway-contract --strict` | `Change 'define-analysis-gateway-contract' is valid`，1 通过、0 跳过 |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | `Totals: 7 passed, 0 failed (7 items)`，0 跳过 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py -q` | 进度达 `[100%]`，退出码 0。JUnit 记录 109 通过、0 失败、0 跳过 |
| `python -m pytest` | `319 passed, 92 skipped, 203 warnings in 30.27s`，退出码 0 |
| `git diff --check` 和 `git diff --cached --check` | 无输出，退出码 0 |

全量跳过 76 项 PostgreSQL 专属和 16 项隔离 RustFS 场景。另用修复前后的结果 Schema 重检两种扩展键，均由接受转为拒绝。单位 `%`、`{stroke}.min-1` 由拒绝转为接受，`m.s-1` 仍通过，`m/s` 仍拒绝。ECMAScript 正则抽查通过，包含划频注释及尾随换行两个边界。

修复 head 和 CI 见 [Draft PR #12 的第二轮 Verify 修复](https://github.com/TuIanL/zhiyong-swim-platform/pull/12)。独立复核待另一会话执行。

## 对接方评审修复

以 `9199ebb5a6d791a68e603cc5935ec476f37b16ef` 为基线完成 M1、M2。OpenSpec 任务 29/29。[Mike 的对接方评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/12#issuecomment-7538306524)

### 改动与样例

| 项目 | 改动 | 样例及回归依据 |
| --- | --- | --- |
| M1 | `succeeded` 必须返回状态为 `succeeded` 的运行摘要。失败发生于任何运行开始前时，摘要可缺省或为 `null`。执行后失败时，摘要须匹配最近失败的运行。运行事件的 `payload` 携带运行 ID 与尝试号，结束事件还携带运行终态 | `task--failed-before-run.json` 验证执行前失败。更新第 04、06 条运行事件，增加第 07、08 条重试运行事件，成功状态事件顺延为第 09 条。成功任务与结果引用第二次尝试及其版本清单 |
| M1 | 根 pytest 核对尝试从 1 递增、重试换 ID、结束事件与开始事件配对、大于零的整数尝试号，以及运行中和终态快照与最近运行事件的关联 | 结构反例为 `task--succeeded-without-latest-run.json`、`task--succeeded-with-null-latest-run.json`、`task--failed-with-succeeded-latest-run.json`、`event--run-started-without-run-id.json`、`event--run-finished-without-attempt.json`、`event--run-finished-without-terminal-state.json`。语义反例为 `event--attempt-regression.json`、`event--finish-without-start.json`。另有摘要与事件不一致及结束尝试号不匹配的内存回归用例 |
| M2 | 新增每项可选的 `retained_test_paths`。相对目录前缀须包含独立的 `tests/` 段并以 `/` 结尾。按路径段匹配，允许已登记目录中的测试夹具保留原标记。AG-M03 登记 `apps/personal-workbench/tests/`，退出条件和 D11 说明同步 | 在临时目录模拟 `replaced`。登记目录内的测试夹具通过，源码、相似前缀及未登记的测试目录触发残留错误。缺少 `tests/` 段、绝对或含目录穿越的前缀由 Schema 拒绝 |

成功任务的 `get_result` 仍按任务 ID 查询，其结果对应 `latest_run`，结果信封继续用 `analysis_task_id` 与该运行的 `VersionManifest` 关联。消费者用运行事件的 ID 更新执行记录，以 `get_task` 提供的摘要刷新任务。旧尝试的事件保留。

新增和迁移的合成样例路径已在 AG-M01 登记。共 22 份合法样例、39 份结构反例、2 份语义反例，全部登记。AG-M03 仍为 `open`，AG-M04 的退出条件沿用原登记。M2 的已替换条目标记保留例外记录在 D11 与登记说明，当前 Spec Delta 的残留场景仍为原表述。

### 验证结果

| 命令 | 实际输出与结果 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate define-analysis-gateway-contract --strict` | `Change 'define-analysis-gateway-contract' is valid`，1 通过、0 跳过 |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | `Totals: 7 passed, 0 failed (7 items)`，0 跳过 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py -q` | 进度达 `[100%]`，退出码 0。JUnit 记录 139 通过、0 失败、0 跳过 |
| `python -m pytest` | `349 passed, 92 skipped, 203 warnings in 27.80s`，退出码 0 |
| `git diff --check` 和 `git diff --cached --check` | 无输出，退出码 0 |

根 pytest 跳过 76 项 PostgreSQL 专属场景和 16 项隔离 RustFS 场景。修复 head 和 CI 见 [Draft PR #12 对接方评审修复](https://github.com/TuIanL/zhiyong-swim-platform/pull/12)。独立复核待另一会话执行。

## 仍为 Mock/占位的清单

以下九项均为 `open`。[机器登记表和关联文件](../contracts/analysis-gateway/v1/placeholders.json) · [Notion 跟进卡](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde)

| ID | 位置 | 替换目标 |
| --- | --- | --- |
| AG-M01 | `profiles.json`、合成任务 / 事件 / 结果样例及相关契约测试 | 首版真实 Profile 和指标键，合成 Profile 保留为测试专用 |
| AG-M02 | 个人快照 Schema 的 `owner_ref` / `workspace_ref`、个人上传样例和契约说明 | PU-5 审批后的正式个人归属字段与授权规则 |
| AG-M03 | 契约消费者表，ES-09 PU-2 的 MockAnalysisGateway 接入计划 | PU-4 接入真实 AnalysisGateway 适配 |
| AG-M04 | 契约消费者表，ES-05 的 MockAnalysisWorker 接入计划 | 真实分析 Worker |
| AG-M05 | 契约逻辑操作及 ADR 的 Cloud 绑定边界 | Cloud AnalysisTask 的路由、持久化与权限 |
| AG-M06 | 契约权威边界、ADR 的分析下发及结果上行 | 云边同步的分析扩展新版本 |
| AG-M07 | 契约权威边界、ADR 的结果接纳 | P0 结果入口的服务身份约束 |
| AG-M08 | `result.schema.json` 的 `report_data_ref`、合成结果样例和契约说明 | ReportData Schema 与发布流程 |
| AG-M09 | 输入快照的 `subject_refs`、输入样例和契约说明 | 业务档案 ID 与授权关系 |
