# Proposal

## Why

2027 年 1 月单场馆试点验收第 4 条要求教练、学员和管理员分别验证权限。多人同课时，只有课级权限无法证明一份报告属于谁，也无法追溯教练何时获得或失去档案访问权。

## What Changes

- 提议以机构内独立档案登记学员，支持停用、重新启用和无账号参与。管理员维护绑定和多对多师生关系，教练只见有效授权档案，关系变更可追溯。
- 课前登记参与名单，按正常接纳的采集逐条确定归属，保留改派历史。列出场馆显式授权成员。
- 学员通过独立入口只读本人摘要和本人采集的已发布真实报告。试点必须支持本人已发布报告对应录像的短期在线播放，云端无片时返回 no_video。现有 Session、Asset、分析路由不向学员扩权。
- 按[已决定的权限边界](design.md)，解除关系后，原教练仍能看到自己课上该学员的历史录像和报告。既有课权仍须有效。

### Non-Goals

不做班组、监护人账号及查看、线上同意书、学员自改档案、批量导入、学员离线访问、Edge 本地权限快照、RLS、通用审计事件表、身份证号、手机号、住址、健康信息、人脸或自动身份识别。P1「建设教练-学员授权关系与学员档案」卡完成本范围后仍余班组和监护人两项。指标中文显示名 WEB-M08 由 ReportData 承接。

## Capabilities

### New Capabilities

- `cloud-athlete-profile` 管理档案、绑定、教练关系与场馆显式授权名单。
- `cloud-session-participation` 管理参与名单、录像归属与发布互锁。
- `cloud-athlete-self-read` 隔离本人记录、报告和在线播放，约束业务引用。

### Modified Capabilities

- `cloud-identity` 增补隔离验证表清单和迁移保障。
- `cloud-media-authorization` 仅为本人已发布报告的在线播放增加独立签发例外，保留原 coach 要求与全部资源谓词。

## Impact

Propose 不等前置 PR。Apply 开始前重新核对依赖。PR 1 可叠加 #28 开发，须等 #28 合并、改目标到 main、复核实际迁移 head 后才合并。共用 models.py、迁移链、openapi.json 和 tests/pg_support.py 清单，编号按实际 head 顺延，不预设 down_revision。PR 2 可叠加报告任务组 3 开发，同样在上游和 PR 1 合并、转向 main 并复核 head 后合并。互锁按设计所列合并顺序落地，本人入口只在 PR 2 开放，最后一项播放必须完成。

#25 和 #29 已合入 main。Cloud 提供服务与快照，Claude 接入并移除 WEB-M06/M07/M10。Edge 真实按需上传是试点依赖，由 Edge 另行交付。归属仅存 Cloud，v1 语义、Schema 和样例不变。实施时仅更新 AG-M09 退出条件，保持 open，合并后告知 Mike。本次只修订提案。
