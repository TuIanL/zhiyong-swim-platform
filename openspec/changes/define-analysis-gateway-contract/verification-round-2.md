# Verify 第二轮｜define-analysis-gateway-contract

> 说明：本报告提到 Mock 标记时一律使用全角括号（如 MOCK（AG-M01）），以免被仓库的 Mock 标记扫描误判。新增对抗探针和变异脚本只放在审查会话的临时目录 `/tmp/verify2/`，没有写入仓库。

- 审查对象：分支 `feat/define-analysis-gateway-contract`，修复提交 `dafc76ab68fe69b808d66d6a0b8fda63b915d20c`（fix(contracts): address AnalysisGateway Verify W1–W5）
- 基线：第一轮 Verify 提交 `d16a753f111c6bbfdf1b09cd912ff5d6e4035db6`（[verification.md](verification.md)）；main `2a3d1e19934afcc42902e98524c8bc51565f60a8`
- 审查范围：`git diff d16a753..dafc76a`，共 25 个文件，+1285/−31
- 审查者：Claude 独立会话。实施方 OpenAI Codex 不参与本轮。本轮只新增本报告，不修改其他文件，不 push，也不改 GitHub PR 或 Notion
- 环境：Python 3.13.18；全新 venv，按 `requirements-dev.lock` 安装并执行 `pip install -e . --no-deps`；jsonschema 4.26.0；OpenSpec CLI `@fission-ai/openspec@latest` = 2.3.0
- 审查日期：2026-12-09

## 结论：有条件通过

- W1–W5 均已按第一轮报告的建议关闭。第一轮记录的 11 个结构探针 GAP（P03、P05–P08、P32、P34–P36、P49，以及语义层负责的 P11、P45）在修复后全部被拒绝。新增 14 份结构反例和 13 个语义内存反例。我对语义检查做变异测试：逐条删除 9 项语义断言，每次都有对应测试按指定原因失败。
- 没有发现 CRITICAL，也没有回归：19 份合法样例都未改动，全部通过；全量 pytest 为 290 passed / 92 skipped；改动全部落在允许路径内；新样例都登记在 D11 中。
- 新发现 2 条 WARNING（N1 扩展键名可以携带路径或 URL；N2 `unit` 的 token 规则拒绝 `m/s`、`%` 等常用单位），另有 6 条 SUGGESTION。N1 是 W1 修复的覆盖缺口，修复只需一行。N2 是需要负责人和消费者确认的契约取舍。
- 通过条件：Archive 前修复 N1，或在契约文档中把它登记为已知限制；对 N2 作出明确决定并写入契约文档。第一轮的流程前置条件仍然有效，见文末。

## W1–W5 逐项判定

