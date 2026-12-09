# Verify｜define-analysis-gateway-contract

> 说明：报告中注入示例的标记括号改为全角，以免被仓库的 Mock 标记扫描误判；探针脚本与 JSON 已存入 `verification-evidence/`，原始路径为审查会话的临时目录。

- 审查对象：TuIanL/zhiyong-swim-platform Draft PR #12「feat: Apply AnalysisGateway v1 统一分析契约」，分支 `feat/define-analysis-gateway-contract`
- head SHA：`472c2a128e8a4f5470e65668bcfde5b770f1f119`（本地克隆 `git rev-parse HEAD` 与 PR API `head.sha` 一致）
- 基线 main SHA：`2a3d1e19934afcc42902e98524c8bc51565f60a8`（等于 merge-base）
- 审查者：独立 Claude 会话（只读，未修改仓库、未 push、未在 GitHub 评论）；实施方：Codex
- 环境：Python 3.13.18，jsonschema 4.26.0（按 `requirements-dev.lock` 安装 + `pip install -e . --no-deps`），OpenSpec CLI `@fission-ai/openspec@latest` = 2.3.0
- 审查日期：2026-12-08

## 结论：通过（可进入 Archive，附前置条件）

- 未发现 CRITICAL：改动范围完全落在 tasks.md 允许的路径内；Spec 中能用 Schema 表达的 MUST 都有 Schema 约束，并有样例和测试证明；提供者语义（幂等、revision 冲突、取消竞态、事件重放一致）已写入契约文档，并在验收矩阵和 Apply 报告中注明“由后续实现验证”。
- 有 5 条 WARNING。主要问题是 Schema 对自由文本和扩展内容放得过宽，以及语义检查缺少常驻的负向用例。这些不破坏现有约束，建议在 Archive 前修复，或登记为后续跟进项。
- Archive 前置条件（流程项，不计入问题数）：(1) PR 已请求 Mike（`Tr-Div`）做消费者评审，但审查时尚无评审结论。`docs/engineering/monorepo.md` 要求“取得双方评审后再发布契约”。(2) ADR 0005 仍为“待批准”。(3) Archive 时要把 Spec Delta 同步到 `openspec/specs/analysis-gateway-contract/`（本 PR 正确地没有改动 `openspec/specs`）。

## 问题清单

### CRITICAL
无。

### WARNING

**W1 自由文本与扩展值可以携带 URL 或本地路径，Schema 未拦截**
- 位置：`docs/contracts/analysis-gateway/v1/result.schema.json:88`（`metrics[].value` 允许任意字符串）、`:95`（`unit` 只要求 `minLength: 1`）；`common.schema.json:35`（`extensions` 只约束键，不约束值）；`common.schema.json:123` / `:284`（`error.message` 只要求 `\S`）。
- 现象：探针 P05（value=`https://bucket.example.com/x.mp4?sig=abc`）、P06（value=`/srv/storage/videos/a.mp4`）、P07（unit 为 URL）、P08（`result.extensions` 中放 `storage_path`/`url`）、P34（task `error.message` 含 `/var/data/u123/video.mp4`）全部**被接受**。Spec「失败必须带错误」要求 message MUST NOT 含路径；D10 要求 DTO 不含路径或 URL。契约文档 `analysis-gateway-v1.md:71` 和 Apply 报告都说明“自由文本和扩展由提供者负责”，所以算已知限制，但 Schema 实际上还能拦住一部分。
- 复现：`/tmp/verify-venv/bin/python -I verification-evidence/scripts/probe.py <repo>/docs/contracts/analysis-gateway/v1 verification-evidence/probes`，看 P05–P08、P34。
- 建议：给 `unit` 加 token 类 pattern；给 `metrics[].value` 的字符串分支和 `error.message` 加 `not: {pattern: "(://|^/|^[A-Za-z]:\\\\)"}` 一类的 URL/路径拒绝规则。再补一个非法样例（如 `result--value-url.json`），让文档中的约束有测试兜底。

