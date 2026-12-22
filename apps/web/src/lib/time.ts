import dayjs from 'dayjs';
import utc from 'dayjs/plugin/utc';
import timezone from 'dayjs/plugin/timezone';
import relativeTime from 'dayjs/plugin/relativeTime';
import 'dayjs/locale/zh-cn';

dayjs.extend(utc);
dayjs.extend(timezone);
dayjs.extend(relativeTime);
dayjs.locale('zh-cn');

export const DEFAULT_TIMEZONE = 'Asia/Shanghai';
export const TIMEZONE_OPTIONS = [
  { value: 'Asia/Shanghai', label: '北京时间（Asia/Shanghai）' },
  { value: 'Asia/Hong_Kong', label: '中国香港（Asia/Hong_Kong）' },
  { value: 'Asia/Tokyo', label: '东京（Asia/Tokyo）' },
  { value: 'Asia/Singapore', label: '新加坡（Asia/Singapore）' },
  { value: 'UTC', label: '协调世界时（UTC）' },
] as const;

export { dayjs };

export function formatDateTime(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
  pattern = 'YYYY年M月D日 HH:mm',
): string {
  if (!iso) return '—';
  return dayjs(iso).tz(timezoneName || DEFAULT_TIMEZONE).format(pattern);
}

export function formatDate(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
): string {
  return formatDateTime(iso, timezoneName, 'YYYY年M月D日');
}

export function formatShortDate(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
): string {
  return formatDateTime(iso, timezoneName, 'M月D日');
}

export function formatTime(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
): string {
  return formatDateTime(iso, timezoneName, 'HH:mm');
}

export function formatDateTimeShort(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
): string {
  return formatDateTime(iso, timezoneName, 'M月D日 HH:mm');
}

export function formatWeekday(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
): string {
  return formatDateTime(iso, timezoneName, 'dddd');
}

/** 相对时间，例如“3 分钟前”“2 天前”；日期无效时返回“—”。 */
export function formatRelative(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
): string {
  void timezoneName;
  if (!iso) return '—';
  const value = dayjs(iso);
  if (!value.isValid()) return '—';
  const diffMs = Date.now() - value.valueOf();
  if (Math.abs(diffMs) < 45_000) return diffMs >= 0 ? '刚刚' : '即将';
  return value.fromNow();
}

/** 相对时间配绝对时间 tooltip 用。 */
export function absoluteTooltip(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
): string {
  if (!iso) return '';
  return `${formatDateTime(iso, timezoneName, 'YYYY年M月D日 HH:mm:ss')}（${timezoneName}）`;
}

/** 场馆时区的今天，格式 YYYY-MM-DD。 */
export function venueToday(timezoneName: string = DEFAULT_TIMEZONE): string {
  return dayjs().tz(timezoneName || DEFAULT_TIMEZONE).format('YYYY-MM-DD');
}

export function isSameVenueDay(
  iso: string | null | undefined,
  dayKey: string,
  timezoneName: string = DEFAULT_TIMEZONE,
): boolean {
  if (!iso) return false;
  return dayjs(iso).tz(timezoneName || DEFAULT_TIMEZONE).format('YYYY-MM-DD') === dayKey;
}

export function isVenueToday(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
): boolean {
  return isSameVenueDay(iso, venueToday(timezoneName), timezoneName);
}

export function formatVenueTodayLong(timezoneName: string = DEFAULT_TIMEZONE): string {
  return dayjs().tz(timezoneName || DEFAULT_TIMEZONE).format('M月D日 dddd');
}

export function durationMinutes(
  startIso: string | null | undefined,
  endIso: string | null | undefined,
): number | null {
  if (!startIso || !endIso) return null;
  const diff = dayjs(endIso).diff(dayjs(startIso), 'minute');
  return diff >= 0 ? diff : null;
}

/** 毫秒 → mm:ss。 */
export function formatMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return '--:--';
  const totalSeconds = Math.floor(ms / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
}

/** 日期块用（训练课卡片左侧）。 */
export function dateParts(
  iso: string | null | undefined,
  timezoneName: string = DEFAULT_TIMEZONE,
): { month: string; day: string; weekday: string } {
  if (!iso) {
    return { month: '待', day: '定', weekday: '时间待定' };
  }
  return {
    month: formatDateTime(iso, timezoneName, 'M月'),
    day: formatDateTime(iso, timezoneName, 'DD'),
    weekday: formatDateTime(iso, timezoneName, 'dddd'),
  };
}

export function greetingForNow(timezoneName: string = DEFAULT_TIMEZONE): string {
  const hour = dayjs().tz(timezoneName || DEFAULT_TIMEZONE).hour();
  if (hour < 6) return '夜深了';
  if (hour < 12) return '早上好';
  if (hour < 14) return '中午好';
  if (hour < 18) return '下午好';
  return '晚上好';
}
