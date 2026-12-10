# ES-02 Debian 集成验收

## 固定版本与环境

- 实测实现提交 `21abdbfa7b347c93244d8982a5b167a84e6cffdd`
- 对照的 `main` 提交 `47c2e9f394e25d7da0044279b9e968b310eb2073`
- 2026-12-10 在 QEMU Debian 13.8 amd64 来宾中检出上述实现提交。开始与结束均用 `git status --porcelain --untracked-files=all` 核对工作树。
- Python 3.13.5，Debian FFmpeg 与 ffprobe `7:7.1.6-0+deb13u1`，MediaMTX `v1.22.1`。逐项核对 Edge 的锁文件后，使用 `pip install --no-index --no-build-isolation --no-deps --target` 安装来自固定检出的 Edge 包，并核对导入路径。
- 测试使用回环合成视频和独立 SQLite 账本。证据 JSON 保留实测 UTC、文件和采集标识、序号、媒体摘要、账本记录与异常结果。现场摄像头与场馆网络属于后续联调范围。

## 录制验收

```sh
bash services/edge-runtime/tests/es02_bench/bench.sh record-acceptance srt
bash services/edge-runtime/tests/es02_bench/bench.sh record-acceptance rtsp
```

正常场景验证 MP4 独立解码、FileStore 引用、CaptureFact 与 Outbox 一一对应，以及同目录互斥和取消后的拒绝。断流场景暂挂合成推流，观察诊断与退避，再恢复推流。重连后的首段使用新身份，独立进程重试旧段仍复用原文件、事件和序号。高码率场景用同一隔离账本验证单段硬上限，并对照超限前后的账本导出和已发布文件摘要。

| 协议 | 北京时间 | 正常分段时长 | 断流及恢复 | 超限结果 |
| --- | --- | --- | --- | --- |
| SRT | 21:45:51–21:47:32 | 10.00 秒、4.00 秒 | 暂挂输入后 8.10 秒观察到断流及退避。恢复首段序号 3，重试旧段仍为序号 2。 | 52,535,216 bit/s，未封口文件停在 16,777,216 字节。原有 3 段及账本记录保留。 |
| RTSP | 21:47:43–21:49:19 | 10.00 秒、2.72 秒 | 暂挂输入后 7.12 秒观察到断流及退避。恢复首段序号 3，重试旧段仍为序号 2。 | 52,538,052 bit/s，未封口文件停在 16,777,216 字节。原有 3 段及账本记录保留。 |

两种协议均返回 `segment_too_large`，恢复前后已发布片段的 SHA-256 可独立复核。验收检查了录制进程回收与台架端口释放。

[SRT 逐段与账本证据](verification-evidence/srt.json) · [RTSP 逐段与账本证据](verification-evidence/rtsp.json)

## Edge 回归与规格校验

```sh
python -m pytest -q -ra -p no:cacheprovider \
  --basetemp "$EDGE_TEST_TEMP" --junitxml "$EDGE_TEST_XML" services/edge-runtime/tests
openspec validate --changes --strict
openspec validate --specs --strict
```

Edge 全量回归执行了 167 项测试，全部通过，0 失败、0 跳过、0 排除。用 JUnit 默认格式输出时，既有的 `test_T43_scan_tiers` 产生一条 `record_property` 格式警告。

针对早先在 Debian 台架复现过的 `test_REVERIFY_W10_audits_both_known_objects_under_recovery[False]` 和 `[True]`，另在干净 `main` 基线检出执行下列对照。两项通过，同文件其余 11 项因 `-k` 筛选未执行。这两项在本轮候选的全量运行中也通过。

```sh
python -m pytest -q -ra -p no:cacheprovider \
  --basetemp "$EDGE_BASELINE_TEMP" --junitxml "$EDGE_BASELINE_XML" \
  services/edge-runtime/tests/test_reverification.py \
  -k test_REVERIFY_W10_audits_both_known_objects_under_recovery
```

两条 OpenSpec 严格校验命令通过，验证了 1 个进行中的变更和 8 份主规格。

## 交付

双协议验收证据已加入独立 draft PR，目标分支为 `main`。[PR #15](https://github.com/TuIanL/zhiyong-swim-platform/pull/15)