**W2 个人来源可以借道 extensions 或 media_ref_kind 携带场馆事实**
- 位置：`input-snapshot.schema.json:66` 起的个人来源分支（只封闭了 `source` 对象）；`:99` 的 `media_ref_kind`（与 `source.kind` 没有关联约束）；顶层 `extensions`。
- 现象：P01/P02（`source` 内加 `device_id`/`site_id`）被正确拒绝；但 P03（`extensions: {"zhiyong.venue": {"site_id":…, "device_id":…}}`）和 P49（个人来源的媒体使用 `edge_local_file`）**被接受**。Spec 要求“个人来源不得伪造场馆事实”，它只点名了 `source` 中的字段，所以不算 MUST 违例，但留有一条绕过路径。
- 复现：探针 P03、P49（`verification-evidence/probes/P03.json`、`P49.json`）。
- 建议：在顶层加 `if source.kind=personal_upload then` 约束：媒体 `media_ref_kind` 不得为 `edge_local_file`，`extensions` 禁用 `zhiyong.venue` 等场馆命名空间（或在语义检查中递归拒绝 `site_id|session_id|edge_node_id|device_id` 键）；再补对应非法样例。

**W3 语义检查只对合法样例做正向检查，没有常驻的负向用例**
- 位置：`services/cloud/tests/test_analysis_gateway_contract.py:155-211`（`validate_event_history`、`test_example_tasks_and_results`）。
- 现象：事件连续、终态不可逆、rerun 指向已成功任务、Mock Profile 必须 `provenance=mock`、低置信度诊断必须 `needs_review`、指标键必须由 Profile 登记，这些检查只在 `examples/valid` 上运行，仓库里没有让它们失败的样例或参数化用例。我在副本中逐一改动样例确认它们会触发：删掉 event 05 报“事件编号存在缺口”；succeeded 之后追加 running 报“非法状态迁移 succeeded → running”；provenance 改为 engine 报 `'engine' == 'mock'`；needs_review 改为 auto_confirmed 时断言失败。所以当前逻辑正确，但以后改坏不会被发现。Spec「一致性测试防止回归」要求“非法样例意外通过”时测试失败，这里只覆盖了 Schema 层。另外，这些检查写在测试内部，消费者（ES-05/PU-2/PU-3）没有可复用的语义校验入口。仅用 Schema 时，P10、P27、P37、P41、P42、P48 都被接受。
- 复现：见下文“语义检查变异测试”。
- 建议：新增 `examples/invalid-semantic/`（或参数化的内存变体），至少覆盖事件缺口、序号从 0 开始、终态后迁移、自指 rerun、Mock Profile 配 engine provenance、低置信度 auto_confirmed、未登记指标键；可以考虑把语义检查抽成可被消费者调用的小函数或文档化的规则清单。

**W4 契约文档已写明、但 Schema 和测试都没强制的约束**
- 位置：`docs/contracts/analysis-gateway-v1.md:47`（“结束时间不得早于开始时间”）、`:50` 与 design D10（“Mock 使用与真实引擎不同的 `engine_build` 前缀”）；`result.schema.json:228-232`；`common.schema.json:236`。
- 现象：P45（time_range `start_ms=5000 > end_ms=100`）被接受；把 Mock 结果和任务的 `engine_build` 改为 `engine/1.0.0` 后，整个契约测试仍然 `48 passed`。
- 建议：语义检查中加 `end_ms >= start_ms`，以及 `provenance.kind=mock ⇒ engine_build` 以登记前缀开头（如 `mock-`）。也可以在 `profiles.json` 登记 `engine_build_prefix`。

