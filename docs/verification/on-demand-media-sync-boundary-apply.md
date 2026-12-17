# 按需媒体同步边界 · Apply 报告

- Change：`openspec/changes/define-on-demand-media-sync-boundary`
- 分支：`claude/project-thread-p8jweu`（基于 Codex 提案提交 56fbd52）
- 实施方：Codex 起草主体改动（未提交），额度用尽后由 Claude Code 接手合入、补测试与文档（71136b9、306f9d3）
- 独立 Verify：尚未进行，须由另一会话复审，实施会话不自验

## 一、实施内容

| 范围 | 文件 | 说明 |
| --- | --- | --- |
| 领域逻辑 | `services/cloud/src/swimplatform/media_sync.py` | 请求 24 小时截止、过期/撤回、同采集 ready Asset 复用、单采集最多一个未终结传输 |
| 迁移 | `alembic/versions/20261211_0005_media_sync_requests.py` | 新表 `media_sync_requests`；`video_assets.source_capture_id`（仅 Edge 来源）；降级守卫：仍有请求或采集来源时拒绝降级 |
| API | `media.py`、`schemas.py` | 新增创建/查询/撤回三个接口；Edge 上传意图必须携带 `media_sync_request_id` 与 `capture_id`；首个意图同事务锁定 SHA-256 与大小 |
| 传输 | `media_transfer.py` | Edge 补签、确认、列表、Complete 与三个 worker 都复核请求；最终提交时请求转为 `fulfilled`；分片 URL TTL 不超过请求截止；最终指纹复核仅限 Edge 同步上传 |
| Mock | `placeholders.json`、`placeholders.md` | 登记 AG-M10：创建请求时暂不核对采集事实存在，代码处有 `# MOCK(AG-M10)`，替换目标为 M4.3 Inbox 的 `capture.recorded` |
| 契约 | `docs/contracts/openapi.json`、`cloud-capture-media.md` | 重新生成 OpenAPI（46 路径 / 60 操作），补 §3.1 按需同步门槛与错误码；表数 20 |
| 规格 | `specs/cloud-identity/spec.md` | 隔离库校验与表数 19→20，新增“拒绝有损降级”场景 |

## 二、实际执行的检查

| 命令 | 结果 |
| --- | --- |
| `python -m pytest`（services/cloud，SQLite） | 385 passed, 93 skipped（跳过项为需 PostgreSQL / RustFS 的用例） |
| `openspec validate define-on-demand-media-sync-boundary --strict` 及 9 份主规格 | 全部通过 |
| `git diff --check` | 无输出 |
| `grep -rn "upload-sessions" services/edge-runtime \| wc -l` | 0，Edge Runtime 目前没有调用上传意图接口，Q5 切换不影响现有 Edge 代码 |
| GitHub CI（PostgreSQL 17、RustFS） | 71136b9 上 PG 3 条、RustFS 1 条失败，已在 306f9d3 修复；306f9d3 上 PG 因一条 SQLite 专用测试未打标记被台账判为跳过，随后修正，结果以本报告所在提交的 CI 为准 |

71136b9 的失败原因：
- PG `test_media_finalize_races_preserve_serial_terminal_state`：Codex 在最终提交处新增的指纹复核对用户直传也生效，与 M3 既有行为冲突。改为仅对 Edge 同步上传复核，用户直传沿用 M3 校验作业的比对结果。
- RustFS `test_identical_bytes_from_two_devices_verify_as_distinct_assets`：仍按旧方式直接发 Edge 意图（422）。改为先建按需同步请求再上传。

## 三、tasks 状态

已完成：1.2、1.3、1.5、2.2、2.3、2.5、3.1、3.2、5.2。

未完成：
- 1.4 待 Mike 确认 Q5 切换时间与历史未终结意图收口（负责人 TuIan 处理），2.6 依赖 1.4。
- 1.1 云边负责人评审结论未记录。
- 2.1 迁移保留历史数据的断言未逐项补齐。
- 2.4 并发锁定指纹已在 PG 17 实测（`test_postgresql_media_sync.py`），但「事务中途失败回滚不可见」的专项断言未补，故仍未勾选。
- 迁移 0005 的降级守卫只在 SQLite 有测试（`@pytest.mark.sqlite`），PostgreSQL 上未单独验证。
- 4.1、4.2、5.1 验收矩阵第 2–5 项仅部分覆盖，详见 Change 内 `verification.md`。

