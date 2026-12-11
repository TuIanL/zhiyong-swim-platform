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

已完成：1.2、1.3、1.5、2.2、2.3、2.5、5.2。

未完成：
- 1.4 待 Mike 确认 Q5 切换时间与历史未终结意图收口（负责人 TuIan 处理），2.6 依赖 1.4。
- 1.1 云边负责人评审结论未记录。
- 2.1 迁移保留历史数据的断言未逐项补齐。
- 2.4 PostgreSQL 17 双连接并发锁定指纹测试未写。
- 3.1 补签/Complete 与已锁定指纹不符的拒绝测试未写。
- 迁移 0005 的降级守卫只在 SQLite 有测试（`@pytest.mark.sqlite`），PostgreSQL 上未单独验证。
- 3.2 PostgreSQL 撤回/过期/取消与最终提交的竞态测试未写。
- 4.1、4.2、5.1 验收矩阵第 2–5 项仅部分覆盖，详见 Change 内 `verification.md`。
