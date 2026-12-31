# 自由泳分析引擎 · PR 2

本包提供[模型接入协议](../../docs/contracts/pose-adapter-v1.md)、离线夹具和 ES-05 输入校验入口。仅支持 Python 3.13、Linux 或 macOS 的本地文件系统，采用 POSIX 文件锁和 SIGTERM。部署者预装依赖，不在运行时获取网络资源。CI 不加载权重。配置正式适配器后可从授权视频生成待复核报告。

## 安装和自检

在 services/analysis-engine 下执行。重新锁定依赖时使用锁文件首行所列 uv 命令。

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation .
.venv/bin/python -m pytest -q
```

## 模型提供方自检

在 services/analysis-engine 中按上述步骤安装引擎，再将提供方的独立包安装到同一虚拟环境。把模块名、权重路径和 SHA-256 换成本机实际值。

```sh
.venv/bin/swim-pose-check --adapter provider.pose:Adapter \
  --weights "$WEIGHTS" --weights-sha256 "$SHA256" --report check.json
```

默认生成六帧，覆盖 64×48、65×49 和 320×180。可追加 `--frames sample.npz` 或 `--replay DIR`，也可同时使用。NPZ 至少两帧，键为 uint8 的 rgb[N,H,W,3]、严格递增的整数 frame_index[N] 和非递减的整数 t_ms[N]，帧号与时间均非负。回放目录放置 describe.json 和 predictions.jsonl，须使用同一权重、同一采样序列。

工具按正式模式加载提供方代码，检查描述与摘要、单帧和多帧推理、批次切分、重置确定性、检查点恢复、严格 JSON 序列化和点位映射。仅指定 --replay 时加载验证专用回放类，逐帧比较并检查尾部。--report 可省略，指定时写入各项 pass/fail 与原因。退出码 0 表示全部通过，1 表示检查失败，2 表示参数、加载或报告写入失败。合成帧只验证接口行为，不评估识别效果。

## ES-05 调用样例（待 Mike 确认）

### 正式离线运行

将 engine.example.json 复制到仓库外的受控目录，填写本机权重绝对路径。可信部署方指定 --config，不从任务加载模块、权重、采样率或超时。只安装经过审核的提供方包。默认 10 帧/秒，sample_fps 为 1–1000 的整数。timeout_seconds 默认为 600，超时与 SIGTERM 在阶段和批次边界检查，不强行打断单次底层推理。

```sh
.venv/bin/swim-analysis --config "$ENGINE_CONFIG" --context "$CONTEXT" \
  --grant "$GRANT" --contracts ../../docs/contracts/analysis-gateway/v1 \
  --run-dir "$RUN_DIR"
```

1. 使用下文的任务及授权文件，媒体尺寸按显示方向填写。latest_run.version_manifest 使用 pipeline.id=freestyle.basic，版本 1，metrics_schema_version、diagnostics_rule_version、report_schema_version 为字符串 1。models 中唯一条目取 describe 的 model_name、model_version、weights_sha256，分别填 name、version、sha256。pose_schema 取 keypoint_schema。正式来源 engine，构建前缀 freestyle-。
2. 每批至多 8 个采样帧。checkpoint.json 的 position 是已提交批次数，绑定运行、配置摘要和批产物摘要。崩溃后同参数恢复，reset 后按原批次重放已提交前缀，丢弃重复推理输出，复用校验过的批产物。progress.json 阶段为 verify_media、decode、infer、metrics、report。
3. 等待退出并核对 binding。成功退出 0，result.json 中 state=succeeded，result 为完整 AnalysisResult。按 result.report_data_ref、manifest_ref 的 artifact_id 在私有运行目录读取同名文件，按实际字节比对 sha256。清单含原始 JSONL 的 raw 引用、派生轨迹 track 引用、实际采样序列、版本和参数。原图不写入这些文件。运行目录、批文件和清单限本机授权访问，不能直接上行。
4. 阻断、超时、推理错误退出 2，state=failed，仅取脱敏 error，不得读取成功报告。停止退出 20，核对 stopped 与最后提交位置。重试使用新 run ID 和目录。禁止在同一运行切换模式。验证专用适配器只允许独立验证配置 verification_only=true 和 mock 来源、mock-AG-M12 构建，返回 verification_only，永不提交或发布。

Q6 恢复约定待 Mike 确认（1.4b）。已有通过复验的成功结果时，取消请求不会覆盖它，进程退出码为 0，Edge 恢复时应先校验并导入该成功结果。

### 仅检查输入的兼容调用

不传 --config 时沿用 PR 1 的以下字节检查点和 input_verified 约定。

MOCK(AG-M12) 下列命令以临时字节流验证文件交接。真实调用方应先从受信分派与本地授权记录取得上下文绑定，再单独解析媒体。禁止将任务传入的路径或其自行声明的授权用作 grant。

```sh
example_dir=$(mktemp -d)
.venv/bin/python tests/example.py "$example_dir"
.venv/bin/swim-analysis --context "$example_dir/context.json" \
  --grant "$example_dir/grant.json" --contracts ../../docs/contracts/analysis-gateway/v1 \
  --run-dir "$example_dir/run"
