# 父会话与训练任务

## ADDED Requirements

### Requirement: 父取消与任务终态串行化

Cloud MUST 在同一父 Session 锁下串行化分配、执行终态及取消，父取消与媒体收口、未终结任务取消及节点命令 MUST 原子提交。

#### Scenario: 父取消先提交 R6、L1–L3

- **WHEN** 父取消先于新分配或已分配任务的合法完成提交
- **THEN** 禁止新分配，已有活动任务只追加一次 session_cancelled 命令，晚到完成只记冲突。活动上传含 completing 和待发布资产一并失败，拒绝新媒体请求与意图

#### Scenario: 已有合法终态 R6、R8

- **WHEN** 任务已完成或失败、媒体已 ready 或历史 Session 无任务时发生合法父取消
- **THEN** 保留既有终态与已发布资产，不产生额外命令，不要求历史回填，重复取消不新增效果
