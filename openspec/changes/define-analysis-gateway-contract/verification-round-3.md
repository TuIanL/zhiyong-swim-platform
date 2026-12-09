# Verify 第三轮｜define-analysis-gateway-contract

> 说明：本报告提到 Mock 标记时一律使用全角括号（如 MOCK（AG-M01）），以免被仓库的 Mock 标记扫描误判。对抗探针和变异脚本只放在审查会话的临时目录 `/tmp/verify3/`，没有写入仓库。

- 审查对象：分支 `feat/define-analysis-gateway-contract`，修复提交 `4bfc449`（fix(contracts): address AnalysisGateway Verify N1 and N2）
- 基线：第二轮 Verify 提交 `73ec7c6`（[verification-round-2.md](verification-round-2.md)）
- 审查范围：`git diff 73ec7c6..4bfc449`，共 10 个文件，+290/−4
- 审查者：Claude 独立会话。实施方 OpenAI Codex 不参与本轮。本轮只新增本报告，不修改其他文件，不 push，也不改 GitHub PR 或 Notion
- 环境：Python 3.13.18；全新 venv（`/tmp/verify3/venv`），按 `requirements-dev.lock` 安装并执行 `pip install -e . --no-deps`；jsonschema 4.26.0；OpenSpec CLI `@fission-ai/openspec@latest` = 2.3.0；Node 用于 ECMAScript 正则抽查
- 审查日期：2026-12-09

## 结论：通过

- 第二轮的两条 WARNING（N1、N2）均已关闭。没有发现严重或警告级的新问题，只有 2 条建议（R1、R2），都不阻塞。
- 没有回归：19 份合法样例中只有 `result--mock-success.json` 把单位 `frames` 改为 `{frame}`，其余未动，全部通过；全量 pytest 为 319 passed / 92 skipped；改动全部落在允许路径内；两份新反例都已登记在 D11 中。
- 剩余的 Archive 前置条件都属于流程事项（消费者评审、ADR 批准、Archive 时的 Spec 同步与链接修正），见文末。

## N1、N2 逐项判定

| 项 | 修复内容 | 对抗探针 | 判定 |
| --- | --- | --- | --- |
| N1 扩展键名 | `common.schema.json` 的 `extension_value` 新增 `propertyNames: {$ref: dto_text}`，借助已有的 `items`/`additionalProperties` 递归作用于任意深度。新增反例 `result--extension-key-path.json`（直接子对象的路径键）和 `result--extension-key-url.json`（数组内对象的 URL 键） | 10 种键名 × 5 种嵌套形态（深度 0、1、4、7、10，数组与对象交替）在 result 扩展中全部被拒绝，task 扩展中同样被拒绝：`/var/data/a.mp4`、`https://…?sig=1`、大写 `HTTPS://`、`FILE:///etc/x`、`C:\Users\a.mp4`、`c:/x`、UNC `\\server\share\a`、`\\?\C:\x`、`note /var/x`、`s3://b/k`。普通键 `ok_key`、`frames`、`a.b-c` 在各深度都被接受。顶层命名空间键本来就受 namespace pattern 约束，URL 被拒绝。变异：在副本中删除 `propertyNames` 后，两份新反例的 `test_invalid_example` 都失败（2 failed / 107 passed），回归保护有效 | **关闭**。键名与值现在使用同一规则，文档“安全、权威与消费者”一节的表述与实测一致。键名继承了 `dto_text` 的已知盲区和误拦，见 R1 |
| N2 单位 | `common.schema.json` 新增 `unit_code`（最多 64 字符，UCUM 风格 pattern，以 `(?![\s\S])` 结尾以防尾随换行），`metrics[].unit` 改为引用它。契约文档新增“指标单位”小节：说明写法、给出速度/划频/时间/百分比/角度/计数的映射，并写明“首版指标与单位清单仍未冻结”。新增 13 个合法、14 个非法参数化用例 | 负责人要求接受的 9 个值（`s`、`ms`、`m`、`m.s-1`、`%`、`1`、`{stroke}.min-1`、`{frame}`、`deg`）全部接受；要求拒绝的 `m/s`、`strokes/min`、`file://x`、`/var/x`、`C:\x`、`m s`、前后空格、制表符、`m//s` 全部拒绝。边界：空串拒绝；64 字符接受，65 字符按 `maxLength` 拒绝；`%.s-1`、`s-1.%`、`%2`、`%{x}` 拒绝（百分号只能单独使用）；`{stroke`、`stroke}`、`{}`、`{1}`、`{a/b}`、`{a b}`、`{a:b}`、`{stroke}{x}` 拒绝；`m.s-1.5`、`10*3`、`10^3`、`.m`、`m.`、`m..s`、`1.s-1`、`s.1` 拒绝；`m2`、`m-2`、`m+2`、`kg.m2`、`cm3`、`min-1`、`{a}-1`、`Cel`、`um` 接受；Unicode `Δ`、`°`、`µs`、`ms²`、`∕`、`⁄`、全角 `／` 拒绝。Node 的 `u` 模式正则对上述核心用例的结果与 Python 一致，`s\n` 也被拒绝 | **关闭**。实现与负责人决定一致，文档要求的三点（写法、游泳映射、清单未冻结）都已写入 |

