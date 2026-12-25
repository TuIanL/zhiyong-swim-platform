# 自由泳分析引擎 PR 2 实施验证

[Draft PR #25](https://github.com/TuIanL/zhiyong-swim-platform/pull/25) 从已合并 #21 的 fa42cf6 开发。完成 W1、W2、3.1、3.2、4.1–4.3、5.1–5.3。以下为本机验证。

## 运行与证据

- W1 对四个对照环节统一采用像素绝对容差 0.001、分数绝对容差 0.0001，缺失、结构、帧身份与可选字段严格匹配。测试覆盖 1e-6 差异和超限拒绝。W2 全部无人给 warn，退出码仍为 0。
- 3.1 按冻结配置的官方地址全新下载并在仓库外解压，校验后使用 ONNX Runtime CPU。按官方包 pipeline.json 使用 BGR 和 114 补边。测试验证奇数宽高、横纵补边逆变换、显示旋转 90°、可变时间戳 [0,40,110,190,250,350] ms 采样为 [0,110,250,350]。实际帧号及显示时间写入清单。PR 1 的纯输入校验模式仍保留，完整分析须传 --config。
- 3.2 原始人员与点位写 JSONL，候选、选中轨迹和参数独立存储。检查交叉竞争、无目标和缺点后断段。恢复测试回退到两批重新执行，核对原始预测摘要与四批完整执行一致。未启用平滑。
- 4.1 合成轨迹峰间距 400 ms，期望 150 {cycle}.min-1。肘膝均值各 90 deg，绝对容差 1e-6。测试覆盖远侧缺失不降级、近侧不确定待复核、零长度剔除计数、跨缺口不拼接、低置信及三种门禁。持平时保守检查两侧角度。诊断分数用于复核分流，不表示准确率。
- 4.2 测试从媒体快照到报告的引用、初态和 UTF-8 字节摘要，拒绝提前发布、敏感字段、越界证据、版本错配及产物篡改。报告数据仅为候选。PR 1 CLI 使用 SIGTERM 退出 20 的约定不变，超时和取消在阶段及批次边界检查，不能抢占底层推理。
- 5.1 使用 PyAV 临时生成视频，进程内测试禁用 socket，验证替身只能写 mock 来源和 verification_only 状态。另以实际子进程检查 SIGTERM。异常测试覆盖 KeyError、TypeError、RuntimeError，均返回脱敏 engine_error。CI 沿用现有 CPU job，不下载权重。另用正式权重运行程序生成的六帧无人视频，退出 2，quality_gate_blocked，无成功报告。
- 5.2 已在本机对 13 条获授权样例使用真实权重运行。13/13 生成结果与报告引用，门禁 6 条 passed、7 条 degraded；真实人工真值未提供，误差未评估。完整自检输出、脱敏统计和观察见下文「5.2 授权样例真实推理」。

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

本次发现现有虚拟环境已安装的副本仍为 torso-v1 / wrist-v1。最终自检和 13 条视频运行均通过 PYTHONPATH 优先加载本 worktree 的引擎源码，并从运行清单核对 torso-v2 / wrist-v2；旧副本下的一次预跑已作废，没有计入统计。

### 真实帧自检

从 sample-01 按显示时间均匀抽取 8 帧，含泳者；NPZ 与输出报告均留在仓库外。命令中的路径用占位文字表示，以免在文档中记录本机位置。

    .venv/bin/swim-pose-check --adapter analysis_engine.adapters.rtmo:RtmoBody7Adapter --weights <本机已校验权重> --weights-sha256 090096ca90f29163cc4f67137dcc0cd4b2ee95ea0af11764fbfda88dd2ae1140 --frames <仓库外 sample-01.npz> --report <仓库外自检报告>
    通过 输入帧 · 8 帧
    通过 描述与权重 · describe 与文件摘要一致
    通过 单帧批 · 逐帧校验通过
    通过 多帧批 · 批量校验通过
    通过 批次切分 · 单帧与多帧结果一致
    通过 重置确定性 · 重跑结果一致
    通过 检查点恢复 · 恢复后续帧一致
    通过 JSON 序列化 · 无非有限数
    通过 COCO-17 映射 · 点位映射可执行

输出中没有「检测覆盖」warn。

## 5.2 授权样例真实推理

### 环境与方法

- 硬件：MacBook Air，Apple M4，10 核（4 性能核、6 能效核），16 GB 内存；macOS 27.3 arm64。
- 运行环境：Python 3.13.13、ONNX Runtime 1.32.0、PyAV 17.1.0；ONNX Runtime CPUExecutionProvider。模型为官方 RTMO-l Body7，checkpoint 为 rtmo-l_16xb16-600e_body7-640x640-b37118ce_20231211，权重 SHA-256 为 090096ca90f29163cc4f67137dcc0cd4b2ee95ea0af11764fbfda88dd2ae1140。
- 断网方式：运行时 sitecustomize 禁止 Python IPv4/IPv6 socket 创建、连接及 DNS 查询，并设置 ORT_DISABLE_TELEMETRY=1；本轮网络拦截日志记录 0 次尝试。视频、权重和运行产物均从本机读取；运行时不下载权重。
- 13 条样例各自使用独立运行目录、10 fps 与真实权重。表中时长和样例编号均已脱敏；没有写入视频原名、路径或身份信息。每份结果均为 succeeded，且带 report_data_ref。
- 指标缩写：LE/LK、RE/RK 分别为左/右肘与左/右膝均值；CR 为 cycle_rate。speed 和 stroke_length 按未标定规则不可用。采样帧比值为引擎选中帧数 / 该样例采样帧数。

### 逐条运行统计

| 样例 | 分辨率 | 片长 | 采样 fps / 帧数 | 墙钟 / 倍率 | 选中帧 | 切段 | 门禁 | 指标可用性 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| sample-01 | 2880×2160 | 25.9 s | 10 / 260 | 77.2 s / 2.98× | 12.7% | 29 | degraded | LE/LK/RE/RK 可；CR 不可（insufficient_cycles）；speed/stroke 不可（uncalibrated） |
| sample-02 | 2880×2160 | 32.9 s | 10 / 330 | 101.4 s / 3.08× | 27.0% | 54 | degraded | LE/LK/RE/RK 可；CR 不可（insufficient_cycles）；speed/stroke 不可（uncalibrated） |
| sample-03 | 2880×2160 | 26.5 s | 10 / 266 | 82.7 s / 3.11× | 81.6% | 26 | passed | LE/LK/RE/RK、CR 可；speed/stroke 不可（uncalibrated） |
| sample-04 | 3840×2160 | 10.5 s | 10 / 105 | 37.3 s / 3.56× | 56.2% | 18 | degraded | LE/LK/RE/RK 可；CR 不可（insufficient_cycles）；speed/stroke 不可（uncalibrated） |
| sample-05 | 3840×2160 | 10.8 s | 10 / 108 | 39.4 s / 3.66× | 58.3% | 21 | degraded | LE/LK/RE/RK 可；CR 不可（insufficient_cycles）；speed/stroke 不可（uncalibrated） |
| sample-06 | 2880×2160 | 27.5 s | 10 / 275 | 100.5 s / 3.66× | 82.2% | 32 | passed | LE/LK/RE/RK、CR 可；speed/stroke 不可（uncalibrated） |
| sample-07 | 3840×2160 | 27.1 s | 10 / 272 | 105.3 s / 3.88× | 84.6% | 32 | passed | LE/LK/RE/RK、CR 可；speed/stroke 不可（uncalibrated） |
| sample-08 | 3840×2160 | 33.9 s | 10 / 340 | 123.4 s / 3.63× | 81.2% | 43 | passed | LE/LK/RE/RK、CR 可；speed/stroke 不可（uncalibrated） |
| sample-09 | 3840×2160 | 12.4 s | 10 / 124 | 44.7 s / 3.61× | 62.1% | 27 | degraded | LE/LK/RE/RK 可；CR 不可（insufficient_cycles）；speed/stroke 不可（uncalibrated） |
| sample-10 | 3840×2160 | 15.2 s | 10 / 152 | 54.9 s / 3.62× | 68.4% | 29 | degraded | LE/LK/RE/RK 可；CR 不可（insufficient_cycles）；speed/stroke 不可（uncalibrated） |
| sample-11 | 2880×2160 | 32.2 s | 10 / 322 | 137.0 s / 4.25× | 68.9% | 43 | passed | LE/LK/RE/RK、CR 可；speed/stroke 不可（uncalibrated） |
| sample-12 | 2880×2160 | 27.8 s | 10 / 278 | 128.2 s / 4.61× | 75.9% | 26 | passed | LE/LK/RE/RK、CR 可；speed/stroke 不可（uncalibrated） |
| sample-13 | 3840×2160 | 9.8 s | 10 / 98 | 53.8 s / 5.50× | 35.7% | 22 | degraded | LE/LK/RE/RK 可；CR 不可（insufficient_cycles）；speed/stroke 不可（uncalibrated） |

### 关联、周期支持度、诊断与证据抽查

association_reason 顺序为 selected / ambiguous / jump / no_candidate。周期支持度列为 confidence / 有效间隔数；confidence 只用于复核分流，不是准确率。诊断缩写：ta=freestyle.target_ambiguous、vis=freestyle.visibility、cs=freestyle.cycle_support、su=freestyle.side_uncertain；列出的诊断均为 needs_review。证据时间是本次抽查的引用范围，所有抽查时段均在视频时长内，画面中可见泳者；sample-05、09、10 近侧不确定，故不把左肘引用冒充近侧肘证据。

| 样例 | association_reason S/A/J/N | 周期支持度 conf/间隔 | target_ambiguous | 诊断键（均 needs_review） | 证据抽查 |
| --- | ---: | ---: | --- | --- | --- |
| sample-01 | 33/217/0/10 | 0.00 / 0 | 是 | ta, vis, cs | CR 8.5–8.6 s；左肘 8.5–8.6 s，已核对 |
| sample-02 | 89/236/0/5 | 0.00 / 0 | 是 | ta, vis, cs | CR 15.5–15.5 s；右肘 15.5–15.5 s，已核对 |
| sample-03 | 217/35/2/12 | 0.67 / 13 | 是 | ta, cs | CR 13.1–13.7 s；左肘 15.3–16.2 s，已核对 |
| sample-04 | 59/46/0/0 | 0.00 / 0 | 是 | ta, vis, cs | CR 5.5–5.7 s；左肘 5.5–5.7 s，已核对 |
| sample-05 | 63/45/0/0 | 0.00 / 0 | 是 | ta, su, vis, cs | CR 5.0–5.0 s，已核对；近侧未判定 |
| sample-06 | 226/36/1/12 | 0.40 / 7 | 是 | ta, cs | CR 19.0–19.4 s；左肘 13.5–13.8 s，已核对 |
| sample-07 | 230/42/0/0 | 0.00 / 4 | 是 | ta, cs | CR 14.6–15.8 s；左肘 11.1–11.3 s，已核对 |
| sample-08 | 276/64/0/0 | 0.47 / 3 | 是 | ta, cs | CR 31.5–33.3 s；左肘 12.2–12.7 s，已核对 |
| sample-09 | 77/47/0/0 | 0.00 / 0 | 是 | ta, su, vis, cs | CR 6.1–6.1 s，已核对；近侧未判定 |
| sample-10 | 104/48/0/0 | 0.00 / 0 | 是 | ta, su, vis, cs | CR 6.2–6.9 s，已核对；近侧未判定 |
| sample-11 | 222/56/4/40 | 0.60 / 9 | 是 | ta, vis, cs | CR 19.2–19.7 s；左肘 16.7–17.7 s，已核对 |
| sample-12 | 211/39/4/24 | 0.67 / 9 | 是 | ta, vis, cs | CR 14.4–17.8 s；左肘 13.7–13.8 s，已核对 |
| sample-13 | 35/63/0/0 | 0.00 / 0 | 是 | ta, vis, cs | CR 4.9–5.0 s；左肘 4.9–5.0 s，已核对 |

### 汇总与观察

- 门禁：passed 6/13，degraded 7/13，blocked 0/13；13/13 均生成 AnalysisResult 与 report_data_ref。指标可用率分母均为 13：左肘、左膝、右肘、右膝各 13/13；cycle_rate 为 6/13；speed、stroke_length 各 0/13（均因 uncalibrated）。
- 耗时：平均 3.78×片长，最大 5.50×片长；这组 CPU 基线慢于实时。没有设置或检验硬性能阈值。
- association_reason 汇总：selected 1,842 帧、ambiguous 974 帧、jump 11 帧、no_candidate 103 帧，共 2,930 个采样帧。原始预测在 2,846/2,930 帧包含多个检测候选；候选数不等于真实泳者人数。逐条证据抽查中，选中框覆盖可见泳者；这不构成整段身份连续性或准确率结论。
- 103 个 no_candidate 帧中，93 帧的所有检测 person_score 均低于 0.3；另 10 帧仍有较高 person_score，但没有可用候选。低分与多数断段同时出现，剩余情况原因未单独归因。各样例仍有 18–54 个选中段；不跨缺口合并周期。
- freestyle.target_ambiguous 与 freestyle.cycle_support 各在 13/13 样例出现并需复核；freestyle.visibility 出现在 9/13，freestyle.side_uncertain 出现在 3/13。cycle_support confidence 均低于 0.80，包括已给出 cycle_rate 的样例。
- 本次没有证据足以判定 torso-v2 权重或 wrist-v2 显著度比例 0.20 明显不合适。选人歧义较多、周期支持度普遍偏低，且没有人工真值，无法区分临时 RTMO 候选质量与规则口径的影响；不调整 RULES 参数，列入后续负责人复核。
- 人工真值目录未提供，周期频率和肘、膝角度误差均标为未评估；无误差分母或缺失量可报告。没有使用旧 swim 原型、SwimXYZ、仓库外预标注或历史结果。

### 5.2 复核命令

    $ OPENSPEC_TELEMETRY=0 openspec validate add-freestyle-analysis-engine --strict
    Change 'add-freestyle-analysis-engine' is valid
    $ cd services/analysis-engine && .venv/bin/python -m pytest -q
    100 passed, 1 warning in 3.71s
    $ export GIT_CONFIG_COUNT=0; git diff --check
    退出码 0，无输出

pytest 的单条警告为 worktree 权限阻止写入 pytest cache；测试本身通过。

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

## 独立复核修复：V1–V3、N1、N2

- V1 选人规则已升为 `torso-v2`。候选记录可见度、方向、相对躯干长度、连续性与总分；方向权重 0.35，水平夹角分按 `max(0, 1 − min(angle, 90°) / 90°)`，相对长度权重 0.15，连续性权重 0.15，可见度权重 0.35。margin 0.12、相对位移上限 1.2 不变。选择不读取 bbox、person_score、track_id。`test_torso_v2_ignores_static_vertical_observer` 验证静止竖直旁观者不影响选人、门禁与指标；`test_torso_v2_abstains_on_similar_horizontal_people` 验证相似候选待复核且不拼周期；原 `test_crossing_gap` 断段断言保持成立。
- V2 峰规则已升为 `wrist-v2`。派生腕肩纵向差使用 `[1, 2, 1] / 4` 轻度平滑；以每帧躯干长度的 0.20 为显著度下限，窗口为左右各 700 ms（段边界裁剪），最小峰距 300 ms。采样与候选间隔不改原始点或派生轨迹坐标。`freestyle.cycle_support` 按有效间隔数和 IQR/中位数给置信度，低于 0.80 为 needs_review；分数用于复核分流，不是准确率。`test_wrist_v2_recovers_noisy_1200ms_cycle` 固定种子 7、11、23、47，四次均为 50 次/分，相对误差 0%；原无噪声 150 次/分仍通过。`test_wrist_v2_pure_noise_has_no_rate_and_requests_review` 确认纯噪声节奏 unavailable 并产生复核诊断。
- V3 每项角度引用实际参与计算的连续选中段；周期引用同段首末峰范围，不跨缺口；不可用项引用对应依据段。结果额外包含可解析且带 SHA-256 的派生 JSON 产物证据。`pipeline.verify()` 校验唯一证据 ID、闭合引用、frame 时间戳、time_range 边界、artifact JSON 可解析性与摘要。测试为 `test_metric_evidence_splits_at_selection_gap`、`test_pipeline`、`test_verify_supports_frame_evidence`、`test_verify_rejects_evidence_outside_sample_range`、`test_verify_rejects_bad_derived_artifact_evidence_sha`、`test_verify_rejects_non_json_artifact_evidence`。
- N1 `freestyle.visibility` 使用近侧有效比例；近侧不确定时采用两侧较低值。远侧低可见度不单独生成诊断。`test_visibility_uses_near_side_only` 覆盖近侧 1.0、远侧 0.0 的情况。
- N2 占位状态未变、未分配新编号。AG-M11 的 `example_files` 包含 `report-data.schema.json` 与 `engine.example.json`；AG-M12 也包含 `report-data.schema.json`。原因是 Schema 枚举中有含 AG-M 编号的提示文字，需要把这些文件纳入 Mock 扫描登记；这不是新编号，也不改变 AG-M11、AG-M12 的 open 状态。

本次复跑结果：

```text
$ OPENSPEC_TELEMETRY=0 openspec validate add-freestyle-analysis-engine --strict
Change 'add-freestyle-analysis-engine' is valid
$ OPENSPEC_TELEMETRY=0 openspec validate --specs --strict
Totals: 9 passed, 0 failed (9 items)
$ cd services/analysis-engine && .venv/bin/python -m pytest -q
100 passed, 1 warning in 5.62s
$ PYTHONPATH="services/analysis-engine/.venv/lib/python3.13/site-packages" python -m pytest services/cloud/tests/test_analysis_gateway_contract.py
177 passed, 1 warning in 0.64s
$ RUFF_CACHE_DIR=/tmp/swim-pr2-ruff-cache ruff check services/analysis-engine
All checks passed!
$ export GIT_CONFIG_COUNT=0; git diff --check
退出码 0，无输出
```

直接使用当前 shell 的 `python -m pytest services/cloud/tests/test_analysis_gateway_contract.py` 时，环境中的 jsonschema 未注册 `date-time` 格式检查器而失败 1 项；根锁文件包含 `rfc3339-validator==0.1.4`，但该 Conda 环境未安装它。通过独立锁环境提供该锁定校验依赖后复跑，契约测试 177 项通过。引擎 pytest 与 Cloud pytest 的缓存目录均因 worktree 权限限制产生一条 pytest cache 警告；测试本身通过。5.2 已完成，运行统计、证据抽查及未评估的误差项见本报告「5.2 授权样例真实推理」。

## Mike 评审修复（R1、R2）

针对 [Mike 对 972ab6a 的评审](https://github.com/TuIanL/zhiyong-swim-platform/pull/25#pullrequestreview-6463139841) 复核并修复以下两项。

### R2 恢复与取消

旧流程先检查停止和超时，后复验成功结果。取消可把成功写成 stopped，再次启动会直接退出 20。媒体缺失（input_unavailable）、大小或摘要不符（validation_failed）、适配器或权重加载失败（engine_error）和超时（timeout）也可能先写 failed。

现在启动及 end() 写入 stopped 或 failed 前都调用 recover()。同一绑定下，先核对检查点位置、验证模式、版本清单、媒体引用、任务、运行、attempt、输入和 Profile，再调用 verify() 校验报告、引用和摘要。保持原有采样率冲突拒绝行为。有效 succeeded 或 verification_only 保留原字节并退出 0，复验无需读取媒体或加载权重。产物损坏或缺失时保留现有产物，写脱敏 engine_error 并退出 2。验证专用结果仍不得提交。

- `test_resume_success` 用进程内合成适配器模拟 succeeded，覆盖启动即停止、媒体缺失、摘要变化、超时设为零和权重缺失。`test_resume_verification_only` 覆盖验证模式。`test_end_preserves_success` 模拟退出前出现有效结果。
- `test_resume_invalid_report` 覆盖报告摘要不符、缺失和 Schema 不符。`test_term_after_success` 对真实子进程立即发 SIGTERM，允许退出 0 或处理器安装前由系统终止，两种情况都要求成功文件逐字节不变。`test_term` 验证未完成运行仍退出 20，stopped 位置与检查点一致。

### R1 显示尺寸

v1 原文和 Schema 未区分编码与显示宽高。原先解码已旋转，批内尺寸断言却把快照错误归到 engine_error。现在从首个采样帧起逐帧检查显示尺寸，覆盖重放和后续推理批次。未改 Schema 或样例。

`test_display_dimensions` 用 PyAV 临时生成编码 320×180 的视频，验证无旋转显示 320×180、±90° 显示 180×320，正确快照均跑通。`test_reject_encoded_dimensions` 验证两种旋转误填编码尺寸均退出 2、validation_failed，未调用推理、未写检查点。`test_ffprobe_display_dimensions` 按契约命令比对三组尺寸，本机 3 项均实际执行并通过。[93b1412 的 GitHub Actions 引擎作业](https://github.com/TuIanL/zhiyong-swim-platform/actions/runs/51726407513/job/159904979253) 输出 `117 passed, 3 skipped in 6.91s`。引擎测试中唯一的跳过条件是找不到 ffprobe，故 CI 未执行这 3 项。PyAV 解码、管线和拒绝测试均已执行，未改 CI 配置。

### 待负责人决定

- Mike 已认可显示尺寸。引擎在推理前拒绝不匹配的尺寸，即使宽高恰好对调也不自动纠正。若需过渡期兼容，由 Mike 决定后另开任务。
- ES-05 尚待 Mike 实现探测和快照写入，并以 Edge 实际生成的快照联调。Q6 的运行映射、检查点恢复、停止证明和成功结果优先校验导入仍待确认。实际兼容性验证和评审记录尚未完成，1.4b 保持未勾选。
- 既有 6 passed / 7 degraded 仅作临时模型门禁基线，本轮未重跑真实样例或调整 RULES、阈值、门禁。

### 本机验证

引擎虚拟环境另有安装副本，使用 PYTHONPATH 并核对 pipeline.__file__ 指向本 worktree 源码，子进程也优先加载该源码。当前 shell 缺少 rfc3339-validator，沿用上次的引擎锁定环境补足根锁同版本依赖。两组 pytest 均 0 跳过。

```text
$ OPENSPEC_TELEMETRY=0 openspec validate add-freestyle-analysis-engine --strict
Change 'add-freestyle-analysis-engine' is valid
$ OPENSPEC_TELEMETRY=0 openspec validate --specs --strict
Totals: 9 passed, 0 failed (9 items)
$ cd services/analysis-engine && export PYTHONPATH="$PWD" && .venv/bin/python -m pytest -q
120 passed in 4.68s
$ PYTHONPATH="services/analysis-engine/.venv/lib/python3.13/site-packages" python -m pytest services/cloud/tests/test_analysis_gateway_contract.py
177 passed in 0.33s
$ RUFF_CACHE_DIR=/tmp/swim-pr2-ruff-cache ruff check services/analysis-engine
All checks passed!
$ export GIT_CONFIG_COUNT=0; git diff --check
退出码 0，无输出
```