| 项 | 修复内容 | 原探针 | 对抗探针与变异 | 判定 |
| --- | --- | --- | --- | --- |
| W1 URL/路径 | `common.schema.json` 新增 `dto_text`：拒绝 `://`、以 `/` 开头的文本，以及空白、引号、括号、`=:,;` 后面紧跟的 `/x`、`X:\`、`X:/`、`\\`。规则用于 `metrics[].value` 的字符串分支、内嵌和独立错误的 `message`，并经 `extension_value` 递归作用于任意深度的扩展**值**。`unit` 改为复用 `token` | P05–P08、P34 由接受变为拒绝 | `file:/`、`file:///`、大写 `FILE://`/`HTTPS://`、`\\server\share`、`\\?\C:\`、`C:/x`、`c:\x`、`file:C:/x`、前导空格路径、换行后路径、`path=/var`、`//host/share`、6 层嵌套数组中的 `file://`、`error.details.extensions`、task 扩展都被拒绝。**未拦截**：扩展对象的**键名**为路径或 URL（N1）；`~/`、`../`、相对对象键、`data:`、`mailto:`、`s3:bucket/key`、百分号编码、全角斜杠、`|/var`（N3）。**过度拦截**：`unit` 的 `m/s`、`%`、`strokes/min`、`°`、`1/s`（N2）；值 `pace (/100m)`、`split:/50m`（N3）。Schema 变异：去掉 `dto_text.not`、扩展值约束、两条递归、`error.message` 引用、`unit` 规则，每次都有对应反例失败；但去掉**根错误文档** `message` 的 `dto_text` 后测试仍全部通过（N5） | **关闭**。文档写明的覆盖范围是“常见形式”，与实测一致；键名缺口另记为 N1 |
| W2 个人来源夹带场馆事实 | 个人来源分支新增：媒体 `media_ref_kind` 不得为 `edge_local_file`；`extensions` 在任意深度（对象和数组）禁止 `site_id`/`session_id`/`edge_node_id`/`device_id` 四个键 | P03、P49 由接受变为拒绝 | 四个键放在 4 层嵌套数组和对象中都被拒绝；第二段媒体使用 `edge_local_file` 被拒绝；场馆来源的扩展可以携带场馆键，也可以使用 `edge_local_file`，没有误拦。**未拦截**：`tenant_id`、`capture_id`（场馆来源 6 个必填 ID 中的两个），`Site_ID`/`siteId`/`site-id` 等大小写和驼峰变体，`{"k":"site_id","v":…}` 这种键值对写法（N4）。去掉两条递归或媒体规则后，对应反例和参数化测试都会失败 | **关闭**。Spec 只点名四个键，已全部覆盖；其余记为 N4 |
| W3 语义检查缺负向用例 | 抽出 `validate_event_history`、`validate_manifest_profile`、`validate_task_semantics`、`validate_result_semantics`，正向夹具和内存反例共用这些函数；新增事件缺口、序号从 0 开始、终态后迁移、自指 rerun、两处 engine_build 前缀、provenance、低置信度、未登记指标、时间范围倒置等反例。每个反例先用 Schema 验证变体合法，再用 `pytest.raises(match=…)` 断言具体失败原因 | 只用 Schema 时 P10、P27、P37、P48 仍被接受，这是设计如此；语义层对这 4 个探针全部按指定原因拒绝 | 变异测试（在仓库副本中逐条删除断言）：删除序号起点、缺口、迁移、自指 rerun、provenance、前缀、指标键、复核阈值、时间范围这 9 项检查，以及 task 中的 manifest 检查，**每一次**都有对应测试失败，并且失败原因与断言消息一致。另外交换事件顺序、`accepted → running`、`succeeded → failed`、重复序号也都被拒绝。**未固定的边界**：把 `>=` 改成 `>` 后测试仍通过，`end_ms == start_ms` 和 `confidence ==` 阈值也没有正向用例（N5） | **关闭**。消费者可复用的语义入口仍在测试内部，见下文 W3 遗留建议 |
| W4 时间范围与 Mock 构建前缀 | 语义层检查 `end_ms >= start_ms`；`profiles.schema.json` 要求 `provenance_kind=mock` 的 Profile 登记 `engine_build_prefix`；`profiles.json` 中合成 Profile 登记为 `mock-`；运行和结果都按前缀检查 | P11、P45 只用 Schema 时仍被接受（设计如此）；语义层拒绝，原因为“Mock engine_build 必须以登记前缀 mock- 开头”和“time_range 的 end_ms 不得早于 start_ms” | `end == start` 接受；`end = start − 1` 拒绝；`engine_build` 取 `mock`、`Mock-…`、`mockery/1`、`engine-mock-1` 时拒绝，取 `mock-`、`mock-gateway/0.2.0` 时接受。前缀从 `profiles.json` 读取，没有硬编码在检查里。**未覆盖**：反向约束（真实引擎不得使用 `mock-` 前缀）和前缀唯一性，目前没有真实引擎 Profile，无法举例（N7）；去掉 `profiles.schema` 中的前缀必填规则后测试仍通过（N5） | **关闭** |
| W5 任务状态、error 与 latest_run 一致 | task 级：只有 `failed` 可以且必须带 `error`；`accepted`/`queued` 的 `latest_run` 只能缺省或为 null；`succeeded`/`failed`/`cancelled` 带运行对象时，`latest_run.state` 必须与任务状态相同。run 级：只有 `failed` 可以带 `error`。文档明确写出 `cancelled` 禁止带 `error`，取消原因经 `cancel.reason` 提交 | P32、P35、P36 由接受变为拒绝 | 6 种任务状态 × 5 种运行状态（含缺省）× 是否带 error，共 60 种组合逐一探测，结果与文档规则完全一致。`cancelled` 运行带 error 被拒绝；`accepted`/`queued`/`failed`/`cancelled` 的 `latest_run: null` 有正向测试。**规则未覆盖的组合**：`succeeded` 任务没有 `latest_run` 时被接受；`running` 任务的 `latest_run` 为 `succeeded`/`failed`/`cancelled` 时被接受（`failed` 可以解释为等待重试）；`failed` 任务的 `error.code = cancelled` 被接受，而文档错误码表把“取消”映射到 `cancelled`，与“cancelled 任务禁止 error”的关系没有说明（N6）。去掉 `failed`、`cancelled` 两条 `latest_run.state` 规则后测试仍通过（N5） | **关闭** |

