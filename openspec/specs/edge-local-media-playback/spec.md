# edge-local-media-playback Specification

## Purpose

为独立 Debian 场馆 Edge 提供已登记录像的本地目录、按文件完整性核验与回放。操作者可以使用同一个文件标识核对原始媒体，沿用现有 Runtime 数据隔离和可用性边界。

## Requirements

### Requirement: 本地目录仅列出已完成登记的录像

Edge SHALL 提供带分页的 `GET /v1/local/recordings`，按稳定顺序返回当前 Runtime 中已登记、具备匹配采集事实且没有已知文件引用阻断的录像账本项。每项 MUST 返回文件、采集和设备标识、账本发生时间、账本记录的大小与 SHA-256，以及逐件核验和播放入口。目录 MUST 将这些值标明为账本预期值。

#### Scenario: 同一账本包含已登记、未完成及非录像记录

- **WHEN** 当前 Runtime 账本同时有 `available` 的 ES-02 录像、仅为 `published` 或暂存的文件、无匹配采集事实的记录、其他来源的媒体或已阻断的录像
- **THEN** 目录 MUST 仅返回满足录像来源及可引用账本条件的记录。公开标识和账本字段 MUST 与原记录一致，媒体读取时 MUST 重新验证可用性

#### Scenario: 既有录像跨页及重启读取

- **WHEN** 使用既有 ES-02 账本启动 ES-04，录像数量超过单页且期间未新增记录
- **THEN** 按分页游标查询 MUST 枚举全部合格录像且无重复。重启 MUST 保留原文件与采集身份，空账本 MUST 返回空列表

### Requirement: 按文件核验实际 MP4 及账本摘要

Edge SHALL 提供 `GET /v1/local/recordings/{file_id}/verification`。对当前作用域内可引用的录像，Edge MUST 读取实际 MP4 的时长、字节数和完整 SHA-256，并将实际大小与摘要同账本预期值比较。仅在时长有效且大小、摘要一致时返回核验成功。

#### Scenario: 核验在 ES-04 发布前已录制的片段

- **WHEN** 操作者对目录中的既有 MP4 请求核验
- **THEN** HTTP 200 MUST 返回 `file_id`、`duration_seconds`、`size_bytes`、`sha256` 和账本预期大小与摘要。时长 MUST 来自实际 MP4 并为有限正数

#### Scenario: 已登记文件丢失、变化或媒体无法探测

- **WHEN** 文件已丢失、不再可引用、实际大小或摘要与账本不符，或无法确认 MP4 时长
- **THEN** Edge MUST 返回受控失败且不得宣称核验成功。后续媒体请求 MUST 沿用已发现的文件异常阻断及既有恢复流程

### Requirement: 可引用的 MP4 支持本机播放和单区间读取

Edge SHALL 提供 `GET /v1/local/recordings/{file_id}/content`。在发送媒体前 MUST 校验当前文件可引用且实际大小和 SHA-256 与账本一致。完整请求 MUST 返回 `200` 和 `video/mp4`，有效单字节区间 MUST 返回 `206`、准确的 `Content-Range` 和对应媒体字节。核验与播放 MUST 在读取前拒绝超过 16 MiB 的文件，并使用有界读缓冲。

#### Scenario: 通过 HTTP 播放并读取指定区间

- **WHEN** 本机客户端请求完整 MP4 或文件内单个字节区间
- **THEN** 完整响应 MUST 可由解码器直接播放，区间响应的字节数和内容 MUST 与同一 MP4 的相同区间一致

#### Scenario: 区间无法满足或媒体已被阻断

- **WHEN** 客户端请求全越界或不受支持的多区间，或者文件已退回不可引用状态
- **THEN** 不受支持的区间 MUST 返回 `416` 及总字节数；不可引用文件 MUST 返回受控失败。两种情况均不得传输媒体字节

### Requirement: 媒体接口显式启用并受本机身份约束

首个切片的媒体接口 SHALL 由 Debian 13 隔离 Runtime 显式启用，只监听 `127.0.0.1`，三个媒体入口 MUST 校验本机操作凭据并受当前 Runtime 数据绑定约束。请求 MUST 通过文件标识定位媒体，响应和诊断 MUST 隐去原始路径、凭据与账本原始载荷。

#### Scenario: 接口关闭、未认证或 Runtime 不可用

- **WHEN** 功能关闭、请求缺少有效凭据、Runtime 未就绪，或文件标识不属于当前 Runtime 的可引用录像
- **THEN** 分别 MUST 返回 `404`、`401`、`503` 或 `404`。系统 MUST 在拒绝后保留其他正常录像的既有访问边界

#### Scenario: 读取或故障核验完成

- **WHEN** 操作者查询目录、核验、播放或遇到任何拒绝结果
- **THEN** 媒体接口 MUST 保留原始文件和已登记业务事实，且不得新增采集事件、重写 Outbox 信封或改变已分配的序号。文件问题 MUST 按既有恢复通道诊断
