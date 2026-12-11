# ES-02 Debian 集成验收

## 固定版本与环境

- 修复后实测实现提交 `061041cdce6c1b42f39eb668e5c70ee7b5c1820a`
- 对照的 `main` 提交 `47c2e9f394e25d7da0044279b9e968b310eb2073`
- 2026-12-11（北京时间）在 QEMU Debian 13.8 amd64 来宾中检出上述实现提交。开始与结束均用 `git status --porcelain --untracked-files=all` 核对工作树。
- Python 3.13.5，Debian FFmpeg 与 ffprobe `7:7.1.6-0+deb13u1`，MediaMTX `v1.22.1`。逐项核对 Edge 的锁文件后，使用 `pip install --no-index --no-build-isolation --no-deps --target` 安装来自固定检出的 Edge 包，并核对导入路径。
- 测试使用回环合成视频和独立 SQLite 账本。证据 JSON 保留实测 UTC、文件和采集标识、序号、媒体摘要、账本记录与异常结果。现场摄像头与场馆网络属于后续联调范围。

## 录制验收

```sh
bash services/edge-runtime/tests/es02_bench/bench.sh record-acceptance srt
bash services/edge-runtime/tests/es02_bench/bench.sh record-acceptance rtsp
```

正常场景验证 MP4 独立解码、FileStore 引用、CaptureFact 与 Outbox 一一对应，以及同目录互斥和取消后的拒绝。断流场景暂挂合成推流，观察诊断与退避，再恢复推流。RTSP 另实际结束并重启推流进程，验证读到 EOF 时也会重连。

恢复场景读取到录制进程退出，重新打开 FileStore 中的每一段 MP4 独立解码，核对时长、帧率、字节数和 SHA-256。每段均与 FileRecord、CaptureFact、Outbox 一一对应，重连后使用新标识，账本序号连续。独立进程重试旧段仍复用原文件、事件和序号。高码率场景在暂停恢复所用的同一账本上复核单段硬上限、账本导出和已发布文件摘要。

| 协议 | 验收时间（北京时间） | 正常分段时长 | 暂挂后触发退避用时 | 恢复首段与尾段（均为 25 fps） |
| --- | --- | --- | --- | --- |
| SRT | 00:43:32–00:45:20 | 10.00 秒、4.00 秒 | 7.63 秒 | 10.00 秒（序号 3）、5.20 秒（序号 4） |
| RTSP | 00:45:32–00:48:16 | 10.00 秒、3.16 秒 | 7.85 秒 | 10.00 秒（序号 3）、2.96 秒（序号 4） |

RTSP 推流进程实际退出后 1.69 秒，Edge 收到 `recording_source_eof` 并进入首轮退避。首轮等待时间为 0.988 秒，第二次录制尝试成功。退出时已封口的旧尾段仍登记为序号 3（2.56 秒），恢复后登记序号 4（10.00 秒）和序号 5（4.76 秒），帧率均为 25 fps。此场景共核对 4 段媒体及各自的账本关联。

两种协议的高码率场景均返回 `segment_too_large`，未封口文件停在 16,777,216 字节，原有 3 段媒体及账本记录完整保留。验收检查了录制进程回收与台架端口释放。

[SRT 逐段与账本证据](verification-evidence/srt.json) · [RTSP 逐段与账本证据](verification-evidence/rtsp.json)

## Edge 回归与规格校验

```sh
python -m pytest -q -ra -p no:cacheprovider \
  --basetemp "$EDGE_TEST_TEMP" --junitxml "$EDGE_TEST_XML" services/edge-runtime/tests
openspec validate --changes --strict
openspec validate --specs --strict
```

Edge 全量回归执行了 170 项测试，全部通过，0 失败、0 跳过、0 排除。新增用例覆盖 FFmpeg 遇到输入 EOF 但退出码为 0 时的自动重连、有限录制的剩余时长预算，以及普通诊断信息的过滤。用 JUnit 默认格式输出时，既有的 `test_T43_scan_tiers` 产生一条 `record_property` 格式警告。

针对早先在 Debian 台架复现过的 `test_REVERIFY_W10_audits_both_known_objects_under_recovery[False]` 和 `[True]`，另在干净 `main` 基线检出执行下列对照。两项通过，同文件其余 11 项因 `-k` 筛选未执行。这两项在本轮候选的全量运行中也通过。

```sh
python -m pytest -q -ra -p no:cacheprovider \
  --basetemp "$EDGE_BASELINE_TEMP" --junitxml "$EDGE_BASELINE_XML" \
  services/edge-runtime/tests/test_reverification.py \
  -k test_REVERIFY_W10_audits_both_known_objects_under_recovery
```

两条 OpenSpec 严格校验命令通过，验证了 1 个进行中的变更和 8 份主规格。

## 交付

修复与复验结果纳入原 PR，目标分支为 `main`。[PR #15](https://github.com/TuIanL/zhiyong-swim-platform/pull/15)