**W5 任务状态与 latest_run 和 error 之间没有一致性约束**
- 位置：`task.schema.json:70-86`（只有 `failed ⇒ required error`）。
- 现象：P32（`succeeded` 任务带 `error`）、P35（`succeeded` 任务的 `latest_run.state=failed`）、P36（`queued` 任务带一个已 `succeeded` 的 run）全部被接受。design D6 规定“任务最终状态由最后一次 run 决定”。
- 建议：加 if/then：非 failed/cancelled 状态禁止 `error`；`accepted/queued` 时 `latest_run` 为 null 或缺省；终态任务的 `latest_run.state` 与任务状态一致（cancelled 情形可放宽）。

### SUGGESTION

**S1 测试代码中的 `MOCK(AG-M01)` 标记与 AG-M01 的语义不符**
- 位置：`test_analysis_gateway_contract.py:258`、`:272`、`:289`（`:176` 合理）。
- 现象：这三处测试的是登记门禁本身，不属于“合成 Profile”这项 Mock。等 AG-M01 改为 `replaced` 时，这些无关测试会触发残留检查，必须一起修改，形成耦合。
- 建议：只在真正依赖 `mock.synthetic` 的位置打 AG-M01 标记；门禁负向用例改用临时目录内构造的假 ID，不在源码中留标记。

**S2 顶层错误文档没有样例**
- `common.schema.json` 的根就是独立错误文档（契约文档 `:54`），但 `examples/valid|invalid` 中没有 `common--*` 样例，所以该根 Schema 只经过 `check_schema`，没有用实例校验过（探针 P50 证明一个最小错误文档可以通过）。建议补 1 个合法样例和 1 个非法样例（如未登记 code）。

**S3 多段媒体允许重复的 media_ref_id 或 role+view_label**
- 探针 P22、P23 被接受（`input-snapshot.schema.json:96` 起）。建议在语义检查中断言 `media_ref_id` 唯一；`declared/verified` 时 `(role, view_label)` 唯一。

**S4 Archive 后链接会失效**
- `docs/decisions/0005-analysis-gateway-contract.md:5`、`:23` 等处链接到 `openspec/changes/define-analysis-gateway-contract/design.md`。Archive 时目录会移到 `openspec/changes/archive/…`，需要同步修正链接（目前 60 个相对链接全部有效）。

**S5 登记表维护规则只有部分被测试覆盖**
- `placeholders.md` 要求 `replaced` 时“清除过期样例路径”，但 `check_mock_tracking` 没有断言 `replaced` 条目的 `example_files` 为空，`dropped` 条目的残留也没有规则。建议补断言或在文档中写明。

**S6 monorepo.md 的改动略超出 5.3 的字面范围**
- `docs/engineering/monorepo.md:25` 改写了“项目负责人维护统一分析引擎和协议”这一条原则，删去了“经统一分析任务、结果和报告接口交互”的表述。tasks.md 开头允许改动“契约与消费者映射段落”，可以接受，但 5.3 写的是“只改 CI 扩展表、不改其他段落”。建议在 Apply 报告中说明，或保留原句再追加。

## 范围核查

`git diff --name-only origin/main...HEAD` 共 61 个文件，全部属于以下允许范围：
- `docs/contracts/analysis-gateway-v1.md`、`docs/contracts/analysis-gateway/v1/**`（8 份 schema、profiles.json、placeholders.json/.md、19 份合法样例 + 17 份非法样例）
- `docs/decisions/0005-analysis-gateway-contract.md`、`docs/engineering/monorepo.md`（+2/−1 行：一条原则改写 + CI 表新增一行）
- `docs/verification/analysis-gateway-contract-apply.md`
- `services/cloud/tests/test_analysis_gateway_contract.py`
- `pyproject.toml`：dev 依赖新增 `jsonschema==4.26.0`、`rfc3339-validator==0.1.4`（后者供 date-time 格式校验，合理）
- `requirements-dev.lock`：只新增 `attrs==26.1.0`、`jsonschema==4.26.0`、`jsonschema-specifications==2025.9.1`、`referencing==0.37.0`、`rfc3339-validator==0.1.4`、`rpds-py==0.30.0`。全部是 jsonschema 的传递依赖，版本固定，没有升级或删除既有依赖
- `openspec/changes/define-analysis-gateway-contract/**`（含 Propose 阶段的 explore/proposal/design/spec/tasks/mock-register）