## 新发现

### 严重
无。

### 警告

**N1 扩展对象的键名不受 URL/路径规则约束**
- 位置：`docs/contracts/analysis-gateway/v1/common.schema.json` 的 `$defs/extension_value`（只用 `if type string` 约束值；`additionalProperties` 递归处理子值，但没有 `propertyNames`）。
- 现象：`result.extensions = {"zhiyong.debug": {"/var/data/u123/a.mp4": true}}` 和 `{"zhiyong.debug": {"https://x.example/a?sig=1": 1}}` 都**被接受**（探针 E01、E02）。契约文档“安全、权威与消费者”一节写的是“任意深度的扩展字符串”，键名同样是字符串，这是绕过 W1 的直接路径。
- 建议：在 `extension_value` 中加 `"propertyNames": {"$ref": "#/$defs/dto_text"}`（或者要求键名为 token），并补一份 `result--extension-key-path` 反例。

**N2 `unit` 复用 token 后拒绝常用物理单位**
- 位置：`result.schema.json` 的 `metrics[].unit` 引用了 `common.schema.json#/$defs/token`（`^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$`）。
- 现象：`m/s`、`%`、`strokes/min`、`°`、`1/s` 全部**被拒绝**；`m`、`ms`、`frames` 可以通过。游泳业务首批指标很可能用到速度、频率和百分比。现有样例只用了 `frames`，所以不会暴露问题。Apply 报告没有提到这一后果。
- 评价：用 token 防止 URL 是有效的防御，但现在没有配套的命名约定，消费者（PU-3/ES-05）不知道应该写 `m.s-1`、`m_per_s` 还是 `percent`。如果以后放宽 pattern，旧版消费者会拒绝新文档，所以应在 v1 冻结前作出决定。
- 建议：二选一，并写入契约文档。(a) 保留 token，明确单位命名约定（例如 UCUM 的点和指数写法 `m.s-1`、`min-1`，百分比用 `percent`），由 Profile 登记每个指标的单位；(b) 放宽为允许 `/`、`%`、`°` 等字符，但不允许以 `/` 开头、不允许 `//` 和 `:`。

### 建议

