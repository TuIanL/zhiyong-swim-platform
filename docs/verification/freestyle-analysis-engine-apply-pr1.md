# 自由泳分析引擎 PR 1 实施验证

[Draft PR #21](https://github.com/TuIanL/zhiyong-swim-platform/pull/21) 从 b2ebdba 实施任务组 1、2。同步时 main 为 8097170。根依赖与 main 一致，CI 只追加独立 Python 3.13 CPU job。以下均为本地验证。

## 交付与证据

- 1.1、1.3 的 [独立接入文档](../contracts/pose-adapter-v1.md) 内三个 JSON 代码块由 test_pose.py 直接解析。覆盖文档往返、单帧和跨批、多人、空帧、可选字段、换包与点位映射、摘要及非法版本、重置恢复、JSONL 缺行多行、重复错序和正式模式拒绝验证替身。
- 1.2 的 [权威登记表](../contracts/analysis-gateway/v1/placeholders.json) 新增 AG-M11 临时官方 Body7、AG-M12 假适配器与合成夹具、AG-M13 JSONL 回放。三者为 open。AG-M01 保持 open。新 Profile 与样例已合入 PR 分支，但 freestyle 样例为 AG-M12 合成数据。profiles.schema.json 的条目禁止额外属性，尚无字段将 mock.synthetic 标为测试专用。新增字段属于共享契约变更，留待任务 4.3 或负责人决定。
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

- v1 仅接收单文件权重。多文件模型采用单个归档、清单文件或其他形式，以及如何校验各组成文件，待负责人决定。

- Q6 已获 TuIan 批准，仍需 Mike 核实运行映射、恢复、停止证明与结果取回。当前引擎在本地授权文件中绑定上下文和媒体。除 stitched_side 外，primary 仅在调用方独立确认已拼接时接受。此约定待联调，未变更 Gateway Schema 或 Runtime。
- 设计中旧选项段落保留原文，按前置签认执行。PR 2 前核实目标机及样例授权。正式报告正文与真实模型结果尚无验证结论。

## PR 1 独立复核修订 V1–V4

本节记录 e39d13b 之后的复测，上方 40 项是初次实施时的引擎测试数。

- V1 新增 swim-pose-check。默认六帧，另测 NPZ 输入、回放摘要与尾行、不同批次切分、非有限数、帧号错位、reset 失效、异常脱敏、报告防覆盖。Fake 和 SinglePoint 通过两帧内部夹具，正式入口拒绝验证专用类。成功演示使用测试目录中的 Compliant 类，未加载真实模型或评估识别效果。
- V2 补齐环境、单文件权重、质量标志归属、缺失组合、分批、异常和采样清单。沿用 validate_person 较严格的分数与坐标约束，另在加载时拒绝非普通文件，在帧、人员和点层拒绝未登记字段，避免提供方混入质量标志。保留三个原始 JSON 代码块。引擎业务层的 engine_error 转换由后续推理接入承担，自检工具保留异常类型和脱敏原因。
- V3 仅修改 AG-M01 的 summary，保留原退出条件与 open 状态，差距见上方登记说明。
- V4 改名 test_multiple_persons 并删除无效算式。坐标逆变换由适配器负责，PR 2 的 RTMO 适配器测试需实际验证缩放与补边还原。

### 修订版实测输出

在引擎目录离线重装可编辑包以刷新脚本入口。以下两次运行的 sample 是仅含三个字节 abc 的临时文件，sha 为其 SHA-256。PYTHONPATH 只用于导入仓库内测试类，正式使用时安装提供方包。

```text
$ cd services/analysis-engine && .venv/bin/python -m pytest -q
.................................................................        [100%]
65 passed in 5.20s

$ PYTHONPATH=. .venv/bin/swim-pose-check --adapter tests.test_pose:Fake --weights "$sample" --weights-sha256 "$sha"
通过 输入帧 · 6 帧
失败 描述与权重 · ValueError: verification_only
exit=2

$ PYTHONPATH=. .venv/bin/swim-pose-check --adapter tests.test_conformance:Compliant --weights "$sample" --weights-sha256 "$sha" --report "$sample.json"
通过 输入帧 · 6 帧
通过 描述与权重 · describe 与文件摘要一致
通过 单帧批 · 逐帧校验通过
通过 多帧批 · 批量校验通过
通过 批次切分 · 单帧与多帧结果一致
通过 重置确定性 · 重跑结果一致
通过 检查点恢复 · 恢复后续帧一致
通过 JSON 序列化 · 无非有限数
通过 COCO-17 映射 · 点位映射可执行
exit=0
```

仓库根目录使用 Cloud 锁定环境，以下为命令和输出摘要。两组测试均无跳过。唯一警告来自 Starlette 使用已弃用的 anyio.abc.BlockingPortal 别名。

```text
$ python -m pytest services/cloud/tests/test_analysis_gateway_contract.py
169 passed, 1 warning in 0.34s
$ OPENSPEC_TELEMETRY=0 openspec validate add-freestyle-analysis-engine --strict
Change 'add-freestyle-analysis-engine' is valid
$ export GIT_CONFIG_COUNT=0; git diff --check
```

空白检查无输出，退出码 0。
