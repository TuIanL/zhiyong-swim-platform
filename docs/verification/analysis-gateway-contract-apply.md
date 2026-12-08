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
| [OpenSpec 任务](../../openspec/changes/define-analysis-gateway-contract/tasks.md)、本报告 | Apply 任务与验证证据 |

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
