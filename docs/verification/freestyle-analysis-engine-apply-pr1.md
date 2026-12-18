# 自由泳分析引擎 PR 1 实施验证

[Draft PR #21](https://github.com/TuIanL/zhiyong-swim-platform/pull/21) 从 b2ebdba 实施任务组 1、2。同步时 main 为 8097170。根依赖与 main 一致，CI 只追加独立 Python 3.13 CPU job。以下均为本地验证。

## 交付与证据

- 1.1、1.3 的 [独立接入文档](../contracts/pose-adapter-v1.md) 内三个 JSON 代码块由 test_pose.py 直接解析。覆盖文档往返、单帧和跨批、多人空帧、可选字段、几何逆变换、换包与点位映射、摘要及非法版本、重置恢复、JSONL 缺行多行、重复错序和正式模式拒绝验证替身。
- 1.2 的 [权威登记表](../contracts/analysis-gateway/v1/placeholders.json) 新增 AG-M11 临时官方 Body7、AG-M12 假适配器与合成夹具、AG-M13 JSONL 回放。三者为 open。AG-M01 仅供测试，待正式 Profile 与样例合入且清理活动标记后再核销。
- 1.4a 记录负责人签认，拆出 1.4b 等待 Mike。2.1 在全新虚拟环境按引擎锁文件安装，pip check 输出 No broken requirements found.，CPU 执行提供程序可用，无权重下载。
- 2.2 新 Profile 采用七个键、封闭参数与 0.80 复核阈值。根测试覆盖登记、样例、来源与构建前缀、键与单位、免标定及 0.79、0.80、0.81 三个边界值。结果样例仅验证信封。
- 2.3 按 [调用示例](../../services/analysis-engine/README.md) 实测返回 input_verified，position 为 1048577。test_cli.py 以真实子进程验证独立授权绑定、摘要、错误脱敏、重放、前缀篡改、跨尝试隔离和 SIGTERM 后退出码 20。当前 position 为已核验媒体前缀字节数，成功只表示输入通过。授权由可信调用方提供，摘要只校验一致性。

## 检查输出

根目录使用按 requirements-dev.lock 安装的独立 Python 3.13 环境。初次用系统环境检查时缺少 date-time 校验依赖，样例缺 detail_code，已切换到锁定环境并补齐样例。106 项跳过来自默认 SQLite 入口对专用 PostgreSQL 与 RustFS 用例的隔离。203 条警告来自 Starlette 和 SQLite 日期转换弃用提示。未运行独立数据库与存储 job。

```text
$ OPENSPEC_TELEMETRY=0 openspec validate add-freestyle-analysis-engine --strict
Change 'add-freestyle-analysis-engine' is valid

$ OPENSPEC_TELEMETRY=0 openspec validate --specs --strict
✓ spec/analysis-gateway-contract
✓ spec/analysis-result-ingest
✓ spec/cloud-edge-registry
✓ spec/cloud-identity
✓ spec/cloud-media-asset
✓ spec/cloud-media-authorization
✓ spec/cloud-media-transfer
✓ spec/cloud-training-session
✓ spec/edge-runtime-persistence
Totals: 9 passed, 0 failed (9 items)

$ python -m pytest
416 passed, 106 skipped, 203 warnings in 127.88s (0:02:07)

$ export GIT_CONFIG_COUNT=0; git diff --check

$ cd services/analysis-engine
$ .venv/bin/python -m pytest -q
........................................                                 [100%]
40 passed in 5.39s
```

引擎 0 项跳过。git diff --check 无输出，退出码 0。Ruff 检查通过。未执行 PR 2 的视频解码、真实模型、选人、指标计算、报告及端到端验收。

## 待负责人决定

- Q6 已获 TuIan 批准，仍需 Mike 核实运行映射、恢复、停止证明与结果取回。当前引擎在本地授权文件中绑定上下文和媒体。除 stitched_side 外，primary 仅在调用方独立确认已拼接时接受。此约定待联调，未变更 Gateway Schema 或 Runtime。
- 设计中旧选项段落保留原文，按前置签认执行。PR 2 前核实目标机及样例授权。正式报告正文与真实模型结果尚无验证结论。
