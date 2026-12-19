# 自由泳分析引擎 · PR 1

本包提供[模型接入协议](../../docs/contracts/pose-adapter-v1.md)、离线夹具和 ES-05 输入校验入口。仅支持 Python 3.13、Linux 或 macOS 的本地文件系统，采用 POSIX 文件锁和 SIGTERM。部署者预装依赖，不在运行时获取网络资源。CI 不加载权重。实际视频解码、模型推理、指标和报告留给 PR 2。

## 安装和自检

在 services/analysis-engine 下执行。重新锁定依赖时使用锁文件首行所列 uv 命令。

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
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
