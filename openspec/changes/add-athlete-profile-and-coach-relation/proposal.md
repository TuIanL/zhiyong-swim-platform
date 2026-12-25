# Proposal

## Why

2027 年 1 月单场馆试点验收第 4 条要求教练、学员和管理员分别验证权限。多人同课时，只有课级权限无法证明一份报告属于谁，也无法追溯教练何时获得或失去档案访问权。

## What Changes

- 提议以机构内独立档案登记学员，允许无账号参与。管理员维护绑定和多对多师生关系，教练只见有效授权档案，关系变更可追溯。
- 课前登记参与名单，按正常接纳的采集逐条确定归属，保留改派历史。列出场馆显式授权成员。
- 学员通过独立入口只读本人摘要和本人采集的已发布真实报告。建议最后接入短期播放。现有 Session、Asset、分析路由不向学员扩权。
- 以上均为待审方案，见 [设计问题](design.md)。特别请确认解除关系后原教练仍可读自己课上的历史录像和报告是否符合验收口径。

### Non-Goals

不做班组、监护人账号及查看、线上同意书、学员自改档案、批量导入、学员离线访问、Edge 本地权限快照、RLS、通用审计事件表、身份证号、手机号、住址、健康信息、人脸或自动身份识别。P1「建设教练-学员授权关系与学员档案」卡完成本范围后仍余班组和监护人两项。指标中文显示名 WEB-M08 由 ReportData 承接。

## Capabilities

### New Capabilities

- `cloud-athlete-profile` 管理档案、绑定、教练关系与场馆显式授权名单。
- `cloud-session-participation` 管理参与名单、录像归属与发布互锁。
- `cloud-athlete-self-read` 隔离本人记录、报告和可选播放，约束业务引用。

### Modified Capabilities

- `cloud-identity` 增补隔离验证表清单和迁移保障。
- `cloud-media-authorization` 仅在 Q7、Q11 获批后限定原签发规则的适用入口，保留原 coach 要求与全部资源谓词。

## Impact

Propose 立即进行，不等任何 PR。Apply 开始前重新核对依赖。按 Q9，PR 1 等 #28 合并，共用 models.py、迁移链、openapi.json 和 tests/pg_support.py 清单，按合并后 main 实际 head 顺延（预计 0009，不预设 down_revision），无需等报告。PR 2 另等 add-cloud-analysis-task-and-report 任务组 3 合并，消费 ReportData、发布/撤回和只读查询。#25 无代码依赖，已合并则复核契约目录与 placeholders.json。

Cloud 负责服务与快照，Claude 负责 Web 接入及移除 WEB-M06/M07/M10。共享分析契约涉及 Mike 负责的 Edge、个人工作台等消费者，须共同评审版本兼容及 AG-M09 退出证据。仅提交提案，本次不改运行代码、契约、数据库或前端。