cat "$example_dir/run/result.json"
```

- 每个运行启动一个进程。部署方提供只读契约目录及独占的私有运行目录。context.json 只含 v1 snapshot、running 状态的 task（带 running 的 latest_run）和 parameters。使用 venue_capture、单路拼接画面、edge_local_file 和 single_media。
- grant.json 是受信调用方独立提供的本机文件，禁止上行。local_file 指定已授权的不可变普通文件，binding 含 analysis_task_id、analysis_run_id、attempt、media_ref_id、context_sha256。摘要为 context 对象经 Python json.dumps(sort_keys=True, separators=(",",":"), ensure_ascii=True, allow_nan=False) 编码的 UTF-8 字节的 SHA-256 小写十六进制。这里只用于本地绑定。校验摘要不能代替上游身份授权。
- 默认要求 role 为 stitched_side。若既有单路媒体标为 primary，受信调用方需在 grant 顶层额外声明 stitched_side 为 true。检查点 checkpoint.json 的 position 是已核验前缀字节数，附前缀摘要与绑定。progress.json 中 verify_media 的 fraction 只代表媒体读取进度。文件分别原子替换，以检查点为准。同运行异常中断可重传原参数，从头校验前缀再继续。重试更换运行 ID、递增 attempt 并使用新目录。
- 调用方等待进程退出并比对 result.json 的 binding。0 表示 input_verified，仅完成摘要校验，不能上报分析成功。收到 SIGTERM 后在块边界停止，写入 stopped 和最后提交位置，退出码 20 且结果匹配才是停止证明。成功先提交则按完成处理。重复停止保留原证明。强杀或信号直接终止均无证明。
- 退出码 2 表示失败。可写且归属匹配时提供 failed 和脱敏 error，绑定检查前失败的 binding 为 null。目录冲突、文件锁竞争或不可写时可能无新结果，禁止读取旧文件当作当前成功。测试入口不接收模型、回放路径或模块配置。

### 自由泳输入与复核

输入要求为俯卧自由泳、同一泳者的侧视视频，**拼接画面不得水平镜像**。direction-v1 以肩中点相对髋中点的水平位置投票。朝左近侧为左，朝右近侧为右。两方向各至少 20 帧且各占选中帧至少 20% 时，statistics.near 为 both。两侧各只取近侧时段计算肘膝均值，按较低的近侧可见比例检查 visibility，四角度和频率均为核心。freestyle.direction_changed 引用两个方向的时段，需复核。其余按多数方向，角度取全程有效均值，仅近侧肘膝与频率为核心。未满足往返条件且票数相同或无人选中时近侧为空，保守检查双侧。

torso-v3 仅在原判歧义时剔除与首选中心距离小于首选躯干长 0.3 倍的重复候选，再判断歧义。trajectory 的 merged_person_indices 记录剔除项，关键点不合并。关联中断后须复核目标身份。

wrist-v3 取左右腕相对各自肩的高度差，按躯干长归一。以真实时间每 4 秒开一个 8 秒窗，合并单频拟合的解释方差，验证主峰后取各窗细搜频率中位数，单位为完整周期/分。可使用同一泳者在缺口两侧的观测，不插值。双腕支持不足时返回 insufficient_cycles，不用单腕补值。清单 rules 保存参数，statistics.cycle_support 记录有效帧数 samples、主次峰 r2 和 rival、各窗首尾毫秒及频率。confidence 是截至 [0,1] 的主峰解释方差，低于 0.8 待复核。门禁 passed 只说明核心指标均可计算。阈值来自 13 条样例，尚无独立验证集。详见[规则及限制](../../openspec/changes/add-freestyle-analysis-engine/design.md)。