- **N3 `dto_text` 只能识别常见形式**：`~/videos/a.mp4`、`../secret/a.mp4`、`videos/u123/a.mp4`（对象键）、`data:…`、`mailto:…`、`s3:bucket/key`、`https%3A%2F%2F…`、`%2Fvar%2Fdata`、全角 `／var`、`see|/var/x` 都被接受，在 `error.message` 中也一样（M01、M02）。反过来，`pace (/100m)`、`split:/50m` 这类合理文本被拒绝。契约文档已经写明“只识别常见形式，脱敏仍由提供者负责”，所以不算违例。建议在文档里列出已知不能识别的形式，并要求提供者使用白名单式脱敏。
- **N4 个人来源扩展只屏蔽四个场馆键**：`tenant_id`、`capture_id`，以及大小写和驼峰变体、键值对写法都可以通过（V05–V11）。Spec 只点名四个键，所以这不是违例。建议把 `tenant_id`、`capture_id` 加入禁用列表，或者在文档中说明这两个键的处理方式；变体写法交给提供者的语义检查。
- **N5 有几条 Schema 和语义规则没有回归保护**：在副本中删掉以下规则后，80 个契约测试仍全部通过——(1) task 级 `failed`、`cancelled` 的 `latest_run.state` 一致性规则；(2) 根错误文档 `message` 的 `dto_text`（与 S2“顶层错误文档没有样例”相同）；(3) `profiles.schema` 中“Mock Profile 必须登记 `engine_build_prefix`”。另外，`end_ms >= start_ms` 被误改为 `>`，或复核阈值比较被误改为 `<=`，也不会被测试发现。建议补 `task--failed-run-state-mismatch`、`task--cancelled-run-state-mismatch`、`common--message-path` 三份反例，一个缺少前缀的 Profile 内存反例，以及 `end == start`、`confidence ==` 阈值两个边界正向用例。
- **N6 W5 规则未覆盖的组合和 `cancelled` 错误码的含义**：(1) `succeeded` 任务没有 `latest_run` 时被接受；修复同时删掉了原文“最终任务状态由最后一次运行决定”这句话。建议规定 `succeeded ⇒ latest_run` 必填且不为 null。(2) `running` 任务的 `latest_run` 处于终态时被接受；如果这是为了在重试间隙表示 `failed`，请在文档中说明，并考虑禁止 `succeeded`/`cancelled`。(3) 错误码 `cancelled` 已登记，文档错误码表也把“取消”映射到它，但 `cancelled` 任务和运行都禁止带 `error`，而 `failed` 任务带 `code = cancelled` 反而被接受。建议在文档中说明 `cancelled` 码只用于独立错误文档（例如对已取消任务调用 `wait`/`get_result`），或在 Schema 中禁止 `failed` 任务使用该码。
- **N7 Mock 前缀只做了单向检查**：现在只检查“Mock 必须使用登记前缀”。Spec 中“Mock 与真实结果不得共用同一 `engine_build` 前缀”的反向约束（真实引擎 Profile 不得以任何 Mock 前缀开头）和 Profile 之间的前缀唯一性都还没有检查。由于还没有真实引擎 Profile，可以推迟到登记首个业务 Profile 的 Change 中处理，但最好在 placeholders 或 tasks 中留一条跟进记录。
- **N8 测试中的 Mock 标记进一步增加（S1 加重）**：本轮新增 4 处 MOCK（AG-M01）注释（事件夹具、成功任务夹具、结果变体、无运行任务夹具）和 1 处 MOCK（AG-M02）（个人扩展测试）。测试文件中的标记现在共 9 处。AG-M02 登记的是“个人归属引用是不透明字符串”，而这里的测试检查的是场馆键禁令，两者语义并不对应。等 AG-M01/M02 改为 `replaced` 时，这些测试都要一起修改。建议同 S1。

### W3 遗留建议
语义检查目前仍写在 `services/cloud/tests/` 的测试模块里，ES-05/PU-2/PU-3 没有可以直接调用的入口。契约文档新增的一段已经列出语义规则清单，可以作为替代；如果要更进一步，可以在后续 Change 中把这些函数提到共享位置。

## 探针前后对比

`verification-evidence/scripts/probe.py` 和 `probe2.py` 分别对 `d16a753` 与 `dafc76a` 的 `docs/contracts` 导出目录各跑一次（输出写到 `/tmp/verify2/`）。用 d16a753 重新生成的 48 份探针 JSON 与仓库中保存的 `verification-evidence/probes/` 逐字节一致。语义列使用 `dafc76a` 中测试模块的 `validate_*_semantics` 函数。

| 探针 | 对应 W | d16a753（Schema） | dafc76a（Schema） | dafc76a（语义层） | 拒绝原因 |
| --- | --- | --- | --- | --- | --- |
| P03 | W2 | 接受 | **拒绝** | — | `'site_id' should not be valid under {'enum': …}` |
| P05 | W1 | 接受 | **拒绝** | — | `value` 不满足 anyOf（`dto_text`） |
| P06 | W1 | 接受 | **拒绝** | — | 同上 |
| P07 | W1 | 接受 | **拒绝** | — | `unit` 不匹配 token |
| P08 | W1 | 接受 | **拒绝** | — | 扩展值 `/var/x` 命中 `dto_text.not` |
| P11 | W4 | 接受 | 接受 | **拒绝** | Mock engine_build 必须以登记前缀 mock- 开头 |
| P32 | W5 | 接受 | **拒绝** | — | 非 failed 状态 `not required error` |
| P34 | W1 | 接受 | **拒绝** | — | `error.message` 命中 `dto_text.not` |
| P35 | W5 | 接受 | **拒绝** | — | `'succeeded' was expected` |
| P36 | W5 | 接受 | **拒绝** | — | `latest_run` 必须为 null |
| P45 | W4 | 接受 | 接受 | **拒绝** | time_range 的 end_ms 不得早于 start_ms |
| P49 | W2 | 接受 | **拒绝** | — | 个人来源 `media_ref_kind` 不得为 `edge_local_file` |

