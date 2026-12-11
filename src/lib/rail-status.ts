import { tr } from './phrases';
import { type DelayFieldSpec, findDelayFromSource } from '@/lib/normalize';

export type RailStatusTone = 'ok' | 'delayed' | 'severe' | 'cancelled' | 'stale' | 'unknown';

export type RailStatusView = {
  delayMinutes: number;
  canceled: boolean;
  stale: boolean;
  delayed: boolean;
  severe: boolean;
  tone: RailStatusTone;
  label: string;
  shortLabel: string;
  sortRank: number;
  source: 'explicit' | 'raw' | 'context' | 'none';
};

export type RailPunctualitySummary = {
  total: number;
  operational: number;
  onTime: number;
  delayed: number;
  canceled: number;
  pct: number;
};

const CANCELLED_RE = /(cancel|annul|afgesch|geannuleerd|cancelled)/i;
const STALE_RE = /(stale|verouderd|oud|expired)/i;
const RAIL_STATUS_DELAY_FIELDS: DelayFieldSpec[] = [['delay', 'minutes']];

function hasTruthyFlag(source: UnsafeBackendPayload, keys: string[]): boolean {
  for (const key of keys) {
    const value = source?.[key];
    if (value === true) return true;
    if (typeof value === 'number' && value > 0) return true;
    if (typeof value === 'string') {
      const normalized = value.trim().toLowerCase();
      if (['true', '1', 'yes', 'ja', 'cancelled', 'canceled', 'geannuleerd', 'afgeschaft', 'stale'].includes(normalized)) return true;
    }
  }
  return false;
}

export function railDelayMinutes(source: UnsafeBackendPayload, context?: UnsafeBackendPayload): number {
  const values = [
    findDelayFromSource(source, RAIL_STATUS_DELAY_FIELDS),
    findDelayFromSource(source?.data || {}, RAIL_STATUS_DELAY_FIELDS),
    findDelayFromSource(source?.live || {}, RAIL_STATUS_DELAY_FIELDS),
    findDelayFromSource(source?.raw || {}),
    findDelayFromSource(context || {}, RAIL_STATUS_DELAY_FIELDS),
    findDelayFromSource(context?.raw || {}),
    findDelayFromSource(context?.data || {}, RAIL_STATUS_DELAY_FIELDS),
  ];
  const firstPresent = values.find((value) => value !== null && Number.isFinite(value));
  return Math.max(0, firstPresent ?? 0);
}

export function railIsCanceled(source: UnsafeBackendPayload, context?: UnsafeBackendPayload): boolean {
  const statusText = [
    source?.status,
    source?.statusLabel,
    source?.status_label,
    source?.lifecycle,
    source?.raw?.status,
    source?.raw?.lifecycle,
    source?.data?.status,
    context?.status,
    context?.raw?.status,
  ].map((value) => String(value || '')).join(' ');

  return hasTruthyFlag(source, ['canceled', 'cancelled', 'is_cancelled', 'isCanceled', 'is_cancelled_departure'])
    || hasTruthyFlag(source?.raw || {}, ['canceled', 'cancelled', 'is_cancelled', 'isCanceled'])
    || hasTruthyFlag(source?.data || {}, ['canceled', 'cancelled', 'is_cancelled', 'isCanceled'])
    || hasTruthyFlag(context || {}, ['canceled', 'cancelled', 'is_cancelled', 'isCanceled'])
    || CANCELLED_RE.test(statusText);
}

export function railIsStale(source: UnsafeBackendPayload, context?: UnsafeBackendPayload): boolean {
  const statusText = [
    source?.freshness,
    source?.position_confidence,
    source?.statusTone,
    source?.status,
    source?.raw?.freshness,
    context?.freshness,
    context?.statusTone,
  ].map((value) => String(value || '')).join(' ');
  return hasTruthyFlag(source, ['stale', 'is_stale'])
    || hasTruthyFlag(source?.raw || {}, ['stale', 'is_stale'])
    || hasTruthyFlag(context || {}, ['stale', 'is_stale'])
    || STALE_RE.test(statusText);
}

