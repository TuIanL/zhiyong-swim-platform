import { describe, expect, it } from 'vitest';
import {
  errorDescription,
  errorTitle,
  formatMetricNumber,
  metricDisplayName,
  readMetric,
  reasonText,
  unitDisplay,
} from '@/lib/display';

describe('显示名字典与单位格式（WEB-M08）', () => {
  it('指标显示名：已知 key、ReportData 自带显示名优先、未知 key 兜底', () => {
    expect(metricDisplayName('freestyle.cycle_rate')).toBe('划频');
    expect(metricDisplayName('freestyle.right_elbow_mean')).toBe('右肘平均角度');
    expect(metricDisplayName('freestyle.speed', '游速（自带）')).toBe('游速（自带）');
    expect(metricDisplayName('freestyle.unknown_metric')).toBe('freestyle.unknown_metric');
  });

  it('单位显示名：契约里的四种单位', () => {
    expect(unitDisplay('{cycle}.min-1')).toBe('次/分');
    expect(unitDisplay('deg')).toBe('°');
    expect(unitDisplay('m.s-1')).toBe('m/s');
    expect(unitDisplay('m')).toBe('m');
    expect(unitDisplay('x', '自带单位')).toBe('自带单位');
  });

  it('原因码：已知原因翻译为中文，未知码保留代码', () => {
    expect(reasonText('occluded')).toBe('关节被遮挡');
    expect(reasonText('uncalibrated')).toBe('未做泳道标定');
    expect(reasonText('low_confidence')).toBe('识别置信度低');
    expect(reasonText('insufficient_cycles')).toBe('有效划水周期不足');
    expect(reasonText('mystery_code')).toBe('暂不可用（代码 mystery_code）');
    expect(reasonText(undefined)).toBe('暂不可用');
  });

  it('数值格式化按单位决定小数位', () => {
    expect(formatMetricNumber(38.44, '{cycle}.min-1')).toBe('38.4');
    expect(formatMetricNumber(92, 'deg')).toBe('92.0');
    expect(formatMetricNumber(1.423, 'm.s-1')).toBe('1.42');
    expect(formatMetricNumber(2.1, 'm')).toBe('2.10');
    expect(formatMetricNumber(Number.NaN, 'deg')).toBeNull();
    expect(formatMetricNumber(undefined, 'deg')).toBeNull();
  });

  it('readMetric：可用指标输出数值+单位；不可用/阻断指标输出原因，不输出 0 或裸 -', () => {
    const available = readMetric({
      metric_key: 'freestyle.cycle_rate',
      unit: '{cycle}.min-1',
      availability: 'available',
      value: 38.44,
    });
    expect(available).toEqual({
      available: true,
      valueText: '38.4',
      unitText: '次/分',
      unavailableText: null,
    });

    const occluded = readMetric({
      metric_key: 'freestyle.right_elbow_mean',
      unit: 'deg',
      availability: 'unavailable',
      reason_code: 'occluded',
    });
    expect(occluded.available).toBe(false);
    expect(occluded.valueText).toBeNull();
    expect(occluded.unavailableText).toBe('关节被遮挡');

    const blocked = readMetric({
      metric_key: 'freestyle.left_knee_mean',
      unit: 'deg',
      availability: 'blocked',
      reason_code: 'low_confidence',
    });
    expect(blocked.available).toBe(false);
    expect(blocked.unavailableText).toBe('已阻断 · 识别置信度低');

    // 异常数据：availability=available 但没有 value，也绝不显示为 0
    const malformed = readMetric({
      metric_key: 'freestyle.speed',
      unit: 'm.s-1',
      availability: 'available',
      reason_code: 'uncalibrated',
    });
    expect(malformed.available).toBe(false);
    expect(malformed.valueText).toBeNull();
    expect(malformed.unavailableText).toBe('未做泳道标定');
  });

  it('错误码中文标题与说明，未知码回退原始 message', () => {
    expect(errorTitle('input_unavailable', 'raw')).toBe('场馆主机未找到这段录像');
    expect(errorTitle('quality_gate_blocked', 'raw')).toBe('视频质量不足');
    expect(errorTitle('engine_error', 'raw')).toBe('分析程序出错');
    expect(errorTitle('timeout', 'raw')).toBe('分析超时');
    expect(errorTitle('cancelled', 'raw')).toBe('已取消');
    expect(errorTitle('new_code', '后端新增的原始说明')).toBe('后端新增的原始说明');
    expect(errorDescription('engine_error', 'raw')).toContain('重新发起分析');
    expect(errorDescription('weird', '原始 message')).toBe('原始 message');
  });
});