没有触碰 `services/cloud/src`、迁移、openapi.json、`services/edge-runtime`、`apps`、`deploy`、`.github`、`openspec/specs`。

## Requirement / Scenario 覆盖表

| Requirement | Scenario | 强制方式 | 结论 |
| --- | --- | --- | --- |
| 1 唯一权威 Schema 与显式版本 | 未知字段被拒绝 | 所有核心对象 `additionalProperties:false`（逐一审读 8 份 schema；只有 `parameters` 和 `extensions` 开放）；非法样例 `input-snapshot--unknown-field`；探针 P04/P17/P43/P44 均被拒绝 | 已强制 |
| | 不支持的契约版本 | `contract` const + `contract_version` const 1 并且必填；非法样例 `bad-contract-version`；P39/P40 被拒绝；错误码映射写在契约文档 `:59` | 已强制（返回哪个错误码属于提供者语义） |
| | 命名空间扩展被保留 | `extensions.propertyNames` pattern；P14/P15 被拒绝，P16 被接受；有合法样例携带 extensions | 已强制；扩展值不受限见 W1/W2 |
| 2 输入不可变且来源真实 | 场馆来源完整归属 | oneOf 场馆分支，6 个 ID 必填；非法样例 `venue-missing-id` | 已强制 |
| | 个人来源不得伪造 | 个人分支封闭，只允许 owner_ref/upload_ref/workspace_ref；非法样例 `personal-with-site-id`；P01/P02 被拒绝 | 已强制；可借道 extensions 和 media_ref_kind 绕过（W2） |
| | 未登记来源类型 | oneOf const；非法样例 `unknown-source-kind`；P13 被拒绝；测试断言 profiles.json 的 `source_kinds` 与 Schema 一致 | 已强制 |
| | 同一 revision 内容不同 | 契约文档 `:19` | 提供者语义，已写入文档，待后续实现验证 |
| | 多段媒体显式对齐 | if/then：≥2 段媒体时 status ∈ {unaligned, declared, verified}，单段时必须为 single_media；declared/verified 要求每段有 role + view_label（字符串）和 `alignment_evidence_ref`；3 个非法样例；P19/P21 被拒绝，P20 被接受 | 已强制；“unaligned 不得产出同步指标”属于提供者语义（契约文档 `:23`）；重复媒体见 S3 |
| | 媒体不含路径或 URL | media 项封闭，P17 被拒绝；token pattern 不允许 `/` 和 `:` | 已强制 |
| 3 提交幂等与 Profile | 同键同参 / 同键异参 | 契约文档 `:9` | 提供者语义，已写入文档，待后续实现验证 |
| | 未登记 Profile | 测试中的 `profile_errors`；非法样例 `submit-request--unknown-profile` | 由测试语义层强制（只用 Schema 时 P41 被接受，符合设计） |
| | 参数不符合登记 Schema | `parameters_schema` 校验；非法样例 `bad-parameters` | 由测试语义层强制 |
| | 输入不存在或不可用 | 契约文档 `:9`、错误码登记 | 提供者语义，已写入文档 |
| 4 生命周期单向且终态不可逆 | 非法状态迁移 | `TRANSITIONS` + `validate_event_history`（只用正向样例，变异测试证明会触发） | 部分（W3） |
| | 运行中取消 / 重复取消终态 | 契约文档 `:12` | 提供者语义，已写入文档 |
| | 失败必须带错误 | task 与 run 都有 `failed ⇒ required error`；非法样例 `task--failed-without-error`；P33 未登记码被拒绝 | 结构已强制；message 脱敏未强制（W1）；状态一致性不足（W5） |
| 5 事件连续 | 断点续取 / 缺口 | `sequence minimum 1`（P12 被拒绝）+ 测试断言连续（变异测试会触发） | 部分（W3）；重放一致属于提供者语义 |
| 6 版本清单与来源 | Mock 结果可识别 | `provenance.kind` enum（P30 被拒绝）；测试把结果和任务的 provenance 与 Profile `provenance_kind` 比对 | 语义层已强制，但缺负向用例（W3）；engine_build 前缀未强制（W4） |
| | 缺少版本清单 | 8 个子项全部必填，models 项要求 sha256；非法样例 `result--missing-manifest`；P29/P31 被拒绝 | 已强制 |
| 7 重跑不覆盖历史 | 同输入重跑 | 测试断言 rerun 指向不同任务且原任务为 succeeded；合法样例 `task--rerun` | 部分：只有同一 Profile 版本（目前只登记了一个），“新 Profile 版本”无法举例；“不覆盖”属于提供者语义 |
| 8 结果质量与可用性 | 不可用指标不得带值 | if/then/else；3 个非法样例；P09（value=null）被拒绝 | 已强制 |
| | 质量门禁阻断 | 结果顶层 `blocked ⇒ not contains available`（P28 被拒绝）；合法样例 `task--failed-quality-gate-blocked` | 已强制 |
| | 低置信度保留待复核 | severity/confidence/review_state 必填且为枚举（P24–P26 被拒绝）；阈值比较只在测试语义层 | 语义层已强制，但缺负向用例（W3） |
| | 未成功任务读取结果 | 契约文档 `:13` | 提供者语义，已写入文档 |
| | 证据只用引用 | evidence 项封闭，非法样例 `with-url`、`with-path`；P44 被拒绝 | 已强制；时间范围顺序未强制（W4） |
| 9 契约变更受控 | 一致性测试防止回归 | 所有合法样例必须通过；非法样例按文件名声明的位置、规则、字段失败；`test_invalid_example_coverage` | Schema 层已强制；语义层缺负向用例（W3） |
| | 登记新的业务 Profile | 契约文档 `:67` | 流程约束，已写入文档 |
| 10 Mock 与占位追踪 | 未登记的 Mock 标记 | 全仓扫描 + 临时目录负向用例；我在副本中注入 AG-M99、AG-M98、AG-M77 均失败 | 已强制 |
| | 开放条目缺少跟进信息 | placeholders.schema 的 if open then required；3 个参数化负向用例 | 已强制 |
| | 已替换条目仍有残留标记 | 扫描 + 负向用例；副本中把 AG-M04 改为 replaced 后报“已替换 ID AG-M04 残留” | 已强制 |
| | Mock 结果展示 | 契约文档 `:88` | 消费者语义，由 PU-3/ES-05 后续测试 |

