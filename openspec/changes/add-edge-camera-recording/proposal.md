# Proposal

## Why

M4.2 已交付 Edge Runtime 的本地文件发布、采集事实和 Outbox，ES-02 需要把可重复的摄像头输入接到这条链路上。先在 Debian 13 用合成 RTSP/SRT 流取得可播放分段和断流恢复证据，为后续现场联调和 ES-04 本地媒体目录提供输入。

## What Changes

- 提供单路合成视频的本地录制入口。先验证 RTSP，再用 SRT 执行同一套验收。录制采用独立可播放的 MP4 分段，并记录实际时长、帧率、字节数和文件摘要。
- 分段目标为 10 秒，单段进入发布链路的硬上限为 16 MiB。同一时刻串行处理一个已封口片段，使用既有 Assignment 授权、文件校验、持久化与发布语义。
- 明确首帧超时、无视频进度判定、有上限的退避重连和退出行为。验证短时断流后可以继续录制，旧片段可读且采集事实和 Outbox 无重复。
- 将合成流、正常录制、超限片段和断流恢复纳入 Debian 13 的可复现实测。真实设备联调由项目负责人协调，作为 ES-02 的后续验收。

## Capabilities

### New Capabilities

- `edge-camera-recording`：在 Edge 上接入 RTSP/SRT 视频源、本地分段录制、有界登记和断流恢复。

### Modified Capabilities

无。

## Impact

- 实现与测试位于 `services/edge-runtime/`，FFmpeg、ffprobe 和合成源的准备及验收命令归属 Edge 模块。首轮在独立 Debian 来宾使用本地测试网络和临时数据目录。
- 复用 [Edge 持久化规格](../../specs/edge-runtime-persistence/spec.md) 和 [M4.2 运行说明](../../../services/edge-runtime/README.md) 中的作用域、单实例锁、FileRecord、CaptureFact 和 Outbox 约定。接口范围为 Edge 模块内部，云端工作类型、上传契约和跨模块数据模型沿用既有版本。
- 本地探测结果用于验收及 ES-04 的后续设计。任务状态、现场设备和最终验收安排以 [Notion · ES-02](https://app.notion.com/p/P1-RTSP-SRT-410f602574aa81fb9900e59b23d832fc?pvs=23) 为准。
