# 云端分析报告 PR 2 验证记录

基线为 main 的 `8ca85e0`。#28 和 #32 的远端分支均无额外提交，#33、#34 已合并。独立工作树使用 Python 3.13、仓库 requirements-dev.lock 和当前项目的可编辑安装。测试只访问临时 SQLite 和脚本创建的 PostgreSQL 17 实例。

## 复现与验收

- 3.1　`test_analysis_gateway_contract.py` 按文件名发现两份有效报告、四份无效报告，并核对具体失败字段和规则。基线 SHA 与选型登记比对。引擎 report-data 保持原样。
- 3.2　`test_coach_chain` 比对落库内容和重算值。`test_derivation` 比对 JCS，保留 degraded、needs_review、不可用原因及 211 条有序合成证据，验证未知键兜底。强制派生抛错后检查任务、事件、结果、收据和审计回滚。
- 3.3　`test_explicit_mock` 检查 AG-M01 标签、禁发禁撤、无动作和状态不变。Cloud 使用 AG-M01 表示 Mock 来源，AG-M12 标记合成样例。引擎自身样例的模型提示仍沿用 AG-M12。
- 3.4　`test_coach_chain` 逐次检查发布、撤回、再次发布与幂等、版本冲突、复核者和时间。生命周期外的内容按 JCS 比较。`test_interlock` 检查首次指定、同值重复、改派、清空、清空后再指定、两份报告分别撤回及历史条数。
- 3.5　`test_authorization` 对七条接口逐格检查匿名、非成员、学员、创建者、授权教练、无关教练、仅资产授权、撤权、管理员、所有者和跨域。当前 A-read 继承 S-read，同课不能仅通过撤销资产 grant 切断这条继承路径。合成快照检查课内资产 ID 匹配、资产不存在、场馆撤权和课授权撤销，另模拟 A-read 单独拒绝。任务列表过滤不可见项，详情返回 404。`test_gets_are_read_only` 监听 SQL，五条 GET 均不得写入。`test_pagination_and_failure` 覆盖同刻创建、筛选游标、边界和运行前失败。
- 3.6–3.8　登记表中 AG-M08 已替换，示例列表清空。AG-M05、06、09、11、12 均保持 open。两份 result Schema 只删除活动注释。设计 D4 已覆盖 Web 打印工期、每页 Mock 标识、未发布标识、无独立存档或扩权以及按需渲染备选。
- 4.2　`test_coach_chain` 与现有 `test_analysis_tasks.py` 共用测试夹具，从采集事实和媒体描述到任务、分派、启动、进度、接纳、读取及复核。按两条一页续取完整事件并还原状态，模拟同键重试、结果重放。错误节点由 `test_edge_boundaries` 验证。
- 归属互锁　`test_report_race` 使用两个真实 PostgreSQL 连接及锁等待观察，分别交换发布与首次指定、改派、撤回的先后，核对归属、版本、发布状态及动作数。学员本人入口尚未实施，关系 Change 2.2 保留未勾选。
- 迁移　head 为 `20270102_0010`，应用批准表共 43 张。空库正常升级。`test_report_migration` 用保留接纳记录的 0009 数据库验证第二张表创建中断回滚、空增量降级再升级、有报告拒绝降级。**旧结果不回填报告**，原结果仍可读取，重放仍返回旧收据。开发库需重跑任务或重建。

## 命令结果

|命令|实际结果|
|---|---|
|`python -m pytest`|565 passed, 219 skipped, 203 warnings in 103.77s|
|`python scripts/test-postgresql.py`|569 passed, 215 skipped, 1 warning in 326.86s。run_id 为 42a89dc4e5d907e4，result 为 passed，cleanup 为 removed|
|`OPENSPEC_TELEMETRY=0 openspec validate add-cloud-analysis-task-and-report --strict`|Change 'add-cloud-analysis-task-and-report' is valid|
|`OPENSPEC_TELEMETRY=0 openspec validate add-athlete-profile-and-coach-relation --strict`|Change 'add-athlete-profile-and-coach-relation' is valid|
|`OPENSPEC_TELEMETRY=0 openspec validate --specs --strict`|Totals: 10 passed, 0 failed (10 items)|
|`git diff --check`|退出 0，无输出|

临时环境最初只安装锁定依赖，两个后端的隔离安装检查均报找不到 swimplatform。在当前工作树运行 `python -m pip install -e . --no-deps` 后，单项复测通过。表中为最终全量结果，后端专属和独立存储用例按项目标记分流。

