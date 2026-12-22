# 需回头替换

与 `src/mocks/registry.ts` 一致，测试会核对。

| ID | 内容 | 原因 | 替换方案 | 退出条件 | 负责人 |
|---|---|---|---|---|---|
| WEB-M01 | 训练课的录像任务与采集列表 | 后端采集投影接口还在合并中 | 换成 6.3 的真实接口 GET /training-sessions/{id}/training-task | 接口上线，联调通过 | 采集投影接口负责人 |
| WEB-M02 | 分析任务创建 / 列表 / 详情 / 取消 | 云端分析任务 Change 尚未实施（PR 1） | 换成 6.4 真实接口（create / list / get / cancel / result） | PR 1 合并，联调通过 | 云端分析任务 Change 负责人 |
| WEB-M03 | 分析任务事件流与进度 | 依赖云端分析任务 Change（PR 1）的事件接口与事件表 | 换成 GET /analysis-tasks/{id}/events 真实轮询（after_sequence 增量） | PR 1 合并，事件序列与联调通过 | 云端分析任务 Change 负责人 |
| WEB-M04 | 报告 ReportData、发布、撤回 | ReportData Schema 未落地（PR 2） | 字段对齐正式 ReportData Schema 后换真实 report / publish / withdraw 接口 | PR 2 合并，类型与样例一致 | ReportData Schema 负责人 |
| WEB-M05 | 报告中的指标 / 诊断 / 证据数值本身 | 演示数据，非真实分析结果 | 由真实分析管线输出替换（同时移除 Mock 水印） | 真实场馆录像跑通分析 | 算法管线负责人 |
| WEB-M06 | 学员档案、教练—学员关系、训练课参与学员 | 后端无此能力 | 后续「教练—学员关系」Change 的接口（/tenants/{id}/athletes 等暂定路径） | 接口上线，联调通过 | 教练—学员关系 Change 负责人 |
| WEB-M07 | 学员端「我的训练记录 / 我的报告」 | 后端尚未允许学员读取 | 同上 Change 的学员读取接口（/me/training-records、/me/reports/{task_id}） | 接口上线，教练发布/撤回与学员端联动通过 | 教练—学员关系 Change 负责人 |
| WEB-M08 | 指标、单位、原因码、诊断的中文显示名字典 | 正式 ReportData 将自带显示名 | 改为直接使用 ReportData 的 display_name / unit_display / reason_text / title | PR 2 合并 | ReportData Schema 负责人 |
| WEB-M09 | 演示账号与一键切换角色（仅 mock 模式） | 方便试看各角色界面 | 删除演示面板，走真实登录；联调模式下不出现 | 联调模式下不出现 | 前端（演示环境） |
| WEB-M10 | 场馆已授权人员列表 | 后端只有授予 / 撤销，无列表接口 | 新增“列出场馆成员”接口后替换（路径暂定为 GET /sites/{id}/members） | 接口上线 | 场馆成员接口负责人 |

## 另外要替换的画面

- 骨架和手部轨迹（`src/scene/rig.ts`）是动作示意，归在 WEB-M05，接入真实关键点后替换。
- 俯视真人动画和侧面录像从 `public/local-media/` 读取。这个目录不进仓库；没有素材时自动退回光点和骨架。素材是真实学员影像，只作展示，不能当作技术分析依据。