## 复跑命令与结果

| 命令 | 实际结果 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 npx --yes @fission-ai/openspec@latest validate define-analysis-gateway-contract --strict` | `Change 'define-analysis-gateway-contract' is valid`，rc=0（CLI 2.3.0） |
| `OPENSPEC_TELEMETRY=0 npx --yes @fission-ai/openspec@latest validate --specs --strict` | `Totals: 7 passed, 0 failed (7 items)`，rc=0 |
| `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py -q` | `48 passed in 0.17s` |
| `python -m pytest`（全量） | `258 passed, 92 skipped in 58.77s`；跳过的都是 PostgreSQL（需 `--cloud-backend=postgresql`）和 RustFS 隔离 Job，符合预期 |
| `git diff --check origin/main...HEAD` | 无输出，rc=0 |
| Markdown 相对链接与锚点检查（脚本覆盖本 PR 改动的全部 .md，包括 Change 目录） | 60 个相对链接，0 个失效 |
| `gh api …/commits/472c2a1…/check-runs` | 两轮运行（pull_request #48050165427 和 push #48050156440），各含 `test`、`PostgreSQL 17 validation`、`Isolated media transfer (RustFS)`，全部 `completed / success`；`test` Job 日志为 `258 passed, 92 skipped` |

与 Apply 报告比对：48 passed、258 passed / 92 skipped、strict 结果完全一致。Apply 报告记录“42 个相对链接”，与我统计的 60 个口径不同（我包含了 Change 目录），两边均无失效链接。环境版本也不同（报告为 Python 3.13.13 / OpenSpec 1.16.0，我为 3.13.18 / 2.3.0），不影响结论。样例数 19 + 17 与实际一致。Apply 报告列出了仍为 Mock 的 9 项清单。tasks.md 的 20 项勾选与实际交付核对一致。6.4 要求的“PR 中通知 Mike”已做（PR 正文请求 `Tr-Div` 评审，requested_reviewers 中也有 Tr-Div），评审结论尚未给出。

## 反例探针结果表

探针脚本：`verification-evidence/scripts/probe.py`、`probe2.py`；探针 JSON：`verification-evidence/probes/`。只用仓库 Schema 校验（Draft 2020-12，本地 registry，开启 format_checker）。“GAP”表示应该拒绝但被接受。标注“仅 Schema”的项，设计上由测试语义层或提供者负责。

| # | 探针 | 实际 | 期望 | 判定 |
|---|---|---|---|---|
| P01 | 个人来源带 device_id | 拒绝 | 拒绝 | OK |
| P02 | 个人来源带 site_id | 拒绝 | 拒绝 | OK |
| P03 | 个人来源经 extensions 夹带 site_id/device_id | 接受 | 拒绝 | GAP（W2） |
| P04 | result 顶层 storage_path 字段 | 拒绝 | 拒绝 | OK |
| P05 | available 指标 value 为 https URL | 接受 | 拒绝 | GAP（W1） |
| P06 | available 指标 value 为本地路径 | 接受 | 拒绝 | GAP（W1） |
| P07 | 指标 unit 为 URL | 接受 | 拒绝 | GAP（W1） |
| P08 | result.extensions 中藏 storage_path/URL | 接受 | 拒绝 | GAP（W1，文档已声明由提供者负责） |
| P09 | available 指标 value=null | 拒绝 | 拒绝 | OK |
| P10 | mock.synthetic 结果 provenance=engine（仅 Schema） | 接受 | 由语义层拒绝 | 语义层能拦，但无负向用例（W3） |
| P11 | mock 结果 engine_build 无 mock 前缀 | 接受 | 拒绝 | GAP（W4，语义层也不拦） |
| P12 | 事件 sequence=0 | 拒绝 | 拒绝 | OK |
| P13 | 未知 source.kind | 拒绝 | 拒绝 | OK |
| P14 | extensions 非命名空间键 `debug` | 拒绝 | 拒绝 | OK |
| P15 | extensions 大写键 | 拒绝 | 拒绝 | OK |
| P16 | extensions 合法命名空间键 | 接受 | 接受 | OK |
| P17 | media 项带 url | 拒绝 | 拒绝 | OK |
| P18 | 未登记 media_ref_kind | 拒绝 | 拒绝 | OK |
| P19 | 多段媒体 status=single_media | 拒绝 | 拒绝 | OK |
| P20 | 多段媒体 unaligned 且无 view_label | 接受 | 接受 | OK |
| P21 | 单段媒体 status=unaligned | 拒绝 | 拒绝 | OK |
| P22 | 多段媒体 media_ref_id 重复 | 接受 | 拒绝 | GAP（S3） |
| P23 | 多段媒体 role+view_label 完全重复 | 接受 | 拒绝 | GAP（S3） |
| P24 | 诊断 confidence=1.5 | 拒绝 | 拒绝 | OK |
| P25 | 诊断 severity 未登记 | 拒绝 | 拒绝 | OK |
| P26 | 诊断缺 review_state | 拒绝 | 拒绝 | OK |
| P27 | 低置信度诊断标为 auto_confirmed（仅 Schema） | 接受 | 由语义层拒绝 | 语义层能拦，但无负向用例（W3） |
| P28 | 质量门禁 blocked 且含 available 指标 | 拒绝 | 拒绝 | OK |
| P29 | manifest 缺 provenance | 拒绝 | 拒绝 | OK |
| P30 | provenance.kind 未登记 | 拒绝 | 拒绝 | OK |
| P31 | model 缺 sha256 | 拒绝 | 拒绝 | OK |
| P32 | succeeded 任务带 error | 接受 | 拒绝 | GAP（W5） |
| P33 | 未登记错误码 | 拒绝 | 拒绝 | OK |
| P34 | error.message 含路径 | 接受 | 拒绝 | GAP（W1） |
| P35 | succeeded 任务的 latest_run=failed | 接受 | 拒绝 | GAP（W5） |
| P36 | queued 任务带已 succeeded 的 run | 接受 | 拒绝 | GAP（W5） |
| P37 | rerun_of_task_id 指向自身（仅 Schema） | 接受 | 由语义层拒绝 | 语义层能拦，但无负向用例（W3） |
| P38 | progress 事件缺 progress | 拒绝 | 拒绝 | OK |
| P39 | contract_version=2 | 拒绝 | 拒绝 | OK |
| P40 | 缺 contract | 拒绝 | 拒绝 | OK |
| P41 | 未登记 Profile（仅 Schema） | 接受 | 由语义层拒绝 | OK（有非法样例覆盖） |
| P42 | mock Profile 带业务参数（仅 Schema） | 接受 | 由语义层拒绝 | OK（有非法样例覆盖） |
| P43 | 提交请求核心字段夹带 stroke | 拒绝 | 拒绝 | OK |
| P44 | evidence 带原始帧 | 拒绝 | 拒绝 | OK |
| P45 | time_range 的 start_ms > end_ms | 接受 | 拒绝 | GAP（W4） |
| P46 | 非 UTC 时间 | 拒绝 | 拒绝 | OK |
| P47 | owner_ref 为手机号样式字符串 | 接受 | — | 无法用 Schema 判定（已知限制，不计问题） |
| P48 | 结果含 Profile 未登记的指标键（仅 Schema） | 接受 | 由语义层拒绝 | 语义层能拦，但无负向用例（W3） |
| P49 | 个人来源的媒体使用 edge_local_file | 接受 | 拒绝 | GAP（W2） |
| P50 | 顶层错误文档最小合法实例 | 接受 | 接受 | OK（但仓库无此类样例，S2） |
| P51 | 错误文档 contract_version=2 | 拒绝 | 拒绝 | OK |

### 语义检查变异测试（在 `/tmp/verify-copy` 副本中进行，原克隆未改动）

| 变异 | 结果 |
|---|---|
| 删除 `event--05-progress.json` | 失败：`事件编号存在缺口` |
| 在 succeeded 之后追加 sequence 8 的 running 事件 | 失败：`非法状态迁移 succeeded → running` |
| 把结果和任务的 provenance 改为 engine | 失败：`assert 'engine' == 'mock'` |
| 把 needs_review 诊断改为 auto_confirmed | 失败：`assert 'auto_confirmed' == 'needs_review'` |
| 把结果和任务的 engine_build 改为 `engine/1.0.0` | **通过**（48 passed），见 W4 |

## D11 Mock 追踪核查

- `placeholders.json` 含 AG-M01–AG-M09，共 9 条，全部 `open`。每条都有 `id/summary/reason/replacement/exit_criteria/owner/follow_up{task,notion_url}/status/example_files`。summary、reason、replacement、exit_criteria、owner 与 `mock-register.md` 表格逐字段比对，一致。
- `placeholders.schema.json`：open 条目必须有 replacement/exit_criteria/follow_up；ID pattern 为 `^AG-M[0-9]{2}$`；notion_url 必须是 `https://app.notion.com/p/` 开头。
- 扫描逻辑（`test_analysis_gateway_contract.py:214-249`）：全仓 `os.walk`，正则 `MOCK\((AG-M[0-9]{2})\)`；排除 `.git/.venv/venv/node_modules/__pycache__/.pytest_cache`、带 `pyvenv.cfg` 的目录、根 `var/` 和二进制文件。**未登记 ID 的检查覆盖包括 `openspec/changes/**` 在内的所有位置**（注入 `openspec/changes/x/a.md` 的 AG-M77 会失败）；只有“replaced 残留”检查豁免 `openspec/changes/**` 和 `placeholders.md`，符合 tasks 4.4。
- 临时目录负向用例：未登记 ID、replaced 残留、example_files 缺失，以及 3 个缺跟进字段的参数化用例，另有 1 个历史豁免的正向用例，都已存在。
- 实测注入：副本中向 `services/cloud/src/swimplatform/__init__.py` 追加 `# MOCK（AG-M99）: x`，测试失败（`AssertionError: 未登记 ID AG-M99: services/cloud/src/swimplatform/__init__.py`）；在根目录 `.ts` 文件注入 `// MOCK（AG-M98）` 也失败；把 AG-M04 改为 replaced 后报 `已替换 ID AG-M04 残留: docs/contracts/analysis-gateway-v1.md`。位于任意层级 `node_modules/` 下的标记被忽略，符合设计。
- 标记与登记：全部 36 份样例 JSON 都登记在至少一个条目的 `example_files` 中（脚本核对，无遗漏）；`profiles.json` 登记在 AG-M01 下；Schema 用 `$comment` 标注 AG-M02/M08/M09；契约文档和 ADR 用 Markdown 标记 M01–M09；测试代码在 4 处标了 AG-M01（其中 3 处语义不当，见 S1）。
- 当前仍为 open 的 AG-M 清单：