另核对 OpenAPI 共 96 个唯一 operationId，引用可离线解析，新增七条均有 HTTPBearer 和响应 Schema。下方实录逐一按对应的 200 Schema 校验通过。引擎 tests/test_pipeline.py 共 77 项通过，未更改引擎代码。

额外运行 `python scripts/test-rustfs.py`。本机两次均为 19 项中 8 通过、11 失败，容器已清理。系统 ffprobe 8.1.2 与项目要求不符。通过 SWIM_MEDIA_FFPROBE_PATH 指向临时编译的官方 6.1.1 后仍失败。独立运行现有 _probe_limits，子进程抛出 SubprocessError；在 macOS 单独设置 RLIMIT_AS 为 512 MiB 抛出 ValueError。因此本机隔离媒体验收未通过，未调整资源限制。Linux 存储结果请单独查看本 PR 的 Isolated media transfer (RustFS) 作业。

## 七条接口实录

以下取自同一次 SQLite TestClient 的 `test_coach_chain`，使用合成数据，删除凭据，保留测试 UUID 便于核对绑定。均返回 HTTP 200 和 `Cache-Control: private, no-store`。前三次查询发生在结果接纳后，发布使用报告外层的 roster_version，撤回无请求体。

### listSessionAnalysisTasks

```http
GET /api/v1/tenants/b133ab5f-9798-4c10-bec8-ba664c3ccbdc/sites/61c0ef40-fadc-4a77-9d1c-5711f431ec39/training-sessions/310641d4-451b-40b9-a873-b54d32f359da/analysis-tasks
```

```json
{
  "items": [
    {
      "task": {
        "contract": "analysis-gateway",
        "contract_version": 1,
        "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
        "analysis_profile": {
          "profile_id": "freestyle.basic",
          "profile_version": 1
        },
        "input": {
          "input_id": "50852f41-0514-46a6-ad3f-1281a2842df2",
          "input_revision": 1
        },
        "created_at": "2027-01-02T11:15:44.953555Z",
        "updated_at": "2027-01-02T11:15:45.003222Z",
        "state": "succeeded",
        "latest_run": {
          "analysis_run_id": "d2ce2cc6-152a-4ba0-b074-9b04f025f566",
          "attempt": 1,
          "state": "succeeded",
          "started_at": "2027-01-02T11:15:44.966128Z",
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
          "finished_at": "2027-01-02T11:15:45.003222Z"
        }
      },
      "session_id": "310641d4-451b-40b9-a873-b54d32f359da",
      "capture_id": "1ca484a7-3534-4b87-8b36-43dfef2607b3",
      "cancel_requested_at": null
    }
  ],
  "next_cursor": null
}
```

### getAnalysisTask

```http
GET /api/v1/tenants/b133ab5f-9798-4c10-bec8-ba664c3ccbdc/sites/61c0ef40-fadc-4a77-9d1c-5711f431ec39/analysis-tasks/dba886a1-8537-41aa-bc43-c622145d0a63
```

```json
{
  "task": {
    "contract": "analysis-gateway",
    "contract_version": 1,
    "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
    "analysis_profile": {
      "profile_id": "freestyle.basic",
      "profile_version": 1
    },
    "input": {
      "input_id": "50852f41-0514-46a6-ad3f-1281a2842df2",
      "input_revision": 1
    },
    "created_at": "2027-01-02T11:15:44.953555Z",
    "updated_at": "2027-01-02T11:15:45.003222Z",
    "state": "succeeded",
    "latest_run": {
      "analysis_run_id": "d2ce2cc6-152a-4ba0-b074-9b04f025f566",
      "attempt": 1,
      "state": "succeeded",
      "started_at": "2027-01-02T11:15:44.966128Z",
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
      "finished_at": "2027-01-02T11:15:45.003222Z"
    }
  },
  "session_id": "310641d4-451b-40b9-a873-b54d32f359da",
  "capture_id": "1ca484a7-3534-4b87-8b36-43dfef2607b3",
  "cancel_requested_at": null
}
```

### listAnalysisTaskEvents

```http
GET /api/v1/tenants/b133ab5f-9798-4c10-bec8-ba664c3ccbdc/sites/61c0ef40-fadc-4a77-9d1c-5711f431ec39/analysis-tasks/dba886a1-8537-41aa-bc43-c622145d0a63/events
```

