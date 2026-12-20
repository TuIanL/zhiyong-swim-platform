# 自由泳分析引擎 PR 2 实施验证

[Draft PR #25](https://github.com/TuIanL/zhiyong-swim-platform/pull/25) 从已合并 #21 的 fa42cf6 开发。完成 W1、W2、3.1、3.2、4.1–4.3、5.1、5.3。以下为本机验证。

## 运行与证据

- W1 对四个对照环节统一采用像素绝对容差 0.001、分数绝对容差 0.0001，缺失、结构、帧身份与可选字段严格匹配。测试覆盖 1e-6 差异和超限拒绝。W2 全部无人给 warn，退出码仍为 0。
- 3.1 按冻结配置的官方地址全新下载并在仓库外解压，校验后使用 ONNX Runtime CPU。按官方包 pipeline.json 使用 BGR 和 114 补边。测试验证奇数宽高、横纵补边逆变换、显示旋转 90°、可变时间戳 [0,40,110,190,250,350] ms 采样为 [0,110,250,350]。实际帧号及显示时间写入清单。PR 1 的纯输入校验模式仍保留，完整分析须传 --config。
- 3.2 原始人员与点位写 JSONL，候选、选中轨迹和参数独立存储。检查交叉竞争、无目标和缺点后断段。恢复测试回退到两批重新执行，核对原始预测摘要与四批完整执行一致。未启用平滑。
- 4.1 合成轨迹峰间距 400 ms，期望 150 {cycle}.min-1。肘膝均值各 90 deg，绝对容差 1e-6。测试覆盖远侧缺失不降级、近侧不确定待复核、零长度剔除计数、跨缺口不拼接、低置信及三种门禁。持平时保守检查两侧角度。诊断分数用于复核分流，不表示准确率。
- 4.2 测试从媒体快照到报告的引用、初态和 UTF-8 字节摘要，拒绝提前发布、敏感字段、越界证据、版本错配及产物篡改。报告数据仅为候选。PR 1 CLI 使用 SIGTERM 退出 20 的约定不变，超时和取消在阶段及批次边界检查，不能抢占底层推理。
- 5.1 使用 PyAV 临时生成视频，进程内测试禁用 socket，验证替身只能写 mock 来源和 verification_only 状态。另以实际子进程检查 SIGTERM。异常测试覆盖 KeyError、TypeError、RuntimeError，均返回脱敏 engine_error。CI 沿用现有 CPU job，不下载权重。另用正式权重运行程序生成的六帧无人视频，退出 2，quality_gate_blocked，无成功报告。
- **5.2 未执行：未提供样例**。没有授权视频 NPZ，未执行真实帧自检。样例耗时、门禁分布、可用率和缺失原因无统计，人工真值未指定，误差未评估。没有使用旧原型、外部预标注或历史结果。合成验证不能代表真实泳者分析效果。

## 官方权重自检

本机可编辑安装的脚本曾无法导入包，按 README 普通离线安装后复测通过。以下使用合成帧，仅验证接口。

```text
$ .venv/bin/swim-pose-check --adapter analysis_engine.adapters.rtmo:RtmoBody7Adapter --weights ~/.cache/zhiyong-models/pr2/end2end.onnx --weights-sha256 090096ca90f29163cc4f67137dcc0cd4b2ee95ea0af11764fbfda88dd2ae1140
通过 输入帧 · 6 帧
通过 描述与权重 · describe 与文件摘要一致
通过 单帧批 · 逐帧校验通过
通过 多帧批 · 批量校验通过
通过 批次切分 · 单帧与多帧结果一致
通过 重置确定性 · 重跑结果一致
通过 检查点恢复 · 恢复后续帧一致
通过 JSON 序列化 · 无非有限数
通过 COCO-17 映射 · 点位映射可执行
```

## 5.3 测试输出摘要

根环境按现有锁文件新建并安装本工作树。初次复用旧环境导致安装路径断言失败，已修正。Edge 子进程起初因相对导入路径失败，使用绝对 PYTHONPATH 复跑。默认根入口跳过项由测试后端和独立环境控制，本机未另跑 PostgreSQL 或 RustFS。警告为 Starlette 和 SQLite 既有弃用提示。引擎、契约与 Edge 分项均 0 跳过。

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
439 passed, 154 skipped, 203 warnings in 44.13s
$ python -m pytest services/cloud/tests/test_analysis_gateway_contract.py
177 passed, 1 warning in 0.35s
$ cd services/analysis-engine && .venv/bin/python -m pytest -q
87 passed in 3.72s
$ cd ../edge-runtime && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" python -m pytest -p no:cacheprovider -q tests/test_adapter.py tests/test_ledger.py tests/test_remediation.py
93 passed in 9.08s
$ export GIT_CONFIG_COUNT=0; git diff --check
```

空白检查无输出，退出码 0。仓库未提交视频、权重、原始帧或学员数据。

## 4.3 占位复查与待负责人决定

本次未新增编号，未改变状态。AG-M12 补登记合成报告正反样例，沿用 AG-M13 验证回放。profiles.json 不变。

- AG-M01 保持 open。profiles.schema.json 不允许条目追加 test_only，是否扩展共享契约待负责人决定。
- AG-M04 保持 open。ES-05 未替换 Worker，Q6 的运行映射、检查点恢复、停止证明和结果取回仍待 Mike 确认，1.4b 未勾选。
- AG-M08 正文和样例已具备，旧 ADR 0005 和 result.schema.json 在本次允许范围外仍有活动标记。直接改 replaced 会违反登记扫描，暂留 open，待批准同步清理。渲染和发布仍由后续 Web 承接。
- AG-M11 保持 open。官方模型仅临时接入，待同学的专门模型通过接口和授权样例回归并切换配置。

AG-M05 Cloud AnalysisTask 与存储、AG-M06 任务下发与结果上行、Web 人工确认和教练复核发布仍待联调。本次不代表完整场馆试点验收，也不归档。
