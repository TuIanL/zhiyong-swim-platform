# 云端分析任务 PR 1 第二批验证

[PR #28](https://github.com/TuIanL/zhiyong-swim-platform/pull/28) 从 9484689 继续。已通过 b634894 合入 main 的 1285556（PR #22），未引入 PR #25 内容。第一批历史记录附后。

## 同步 #25 与启动拒绝原因（基准 31b14f9）

- 普通合并提交 `6b2612f5e335dd4ff0bbf6c91c52f3b2a95534b5` 合入 main 的 `9daa8502129dd1baed6641a936d477a7461caf9e`。唯一冲突在网关文档，逐段比对两个父提交，完整保留「Edge HTTP 绑定与媒体描述」和「自由泳报告数据 v1」。Cloud 的 report-data.schema.json 与契约逐字节相同。通过 FastAPI `create_app().openapi()` 生成快照，只增加 `Gateway_report-data`，路径仍为 61 条。增加拒绝原因后再次生成，字节不变。
- TuIan 于 2026-12-26 决定先实施，Mike 待确认。仅在任务锁内原有两个启动拒绝点填充 `detail.details.extensions["zhiyong.transition_reason"]`。优先级为 failed、cancelled、cancel_pending、attempt_not_allowed。任务 2.5、2.6、2.7 仍未勾选，AG-M05 保持 open。未实施任务组 3、4。
- `test_start_rejection_priority` 覆盖启动前后失败、未启动即取消、待取消以及普通排队、运行中、已成功任务的 attempt=2。`test_start_cancel_beyond_poll_limit` 验证三个取消只返回一个时，其余两个均可确认。`test_rejected_start_key_rechecked` 覆盖同键重判、确认重放以及 failures 先到。`test_started_replay_current_state` 校验三种 200 重放的原事件、当前状态和取消时间。
- `test_transition_reason_only_on_start` 验证 stale_run 和其他操作的拒绝不带新字段。加强 `test_matrix`、`test_rejections`、`test_pending_cancel_blocks_start_until_ack`，检查鉴权、完整错误响应及写入。共享测试用任务快照、事件和八张分析表计数核对拒绝无写入。
- `test_pg_start_cancel_order[True]` 取消先到，启动返回 409 cancel_pending，未产生 Run。`test_pg_start_cancel_order[False]` 启动先到，返回 200，最终为 running 且有取消时间。

| 命令 | 实际输出 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate add-cloud-analysis-task-and-report --strict` | Change 'add-cloud-analysis-task-and-report' is valid |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | Totals: 10 passed, 0 failed (10 items) |
| `python -m pytest` | 515 passed, 200 skipped, 202 warnings in 69.71s (0:01:09) |
| `python scripts/test-postgresql.py` | 507 passed, 208 skipped in 180.68s (0:03:00)，shared=326，postgresql=181 |
| `git diff --check` | 无输出 |

PostgreSQL 17.11 运行 `7472978188f5d2da`，passed，removed。JUnit 确认 14 个新增共享用例、2 个新增并发用例和 3 个加强用例全部通过。两组持锁、等待和监控 PID 分别为 459/460/461 和 467/468/469，均观测到 Lock/transactionid。SQLite 警告为日期适配器弃用提示。RustFS 由独立 CI 作业验证。

## 第二批独立复核修复（基准 b634894）

- F1 取消前先检查机构和场馆权限，保留锁后身份与会话授权复核。`test_cancel_hides_task` 对非成员、无场馆权限的 Coach、无 S-read 的 Coach 分别比较真实与随机任务 ID，均为 404 且响应体逐字节相同，任务行、事件及各分析表行数不变。
- F2 在 safe_message 拒绝 U+0000。`test_cancel_rejects_nul`、`test_edge_error_rejects_nul` 验证取消原因与运行失败消息均返回 422 validation_failed，任务与事件不变。
- F3 从登记表取 Profile 标识与整数版本，查询与计算幂等指纹前统一两个 UUID。`test_create_normalizes_profile_and_ids` 覆盖 1.0 与 1 同键重放、保存和响应的版本类型、大写采集与重跑 ID。
- `test_pending_cancel_blocks_start_until_ack` 验证待取消任务拒绝启动（409 invalid_state_transition），收到 cancel-ack 后返回 200 cancelled，未产生 Run。

| 命令 | 实际输出 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate add-cloud-analysis-task-and-report --strict` | Change 'add-cloud-analysis-task-and-report' is valid |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | Totals: 9 passed, 0 failed (9 items) |
| `python -m pytest` | 493 passed, 198 skipped, 202 warnings in 85.46s |
| `python scripts/test-postgresql.py` | 491 passed, 200 skipped in 198.00s，shared=312，postgresql=179 |
| `git diff --check` | 无输出 |

PG17 运行 447bc1d38712a044，passed，removed。JUnit 已核对上述 7 个共享用例均执行通过，必需场景跳过 0。OpenAPI 快照与运行时一致。迁移、任务勾选与 AG-M05 状态保持不变。

## 决定与验收边界

- [Tr-Div 于 2026-12-24 确认 Q6 选 A](https://github.com/TuIanL/zhiyong-swim-platform/pull/28#issuecomment-8039418101)。拼接成品使用独立 camera Device，任务仅消费一条 applied capture.recorded。此确认不批准合并。
- [Tr-Div 核验记录](https://github.com/TuIanL/zhiyong-swim-platform/pull/28#issuecomment-8040345940) 复用 Cloud 与 Node.js 参考证据，5 个正例与 9 个反例已核对。Edge Runtime 还没有实际 AnalysisResult 摘要生产路径。2.5 ⑫、2.6、2.7 等待接入后跨端复验及 AG-M05 退出条件满足。AG-M05、06、08、09 均 open。
- 已勾选 1.1–1.3、2.1–2.4。未提供 User 列表、事件查询、报告或发布接口。仅按原样保存结果内的 report_data_ref。
- 0008 在第一批媒体表之上新增 analysis_inputs、analysis_tasks、analysis_runs、analysis_events、analysis_keys、analysis_results、analysis_receipts、analysis_audit 和节点轮询索引。每个 Task 只允许一个 Run。降级前逐表检查。已运行第一批 0008 的临时库须重新建隔离库验证，Alembic 不会自动重放同 revision。
- S1–S4 依次对应 test_sha、test_numbers、test_newlines、test_pool。测试配置 SWIM_ANALYSIS_MOCK_ENABLED 默认关闭，开启仅允许 development 或 isolated-test。test_explicit_mock 使用已登记的合成样例。

## 2.5 测试对应

测试位于 services/cloud/tests/test_analysis_tasks.py、test_analysis_descriptor.py 和 test_analysis_result_ingest_guard.py。

| 项 | 证据 |
| --- | --- |
| ① | test_runtime_contract、test_creation、test_success、test_analysis_writes，运行时按本地注册的 Schema 校验 |
| ② | test_success，同摘要原收据、无新增行及成功结束事件重放 |
| ③ | test_success，修改扩展且重算摘要后 result_conflict |
| ④ | test_rejections，failed 与过期 attempt 同时满足 |
| ⑤ | test_step_four、test_bad_result，Schema、语义、摘要、测试开关、个人来源。个人来源仅在校验函数输入处验证，正式创建只产生 venue_capture |
| ⑥ | test_rejections，Profile 与输入双错先判输入 |
| ⑦ | test_success、test_run_identity，逐项绑定错误、首字段和行数。输入与清单在 result 内，修改时同步重算摘要才能到达绑定检查，原摘要不变的篡改先被第④步拒绝 |
| ⑧ | test_matrix、test_edge_boundaries、test_roles、test_auth_and_envelope、test_projection、test_analysis_writes、test_guard_detects_mounted_analysis_result_write_routes |
| ⑨ | test_pool、test_auth_and_envelope、test_creation、test_success |
| ⑩ | test_rejections，错误摘要不写入 |
| ⑪ | test_jcs_vectors，Cloud 及独立 Node.js 参考实现 |
| ⑫ | test_jcs_vectors 只完成参考向量核对，Edge 实际生产路径待复验 |

test_rollback 分别在结果、收据、审计、Run、两次事件、Task 写入后抛错，检查行数及后续重试。test_cancel_and_failure 覆盖无 Run 取消和运行前失败。test_analysis_outside_sync 固定同步白名单。test_pg_locks 在事件、首次提交、同摘要重放分别断言 SQL 行锁顺序 TrainingSession → AnalysisTask → AnalysisRun → EdgeNode → EdgeCredential。

## PostgreSQL 17 竞态

test_pg_races 与 test_pg_descriptor 从正式分配和 Edge HTTP 创建事实。每组交换先提交方，两个不同业务后端与独立监控后端通过 pg_stat_activity 及阻塞 PID 证明 Lock 等待，锁超时、死锁和测试超时不重试。

| 场景 | 断言 |
| --- | --- |
| 同键创建、并发开始、重复结果 | 两次成功响应一致，分别只写一项任务、一次运行、一套结果 |
| 结果与取消确认、结果与失败 | 先提交方成功，另一方 409 invalid_state_transition，不覆盖终态 |
| 凭据撤销与结果 | 先撤销则结果 401，先接纳则保留结果 |
| 不同媒体描述 | 先登记 201、后登记 409 |

| 用例 | 持锁 PID | 等待 PID | 监控 PID | 实际等待 |
| --- | --- | --- | --- | --- |
| `test_pg_descriptor[False]` | 105 | 106 | 107 | Lock/transactionid |
| `test_pg_descriptor[True]` | 114 | 115 | 116 | Lock/transactionid |
| `test_pg_races[create-True]` | 200 | 201 | 202 | Lock/transactionid |
| `test_pg_races[create-False]` | 208 | 209 | 210 | Lock/transactionid |
| `test_pg_races[start-True]` | 216 | 217 | 218 | Lock/transactionid |
| `test_pg_races[start-False]` | 224 | 225 | 226 | Lock/transactionid |
| `test_pg_races[duplicate-True]` | 232 | 233 | 234 | Lock/transactionid |
| `test_pg_races[duplicate-False]` | 240 | 241 | 242 | Lock/transactionid |
| `test_pg_races[cancelled-True]` | 248 | 249 | 250 | Lock/transactionid |
| `test_pg_races[cancelled-False]` | 256 | 257 | 258 | Lock/transactionid |
| `test_pg_races[failed-True]` | 264 | 265 | 266 | Lock/transactionid |
| `test_pg_races[failed-False]` | 272 | 273 | 274 | Lock/transactionid |
| `test_pg_races[revoke-True]` | 280 | 281 | 282 | Lock/transactionid |
| `test_pg_races[revoke-False]` | 288 | 289 | 290 | Lock/transactionid |

## 第二批命令输出

- `OPENSPEC_TELEMETRY=0 openspec validate add-cloud-analysis-task-and-report --strict` 返回 Change 'add-cloud-analysis-task-and-report' is valid。
- `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` 返回 Totals: 9 passed, 0 failed (9 items)。
- `python -m pytest` 初轮 482 passed, 198 skipped，最终 486 passed, 198 skipped, 202 warnings in 77.93s。跳过 PG 专属及隔离存储，警告为 SQLite 日期适配器弃用提示。
- `python scripts/test-postgresql.py` 初轮 480 passed, 200 skipped。补充四个共享测试后完整重跑，独立输出参数为 `--junit var/second.xml --summary var/second.json --run-file var/second-run.json --basetemp var/second-pg --instance-log var/second-instance.log`。最终 484 passed, 200 skipped in 228.21s，shared=305，postgresql=179，必需跳过 0。运行 16865ba3c32a9779，passed，removed。跳过 SQLite 专属及 RustFS。RustFS 以 [CI](https://github.com/TuIanL/zhiyong-swim-platform/pull/28/checks) 为准。
- `git diff --check` 无输出。独立构建并安装 wheel 后成功加载 10 份 Schema、61 个 OpenAPI 路径，317 个本地引用可解析。

## Edge 请求与响应实录

下列 JSON 从隔离 HTTP 测试 test_success、test_creation、test_cancel_and_failure 采集，各用例的 ID 独立。所用自由泳结果来自契约样例，不代表 Edge 真实推理。省略 Authorization 头，调用时须提供 Bearer EdgeCredential。events 还须提供 Idempotency-Key，每个新事件使用独立键，重发保留原键。成功结束示例为接纳后的重放。

<details>
<summary>media-descriptor · PUT /api/v1/edge/analysis/captures/40a18ac5-4ee3-4ce6-8f3e-d4c1ebbf7043/media-descriptor → 201</summary>

请求体

```json
{
  "session_id": "d5359553-bf89-43c3-b3f8-3351fa41a173",
  "device_id": "29003746-2b14-4dad-80a3-d8e4fe5a6972",
  "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "size_bytes": 123,
  "container": "mp4",
  "video_codec": "h264",
  "duration_ms": 1000,
  "frame_rate": {
    "num": 30,
    "den": 1
  },
  "width": 1920,
  "height": 1080
}
```

响应体

```json
{
  "session_id": "d5359553-bf89-43c3-b3f8-3351fa41a173",
  "device_id": "29003746-2b14-4dad-80a3-d8e4fe5a6972",
  "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "size_bytes": 123,
  "container": "mp4",
  "video_codec": "h264",
  "duration_ms": 1000,
  "frame_rate": {
    "num": 30,
    "den": 1
  },
  "width": 1920,
  "height": 1080,
  "capture_id": "40a18ac5-4ee3-4ce6-8f3e-d4c1ebbf7043"
}
```

</details>

<details>
<summary>run_started · POST /api/v1/edge/analysis/tasks/dc48d330-43d5-4c4e-b4f2-44f0810aa313/events → 200</summary>

请求体

```json
{
  "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
  "attempt": 1,
  "type": "run_started",
  "version_manifest": {
    "pipeline": {
      "id": "freestyle.basic",
      "version": "1"
    },
    "models": [
      {
        "name": "fixture",
        "version": "1",
        "sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
      }
    ],
    "pose_schema": "COCO-17",
    "metrics_schema_version": "1",
    "diagnostics_rule_version": "1",
    "report_schema_version": "1",
    "engine_build": "freestyle-example",
    "provenance": {
      "kind": "engine"
    }
  }
}
```

响应体

```json
{
  "task": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "dc48d330-43d5-4c4e-b4f2-44f0810aa313",
    "analysis_profile": {
      "profile_id": "freestyle.basic",
      "profile_version": 1
    },
    "input": {
      "input_id": "e6b071df-5271-4d43-9373-7da5130bc7e6",
      "input_revision": 1
    },
    "created_at": "2026-12-25T05:15:45.495400Z",
    "updated_at": "2026-12-25T05:15:45.505724Z",
    "state": "running",
    "latest_run": {
      "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
      "attempt": 1,
      "state": "running",
      "started_at": "2026-12-25T05:15:45.505724Z",
      "version_manifest": {
        "pipeline": {
          "id": "freestyle.basic",
          "version": "1"
        },
        "models": [
          {
            "name": "fixture",
            "version": "1",
            "sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
          }
        ],
        "pose_schema": "COCO-17",
        "metrics_schema_version": "1",
        "diagnostics_rule_version": "1",
        "report_schema_version": "1",
        "engine_build": "freestyle-example",
        "provenance": {
          "kind": "engine"
        }
      }
    }
  },
  "session_id": "d5359553-bf89-43c3-b3f8-3351fa41a173",
  "capture_id": "40a18ac5-4ee3-4ce6-8f3e-d4c1ebbf7043",
  "cancel_requested_at": null,
  "event": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "dc48d330-43d5-4c4e-b4f2-44f0810aa313",
    "sequence": 4,
    "occurred_at": "2026-12-25T05:15:45.505724Z",
    "type": "run_started",
    "payload": {
      "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
      "attempt": 1
    }
  }
}
```

</details>

<details>
<summary>progress · POST /api/v1/edge/analysis/tasks/dc48d330-43d5-4c4e-b4f2-44f0810aa313/events → 200</summary>

请求体

```json
{
  "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
  "attempt": 1,
  "type": "progress",
  "progress": {
    "stage": "detect",
    "fraction": 0.5
  }
}
```

响应体

```json
{
  "task": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "dc48d330-43d5-4c4e-b4f2-44f0810aa313",
    "analysis_profile": {
      "profile_id": "freestyle.basic",
      "profile_version": 1
    },
    "input": {
      "input_id": "e6b071df-5271-4d43-9373-7da5130bc7e6",
      "input_revision": 1
    },
    "created_at": "2026-12-25T05:15:45.495400Z",
    "updated_at": "2026-12-25T05:15:45.505724Z",
    "state": "running",
    "latest_run": {
      "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
      "attempt": 1,
      "state": "running",
      "started_at": "2026-12-25T05:15:45.505724Z",
      "version_manifest": {
        "pipeline": {
          "id": "freestyle.basic",
          "version": "1"
        },
        "models": [
          {
            "name": "fixture",
            "version": "1",
            "sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
          }
        ],
        "pose_schema": "COCO-17",
        "metrics_schema_version": "1",
        "diagnostics_rule_version": "1",
        "report_schema_version": "1",
        "engine_build": "freestyle-example",
        "provenance": {
          "kind": "engine"
        }
      }
    }
  },
  "session_id": "d5359553-bf89-43c3-b3f8-3351fa41a173",
  "capture_id": "40a18ac5-4ee3-4ce6-8f3e-d4c1ebbf7043",
  "cancel_requested_at": null,
  "event": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "dc48d330-43d5-4c4e-b4f2-44f0810aa313",
    "sequence": 5,
    "occurred_at": "2026-12-25T05:15:45.523839Z",
    "type": "progress",
    "progress": {
      "stage": "detect",
      "fraction": 0.5
    }
  }
}
```

</details>

<details>
<summary>result · POST /api/v1/edge/analysis/tasks/dc48d330-43d5-4c4e-b4f2-44f0810aa313/result → 200</summary>

请求体

```json
{
  "contract": "analysis-gateway",
  "contract_version": 1,
  "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
  "attempt": 1,
  "input_id": "e6b071df-5271-4d43-9373-7da5130bc7e6",
  "input_revision": 1,
  "analysis_task_id": "dc48d330-43d5-4c4e-b4f2-44f0810aa313",
  "analysis_profile": {
    "profile_id": "freestyle.basic",
    "profile_version": 1
  },
  "result_digest": "5ce974bf5e1e0669e8b980c9e3336cd1b12674a60768e3c5e5a4f6db1ebeb9df",
  "result": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "dc48d330-43d5-4c4e-b4f2-44f0810aa313",
    "input": {
      "input_id": "e6b071df-5271-4d43-9373-7da5130bc7e6",
      "input_revision": 1
    },
    "analysis_profile": {
      "profile_id": "freestyle.basic",
      "profile_version": 1
    },
    "version_manifest": {
      "pipeline": {
        "id": "freestyle.basic",
        "version": "1"
      },
      "models": [
        {
          "name": "fixture",
          "version": "1",
          "sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
        }
      ],
      "pose_schema": "COCO-17",
      "metrics_schema_version": "1",
      "diagnostics_rule_version": "1",
      "report_schema_version": "1",
      "engine_build": "freestyle-example",
      "provenance": {
        "kind": "engine"
      }
    },
    "quality_gate": {
      "status": "passed",
      "checks": [
        {
          "check_key": "freestyle.core",
          "status": "passed",
          "detail_code": "sufficient"
        }
      ]
    },
    "metrics": [
      {
        "metric_key": "freestyle.cycle_rate",
        "unit": "{cycle}.min-1",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 30
      },
      {
        "metric_key": "freestyle.left_elbow_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 115
      },
      {
        "metric_key": "freestyle.right_elbow_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "occluded"
      },
      {
        "metric_key": "freestyle.left_knee_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 155
      },
      {
        "metric_key": "freestyle.right_knee_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "occluded"
      },
      {
        "metric_key": "freestyle.speed",
        "unit": "m.s-1",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "uncalibrated"
      },
      {
        "metric_key": "freestyle.stroke_length",
        "unit": "m",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "uncalibrated"
      }
    ],
    "diagnostics": [
      {
        "diagnostic_key": "freestyle.visibility",
        "rule_version": "1",
        "severity": "minor",
        "confidence": 0.4,
        "review_state": "needs_review",
        "metric_refs": [
          "freestyle.right_elbow_mean"
        ],
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ]
      }
    ],
    "evidence": [
      {
        "evidence_id": "00000000-0000-0000-0000-000000000046",
        "kind": "time_range",
        "media_ref_id": "00000000-0000-0000-0000-00000000000a",
        "start_ms": 0,
        "end_ms": 10000
      }
    ],
    "report_data_ref": {
      "artifact_id": "00000000-0000-0000-0000-000000000047",
      "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      "report_schema_version": "1"
    },
    "extensions": {
      "zhiyong.test": {
        "value": 1
      }
    }
  }
}
```

响应体

```json
{
  "contract": "analysis-gateway",
  "contract_version": 1,
  "analysis_task_id": "dc48d330-43d5-4c4e-b4f2-44f0810aa313",
  "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
  "attempt": 1,
  "result_digest": "650be22b5d8671d1b050ebcceea8776c0ab3210866cfd2bba44ffe53b056d8e0",
  "review_state": "pending_review",
  "accepted_at": "2026-12-25T05:15:45.531646Z",
  "provenance_kind": "engine"
}
```

</details>

<details>
<summary>run_finished · POST /api/v1/edge/analysis/tasks/dc48d330-43d5-4c4e-b4f2-44f0810aa313/events → 200</summary>

请求体

```json
{
  "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
  "attempt": 1,
  "type": "run_finished",
  "state": "succeeded"
}
```

响应体

```json
{
  "task": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "dc48d330-43d5-4c4e-b4f2-44f0810aa313",
    "analysis_profile": {
      "profile_id": "freestyle.basic",
      "profile_version": 1
    },
    "input": {
      "input_id": "e6b071df-5271-4d43-9373-7da5130bc7e6",
      "input_revision": 1
    },
    "created_at": "2026-12-25T05:15:45.495400Z",
    "updated_at": "2026-12-25T05:15:45.531646Z",
    "state": "succeeded",
    "latest_run": {
      "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
      "attempt": 1,
      "state": "succeeded",
      "started_at": "2026-12-25T05:15:45.505724Z",
      "version_manifest": {
        "pipeline": {
          "id": "freestyle.basic",
          "version": "1"
        },
        "models": [
          {
            "name": "fixture",
            "version": "1",
            "sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
          }
        ],
        "pose_schema": "COCO-17",
        "metrics_schema_version": "1",
        "diagnostics_rule_version": "1",
        "report_schema_version": "1",
        "engine_build": "freestyle-example",
        "provenance": {
          "kind": "engine"
        }
      },
      "finished_at": "2026-12-25T05:15:45.531646Z"
    }
  },
  "session_id": "d5359553-bf89-43c3-b3f8-3351fa41a173",
  "capture_id": "40a18ac5-4ee3-4ce6-8f3e-d4c1ebbf7043",
  "cancel_requested_at": null,
  "event": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "dc48d330-43d5-4c4e-b4f2-44f0810aa313",
    "sequence": 6,
    "occurred_at": "2026-12-25T05:15:45.531646Z",
    "type": "run_finished",
    "payload": {
      "analysis_run_id": "776dba1a-78af-4eba-8b8d-b41d2527d886",
      "attempt": 1,
      "state": "succeeded"
    }
  }
}
```

</details>

<details>
<summary>assignments · GET /api/v1/edge/analysis/assignments → 200</summary>

响应体

```json
{
  "assignments": [
    {
      "task": {
        "contract": "analysis-gateway",
        "contract_version": 1,
        "analysis_task_id": "d197171e-9f72-4b4d-8a4f-94957663c694",
        "analysis_profile": {
          "profile_id": "freestyle.basic",
          "profile_version": 1
        },
        "input": {
          "input_id": "26ca3189-1433-442c-94ec-e43ce13ad809",
          "input_revision": 1
        },
        "created_at": "2026-12-25T05:15:45.871144Z",
        "updated_at": "2026-12-25T05:15:45.871144Z",
        "state": "queued",
        "rerun_of_task_id": "e2600dae-f4c1-4c2a-8b4d-9d70dd719395"
      },
      "session_id": "239fea55-07f1-44b9-9159-aace909ea0fe",
      "capture_id": "efd66e3c-7d29-43c6-a2fd-f08ca4423095",
      "cancel_requested_at": null,
      "snapshot": {
        "contract": "analysis-gateway",
        "contract_version": 1,
        "input_id": "26ca3189-1433-442c-94ec-e43ce13ad809",
        "input_revision": 1,
        "created_at": "2026-12-25T05:15:45.854357Z",
        "source": {
          "tenant_id": "53bd8cd1-2eb2-4df2-b561-0aecf97a4105",
          "site_id": "2f729f9a-ffd4-477c-be15-24a55cddabb7",
          "session_id": "239fea55-07f1-44b9-9159-aace909ea0fe",
          "edge_node_id": "cf25a5ab-aa28-4c40-bf0f-d2fd15a85b08",
          "device_id": "79b31bf8-f456-439e-9ecb-d76a6c09f5df",
          "capture_id": "efd66e3c-7d29-43c6-a2fd-f08ca4423095",
          "kind": "venue_capture"
        },
        "media": [
          {
            "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "size_bytes": 123,
            "container": "mp4",
            "video_codec": "h264",
            "duration_ms": 1000,
            "frame_rate": {
              "num": 30,
              "den": 1
            },
            "width": 1920,
            "height": 1080,
            "media_ref_id": "efd66e3c-7d29-43c6-a2fd-f08ca4423095",
            "media_ref_kind": "edge_local_file",
            "role": "stitched_side"
          }
        ],
        "media_alignment": {
          "status": "single_media"
        }
      },
      "analysis_profile": {
        "profile_id": "freestyle.basic",
        "profile_version": 1
      },
      "parameters": {
        "stroke": "freestyle",
        "view": "side"
      }
    },
    {
      "task": {
        "contract": "analysis-gateway",
        "contract_version": 1,
        "analysis_task_id": "e2600dae-f4c1-4c2a-8b4d-9d70dd719395",
        "analysis_profile": {
          "profile_id": "freestyle.basic",
          "profile_version": 1
        },
        "input": {
          "input_id": "26ca3189-1433-442c-94ec-e43ce13ad809",
          "input_revision": 1
        },
        "created_at": "2026-12-25T05:15:45.854357Z",
        "updated_at": "2026-12-25T05:15:45.854357Z",
        "state": "queued"
      },
      "session_id": "239fea55-07f1-44b9-9159-aace909ea0fe",
      "capture_id": "efd66e3c-7d29-43c6-a2fd-f08ca4423095",
      "cancel_requested_at": null,
      "snapshot": {
        "contract": "analysis-gateway",
        "contract_version": 1,
        "input_id": "26ca3189-1433-442c-94ec-e43ce13ad809",
        "input_revision": 1,
        "created_at": "2026-12-25T05:15:45.854357Z",
        "source": {
          "tenant_id": "53bd8cd1-2eb2-4df2-b561-0aecf97a4105",
          "site_id": "2f729f9a-ffd4-477c-be15-24a55cddabb7",
          "session_id": "239fea55-07f1-44b9-9159-aace909ea0fe",
          "edge_node_id": "cf25a5ab-aa28-4c40-bf0f-d2fd15a85b08",
          "device_id": "79b31bf8-f456-439e-9ecb-d76a6c09f5df",
          "capture_id": "efd66e3c-7d29-43c6-a2fd-f08ca4423095",
          "kind": "venue_capture"
        },
        "media": [
          {
            "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "size_bytes": 123,
            "container": "mp4",
            "video_codec": "h264",
            "duration_ms": 1000,
            "frame_rate": {
              "num": 30,
              "den": 1
            },
            "width": 1920,
            "height": 1080,
            "media_ref_id": "efd66e3c-7d29-43c6-a2fd-f08ca4423095",
            "media_ref_kind": "edge_local_file",
            "role": "stitched_side"
          }
        ],
        "media_alignment": {
          "status": "single_media"
        }
      },
      "analysis_profile": {
        "profile_id": "freestyle.basic",
        "profile_version": 1
      },
      "parameters": {
        "stroke": "freestyle",
        "view": "side"
      }
    }
  ],
  "cancellations": []
}
```

</details>

<details>
<summary>cancel-ack · POST /api/v1/edge/analysis/tasks/58857102-2bb1-479d-8848-f6390e6e0e71/cancel-ack → 200</summary>

请求体

```json
{}
```

响应体

```json
{
  "task": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "58857102-2bb1-479d-8848-f6390e6e0e71",
    "analysis_profile": {
      "profile_id": "freestyle.basic",
      "profile_version": 1
    },
    "input": {
      "input_id": "f4c7ed92-56ac-4338-8ebf-48075426b0e3",
      "input_revision": 1
    },
    "created_at": "2026-12-25T05:15:46.117025Z",
    "updated_at": "2026-12-25T05:15:46.137347Z",
    "state": "cancelled"
  },
  "session_id": "bc04f1bc-15fa-4297-b4d8-a5e10bec1c4c",
  "capture_id": "191fa641-e2c9-4d23-aa21-192438c1f46e",
  "cancel_requested_at": "2026-12-25T05:15:46.127210Z",
  "event": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "58857102-2bb1-479d-8848-f6390e6e0e71",
    "sequence": 3,
    "occurred_at": "2026-12-25T05:15:46.137347Z",
    "type": "state_changed",
    "state": "cancelled"
  }
}
```

</details>

<details>
<summary>failures · POST /api/v1/edge/analysis/tasks/b18636f7-85f4-4969-9e11-cf35061a238a/failures → 200</summary>

请求体

```json
{
  "error": {
    "code": "input_unavailable",
    "message": "执行中断",
    "retryable": false
  }
}
```

响应体

```json
{
  "task": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "b18636f7-85f4-4969-9e11-cf35061a238a",
    "analysis_profile": {
      "profile_id": "freestyle.basic",
      "profile_version": 1
    },
    "input": {
      "input_id": "f4c7ed92-56ac-4338-8ebf-48075426b0e3",
      "input_revision": 1
    },
    "created_at": "2026-12-25T05:15:46.144407Z",
    "updated_at": "2026-12-25T05:15:46.151114Z",
    "state": "failed",
    "error": {
      "code": "input_unavailable",
      "message": "执行中断",
      "retryable": false
    }
  },
  "session_id": "bc04f1bc-15fa-4297-b4d8-a5e10bec1c4c",
  "capture_id": "191fa641-e2c9-4d23-aa21-192438c1f46e",
  "cancel_requested_at": null,
  "event": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "b18636f7-85f4-4969-9e11-cf35061a238a",
    "sequence": 3,
    "occurred_at": "2026-12-25T05:15:46.151114Z",
    "type": "state_changed",
    "state": "failed"
  }
}
```

</details>

---

# 云端分析任务 PR 1 第一批验证

[Draft PR #28](https://github.com/TuIanL/zhiyong-swim-platform/pull/28) 沿用方案 6dcbe1a，普通合入 86b21ef，祖先检查包含 9ac7231。Q6 等 Tr-Div 对本 PR 第 1 条确认，PR #25 的 Q6 不适用。

## 来源和迁移

核实合并后的 0007 SHA-256 为 `01a6131fc411814df661045da1ebb2eecaeb03254df631302758b5f6554b2983`，已登记到 PUBLISHED_DIGESTS。20261223_0008 直接接在 20261220_0007 后，只新增 analysis_media_descriptors。event_id 主键引用 sync_inbox，唯一约束覆盖 tenant_id、site_id、edge_node_id、session_id、capture_id。登记内容包含声明的设备。已有数据时拒绝降级。

登记使用无锁预鉴权，锁定 Session 后按 Node、Credential 顺序重验，按上述五项和 device_id 查询 applied 的 capture.recorded。只读不可变收据，不改变采集或同步流。所有采集均由 User 分配与 Edge HTTP 构造。

## 已执行的检查

- test_runtime_contract 逐字节对照 10 份 Schema 与 profiles.json，校验有效样例、版本清单、格式和未登记的远端引用。临时目录构建 wheel，以 pip --target 独立安装并从安装目录加载 10 份 Schema、验证 Profile 和 UTC 时间。
- test_auth_and_envelope、test_projection 覆盖非法请求先鉴权、错误脱敏、未接纳、冲突、其他节点、跨场馆、错误声明、原样重放及异内容冲突。test_sqlite_descriptor_downgrade 覆盖分块超限、恰好 65536 字节及非空降级。
- test_pg_descriptor[False] 和 [True] 由 controlled / SyncRace 在两条业务连接交换先后顺序，独立监控连接确认 Lock 等待，要求先写 201、后写 409，非空拒绝降级且仅存一条。无应用重试。
- test_analysis_outside_sync 固定同步 v1 三种事件、登记认证与响应码。原结果路由守卫仅放行封闭的媒体描述接口，继续检查挂载子应用。
- Node.js v24.15.0 使用 JSON.parse、递归 Object.keys().sort()、JSON.stringify 和 node:crypto 生成独立参照。test_jcs_vectors 对 5 条有效输入逐条比对字节与 SHA-256，全部一致，9 条非法输入全部拒绝。test_mock_result_submission_and_receipt 使用正式 JCS 重算既有样例。

## 验收范围

任务 1.1、1.3 已勾选。1.2、2.1 剩余部分及 2.2–2.5 待 Q6 确认后继续。2.5 的①目前只有 Schema 检查，②–⑦及⑩等待提交与接纳，⑧⑨只覆盖登记，⑪已由 test_jcs_vectors 覆盖，⑫待 Edge 回贴。2.6、2.7 保留未勾。AG-M05、06、08、09 均为 open。报告和查询留给 PR 2。

## 命令和结果

首轮只设置 PYTHONPATH，隔离子进程 python -I 无法导入项目，test_installed_package 失败。默认套件 1 failed, 467 passed, 185 skipped，PG 1 failed, 453 passed, 199 skipped。随后在临时虚拟环境执行可编辑安装、补齐已锁定的 rfc3339-validator，增加 SQLite 降级和同步白名单测试后重新完整运行。

| 命令 | 最终输出 |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 openspec validate add-cloud-analysis-task-and-report --strict` | Change 'add-cloud-analysis-task-and-report' is valid |
| `OPENSPEC_TELEMETRY=0 openspec validate --specs --strict` | Totals: 9 passed, 0 failed (9 items) |
| `python -m pytest` | 470 passed, 185 skipped, 202 warnings in 76.21s |
| `python scripts/test-postgresql.py` | 455 passed, 200 skipped in 181.65s，shared=289，postgresql=166，必需跳过 0 |
| `git diff --check`、`git diff --cached --check` | 无输出 |

PG 重跑仅指定独立产物和临时目录参数 `--junit var/pr28.xml --summary var/pr28.json --run-file var/pr28-run.json --basetemp var/pr28-pg --instance-log var/pr28-instance.log`，未筛选用例。PG 17.11，运行 6d0d7c719ede0b09，passed，removed。JUnit 记录的持锁、等待、监控 PID 分别为 105/106/107 和 114/115/116，两次均为 Lock/transactionid。默认套件跳过 PG 与隔离存储，PG 跳过 SQLite 专属和隔离存储。RustFS 以 [PR 检查](https://github.com/TuIanL/zhiyong-swim-platform/pull/28/checks) 中的 Isolated media transfer 为准。