```json
{
  "items": [
    {
      "contract": "analysis-gateway",
      "contract_version": 1,
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "sequence": 1,
      "occurred_at": "2027-01-02T11:15:44.953555Z",
      "type": "state_changed",
      "state": "accepted"
    },
    {
      "contract": "analysis-gateway",
      "contract_version": 1,
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "sequence": 2,
      "occurred_at": "2027-01-02T11:15:44.953555Z",
      "type": "state_changed",
      "state": "queued"
    },
    {
      "contract": "analysis-gateway",
      "contract_version": 1,
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "sequence": 3,
      "occurred_at": "2027-01-02T11:15:44.966128Z",
      "type": "state_changed",
      "state": "running"
    },
    {
      "contract": "analysis-gateway",
      "contract_version": 1,
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "sequence": 4,
      "occurred_at": "2027-01-02T11:15:44.966128Z",
      "type": "run_started",
      "payload": {
        "analysis_run_id": "d2ce2cc6-152a-4ba0-b074-9b04f025f566",
        "attempt": 1
      }
    },
    {
      "contract": "analysis-gateway",
      "contract_version": 1,
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "sequence": 5,
      "occurred_at": "2027-01-02T11:15:44.972594Z",
      "type": "progress",
      "progress": {
        "stage": "detect",
        "fraction": 0.5
      }
    },
    {
      "contract": "analysis-gateway",
      "contract_version": 1,
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "sequence": 6,
      "occurred_at": "2027-01-02T11:15:45.003222Z",
      "type": "run_finished",
      "payload": {
        "analysis_run_id": "d2ce2cc6-152a-4ba0-b074-9b04f025f566",
        "attempt": 1,
        "state": "succeeded"
      }
    },
    {
      "contract": "analysis-gateway",
      "contract_version": 1,
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "sequence": 7,
      "occurred_at": "2027-01-02T11:15:45.003222Z",
      "type": "state_changed",
      "state": "succeeded"
    }
  ],
  "next_after_sequence": 7
}
```

### getAnalysisResult

```http
GET /api/v1/tenants/b133ab5f-9798-4c10-bec8-ba664c3ccbdc/sites/61c0ef40-fadc-4a77-9d1c-5711f431ec39/analysis-tasks/dba886a1-8537-41aa-bc43-c622145d0a63/result
```

```json
{
  "contract": "analysis-gateway",
  "contract_version": 1,
  "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
  "input": {
    "input_id": "50852f41-0514-46a6-ad3f-1281a2842df2",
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
  }
}
```

### getAnalysisReport

```http
GET /api/v1/tenants/b133ab5f-9798-4c10-bec8-ba664c3ccbdc/sites/61c0ef40-fadc-4a77-9d1c-5711f431ec39/analysis-tasks/dba886a1-8537-41aa-bc43-c622145d0a63/report
```

```json
{
  "roster_version": 0,
  "subject": null,
  "report": {
    "report_schema_id": "cloud-report",
    "report_schema_version": "1",
    "display_rules_version": "1",
    "generated_at": "2027-01-02T11:15:45.003222Z",
    "binding": {
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "analysis_run_id": "d2ce2cc6-152a-4ba0-b074-9b04f025f566",
      "attempt": 1,
      "result_digest": "630640cef3478403c6429eef7d3a226ffcf9cfa8f598f16f15eb108f2b96c533",
      "input_id": "50852f41-0514-46a6-ad3f-1281a2842df2",
      "input_revision": 1,
      "profile_id": "freestyle.basic",
      "profile_version": 1,
      "session_id": "310641d4-451b-40b9-a873-b54d32f359da",
      "capture_id": "1ca484a7-3534-4b87-8b36-43dfef2607b3"
    },
    "provenance": {
      "kind": "engine"
    },
    "model_notice": "正式模型",
    "confirmation_state": "pending_confirmation",
    "confirmation_text": "关键点由模型自动识别，未经人工逐帧确认",
    "quality_gate": {
      "status": "passed",
      "checks": [
        {
          "check_key": "freestyle.core",
          "status": "passed",
          "detail_code": "sufficient",
          "text": "未登记检查项（sufficient）暂无说明，请对照原片复核。"
        }
      ],
      "summary_text": "核心指标齐全。通过不代表数值准确，请对照原片复核。"
    },
    "metrics": [
      {
        "metric_key": "freestyle.cycle_rate",
        "unit": "{cycle}.min-1",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 30,
        "display_name": "划频",
        "unit_display": "次/分"
      },
      {
        "metric_key": "freestyle.left_elbow_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 115,
        "display_name": "左肘平均角度",
        "unit_display": "°"
      },
      {
        "metric_key": "freestyle.right_elbow_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "occluded",
        "display_name": "右肘平均角度",
        "unit_display": "°",
        "reason_text": "关节被遮挡"
      },
      {
        "metric_key": "freestyle.left_knee_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 155,
        "display_name": "左膝平均角度",
        "unit_display": "°"
      },
      {
        "metric_key": "freestyle.right_knee_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "occluded",
        "display_name": "右膝平均角度",
        "unit_display": "°",
        "reason_text": "关节被遮挡"
      },
      {
        "metric_key": "freestyle.speed",
        "unit": "m.s-1",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "uncalibrated",
        "display_name": "游速",
        "unit_display": "m/s",
        "reason_text": "未做距离标定"
      },
      {
        "metric_key": "freestyle.stroke_length",
        "unit": "m",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "uncalibrated",
        "display_name": "划幅",
        "unit_display": "m",
        "reason_text": "未做距离标定"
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
        ],
        "title": "部分关节看不清",
        "text": "近镜头一侧的有效关键点不足，角度和划频请对照原片复核。"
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
    "version_summary": "1 · fixture 1 · freestyle-example",
    "session_display": {
      "title": "训练",
      "site_name": "S1",
      "site_timezone": "Asia/Shanghai",
      "started_at": null
    },
    "publication": {
      "state": "pending_review",
      "reviewed_by_display_name": null,
      "reviewed_at": null,
      "withdrawn_by_display_name": null,
      "withdrawn_at": null
    }
  }
}
```