其余 37 个探针（加上 P50、P51）在两个版本中的判定完全相同，没有新增误拒。修复后只用 Schema 时仍被接受的 11 个探针为 P10、P11、P22、P23、P27、P37、P41、P42、P45、P47、P48。其中 P10、P11、P27、P37、P45、P48 由语义层拒绝（本轮实测），P41、P42 由 Profile 层拒绝（第一轮已有非法样例），P22、P23 对应 S3，至今未处理，P47 属于 Schema 无法判断的已知限制。

## 新增对抗探针汇总

脚本：`/tmp/verify2/adv.py`（Schema）、`/tmp/verify2/sem.py`（语义层）、`/tmp/verify2/mutate.py`（语义断言变异）、`/tmp/verify2/smutate.py`（Schema 规则变异）。变异都在 `/tmp/verify2/repo` 副本中进行，原克隆的工作区没有改动。

| 组 | 数量 | 符合预期 | 偏差 |
| --- | --- | --- | --- |
| W1 值和消息变体（Q01–Q30、M01–M03） | 33 | 20 | 11 个漏拦（N3）、2 个误拦（N3） |
| `unit` 合法值（U01–U07） | 7 | 2 | 5 个误拦（N2） |
| 扩展深度和位置（E01–E06） | 6 | 4 | 2 个键名漏拦（N1） |
| W2 个人来源（V01–V15） | 15 | 13（其中 5 个为“—”，即预期未定、只记录） | `tenant_id`、`capture_id` 漏拦（N4） |
| W4 语义边界（T01/T02、6 种前缀、阈值边界） | 10 | 10 | — |
| W5 状态组合（6 × 5 × 2 + 2） | 62 | 56 个与文档一致，6 个属于 `running` 或 `code = cancelled` 等文档未规定的组合 | 见 N6 |
| 语义断言变异 | 11 | 10 个被测试发现 | 时间范围 `>=` 改为 `>` 未被发现（N5） |
| Schema 规则变异 | 17 | 14 个被测试发现 | 3 个未被发现（N5） |

## 回归、范围与 D11 核查

- 合法样例：`examples/valid/` 的 19 份文件在 `d16a753..HEAD` 中都没有改动，`test_valid_example` 全部通过；W5 新增的 `latest_run: null` 正向测试覆盖 4 种状态。
- 非法样例：从 17 份增加到 31 份。`EXPECTED_SCHEMA_ERRORS` 为每份新反例声明了位置、规则和片段；`test_invalid_example_coverage` 通过。
- 改动范围：`git diff --name-only d16a753..HEAD` 共 25 个文件，都在 `docs/contracts/analysis-gateway-v1.md`、`docs/contracts/analysis-gateway/v1/**`、`docs/verification/analysis-gateway-contract-apply.md`、`services/cloud/tests/test_analysis_gateway_contract.py`、`openspec/changes/define-analysis-gateway-contract/tasks.md` 之内。没有触碰 `services/cloud/src`、迁移、`openapi.json`、`services/edge-runtime`、`apps`、`deploy`、`.github`、`openspec/specs`，也没有改动第一轮的 `verification.md` 和 `verification-evidence/`。
- D11：50 份样例（19 份合法 + 31 份非法）全部登记在至少一个条目的 `example_files` 中，没有登记了但不存在的路径。新反例按主题登记到 AG-M01、AG-M02、AG-M08、AG-M09。9 个条目仍全部为 `open`，没有新增 ID。diff 中出现的标记只有已登记的 AG-M01/02/05/06/07/08/09。`test_mock_tracking*` 通过。
- 文档一致性：契约文档新增的规则描述（`unit` token、个人来源禁用 Edge 媒体和四个场馆键、只有 failed 能带 error、latest_run 规则、`engine_build_prefix`、语义规则清单）与 Schema 和测试的实际行为一致；N1、N6 的出入见上文。Apply 报告中的探针前后表与本轮实测一致。

