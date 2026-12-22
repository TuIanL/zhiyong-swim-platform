import type {
  Availability,
  GateStatus,
  Metric,
  PublicationState,
  Role,
  SessionStatus,
  Severity,
  TaskState,
} from '@/api/types';

/**
 * 显示名字典（WEB-M08）。
 * 正式 ReportData 落地后，优先使用 ReportData 自带的 display_name / unit_display /
 * reason_text / title；这里只作为兜底和聚合视图（学员趋势、筛选）使用。
 */

export const METRIC_NAMES: Record<string, string> = {
  'freestyle.cycle_rate': '划频',
  'freestyle.left_elbow_mean': '左肘平均角度',
  'freestyle.right_elbow_mean': '右肘平均角度',
  'freestyle.left_knee_mean': '左膝平均角度',
  'freestyle.right_knee_mean': '右膝平均角度',
  'freestyle.speed': '游速',
  'freestyle.stroke_length': '划幅',
};

export const UNIT_NAMES: Record<string, string> = {
  '{cycle}.min-1': '次/分',
  deg: '°',
  'm.s-1': 'm/s',
  m: 'm',
};

export const REASON_NAMES: Record<string, string> = {
  occluded: '关节被遮挡',
  uncalibrated: '未做泳道标定',
  low_confidence: '识别置信度低',
  insufficient_cycles: '有效划水周期不足',
};

export const GATE_CHECK_NAMES: Record<string, string> = {
  framerate: '帧率稳定性',
  visibility: '关节可见性',
  calibration: '泳道标定',
  lighting: '光照条件',
  occlusion: '遮挡比例',
};

export const DIAGNOSTIC_DICTIONARY: Record<string, { title: string; text: string }> = {
  'freestyle.visibility': {
    title: '部分关节被遮挡，相关指标需教练复核',
    text: '部分帧的肘、膝关节被水花或身体遮挡，相关角度指标的可信度下降，请结合原片复核后再作为训练依据。',
  },
  'freestyle.high_elbow_recovery': {
    title: '移臂阶段肘部偏低',
    text: '移臂阶段肘关节角度偏小，提示存在“拖肘”倾向。建议进行高肘移臂分解练习，保持肘高于腕。',
  },
  'freestyle.knee_flexion_excess': {
    title: '打腿屈膝幅度偏大',
    text: '膝关节平均角度偏小，提示打腿时屈膝较多、发力点偏向小腿。建议加强直腿打腿与髋部发力练习。',
  },
  'freestyle.cycle_rate_high': {
    title: '划频偏快，注意划水效率',
    text: '划频高于当前训练组建议区间，若划幅同步下降，可能以频率代替了有效推进。建议用节拍器控制节奏。',
  },
  'freestyle.rhythm_stable': {
    title: '划频节奏稳定',
    text: '本次采集中左右划水周期差异较小，整体节奏稳定，可作为后续训练对比的基线。',
  },
  'freestyle.breathing_timing': {
    title: '换气时机偏晚',
    text: '换气时头部抬起时间偏晚，可能破坏身体流线型。建议在划臂后段提前转头，保持一侧泳镜在水中。',
  },
  'freestyle.insufficient_cycles': {
    title: '有效划水周期不足',
    text: '视频中可用的完整划水周期较少，周期类指标仅供参考，建议延长单次采集时长。',
  },
  'freestyle.continuous_occlusion': {
    title: '关键关节持续丢失，结果不可用',
    text: '有效帧中超过 40% 无法稳定识别关键关节，本次指标不能作为训练结论，建议调整机位或清理镜头后重新采集。',
  },
};

export const ERROR_CODE_MESSAGES: Record<string, string> = {
  input_unavailable: '场馆主机未找到这段录像',
  quality_gate_blocked: '视频质量不足',
  engine_error: '分析程序出错',
  timeout: '分析超时',
  cancelled: '已取消',
};

export const ERROR_DESCRIPTIONS: Record<string, string> = {
  input_unavailable: '场馆主机尚未上报这段录像的媒体信息。请稍后再试，或在采集卡片上重新调取原片。',
  quality_gate_blocked:
    '画面质量未达到分析门槛（如关键部位持续遮挡、光照不足）。建议调整机位或重新录制后再分析。',
  engine_error: '分析程序运行时出现异常，本次任务已结束。可直接重新发起分析。',
  timeout: '分析耗时超过上限，本次任务已结束。可直接重新发起分析。',
  cancelled: '任务已取消，未生成报告。',
};

export const SESSION_STATUS_LABELS: Record<SessionStatus, string> = {
  planned: '计划中',
  recording: '录制中',
  completed: '已完成',
  cancelled: '已取消',
};

