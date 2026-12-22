/**
 * Mock 登记表 —— 「需回头替换」清单的唯一事实来源。
 * 本文件与 MOCKS.md 必须保持一致（有单元测试校验 ID 一致）。
 * 页面上的 Mock 横幅、角标只从这里读取标题与说明，禁止手写 ID 文案。
 */
export type MockId =
  | 'WEB-M01'
  | 'WEB-M02'
  | 'WEB-M03'
  | 'WEB-M04'
  | 'WEB-M05'
  | 'WEB-M06'
  | 'WEB-M07'
  | 'WEB-M08'
  | 'WEB-M09'
  | 'WEB-M10';

export interface MockRegistryItem {
  id: MockId;
  title: string;
  scope: string;
  reason: string;
  replacement: string;
  exitCriteria: string;
  owner: string;
}

export const MOCK_REGISTRY: readonly MockRegistryItem[] = [
  {
    id: 'WEB-M01',
    title: '训练课的录像任务与采集列表',
    scope: '训练课详情页「录像」与「采集」分区；GET training-task',
    reason: '后端采集投影接口还在合并中',
    replacement: '换成 6.3 的真实接口 GET /training-sessions/{id}/training-task',
    exitCriteria: '接口上线，联调通过',
    owner: '采集投影接口负责人',
  },
  {
    id: 'WEB-M02',
    title: '分析任务创建 / 列表 / 详情 / 取消',
    scope: '创建分析任务、任务列表、任务详情、取消请求、重新分析',
    reason: '云端分析任务 Change 尚未实施（PR 1）',
    replacement: '换成 6.4 真实接口（create / list / get / cancel / result）',
    exitCriteria: 'PR 1 合并，联调通过',
    owner: '云端分析任务 Change 负责人',
  },
  {
    id: 'WEB-M03',
    title: '分析任务事件流与进度',
    scope: '任务进度条、阶段文案、任务详情事件时间线；events 增量轮询',
    reason: '依赖云端分析任务 Change（PR 1）的事件接口与事件表',
    replacement: '换成 GET /analysis-tasks/{id}/events 真实轮询（after_sequence 增量）',
    exitCriteria: 'PR 1 合并，事件序列与联调通过',
    owner: '云端分析任务 Change 负责人',
  },
  {
    id: 'WEB-M04',
    title: '报告 ReportData、发布、撤回',
    scope: '报告页、报告列表、发布复核确认、撤回、学员端报告可见性',
    reason: 'ReportData Schema 未落地（PR 2）',
    replacement: '字段对齐正式 ReportData Schema 后换真实 report / publish / withdraw 接口',
    exitCriteria: 'PR 2 合并，类型与样例一致',
    owner: 'ReportData Schema 负责人',
  },
  {
    id: 'WEB-M05',
    title: '报告中的指标 / 诊断 / 证据数值本身',
    scope: '指标数值、质量门禁、诊断文本与置信度、证据时间段',
    reason: '演示数据，非真实分析结果',
    replacement: '由真实分析管线输出替换（同时移除 Mock 水印）',
    exitCriteria: '真实场馆录像跑通分析',
    owner: '算法管线负责人',
  },
  {
    id: 'WEB-M06',
    title: '学员档案、教练—学员关系、训练课参与学员',
    scope: '学员页、学员详情、训练课名单、学员与录像的对应（capture_id 为前端暂定字段）',
    reason: '后端无此能力',
    replacement: '后续「教练—学员关系」Change 的接口（/tenants/{id}/athletes 等暂定路径）',
    exitCriteria: '接口上线，联调通过',
    owner: '教练—学员关系 Change 负责人',
  },
  {
    id: 'WEB-M07',
    title: '学员端「我的训练记录 / 我的报告」',
    scope: '学员端我的训练、我的报告、我的进步、报告详情',
    reason: '后端尚未允许学员读取',
    replacement: '同上 Change 的学员读取接口（/me/training-records、/me/reports/{task_id}）',
    exitCriteria: '接口上线，教练发布/撤回与学员端联动通过',
    owner: '教练—学员关系 Change 负责人',
  },
  {
    id: 'WEB-M08',
    title: '指标、单位、原因码、诊断的中文显示名字典',
    scope: 'src/lib/display.ts 中的显示名、单位、原因码、诊断标题兜底',
    reason: '正式 ReportData 将自带显示名',
    replacement: '改为直接使用 ReportData 的 display_name / unit_display / reason_text / title',
    exitCriteria: 'PR 2 合并',
    owner: 'ReportData Schema 负责人',
  },
  {
    id: 'WEB-M09',
    title: '演示账号与一键切换角色（仅 mock 模式）',
    scope: '登录页演示账号面板、演示模式提示',
    reason: '方便试看各角色界面',
    replacement: '删除演示面板，走真实登录；联调模式下不出现',
    exitCriteria: '联调模式下不出现',
    owner: '前端（演示环境）',
  },
  {
    id: 'WEB-M10',
    title: '场馆已授权人员列表',
    scope: '场馆管理「场馆授权」对话框（listSiteMembers）',
    reason: '后端只有授予 / 撤销，无列表接口',
    replacement: '新增“列出场馆成员”接口后替换（路径暂定为 GET /sites/{id}/members）',
    exitCriteria: '接口上线',
    owner: '场馆成员接口负责人',
  },
] as const;

export function getMockItem(id: MockId): MockRegistryItem {
  const item = MOCK_REGISTRY.find((entry) => entry.id === id);
  if (!item) throw new Error(`Unknown mock id: ${id}`);
  return item;
}
