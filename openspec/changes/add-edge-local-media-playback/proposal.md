# ES-04 本地录像目录与回放

## Why

ES-02 已在 Debian 13 将合成 RTSP/SRT 流录为独立 MP4，并通过 FileStore 登记文件、采集事实与 Outbox。ES-04 补齐从已登记录像到查找、核验和本地播放的链路，使已有录像可以直接作为验收输入和后续控制台接入样本。

## What Changes

- 基于当前 Runtime 账本列出已完成登记的 ES-02 录像。复用 `file_id`、采集关联、账本时间、预期字节数与 SHA-256，沿用 FileStore 的可用状态与恢复阻断。
- 增加按文件核验的本地接口，从已发布 MP4 读取实际时长、大小和 SHA-256。兼容已有 ES-02 录像及账本格式。
- 增加按 `file_id` 流式返回 MP4 的回环接口，支持一段字节范围读取。隔离配置须显式启用，并为三个媒体接口校验本机操作凭据。
- 在 Debian 13 使用 ES-02 既有录制入口产生的合成录像，验证列表、实测元数据、HTTP 解码播放和不可用文件的拒绝行为。

## Capabilities

### New Capabilities

- `edge-local-media-playback` — Edge 本地录像目录、按件完整性核验与受控 MP4 回放。

### Modified Capabilities

## Impact

- 开发范围为 `services/edge-runtime/` 的隔离 CLI、只读目录查询、FileStore 引用与模块内测试。方案复用现有 SQLite 账本结构、已安装的 FFmpeg 工具链及既有录制发布流程。
- 首个消费者为 Debian 台架的本机验收客户端。Venue Console 后续按 ES-03 的会话与权限方案接入。局域网发布、前端页面、Cloud 媒体、转码和保留策略属于后续切片。
- 方案以 `main` 的 `bae4080f96d2a034445a344e3099b41732318157` 为依据。[ES-02 合并 PR](https://github.com/TuIanL/zhiyong-swim-platform/pull/15) · [ES-02 录制规格](https://github.com/TuIanL/zhiyong-swim-platform/blob/bae4080f96d2a034445a344e3099b41732318157/openspec/changes/add-edge-camera-recording/specs/edge-camera-recording/spec.md) · [Notion ES-04](https://app.notion.com/p/ES-04-41ef602574aa81d6b737fcd37ab077b1)
