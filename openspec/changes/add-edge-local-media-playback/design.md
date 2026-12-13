# ES-04 最小回放切片设计

## Context

ES-02 通过 `record_assignment` 将封口片段交给 `FileStore`。最终发布事务更新 `file_record.state=available`，同时落下 `capture`、对应 Outbox 事件和 Assignment 序号。`published` 处于文件已落盘而业务登记尚未完成的阶段。`file_record` 已有 `expected_size`、`expected_hash`、`occurred_at` 及录制意图载荷。`duration_seconds` 来自录制时的 MP4 探测和验收输出，账本未保存这一字段。

`edge-runtime serve` 在 `127.0.0.1` 提供诊断，并由一个 Runtime 持有数据目录锁。ES-02 的独立 `record` CLI 在录制流程中也持有这把锁。现有 `FileStore.reference` 校验 Runtime 就绪状态、Assignment 恢复阻断、保存的文件元数据及重新打开对象的身份，再返回文件句柄。快速引用不等同于本次核验重新计算了完整 SHA-256。

## Goals / Non-Goals

**Goals**

- 从同一隔离 Runtime 安全复用已经登记的 MP4，把列表、核验和 HTTP 播放关联到同一个 `file_id`。
- 控制对账本查询、文件读取和校验子进程的资源占用。可直接核验已有录像以及较短的恢复尾段。

**Non-Goals**

- 局域网访问、浏览器登录和 Venue Console 页面由后续接入切片处理。跨模块消费者接入前按项目约定评审版本化接口和授权边界。
- 录像拼接、转码、上传、保留、清理及录制期间多进程共享 Runtime 属于各自的后续切片。

## Decisions

### 1. 以现有账本为目录

在 Edge Runtime 内使用短只读查询。按 `file_id`、`assignment_id`、`capture_id` 关联 `file_record` 与 `capture`，仅接受 `available`、具备录制意图标记 `recording_run_id`、未被拒绝且没有对应未解决恢复阻断的记录。复用现有录制载荷解码获取设备标识。查询保留原采集和事件标识；`recording_segment_id` 可用于已有记录的追溯，目录键采用始终存在的 `file_id`。文件和采集事实已由现有事务保证与 Outbox 的关联。

列表按 `(occurred_at, file_id)` 降序稳定排序，默认每页 20 条，上限 50 条。使用范围有限、可校验的游标和参数化查询。只读取当前页账本数据，按条核验时再打开实际对象。复用现有结构使本切片可直接消费旧账本，并减少重启后的索引一致性工作。`occurred_at` 表示账本登记的发生时间，摄像机实际采集起止时间属于后续元数据。

### 2. 将账本预期与媒体实测放在各自的响应里

| 方法与路径 | 成功响应 |
| --- | --- |
| `GET /v1/local/recordings` | `200`。`items` 包含 `file_id`、`capture_id`、`device_id`、`occurred_at`、`expected_size_bytes`、`expected_sha256`、`verification_url`、`content_url`，另返回 `next_cursor`。 |
| `GET /v1/local/recordings/{file_id}/verification` | `200`。`file_id`、`duration_seconds`、实测 `size_bytes`、实测 `sha256` 和账本预期的大小、摘要。 |
| `GET /v1/local/recordings/{file_id}/content` | `200` 或 `206`。返回同一文件的 `video/mp4`，并携带准确的 `Content-Length`。 |

按件请求经现有 Runtime 与 FileStore 安全引用入口取得对象。用同一个受控文件描述符完成读取、校验和回放。将 16 MiB 的录像上限传入引用校验，在任何重新哈希前检查账本大小和已打开描述符的实际大小。以固定大小缓冲重新计算完整 SHA-256，并校验文件描述符元数据。验证接口额外使用 Debian 已有的 `ffprobe` 对描述符进行有超时的 MP4 探测，要求有限正时长。原始路径、完整账本载荷和工具原始错误留在服务边界内。异常沿用现有恢复诊断通道。

播放请求先核对完整大小和摘要，再从同一文件描述符流式输出请求的范围。小范围读取也执行完整性核验。首个切片的 16 MiB 边界使这个策略可测，并避免在多次请求间维护额外的验证状态。区间支持 `bytes=N-M`、`bytes=N-` 和 `bytes=-N`。对无法满足或多区间请求返回 `416` 与 `Content-Range: bytes */<size>`，对有效区间精确设置响应边界。文件在读取期间变化时关闭响应并记录诊断。

### 3. 复用持锁 Runtime 与回环服务

提议以 `edge-runtime serve --local-media` 启用路由，沿用 `EDGE_PROFILE=isolated` 和固定回环监听。启用时从环境提供独立的本机操作凭据 `EDGE_LOCAL_MEDIA_TOKEN`，用 `Authorization: Bearer` 校验后才查账本。凭据随当前服务实例的数据绑定生效，接口通过本地文件 UUID 定位内容，响应链接采用相对路径。凭据和本机录像不交给跨源调用。对媒体响应设置 `Cache-Control: no-store`。启用但凭据缺失时拒绝启动媒体模式。

媒体请求以现有 Runtime 的实时就绪及文件引用规则为准。路由关闭、未认证、暂不可用、文件未知分别使用 `404`、`401`、`503`、`404`。已取得引用后发现媒体与账本不符或格式无法确认，返回脱敏 `409`。无效分页参数返回 `400`。对校验和慢客户端设并发容量及请求期间的超时预算，流式写出期间释放数据库连接。服务退出时先停止接收媒体请求，再结束仍在处理的请求并释放 Runtime 持锁，保护诊断服务和同目录运行权。

## Risks / Trade-offs

- 主机文件在列目录后变动 → 列表描述账本快照，每次核验或播放重新检查可引用性、文件大小和摘要。失败走既有恢复路径。
- 每次播放前计算完整摘要增加磁盘读取 → 运用 ES-02 的 16 MiB 边界、固定读缓冲与有限并发。验收记录首包和 Range 读回结果，实际并发需求交给后续场馆验收。
- 录制 CLI 和回放服务竞争目录锁 → 台架先录制并等待 CLI 退出，再以相同目录和身份启动回放服务。运行权竞争继续由 Runtime 管理。

## Migration Plan

以同一 Tenant/Site/Node 和同一隔离数据根启动，沿用现有 SQLite 版本及已发布媒体。台架覆盖升级前录制、升级后读取和重启后重复读取。需要回退时停止已启用媒体模式的进程，移除启用参数和媒体凭据后按原命令启动。