## 复跑命令与结果

| 命令 | 实际结果 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 npx --yes @fission-ai/openspec@latest validate define-analysis-gateway-contract --strict` | `Change 'define-analysis-gateway-contract' is valid`，rc=0（CLI 2.3.0） |
| `OPENSPEC_TELEMETRY=0 npx --yes @fission-ai/openspec@latest validate --specs --strict` | `Totals: 7 passed, 0 failed (7 items)`，rc=0 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py -q` | rc=0。因为 `addopts = "-q"` 叠加后变成 `-qq`，不打印汇总行；JUnit 记录 80 tests、0 failures、0 skipped（加 `-o addopts=` 时输出 `80 passed`）。第一轮为 48 个 |
| `python -m pytest -q`（全量） | `290 passed, 92 skipped, 203 warnings in 69.18s`，rc=0。跳过项全部是 PostgreSQL（`--cloud-backend=postgresql`）和隔离 RustFS 场景。第一轮为 258 passed / 92 skipped，新增的 32 个都在契约测试中 |
| `git diff --check d16a753..HEAD` | 无输出，rc=0 |
| `python -I verification-evidence/scripts/probe.py <contracts> <out>` 与 `probe2.py` | 见“探针前后对比” |
| `python -I verification-evidence/scripts/links.py <repo>`（`origin/main...HEAD` 中改动的 .md） | 63 个相对链接，0 个失效 |

环境备注：第一次全量运行用的是旧 venv（`/tmp/verify-venv`），它的可编辑安装指向第一轮的另一个克隆，导致 `test_installed_package_finds_new_project_from_other_directory` 因 ROOT 路径不同而失败。这是环境问题，与本次改动无关。改用全新 venv 后，上表结果全部通过。本轮的 `pip install -e .` 会在 `services/cloud/src/` 下生成 git 忽略的 `swim_platform_cloud.egg-info/`。

## 第一轮 SUGGESTION 现状

| 项 | 现状 |
| --- | --- |
| S1 测试中 AG-M01 标记语义不符 | 未处理，并且加重了（见 N8） |
| S2 顶层错误文档没有样例 | 未处理；根 `message` 的新规则也因此没有回归保护（N5） |
| S3 多段媒体允许重复 media_ref_id 或 role+view_label | 未处理（P22、P23 仍被接受） |
| S4 Archive 后指向 Change 目录的链接会失效 | 未处理；ADR 0005 第 5、23 行仍链接 `openspec/changes/define-analysis-gateway-contract/design.md`，Apply 报告又新增了指向 `verification.md` 和 `verification-evidence/probes/` 的链接 |
| S5 replaced/dropped 条目的样例路径规则 | 未处理 |
| S6 monorepo.md 改动超出 5.3 的字面范围 | 未处理（本轮没有改动该文件） |

S1–S6 都属于 SUGGESTION，不影响通过结论，可以放进后续 Change 或 Archive 时一并处理。

## Archive 前置条件

1. 处理 N1（补 `propertyNames` 和一份反例），或者在契约文档中把扩展键名明确登记为已知限制。
2. 对 N2 作出决定：确定单位命名约定，或者放宽 `unit` 的 pattern，并写入契约文档。如果影响消费者，请在 PR 中告知 Mike（`Tr-Div`）。
3. 取得 Mike（`Tr-Div`）对消费者影响的评审结论（`docs/engineering/monorepo.md` 要求“取得双方评审后再发布契约”）。
4. ADR 0005 从“待批准”改为已批准。
5. Archive 时把 Spec Delta 同步到 `openspec/specs/analysis-gateway-contract/`，并修正指向 `openspec/changes/define-analysis-gateway-contract/` 的相对链接（S4）。
6. 建议（不阻塞）：在同一个修复提交中补上 N5 的回归反例和边界用例，并对 N6 中 `cancelled` 错误码的用途作出说明。

## 未验证项

- 提供者语义（幂等、revision 冲突、取消竞态、事件重放、授权与脱敏）：仍待后续实现 Change 验证，与第一轮相同。
- 修复提交的 GitHub CI check-runs：本轮按要求没有访问 GitHub。
- Notion 跟进卡：没有访问。