| ID | 内容 | 归属 |
|---|---|---|
| AG-M01 | Profile 只有 `mock.synthetic@1`，指标键只有 `mock.*` | 项目负责人（业务范围） |
| AG-M02 | 个人来源 `owner_ref`/`workspace_ref` 为不透明字符串 | ES-09 PU-5；负责人审批 |
| AG-M03 | Personal Workbench 使用 MockAnalysisGateway | ES-09 PU-4（Mike） |
| AG-M04 | Edge Runtime 使用 MockAnalysisWorker | ES-05（Mike） |
| AG-M05 | 无 HTTP 绑定，Cloud 无 AnalysisTask 表和路由 | 项目负责人（Cloud） |
| AG-M06 | 分析下发和结果上行未接入云边同步 | 项目负责人（云边同步） |
| AG-M07 | 结果接纳的服务身份未定义 | 项目负责人（安全） |
| AG-M08 | 只有 `report_data_ref`，没有报告结构 | 项目负责人（报告） |
| AG-M09 | `subject_refs` 为不透明引用 | 项目负责人（业务模型） |

所有条目的 follow_up 都指向同一张 Notion 跟进卡；本审查没有访问 Notion 核实卡片内容。

## 未验证项

- 提供者语义（输入 revision 冲突、幂等重放和冲突、取消竞态、事件重放一致、`get_result` 的状态限制、授权和脱敏）：当前没有实现，按设计由后续 Cloud、Mock、Edge 实现 Change 验证。
- 消费者展示“Mock / 非真实分析”标识：由 PU-3/ES-05 后续测试覆盖。
- Notion 跟进卡的内容和镜像状态：未访问。
- Mike（`Tr-Div`）的消费者评审结论：审查时尚未给出。ADR 0005 仍待批准。
- PostgreSQL 和 RustFS 用例在本地跳过，只依据 CI check-runs 的 success 结论（`test` Job 日志为 258 passed / 92 skipped）。
- 没有验证契约在其他语言（TypeScript、Pydantic 生成）中的可用性。
