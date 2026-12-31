## ADDED Requirements

### Requirement: 分析任务独立持久化并由 Runtime 认领

Edge Runtime MUST 在既有 SQLite 账本中以 `analysis_task_id` 独立登记与 `capture_id` 关联的任务，并在同一事务检查资格、认领任务和绑定运行身份。录像和分析 MUST 各自认领和取消。

#### Scenario: 并发认领或重复登记

- **WHEN** 两个调用方争用同一任务，或同一任务及输入绑定被再次登记
- **THEN** 同一次尝试只有一个认领者，重复登记返回已有记录，异绑定拒绝覆盖

### Requirement: 运行恢复与重试保留证据

Edge Runtime MUST 将运行身份、输入、尝试号及检查点绑定，按可核验的证据恢复或挂起。

#### Scenario: 一致检查点和显式新尝试

- **WHEN** 进程重启后检查点和绑定一致，或确实失败且允许重试的任务被显式重试
- **THEN** 恢复沿用原运行 ID 和尝试号，而新尝试指定新的双运行 ID、递增尝试号及独立目录

#### Scenario: 无法核验恢复证据

- **WHEN** 在途批次或持久检查点缺少有效证据
- **THEN** Runtime 挂起运行并登记 recovery 诊断，保留身份与已知证据

#### Scenario: 临时暂停解除

- **WHEN** 未取消的任务因临时 hold 暂停，随后 hold 被解除
- **THEN** Runtime 重放有效的已落盘观察或从原检查点继续，保留运行身份与尝试号

### Requirement: 本地结果与取消按事务顺序裁决

Edge Runtime MUST 验证 Worker 结果、脱敏错误和停止证明，并以 SQLite 事务提交本地结果与终态。重放 MUST 保持幂等。

#### Scenario: 成功和取消竞争

- **WHEN** 结果提交先于取消门落账，或取消门落账后收到有效的迟到结果
- **THEN** 已提交成功保持原状，迟到结果仅作为文件证据保留

#### Scenario: 活动 Worker 停止证明

- **WHEN** 同一次运行实际以退出码 20 退出并提供匹配的 stopped 记录，或缺少任一证明
- **THEN** Runtime 仅在证据齐全时提交取消终态，缺证据时挂起核实

#### Scenario: 未启动或批次之间取消

- **WHEN** Runtime 可证明任务未启动或当前运行没有活动进程
- **THEN** Runtime 持久记录依据并确认本地取消