export function railStatusView(source: UnsafeBackendPayload, context?: UnsafeBackendPayload): RailStatusView {
  const explicitDelay = [
    findDelayFromSource(source, RAIL_STATUS_DELAY_FIELDS),
    findDelayFromSource(source?.data || {}, RAIL_STATUS_DELAY_FIELDS),
    findDelayFromSource(source?.live || {}, RAIL_STATUS_DELAY_FIELDS),
  ].find((value) => value !== null && Number.isFinite(value));
  const rawDelay = findDelayFromSource(source?.raw || {});
  const contextDelay = [
    findDelayFromSource(context || {}, RAIL_STATUS_DELAY_FIELDS),
    findDelayFromSource(context?.raw || {}),
  ].find((value) => value !== null && Number.isFinite(value));
  const delaySource = explicitDelay ?? rawDelay ?? contextDelay ?? 0;
  const delayMinutes = Math.max(0, delaySource);
  const canceled = railIsCanceled(source, context);
  const stale = !canceled && railIsStale(source, context);
  const delayed = !canceled && delayMinutes > 0;
  const severe = canceled || delayMinutes >= 15;
  const tone: RailStatusTone = canceled ? 'cancelled' : severe ? 'severe' : delayed ? 'delayed' : stale ? 'stale' : 'ok';
  const label = canceled ? tr('Geannuleerd') : severe ? `${tr('Zware vertraging')} +${delayMinutes} min` : delayed ? `${tr('Vertraagd')} +${delayMinutes} min` : stale ? tr('Livebeeld verouderd') : tr('Op tijd');
  const shortLabel = canceled ? tr('GEANNULEERD') : delayed ? `+${delayMinutes}m` : stale ? 'STALE' : tr('OP TIJD');
  const sourceKind: RailStatusView['source'] = explicitDelay !== undefined
    ? 'explicit'
    : rawDelay !== null && rawDelay !== undefined
      ? 'raw'
      : contextDelay !== undefined
        ? 'context'
        : 'none';

  return {
    delayMinutes,
    canceled,
    stale,
    delayed,
    severe,
    tone,
    label,
    shortLabel,
    sortRank: canceled ? 4 : severe ? 3 : delayed ? 2 : stale ? 1 : 0,
    source: sourceKind,
  };
}

export function railPunctualitySummary(statuses: RailStatusView[]): RailPunctualitySummary {
  const total = statuses.length;
  const canceled = statuses.filter((status) => status.canceled).length;
  const delayed = statuses.filter((status) => status.delayed).length;
  const onTime = statuses.filter((status) => status.tone === 'ok').length;
  const operational = Math.max(0, total - canceled);
  const pct = operational > 0 ? Math.round((onTime / operational) * 100) : 100;
  return { total, operational, onTime, delayed, canceled, pct };
}

export function railStatusClass(status: RailStatusView, mode: 'badge' | 'text' | 'soft' = 'badge'): string {
  const key = status.tone;
  if (mode === 'text') {
    return key === 'cancelled' || key === 'severe'
      ? 'text-rose-600 dark:text-rose-300'
      : key === 'delayed'
        ? 'text-amber-600 dark:text-amber-300'
        : key === 'stale'
          ? 'text-slate-500 dark:text-slate-300'
          : 'text-emerald-600 dark:text-emerald-300';
  }
  if (mode === 'soft') {
    return key === 'cancelled' || key === 'severe'
      ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-200 dark:border-rose-900/60'
      : key === 'delayed'
        ? 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-200 dark:border-amber-900/60'
        : key === 'stale'
          ? 'bg-slate-50 text-slate-600 border-slate-200 dark:bg-slate-900/60 dark:text-slate-300 dark:border-slate-800'
          : 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-200 dark:border-emerald-900/60';
  }
  return key === 'cancelled' || key === 'severe'
    ? 'bg-rose-500 text-white'
    : key === 'delayed'
      ? 'bg-amber-500 text-white'
      : key === 'stale'
        ? 'bg-slate-500 text-white'
        : 'bg-emerald-500 text-white';
}

export function railStatusTooltip(status: RailStatusView): string {
  if (status.canceled) return tr('Deze rit is geannuleerd volgens minstens één livebron.');
  if (status.delayed && status.source === 'context') return tr('De vertraging komt uit de geopende lijst/kaartcontext en wordt conservatief getoond.');
  if (status.delayed) return `${tr('Actuele vertraging ongeveer')} ${status.delayMinutes} ${tr('minuten')}.`;
  if (status.stale) return tr('Deze livepositie is mogelijk verouderd.');
  return tr('Geen vertraging bekend in de huidige livebronnen.');
}