## 四、独立 Verify 后的补充（2026-12-11）

独立复核报告：`/mnt/project-files/verify/on-demand-media-sync-apply-verify.md`（项目文件，未入库）。按其 B2、M1–M4 处理：

- B2：新增 `services/cloud/tests/test_postgresql_media_sync.py`，含 2.4 并发锁定指纹（两种模式）、3.2 撤回/取消与最终提交双连接两种顺序（4 组）、请求截止与最终提交两种先后（顺序执行）。
- M1：`cloud-capture-media.md` §9 写明存量 Edge 意图的当前收口实现，标为待 1.4 确认。
- M2：Notion「AG-M 登记表」卡补 AG-M10，Outbox/Inbox 卡注明承接与退出条件。
- M3：`verification.md` 矩阵第 6、7 项改为实际 CI 结果，第 2–5 项写明下一步位置与负责方。
- M4：3.1 异指纹拒绝测试（SQLite/PG 共享的补签用例，RustFS 的 Complete 用例）。
- S6：`default_sync_request` 补使用注意。
- 提交 c8a07a2 的 CI：test、PostgreSQL 17 validation、Isolated media transfer (RustFS) 三项 success。
- 合并前仍卡：B1（tasks 1.4）。2026-12-12 TuIan 说明目前只有开发、测试环境、没有真实场馆，存量意图按当前实现失败即可；同日按 TuIan 决定改为在 Notion 给 Mike 建提醒卡（https://app.notion.com/p/434f602574aa81c7aa33d9ea78119c7d），tasks 1.4 记为已通过 Notion 通知；切换时间即合并时间，由 TuIan 决定。S1–S5 建议项未处理。

## 剩余验证补齐（2026-12-13）

TuIan 同意先补验证。本轮在 `codex/on-demand-media-sync-verify@b5916c6` 工作区补齐 0004 → 0005 历史数据保留、同步约束、PG 降级守卫、首次绑定回滚与重试、换键并发、旧 Edge 上传收口和 ready 资产鉴权。新增 Cloud OpenAPI 快照比对。旧上传未准备对象时列分片曾返回 200，现将已有 Edge 同步检查移到空列表返回前，未终结旧上传返回 409 sync_request_required，保留终态查询。

- SQLite 完整入口 405 通过、0 失败、106 跳过。PostgreSQL 17.11 完整入口 327 通过、0 失败、184 跳过，必需场景全部通过，本轮容器已移除。Cloud 契约专项 162 通过。Change、9 份主规格 strict 及 `git diff --check` 均退出 0。
- RustFS 本机未跑（本机 ffprobe 8.1.2，应用钉 6.1.1）；同步 Asset 的原件一致性、复用、读权变化、未签名对象、Range 和下载断言在 [CI run 49115379838](https://github.com/TuIanL/zhiyong-swim-platform/actions/runs/49115379838)（提交 `3a1e587`）的 RustFS job 通过，同一 run 的 test 与 PostgreSQL 17 validation 也均 success。
- Claude 复核：同一环境独立复跑 SQLite 完整入口 405 通过 / 0 失败 / 106 跳过，与上一条一致；逐项解析 PG JUnit，新增用例在 PostgreSQL 17 上全部通过；改动只涉及测试、两份记录、tasks.md 和 `media_transfer.py` 的一处最小修复。
- 本轮勾选 2.1、2.6、4.1、4.2、5.1。2.4 缺 AnalysisGateway 输入快照运行时，保持未勾；S2 数据库层指纹防改待负责人决定；1.1 保持未勾，待 Mike 评审。未归档、未合并、未改 Notion。详见[七行矩阵、命令和环境](../../openspec/changes/define-on-demand-media-sync-boundary/verification.md)。
- 2026-12-16 负责人决定：2.4 的「AnalysisGateway 快照引用变化须新 revision」移交 AG-M05（登记在 [Notion｜AG-M 登记表](https://app.notion.com/p/430f602574aa81879d3bdd92af2f5cde)）后勾选 2.4；S2 不加数据库层防改，属有意取舍；G4 继续作为开放问题。1.1 仍待 Mike 评审签认。未归档、未合并。详见 [verification.md 第 5 节](../../openspec/changes/define-on-demand-media-sync-boundary/verification.md)。
