export const BELGIUM_TIME_ZONE = 'Europe/Brussels';

export function normalizeEpochMs(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return null;
  return n < 10_000_000_000 ? n * 1000 : n;
}


export function formatBelgianDateInput(value: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: BELGIUM_TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(value);
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
  const year = get('year');
  const month = get('month');
  const day = get('day');
  return year && month && day ? `${year}-${month}-${day}` : value.toISOString().slice(0, 10);
}
export function formatBelgianTimeInput(value: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: BELGIUM_TIME_ZONE,
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(value);
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
  const hour = get('hour');
  const minute = get('minute');
  return hour && minute ? `${hour}:${minute}` : value.toTimeString().slice(0, 5);
}

function timeZoneOffsetMs(date: Date, timeZone = BELGIUM_TIME_ZONE): number {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone,
    hour12: false,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).formatToParts(date);
  const value = (type: string) => Number(parts.find((part) => part.type === type)?.value ?? 0);
  const asUtc = Date.UTC(value('year'), value('month') - 1, value('day'), value('hour'), value('minute'), value('second'));
  return asUtc - date.getTime();
}

export function belgianDateTimeToEpochMs(dateValue: unknown, timeValue: unknown, fallback: number | null = null): number | null {
  const dateText = String(dateValue ?? '').trim();
  const timeText = String(timeValue ?? '').trim().slice(0, 5);
  const dateMatch = dateText.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  const timeMatch = timeText.match(/^(\d{1,2})[:.](\d{2})$/);
  if (!dateMatch || !timeMatch) return fallback;
  const [, y, m, d] = dateMatch;
  const [, hh, mm] = timeMatch;
  const localUtc = Date.UTC(Number(y), Number(m) - 1, Number(d), Number(hh), Number(mm), 0, 0);
  const firstOffset = timeZoneOffsetMs(new Date(localUtc));
  let utc = localUtc - firstOffset;
  const secondOffset = timeZoneOffsetMs(new Date(utc));
  if (secondOffset !== firstOffset) utc = localUtc - secondOffset;
  return Number.isFinite(utc) ? utc : fallback;
}

export function formatBelgianTimeFromEpoch(value: unknown, fallback = '—'): string {
  const ms = normalizeEpochMs(value);
  if (!ms) return fallback;
  return new Date(ms).toLocaleTimeString('nl-BE', {
    hour: '2-digit',
    minute: '2-digit',
    timeZone: BELGIUM_TIME_ZONE,
  });
}

export function formatBelgianDateTimeFromEpoch(value: unknown, fallback = '—'): string {
  const ms = normalizeEpochMs(value);
  if (!ms) return fallback;
  return new Date(ms).toLocaleString('nl-BE', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: BELGIUM_TIME_ZONE,
  });
}

export function formatBelgianTimeFromIso(value: unknown, fallback = '—'): string {
  const text = String(value ?? '').trim();
  const ms = text ? Date.parse(text) : NaN;
  return Number.isFinite(ms) ? formatBelgianTimeFromEpoch(ms, fallback) : fallback;
}

export function formatBelgianNowTime(withSeconds = true): string {
  return new Date().toLocaleTimeString('nl-BE', {
    hour: '2-digit',
    minute: '2-digit',
    second: withSeconds ? '2-digit' : undefined,
    timeZone: BELGIUM_TIME_ZONE,
    hour12: false,
  });
}

export function formatBelgianTodayDate(): string {
  return new Date().toLocaleDateString('nl-BE', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    timeZone: BELGIUM_TIME_ZONE,
  });
}

export function parseDisplayTimeForToday(value: unknown, now = new Date()): number | null {
  const text = String(value ?? '').trim();
  const match = text.match(/^(\d{1,2})[:.](\d{2})$/);
  if (!match) return null;
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: BELGIUM_TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(now);
  const get = (type: string) => Number(parts.find((part) => part.type === type)?.value);
  const year = get('year');
  const month = get('month');
  const day = get('day');
  if (!year || !month || !day) return null;
  const today = `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
  let epoch = belgianDateTimeToEpochMs(today, `${match[1]}:${match[2]}`);
  if (!epoch) return null;
  if (epoch < now.getTime() - 6 * 60 * 60 * 1000) {
    const nextDay = new Date(epoch);
    nextDay.setUTCDate(nextDay.getUTCDate() + 1);
    const nextDate = formatBelgianDateInput(nextDay);
    epoch = belgianDateTimeToEpochMs(nextDate, `${match[1]}:${match[2]}`) ?? epoch + 24 * 60 * 60 * 1000;
  }
  return epoch;
}

export function bestDepartureEpochMs(source: Record<string, unknown> | null | undefined): number | null {
  if (!source) return null;
  const candidates = [
    source.realtime_departure_ts,
    source.realtime_dep_ts,
    source.departure_ts,
    source.sched_dep_ts,
    source.scheduled_departure_ts,
    source.timestamp,
  ];
  for (const candidate of candidates) {
    const ms = normalizeEpochMs(candidate);
    if (ms) return ms;
  }
  const raw = source.raw as Record<string, unknown> | undefined;
  if (raw && raw !== source) {
    const nested = bestDepartureEpochMs(raw);
    if (nested) return nested;
  }
  return null;
}

export function bestDepartureDisplay(source: Record<string, unknown> | null | undefined, fallback = '—'): string {
  const epoch = bestDepartureEpochMs(source);
  if (epoch) return formatBelgianTimeFromEpoch(epoch, fallback);
  const direct = String(source?.departure_time_local ?? source?.time_local ?? source?.departure_time ?? source?.time ?? '').trim();
  return direct && /\d{1,2}[:.]\d{2}/.test(direct) ? direct.slice(0, 5).replace('.', ':') : fallback;
}

export function formatDelay(minutes: number): string {
  if (minutes <= 0) return 'Op tijd';
  return `+${minutes} min`;
}

export function delayClass(minutes: number): 'ok' | 'soon' | 'late' {
  if (minutes <= 0) return 'ok';
  if (minutes < 8) return 'soon';
  return 'late';
}