### publishAnalysisReport

```http
POST /api/v1/tenants/b133ab5f-9798-4c10-bec8-ba664c3ccbdc/sites/61c0ef40-fadc-4a77-9d1c-5711f431ec39/analysis-tasks/dba886a1-8537-41aa-bc43-c622145d0a63/report/publish
Content-Type: application/json

{"expected_version": 0}
```

```json
{
  "roster_version": 0,
  "subject": null,
  "report": {
    "report_schema_id": "cloud-report",
    "report_schema_version": "1",
    "display_rules_version": "1",
    "generated_at": "2027-01-02T11:15:45.003222Z",
    "binding": {
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "analysis_run_id": "d2ce2cc6-152a-4ba0-b074-9b04f025f566",
      "attempt": 1,
      "result_digest": "630640cef3478403c6429eef7d3a226ffcf9cfa8f598f16f15eb108f2b96c533",
      "input_id": "50852f41-0514-46a6-ad3f-1281a2842df2",
      "input_revision": 1,
      "profile_id": "freestyle.basic",
      "profile_version": 1,
      "session_id": "310641d4-451b-40b9-a873-b54d32f359da",
      "capture_id": "1ca484a7-3534-4b87-8b36-43dfef2607b3"
    },
    "provenance": {
      "kind": "engine"
    },
    "model_notice": "正式模型",
    "confirmation_state": "pending_confirmation",
    "confirmation_text": "关键点由模型自动识别，未经人工逐帧确认",
    "quality_gate": {
      "status": "passed",
      "checks": [
        {
          "check_key": "freestyle.core",
          "status": "passed",
          "detail_code": "sufficient",
          "text": "未登记检查项（sufficient）暂无说明，请对照原片复核。"
        }
      ],
      "summary_text": "核心指标齐全。通过不代表数值准确，请对照原片复核。"
    },
    "metrics": [
      {
        "metric_key": "freestyle.cycle_rate",
        "unit": "{cycle}.min-1",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 30,
        "display_name": "划频",
        "unit_display": "次/分"
      },
      {
        "metric_key": "freestyle.left_elbow_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 115,
        "display_name": "左肘平均角度",
        "unit_display": "°"
      },
      {
        "metric_key": "freestyle.right_elbow_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "occluded",
        "display_name": "右肘平均角度",
        "unit_display": "°",
        "reason_text": "关节被遮挡"
      },
      {
        "metric_key": "freestyle.left_knee_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 155,
        "display_name": "左膝平均角度",
        "unit_display": "°"
      },
      {
        "metric_key": "freestyle.right_knee_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "occluded",
        "display_name": "右膝平均角度",
        "unit_display": "°",
        "reason_text": "关节被遮挡"
      },
      {
        "metric_key": "freestyle.speed",
        "unit": "m.s-1",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "uncalibrated",
        "display_name": "游速",
        "unit_display": "m/s",
        "reason_text": "未做距离标定"
      },
      {
        "metric_key": "freestyle.stroke_length",
        "unit": "m",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "uncalibrated",
        "display_name": "划幅",
        "unit_display": "m",
        "reason_text": "未做距离标定"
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
        ],
        "title": "部分关节看不清",
        "text": "近镜头一侧的有效关键点不足，角度和划频请对照原片复核。"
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
    "version_summary": "1 · fixture 1 · freestyle-example",
    "session_display": {
      "title": "训练",
      "site_name": "S1",
      "site_timezone": "Asia/Shanghai",
      "started_at": null
    },
    "publication": {
      "state": "published",
      "reviewed_by_display_name": "coach",
      "reviewed_at": "2027-01-02T11:15:45.036852Z",
      "withdrawn_by_display_name": null,
      "withdrawn_at": null
    }
  }
}
```