export const TASK_STATE_LABELS: Record<TaskState, string> = {
  accepted: '已接收',
  queued: '排队中',
  running: '分析中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

export const PUBLICATION_LABELS: Record<PublicationState, string> = {
  pending_review: '待复核',
  published: '已发布',
  withdrawn: '已撤回',
};

export const GATE_LABELS: Record<GateStatus, string> = {
  passed: '通过',
  degraded: '降级',
  blocked: '未通过',
};

export const SEVERITY_LABELS: Record<Severity, string> = {
  info: '提示',
  minor: '轻微',
  major: '重要',
  critical: '严重',
};

export const AVAILABILITY_LABELS: Record<Availability, string> = {
  available: '可用',
  unavailable: '不可用',
  blocked: '已阻断',
};

export const ROLE_LABELS: Record<Role, string> = {
  owner: '机构所有者',
  admin: '机构管理员',
  coach: '教练',
  athlete: '学员',
};

export const PROVENANCE_LABELS: Record<string, string> = {
  engine: '真实分析管线',
  mock: '演示占位数据',
};

export const STAGE_LABELS: Record<string, string> = {
  queued: '等待分析资源',
  preprocess: '视频预处理',
  pose: '关键点检测',
  metrics: '指标计算',
  diagnostics: '规则诊断',
  report: '生成报告',
  finalize: '收尾归档',
  done: '完成',
};

const ANGLE_UNITS = new Set(['deg']);

export function stageLabel(stage: string): string {
  return STAGE_LABELS[stage] ?? stage;
}

export function metricDisplayName(key: string, fallback?: string | null): string {
  if (fallback && fallback.trim()) return fallback;
  return METRIC_NAMES[key] ?? key;
}

export function unitDisplay(unit: string, fallback?: string | null): string {
  if (fallback && fallback.trim()) return fallback;
  return UNIT_NAMES[unit] ?? unit;
}

export function reasonText(code: string | null | undefined, fallback?: string | null): string {
  if (fallback && fallback.trim()) return fallback;
  if (!code) return '暂不可用';
  return REASON_NAMES[code] ?? `暂不可用（代码 ${code}）`;
}

export function diagnosticDisplayName(key: string, fallbackTitle?: string | null): string {
  if (fallbackTitle && fallbackTitle.trim()) return fallbackTitle;
  return DIAGNOSTIC_DICTIONARY[key]?.title ?? key;
}

export function gateCheckName(key: string): string {
  return GATE_CHECK_NAMES[key] ?? key;
}

export function isAngleMetric(metric: Pick<Metric, 'unit' | 'metric_key'>): boolean {
  return ANGLE_UNITS.has(metric.unit) || metric.metric_key.includes('elbow') || metric.metric_key.includes('knee');
}

/** 数值展示精度：按单位决定小数位；非数值返回 null，由调用方给出原因文案。 */
export function formatMetricNumber(value: number | null | undefined, unit: string): string | null {
  if (value === null || value === undefined || !Number.isFinite(value)) return null;
  if (unit === '{cycle}.min-1') return value.toFixed(1);
  if (unit === 'deg') return value.toFixed(1);
  if (unit === 'm.s-1') return value.toFixed(2);
  if (unit === 'm') return value.toFixed(2);
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

export interface MetricReading {
  available: boolean;
  valueText: string | null;
  unitText: string;
  unavailableText: string | null;
}

/** 统一读取指标：可用 → 数值 + 单位；不可用/阻断 → 明确原因，绝不退化成 0 或裸 “-”。 */
export function readMetric(
  metric: Pick<Metric, 'metric_key' | 'unit' | 'availability' | 'value' | 'reason_code'> & {
    unit_display?: string;
    reason_text?: string;
  },
): MetricReading {
  const unitText = unitDisplay(metric.unit, metric.unit_display);
  if (metric.availability === 'available' && typeof metric.value === 'number') {
    const valueText = formatMetricNumber(metric.value, metric.unit);
    if (valueText !== null) {
      return { available: true, valueText, unitText, unavailableText: null };
    }
  }
  const reason = reasonText(metric.reason_code, metric.reason_text);
  return {
    available: false,
    valueText: null,
    unitText,
    unavailableText: metric.availability === 'blocked' ? `已阻断 · ${reason}` : reason,
  };
}

/** 错误码的中文标题；未知码回退为后端原始 message。 */
export function errorTitle(code: string, rawMessage?: string | null): string {
  const known = ERROR_CODE_MESSAGES[code];
  if (known) return known;
  return rawMessage && rawMessage.trim() ? rawMessage : `分析失败（代码 ${code}）`;
}

export function errorDescription(code: string, rawMessage?: string | null): string {
  const known = ERROR_DESCRIPTIONS[code];
  if (known) return known;
  return rawMessage && rawMessage.trim() ? rawMessage : '发生未知错误，请稍后重试或联系管理员。';
}

export function percentText(value: number): string {
  const clamped = Math.max(0, Math.min(1, value));
  return `${Math.round(clamped * 100)}%`;
}