### N2 正则是否为合理的 UCUM 子集

- 安全性：可用字符只有字母、数字、`+`、`-`、`.`、`{`、`}`、`%`，花括号内不允许 `/`、`:`、空白。`/`、`:`、`\`、空白都无法出现，因此不可能构成 URL 或本地路径。没有发现漏拦。
- 与 UCUM 一致的部分：`.` 连乘、整数指数（含正负号）、`{…}` 注释、单独的 `%` 和 `1`、`deg`、`Cel`、`us` 等写法。
- 有意比 UCUM 更严：禁止 `/`（负责人决定，除法改用负指数）；注释限定为字母开头的 `[A-Za-z0-9_-]`，UCUM 允许任意可打印 ASCII，收紧是合理的。
- 不支持但 UCUM 合法的写法：方括号原子（`[yd_i]`、`[ft_i]`、`[degF]`、`mm[Hg]`）、`10*3`/`10^3` 数值因子、`%` 参与乘积。其中只有码制单位（`[yd_i]`）与游泳直接相关，见 R2。
- 偏宽松但无害：`m02`、`m-0`、`m.m`、`https`、任意字母串都能通过，即 Schema 只约束写法，不校验单位是否真实存在。文档明确“本约定只规定写法”，与此一致。

## 新发现

### 严重

无。

### 警告

无。

### 建议

- **R1 键名继承 `dto_text` 的盲区与误拦**：相对路径键 `videos/u123/a.mp4`、`~/x`、`../x`，以及 `data:…`、`mailto:…`、`%2Fvar` 作为键名仍被接受；`pace (/100m)` 这样的合理键名被拒绝。这与第二轮 N3 对值的结论相同，文档也已写明只识别常见形式，因此不算违例。建议在处理 N3 时一并把键名写进“已知不能识别的形式”。
- **R2 码制单位没有写法**：UCUM 中码写作 `[yd_i]`，方括号被 pattern 拒绝。如果短池码（25 码）场景进入首版指标，只能把数值折算为米或改用注释（如 `{yard}`），后者会失去 UCUM 换算语义。建议在冻结首版单位清单时明确：要么约定只用公制，要么允许方括号原子。

## 回归、范围与 D11 核查

- 改动范围：`git diff --name-only 73ec7c6..HEAD` 共 10 个文件，都在 `docs/contracts/analysis-gateway-v1.md`、`docs/contracts/analysis-gateway/v1/**`、`docs/verification/analysis-gateway-contract-apply.md`、`services/cloud/tests/test_analysis_gateway_contract.py`、`openspec/changes/define-analysis-gateway-contract/tasks.md` 之内。没有触碰 `services/cloud/src`、迁移、`openapi.json`、`services/edge-runtime`、`apps`、`deploy`、`.github`、`openspec/specs`、`verification.md`、`verification-round-2.md` 和 `verification-evidence/`。
- D11：52 份样例（19 份合法 + 33 份非法）全部登记在至少一个条目的 `example_files` 中；两份新反例登记到 AG-M01 和 AG-M08。登记表中唯一不在 `examples/` 下的路径是 `profiles.json`，属于原有的 Profile 登记，不是缺失文件。9 个条目仍全部为 `open`，没有新增 ID。
- Mock 标记：diff 新增行中没有 ASCII 括号形式的 Mock 标记。测试文件中的标记仍为 9 处，与第二轮相同（N8 未加重）。
- 合法样例的单位改动：`frames` → `{frame}`，与文档映射表“计数 `1` 或 `{stroke}`”的写法一致。

## 复跑命令与结果

| 命令 | 实际结果 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 npx --yes @fission-ai/openspec@latest validate define-analysis-gateway-contract --strict` | `Change 'define-analysis-gateway-contract' is valid`，rc=0（CLI 2.3.0） |
| `OPENSPEC_TELEMETRY=0 npx --yes @fission-ai/openspec@latest validate --specs --strict` | `Totals: 7 passed, 0 failed (7 items)`，rc=0 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py -q` | rc=0；加 `-o addopts=` 时输出 `109 passed`（第二轮为 80） |
| `python -m pytest -q`（全量） | `319 passed, 92 skipped, 203 warnings in 75.74s`，rc=0。跳过项为 PostgreSQL 和隔离 RustFS 场景，与第二轮相同；新增 29 项都在契约测试中 |
| `git diff --check 73ec7c6..HEAD` | 无输出，rc=0 |
| `/tmp/verify3/probe.py`、`probe2.py`、`re.js` | 见“N1、N2 逐项判定” |
| 变异：删除 `extension_value.propertyNames` 后跑契约测试 | `2 failed, 107 passed`，失败的正是两份新反例 |

全量测试使用全新 venv，`test_installed_package_*` 通过。`pip install -e .` 生成的 git 忽略目录 `services/cloud/src/swim_platform_cloud.egg-info/` 已在审查后删除。

## 第二轮 SUGGESTION 与第一轮 S1–S6 现状

| 项 | 现状 |
| --- | --- |
| N3 `dto_text` 只识别常见形式 | 未处理；现在同样适用于键名（R1） |
| N4 个人来源只屏蔽四个场馆键 | 未处理 |
| N5 若干规则缺回归保护 | 未处理（`task--*-run-state-mismatch`、根错误 `message`、Mock 前缀登记、时间与阈值边界） |
| N6 W5 未覆盖组合与 `cancelled` 错误码含义 | 未处理 |
| N7 Mock 前缀只做单向检查 | 未处理，可推迟到首个业务 Profile |
| N8 测试中的 Mock 标记语义 | 未加重，仍为 9 处 |
| S1–S6 | 均未处理；S4 仍需在 Archive 时修正 ADR 0005 和 Apply 报告指向 Change 目录的链接，本报告与第二轮报告也会受影响 |

上述各项都是建议级，不影响通过结论。

## Archive 前置条件

1. ~~处理 N1~~：已关闭。
2. ~~对 N2 作出决定并写入契约~~：已关闭。如果单位约定影响消费者，请在 PR 中告知 Mike（`Tr-Div`）。
3. 取得 Mike（`Tr-Div`）对消费者影响的评审结论（`docs/engineering/monorepo.md` 要求“取得双方评审后再发布契约”）。
4. ADR 0005 从“待批准”改为已批准（当前仍为 **待批准**）。
5. Archive 时把 Spec Delta 同步到 `openspec/specs/analysis-gateway-contract/`，并修正指向 `openspec/changes/define-analysis-gateway-contract/` 的相对链接（S4）。
6. 建议（不阻塞）：N3–N8、S1–S6、R1–R2 可放入后续 Change，或在 Archive 时一并处理。

## 未验证项

- 提供者语义（幂等、revision 冲突、取消竞态、事件重放、授权与脱敏）：仍待后续实现 Change 验证。
- 修复提交的 GitHub CI check-runs：本轮按要求没有访问 GitHub。
- Notion 跟进卡：没有访问。