### withdrawAnalysisReport

```http
POST /api/v1/tenants/b133ab5f-9798-4c10-bec8-ba664c3ccbdc/sites/61c0ef40-fadc-4a77-9d1c-5711f431ec39/analysis-tasks/dba886a1-8537-41aa-bc43-c622145d0a63/report/withdraw
```

```json
{
  "roster_version": 0,
  "subject": null,
  "report": {
    "report_schema_id": "cloud-report",
    "report_schema_version": "1",
    "display_rules_version": "1",
    "generated_at": "2027-01-02T11:15:45.003222Z",
    "binding": {
      "analysis_task_id": "dba886a1-8537-41aa-bc43-c622145d0a63",
      "analysis_run_id": "d2ce2cc6-152a-4ba0-b074-9b04f025f566",
      "attempt": 1,
      "result_digest": "630640cef3478403c6429eef7d3a226ffcf9cfa8f598f16f15eb108f2b96c533",
      "input_id": "50852f41-0514-46a6-ad3f-1281a2842df2",
      "input_revision": 1,
      "profile_id": "freestyle.basic",
      "profile_version": 1,
      "session_id": "310641d4-451b-40b9-a873-b54d32f359da",
      "capture_id": "1ca484a7-3534-4b87-8b36-43dfef2607b3"
    },
    "provenance": {
      "kind": "engine"
    },
    "model_notice": "正式模型",
    "confirmation_state": "pending_confirmation",
    "confirmation_text": "关键点由模型自动识别，未经人工逐帧确认",
    "quality_gate": {
      "status": "passed",
      "checks": [
        {
          "check_key": "freestyle.core",
          "status": "passed",
          "detail_code": "sufficient",
          "text": "未登记检查项（sufficient）暂无说明，请对照原片复核。"
        }
      ],
      "summary_text": "核心指标齐全。通过不代表数值准确，请对照原片复核。"
    },
    "metrics": [
      {
        "metric_key": "freestyle.cycle_rate",
        "unit": "{cycle}.min-1",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 30,
        "display_name": "划频",
        "unit_display": "次/分"
      },
      {
        "metric_key": "freestyle.left_elbow_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 115,
        "display_name": "左肘平均角度",
        "unit_display": "°"
      },
      {
        "metric_key": "freestyle.right_elbow_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "occluded",
        "display_name": "右肘平均角度",
        "unit_display": "°",
        "reason_text": "关节被遮挡"
      },
      {
        "metric_key": "freestyle.left_knee_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "available",
        "value": 155,
        "display_name": "左膝平均角度",
        "unit_display": "°"
      },
      {
        "metric_key": "freestyle.right_knee_mean",
        "unit": "deg",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "occluded",
        "display_name": "右膝平均角度",
        "unit_display": "°",
        "reason_text": "关节被遮挡"
      },
      {
        "metric_key": "freestyle.speed",
        "unit": "m.s-1",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "uncalibrated",
        "display_name": "游速",
        "unit_display": "m/s",
        "reason_text": "未做距离标定"
      },
      {
        "metric_key": "freestyle.stroke_length",
        "unit": "m",
        "evidence_refs": [
          "00000000-0000-0000-0000-000000000046"
        ],
        "availability": "unavailable",
        "reason_code": "uncalibrated",
        "display_name": "划幅",
        "unit_display": "m",
        "reason_text": "未做距离标定"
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
        ],
        "title": "部分关节看不清",
        "text": "近镜头一侧的有效关键点不足，角度和划频请对照原片复核。"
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
    "version_summary": "1 · fixture 1 · freestyle-example",
    "session_display": {
      "title": "训练",
      "site_name": "S1",
      "site_timezone": "Asia/Shanghai",
      "started_at": null
    },
    "publication": {
      "state": "withdrawn",
      "reviewed_by_display_name": "coach",
      "reviewed_at": "2027-01-02T11:15:45.036852Z",
      "withdrawn_by_display_name": "coach",
      "withdrawn_at": "2027-01-02T11:15:45.042886Z"
    }
  }
}
```
