import type { LiveTrain } from '@/types/rail';
import { tr } from './phrases';
import { bestDepartureDisplay, bestDepartureEpochMs } from '@/lib/time';

function cleanLabel(...values: UnsafeBackendPayload[]): string {
  for (const value of values) {
    const text = String(value ?? '').trim();
    if (!text) continue;
    if (/^(unknown|onbekend|bestemming onbekend|vertrek onbekend|station onbekend|null|undefined|-|—)$/i.test(text)) continue;
    return text;
  }
  return '';
}

export function normalizeTextLabel(...values: UnsafeBackendPayload[]): string {
  return cleanLabel(...values);
}

export function normalizeDelayMinutes(rawValue: UnsafeBackendPayload, unit?: 'seconds' | 'minutes'): number {
  const raw = Number(rawValue ?? 0);
  if (!Number.isFinite(raw) || raw <= 0) return 0;
  if (unit === 'seconds') return Math.round(raw / 60);
  if (unit === 'minutes') return Math.round(raw);
  return raw >= 60 ? Math.round(raw / 60) : Math.round(raw);
}

function delayToMinutes(rawValue: UnsafeBackendPayload): number {
  return normalizeDelayMinutes(rawValue);
}

export type DelayFieldSpec = [string, ('seconds' | 'minutes')?];

export function findDelayFromFields(source: UnsafeBackendPayload, fields: DelayFieldSpec[]): number | null {
  for (const [key, unit] of fields) {
    const value = source?.[key];
    if (value === undefined || value === null || value === '') continue;
    return normalizeDelayMinutes(value, unit);
  }
  return null;
}

export function delayFromFields(source: UnsafeBackendPayload, fields: DelayFieldSpec[]): number {
  const delay = findDelayFromFields(source, fields);
  if (delay !== null) return delay;
  return 0;
}

export function effectiveDelayFromFields(source: UnsafeBackendPayload, fields: DelayFieldSpec[]): number {
  let best = 0;
  for (const [key, unit] of fields) {
    const value = source?.[key];
    if (value === undefined || value === null || value === '') continue;
    best = Math.max(best, normalizeDelayMinutes(value, unit));
  }
  return best;
}

const COMMON_DELAY_FIELDS: DelayFieldSpec[] = [
  ['delayMinutes', 'minutes'],
  ['delay_minutes', 'minutes'],
  ['delay_min', 'minutes'],
  ['delayMin', 'minutes'],
  ['current_delay_min', 'minutes'],
  ['departure_delay_min', 'minutes'],
  ['arrival_delay_min', 'minutes'],
  ['dep_delay_min', 'minutes'],
  ['arr_delay_min', 'minutes'],
  ['avg_delay_min', 'minutes'],
  ['avg_arrival_delay_min', 'minutes'],
  ['max_delay_minutes', 'minutes'],
  ['max_delay_min', 'minutes'],
  ['delay_seconds', 'seconds'],
  ['delay_sec', 'seconds'],
  ['current_delay', 'seconds'],
  ['departure_delay', 'seconds'],
  ['arrival_delay', 'seconds'],
  ['dep_delay_s', 'seconds'],
  ['arr_delay_s', 'seconds'],
];

export function normalizeDelayFromSource(
  source: UnsafeBackendPayload,
  extraFields: DelayFieldSpec[] = [],
): number {
  return delayFromFields(source, [...extraFields, ...COMMON_DELAY_FIELDS]);
}

export function findDelayFromSource(
  source: UnsafeBackendPayload,
  extraFields: DelayFieldSpec[] = [],
): number | null {
  return findDelayFromFields(source, [...extraFields, ...COMMON_DELAY_FIELDS]);
}

export function normalizeEffectiveDelayFromSource(
  source: UnsafeBackendPayload,
  extraFields: DelayFieldSpec[] = [],
): number {
  return effectiveDelayFromFields(source, [...extraFields, ...COMMON_DELAY_FIELDS]);
}

type RuntimeStatusTone = 'ok' | 'delayed' | 'severe' | 'cancelled' | 'stale';
export const LIVE_TRAIN_STALE_AFTER_MS = 60_000;

function isPlainObject(value: UnsafeBackendPayload): value is Record<string, UnsafeBackendPayload> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value));
}

const DEFAULT_ROW_KEYS = [
  'items',
  'rows',
  'data',
  'results',
  'stations',
  'departures',
  'arrivals',
  'trains',
  'vehicles',
  'favorites',
  'trips',
  'connections',
  'journeys',
  'routes',
  'recent',
  'table',
];

export function unwrapRows(input: UnsafeBackendPayload, keys: string[] = DEFAULT_ROW_KEYS): UnsafeBackendPayload[] {
  if (!input) return [];
  if (Array.isArray(input)) return input;

  if (input.type === 'FeatureCollection' && Array.isArray(input.features)) {
    return unwrapLiveTrainPayload(input);
  }

  if (isPlainObject(input)) {
    for (const key of keys) {
      if (!(key in input)) continue;
      const value = input[key];
      if (Array.isArray(value)) return value;
      if (isPlainObject(value)) {
        const nested = unwrapRows(value, keys);
        if (nested.length) return nested;
      }
    }
  }

  return [];
}

function parseMaybeObject(value: UnsafeBackendPayload): Record<string, UnsafeBackendPayload> {
  if (isPlainObject(value)) return value;
  if (typeof value !== 'string') return {};
  try {
    const parsed = JSON.parse(value);
    return isPlainObject(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

function parseMaybeArray(value: UnsafeBackendPayload): UnsafeBackendPayload[] {
  if (Array.isArray(value)) return value;
  if (typeof value !== 'string') return [];
  try {
    const parsed = JSON.parse(value);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function splitRouteValue(value: string): { origin: string; destination: string } {
  const text = String(value || '').trim();
  if (!text) return { origin: '', destination: '' };
  const normalized = text.replace(/\s*->\s*/g, '__').replace(/\s*\u2192\s*/g, '__');
  const [origin, destination] = normalized.split('__').map((part) => cleanLabel(part));
  return { origin: origin || '', destination: destination || '' };
}

export function normalizeStationName(item: UnsafeBackendPayload): string {
  if (typeof item === 'string') return cleanLabel(item);
  return cleanLabel(
    item?.display_name,
    item?.standard_name,
    item?.name,
    item?.station,
    item?.station_name,
    item?.name_nl,
    item?.label,
    item?.id,
  );
}

export function normalizeFavorite(item: UnsafeBackendPayload): UnsafeBackendPayload {
  const meta = {
    ...parseMaybeObject(item?.metadata),
    ...parseMaybeObject(item?.meta),
    ...parseMaybeObject(item?.payload),
    ...(isPlainObject(item?.metadata) ? item.metadata : {}),
    ...(isPlainObject(item?.meta) ? item.meta : {}),
    ...(isPlainObject(item?.payload) ? item.payload : {}),
  };
  const value = cleanLabel(item?.value, item?.route, item?.name, item?.id);
  const split = splitRouteValue(value);
  const origin = cleanLabel(item?.origin, item?.from, meta.origin, meta.from, split.origin);
  const destination = cleanLabel(item?.destination, item?.to, meta.destination, meta.to, split.destination);

  return {
    ...item,
    ...meta,
    id: item?.id ?? value,
    type: item?.type || meta.type || 'route',
    value,
    label: cleanLabel(item?.label, item?.display_name, item?.name, meta.label, value),
    origin,
    destination,
  };
}

export function normalizeUserTrip(item: UnsafeBackendPayload): UnsafeBackendPayload {
  const origin = cleanLabel(
    item?.origin_name,
    item?.origin,
    item?.from_station,
    item?.from,
    item?.departure_station,
  );
  const destination = cleanLabel(
    item?.destination_name,
    item?.dest_name,
    item?.destination,
    item?.direction,
    item?.to,
    item?.arrival_station,
  );
  const rawStatus = String(item?.status || (item?.cancelled || item?.canceled ? 'cancelled' : '') || '').toLowerCase();
  const missingReasons = isPlainObject(item?.missing_reasons) ? item.missing_reasons : {};
  const availability = isPlainObject(item?.availability) ? item.availability : {};
  const plannedDeparture = cleanLabel(item?.planned_departure, item?.departure_time, item?.departureTime, item?.departure);
  const plannedArrival = cleanLabel(item?.planned_arrival, item?.arrival_time, item?.arrivalTime, item?.arrival);
  const vehicleId = cleanLabel(item?.vehicle_id, item?.train_id, item?.vehicleId, item?.train_number);
  const trainNumber = cleanLabel(item?.train_number, vehicleId.replace('BE.NMBS.', ''));
  const segments = parseMaybeArray(item?.segments || item?.segments_json || item?.trip_segments);
  const plannerScore = parseMaybeObject(item?.planner_score || item?.score || item?.score_json);
  const plannerContext = parseMaybeObject(item?.planner_context || item?.planner_context_json);
  const routeComplete = Boolean(origin && destination);
  const timingComplete = Boolean(item?.trip_date || plannedDeparture || plannedArrival);
  const trainLinked = Boolean(vehicleId || trainNumber);
  const completeness = String(item?.completeness || (routeComplete && timingComplete ? 'complete' : routeComplete || timingComplete || trainLinked ? 'partial' : 'minimal'));
  const status = rawStatus.includes('cancel') ? 'cancelled' : (rawStatus || (completeness === 'complete' ? 'completed' : 'incomplete'));
  const delayMinutes = normalizeDelayFromSource(item);

  return {
    ...item,
    trip_id: item?.trip_id ?? item?.id ?? item?.journey_id ?? item?.irail_id ?? '',
    domain_type: item?.domain_type || 'user_trip',
    domain_label: item?.domain_label || 'Persoonlijke rit',
    origin_name: origin,
    destination_name: destination,
    route_label: item?.route_label || (origin && destination ? `${origin} → ${destination}` : origin || destination || 'Onvolledige rit'),
    vehicle_id: vehicleId,
    train_number: trainNumber,
    train_type: item?.train_type ?? item?.trainType ?? item?.type ?? '',
    train_label: item?.train_label || trainNumber || vehicleId.replace('BE.NMBS.', '') || 'Geen trein gekoppeld',
    trip_date: item?.trip_date ?? item?.date ?? item?.created_at ?? '',
    planned_departure: plannedDeparture,
    planned_arrival: plannedArrival,
    departure_time: item?.departure_time ?? item?.departureTime ?? plannedDeparture ?? '',
    departure_display: item?.departure_display || (plannedDeparture?.includes('T') ? plannedDeparture.slice(11, 16) : plannedDeparture?.slice(0, 5) || ''),
    arrival_display: item?.arrival_display || (plannedArrival?.includes('T') ? plannedArrival.slice(11, 16) : plannedArrival?.slice(0, 5) || ''),
    status,
    status_label: item?.status_label || ({ planned: 'Gepland', active: 'Actief', completed: 'Voltooid', cancelled: 'Geannuleerd', incomplete: 'Onvolledig' } as Record<string, string>)[status] || status,
    completeness,
    availability: {
      route: routeComplete,
      timing: timingComplete,
      train_reference: trainLinked,
      segments: segments.length > 0,
      planner_score: Object.keys(plannerScore).length > 0,
      ...availability,
    },
    missing_reasons: missingReasons,
    messages: Array.isArray(item?.messages) ? item.messages : Object.entries(missingReasons).map(([section, message]) => ({ section, severity: 'info', message })),
    can_open_train_detail: Boolean(item?.can_open_train_detail ?? vehicleId),
    segments,
    segment_count: Number(item?.segment_count ?? segments.length) || segments.length,
    planner_score: plannerScore,
    score: plannerScore,
    planner_context: plannerContext,
    delayMinutes,
    delay_min: delayMinutes,
  };
}

function isPointFeature(feature: UnsafeBackendPayload): boolean {
  return feature?.type === 'Feature'
    && feature?.geometry?.type === 'Point'
    && Array.isArray(feature.geometry.coordinates)
    && feature.geometry.coordinates.length >= 2;
}

function featureToTrain(feature: UnsafeBackendPayload): UnsafeBackendPayload {
  const [lon, lat] = feature.geometry.coordinates;
  return {
    ...(feature.properties || {}),
    geometry: feature.geometry,
    lat,
    lon,
  };
}

function lifecycleText(raw: UnsafeBackendPayload): string {
  return String(
    raw?.lifecycle
    ?? raw?.lifecycle_status
    ?? raw?.status
    ?? raw?.freshness
    ?? raw?.position_freshness
    ?? '',
  ).toLowerCase();
}

function isCancelledRuntime(raw: UnsafeBackendPayload, train: UnsafeBackendPayload): boolean {
  const lifecycle = lifecycleText(raw);
  return Boolean(
    train?.canceled
    || raw?.canceled
    || raw?.cancelled
    || raw?.is_cancelled
    || lifecycle.includes('cancel'),
  );
}

function isStaleRuntime(raw: UnsafeBackendPayload): boolean {
  const lifecycle = lifecycleText(raw);
  return Boolean(
    raw?.stale
    || raw?.is_stale
    || raw?.fresh === false
    || raw?.is_fresh === false
    || lifecycle.includes('stale')
    || lifecycle.includes('expired'),
  );
}

function toEpochMillis(value: UnsafeBackendPayload): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value > 1e12 ? value : value * 1000;
  }
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (/^\d{10,13}$/.test(trimmed)) {
    const n = Number(trimmed);
    return Number.isFinite(n) ? (trimmed.length >= 13 ? n : n * 1000) : null;
  }
  const parsed = Date.parse(trimmed);
  return Number.isFinite(parsed) ? parsed : null;
}

function extractUpdatedAtMillis(raw: UnsafeBackendPayload): number | null {
  if (!raw || typeof raw !== 'object') return null;
  const keys = [
    'updated_at',
    'updatedAt',
    'last_updated',
    'lastUpdated',
    'seen_at',
    'seenAt',
    'timestamp',
    'time',
    'created_at',
    'createdAt',
    'received_at',
    'receivedAt',
    'recorded_at',
    'recordedAt',
    'position_time',
    'positionTime',
    'event_time',
    'eventTime',
    'source_timestamp',
    'sourceTimestamp',
    'ts',
    'last_seen',
    'lastSeen',
  ];
  for (const key of keys) {
    const value = toEpochMillis(raw[key]);
    if (value !== null) return value;
  }
  const fromMeta = raw.meta && typeof raw.meta === 'object' ? toEpochMillis(raw.meta.updated_at || raw.meta.last_updated || raw.meta.timestamp || raw.meta.time) : null;
  if (fromMeta !== null) return fromMeta;
  return null;
}

function routeLabel(train: UnsafeBackendPayload, raw: UnsafeBackendPayload): string {
  const from = cleanLabel(train?.from, train?.origin, raw?.origin, raw?.from);
  const to = cleanLabel(train?.to, train?.destination, raw?.destination, raw?.to, raw?.direction);
  if (from && to) return `${from} -> ${to}`;
  return to || from || cleanLabel(train?.direction, raw?.direction) || '';
}

function runtimeId(train: UnsafeBackendPayload, raw: UnsafeBackendPayload, index: number): string {
  return String(
    raw?.runtime_id
    || raw?.runtimeId
    || train?.id
    || train?.trainNum
    || raw?.id
    || raw?.service_id
    || raw?.vehicle_id
    || `runtime-${index}`,
  );
}

function runtimeViewFields(
  train: UnsafeBackendPayload,
  raw: UnsafeBackendPayload,
  index: number,
  staleByAge: boolean,
  ageSeconds: number | null,
  updatedAt: number | null,
) {
  const delayMinutes = Math.max(
    0,
    effectiveDelayFromFields(raw, [
      ['delay_minutes', 'minutes'],
      ['delay_min', 'minutes'],
      ['current_delay_min', 'minutes'],
      ['delay_seconds', 'seconds'],
      ['current_delay', 'seconds'],
      ['departure_delay', 'seconds'],
      ['arrival_delay', 'seconds'],
      ['delay', 'seconds'],
    ]),
    effectiveDelayFromFields(train, [
      ['delayMinutes', 'minutes'],
      ['delay_minutes', 'minutes'],
      ['delay_min', 'minutes'],
      ['departure_delay', 'seconds'],
      ['arrival_delay', 'seconds'],
      ['delay', 'seconds'],
    ]),
  );
  const cancelled = isCancelledRuntime(raw, train);
  const stale = !cancelled && (isStaleRuntime(raw) || staleByAge);
  const statusTone: RuntimeStatusTone = cancelled
    ? 'cancelled'
    : stale
      ? 'stale'
      : delayMinutes >= 15
        ? 'severe'
        : delayMinutes > 0
          ? 'delayed'
          : 'ok';

  const visual = {
    ok: { label: 'OP TIJD', color: '#10b981', ring: 'rgba(16,185,129,.13)' },
    delayed: { label: `+${delayMinutes}m`, color: '#f59e0b', ring: 'rgba(245,158,11,.15)' },
    severe: { label: `+${delayMinutes}m`, color: '#ef4444', ring: 'rgba(239,68,68,.16)' },
    cancelled: { label: 'GEANNULEERD', color: '#ef4444', ring: 'rgba(239,68,68,.18)' },
    stale: { label: 'STALE', color: '#64748b', ring: 'rgba(100,116,139,.16)' },
  }[statusTone];

  return {
    runtimeId: runtimeId(train, raw, index),
    delayMinutes,
    statusTone,
    statusLabel: visual.label,
    markerColor: visual.color,
    markerRing: visual.ring,
    isSevere: statusTone === 'severe' || statusTone === 'cancelled',
    displayRoute: routeLabel(train, raw),
    isStaleByAge: staleByAge,
    ageSeconds,
    raw_updated_at: updatedAt,
  };
}

function isDrawableBelgianRuntimePosition(train: UnsafeBackendPayload): boolean {
  const lat = Number(train?.lat ?? train?.latitude ?? train?.location?.lat);
  const lon = Number(train?.lon ?? train?.longitude ?? train?.location?.lon);
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return false;
  if (lat === 0 && lon === 0) return false;
  return lat >= 49.0 && lat <= 52.3 && lon >= 2.0 && lon <= 6.8;
}

export function unwrapLiveTrainPayload(input: UnsafeBackendPayload): UnsafeBackendPayload[] {
  if (!input) return [];
  if (Array.isArray(input)) return input;

  if (input.type === 'FeatureCollection' && Array.isArray(input.features)) {
    return input.features.filter(isPointFeature).map(featureToTrain);
  }

  if (isPlainObject(input)) {
    for (const key of ['trains', 'vehicles', 'rows', 'data']) {
      if (!(key in input)) continue;

      const value = input[key];
      if (Array.isArray(value)) return value;
      if (isPlainObject(value)) return unwrapLiveTrainPayload(value);
    }
  }

  return [input];
}

export function normalizeLiveTrainRuntime(
  input: UnsafeBackendPayload,
  options: { maxAgeMs?: number; referenceNow?: number; fallbackTimestampMs?: number | null } = {},
) {
  const now = Number.isFinite(options.referenceNow) ? Number(options.referenceNow) : Date.now();
  const maxAgeMs = Number.isFinite(options.maxAgeMs) && options.maxAgeMs > 0 ? Number(options.maxAgeMs) : 0;

  return unwrapLiveTrainPayload(input).map((item, index) => {
    const normalized = normalizeTrain(item);
    const raw = normalized.raw || item?.data || item || {};
    const updatedAt = extractUpdatedAtMillis(raw) ?? extractUpdatedAtMillis(item) ?? options.fallbackTimestampMs ?? null;
    const staleByAge = maxAgeMs > 0 && updatedAt !== null && now - updatedAt > maxAgeMs;
    const ageSeconds = updatedAt === null ? null : Math.max(0, Math.round((now - updatedAt) / 1000));
    const fields = runtimeViewFields(normalized, raw, index, staleByAge, ageSeconds, updatedAt);

    return {
      ...normalized,
      delay: fields.delayMinutes,
      canceled: fields.statusTone === 'cancelled',
      ...fields,
    };
  }).filter(isDrawableBelgianRuntimePosition);
}

export function liveFeedDiagnostics(source: UnsafeBackendPayload, visibleCount?: number) {
  const stats = source?.stats || source?.source_stats || source?.meta || {};
  const upstreamStats = stats?.upstream_stats || {};
  const registry = stats?.registry || {};
  const numberOrZero = (value: UnsafeBackendPayload) => Number.isFinite(Number(value)) ? Number(value) : 0;
  const hasVisibleOverride = Number.isFinite(Number(visibleCount));
  const visibleTrainCount = hasVisibleOverride
    ? Math.max(0, Number(visibleCount))
    : numberOrZero(stats?.visible_train_count ?? stats?.visible_count ?? source?.count);
  const activeTrainCount = numberOrZero(stats?.active_train_count ?? registry?.active_count ?? visibleTrainCount);
  const rawSourceCount = numberOrZero(stats?.raw_source_count ?? upstreamStats?.raw_source_count ?? stats?.candidates ?? upstreamStats?.candidates ?? source?.candidates);
  const candidateCount = numberOrZero(stats?.candidates ?? upstreamStats?.candidates ?? source?.candidates);
  const acceptedCount = numberOrZero(stats?.accepted ?? upstreamStats?.accepted ?? visibleTrainCount);
  const registryTotal = numberOrZero(stats?.registry_total_count ?? registry?.total_count);
  // Registry totals can include old/no-position vehicles. For map UX we prefer
  // accepted/visible marker counts and only expose registry total when it adds
  // context instead of creating the misleading “0/6000 positions” state.
  const totalCount = visibleTrainCount;
  const staleCount = numberOrZero(stats?.stale_train_count ?? registry?.stale_count ?? stats?.stale_count ?? upstreamStats?.stale_count);
  const positionlessCount = numberOrZero(stats?.positionless_count ?? stats?.rejected_no_position ?? upstreamStats?.rejected_no_position);
  const duplicateCount = numberOrZero(stats?.duplicate_count);
  const snapshotCount = numberOrZero(stats?.snapshot_count);
  const stationCallCount = numberOrZero(stats?.station_call_count);
  const rejectedNoPosition = positionlessCount;
  const rejectedNoStops = numberOrZero(stats?.rejected_no_stops ?? upstreamStats?.rejected_no_stops);
  const positionBacklogCount = activeTrainCount > 0
    ? activeTrainCount
    : rejectedNoPosition > 0
      ? rejectedNoPosition
      : candidateCount > 0
        ? candidateCount
        : rawSourceCount > 0
          ? rawSourceCount
          : registryTotal;
  const positionBacklogLabel = activeTrainCount > 0
    ? 'actieve live records'
    : rejectedNoPosition > 0
      ? 'records zonder bruikbare positie'
      : candidateCount > 0
        ? 'bronrecords zonder livepositie'
        : rawSourceCount > 0
          ? 'ruwe bronrecords'
          : 'diagnostische registry entries';
  const lastSeenAt = registry?.latest_seen_at || source?.timestamp || source?.generated_at || stats?.last_updated || '';
  const hasPositionBacklog = totalCount === 0 && (activeTrainCount > 0 || rawSourceCount > 0 || candidateCount > 0 || rejectedNoPosition > 0 || registryTotal > 0);
  const stalePopulation = activeTrainCount > 0
    ? activeTrainCount
    : rawSourceCount > 0
      ? rawSourceCount
      : candidateCount > 0
        ? candidateCount
        : visibleTrainCount > 0
          ? visibleTrainCount
          : 1;
  const isStale = Boolean(stats?.stale) || (staleCount >= stalePopulation && staleCount > 0);

  return {
    candidateCount,
    totalCount,
    registryTotal,
    rawSourceCount,
    activeTrainCount,
    visibleTrainCount: totalCount,
    positionlessCount,
    positionBacklogCount,
    positionBacklogLabel,
    duplicateCount,
    snapshotCount,
    stationCallCount,
    diagnosticLabels: {
      rawSourceCount: 'ruwe bronrecords',
      registryTotal: 'diagnostische registry entries',
      snapshotCount: 'diagnostische snapshots',
      stationCallCount: 'station-call records',
    },
    acceptedCount,
    staleCount,
    rejectedNoPosition,
    rejectedNoStops,
    lastSeenAt,
    hasPositionBacklog,
    isStale,
    visibleCount: totalCount,
  };
}

export function normalizeTrain(train: UnsafeBackendPayload): LiveTrain {
  if (!train) return {} as LiveTrain;

  const raw = train.data || train;
  const rawId = raw.service_id || raw.id || raw.trainNum || raw.vehicle_id || raw.train_number || raw.shortname || '';
  const id = String(rawId).replace('http://irail.be/vehicle/', '').replace('BE.NMBS.', 'BE.NMBS.');
  const delayMinutes = delayFromFields(raw, [
    ['delay_minutes', 'minutes'],
    ['delay_min', 'minutes'],
    ['current_delay_min', 'minutes'],
    ['delay_seconds', 'seconds'],
    ['current_delay', 'seconds'],
    ['departure_delay', 'seconds'],
    ['arrival_delay', 'seconds'],
    ['delay', 'seconds'],
  ]);
  const lat = Number(raw.lat ?? raw.latitude ?? raw.location?.lat ?? 0);
  const lon = Number(raw.lon ?? raw.longitude ?? raw.location?.lon ?? 0);

  const departureEpochMs = bestDepartureEpochMs(raw);
  const displayTime = bestDepartureDisplay(raw, '');

  const inferredType = (() => {
    const txt = String(raw.type || raw.train_type || raw.shortname || raw.service_id || raw.vehicle_id || raw.id || raw.trainNum || '').toUpperCase();
    if (/(EUROSTAR|THA|THALYS|ICE|TGV|(^|\s)EC($|\s)|(^|\s)INT($|\s)|(^|\s)EUR($|\s)|ICB|ECD)/.test(txt)) return 'INT';
    if (/(^|\s)IC/.test(txt)) return 'IC';
    if (/(^|\s)S\d*/.test(txt)) return 'S';
    if (/(^|\s)L($|\s|\d)/.test(txt)) return 'L';
    if (/(^|\s)P($|\s|\d)/.test(txt)) return 'P';
    return raw.type || raw.train_type || 'IC';
  })();
  let origin = cleanLabel(raw.origin, raw.origin_name, raw.from, raw.from_station, raw.departure_station);
  let destination = cleanLabel(raw.destination, raw.destination_name, raw.dest_name, raw.to, raw.direction, raw.arrival_station);
  const previous = cleanLabel(raw.previous_stop, raw.previousStop);
  const next = cleanLabel(raw.next_stop, raw.nextStop);
  if (origin && destination && origin.toLowerCase() === destination.toLowerCase()) {
    origin = cleanLabel(raw.origin_name, raw.from_station, previous);
    if (origin && origin.toLowerCase() === destination.toLowerCase()) origin = '';
  }
  if (!destination) destination = cleanLabel(raw.direction, next);

  return {
    id: String(id),
    trainNum: raw.train_number || raw.shortname || raw.name || raw.trainNum || String(id).replace('BE.NMBS.', ''),
    type: inferredType,
    from: origin,
    to: destination,
    direction: destination,
    board_station: cleanLabel(raw.board_station, raw.station, raw.station_name, raw.departure_station, raw.from_station, raw.origin, raw.from, previous),
    previous_stop: previous,
    next_stop: next,
    destination,
    origin,
    sched_dep_ts: raw.sched_dep_ts,
    sched_arr_ts: raw.sched_arr_ts,
    departure_ts: departureEpochMs ? Math.round(departureEpochMs / 1000) : raw.departure_ts,
    departure_time: displayTime || raw.departure_time || raw.time || '',
    platform: raw.platform || raw.platform_current || '—',
    delay: Math.max(0, delayMinutes),
    canceled: Boolean(raw.canceled || raw.status === 'cancelled' || raw.cancelled),
    time: displayTime,
    status: raw.status || (delayMinutes > 0 ? 'Delayed' : 'On Time'),
    lat: Number.isNaN(lat) ? 0 : lat,
    lon: Number.isNaN(lon) ? 0 : lon,
    occupancy: raw.occupancy || raw.loadFactor || 'unknown',
    occupancy_source: raw.occupancy_source || raw.loadFactorSource || '',
    position_source: raw.position_source || '',
    position_confidence: raw.position_confidence || '',
    segment_pct: raw.segment_pct,
    active: raw.active !== false,
    raw,
  } as UnsafeBackendPayload;
}

export function normalizeStationPage(data: UnsafeBackendPayload) {
  if (!data) return null;
  return {
    station: data.station || data.display_name || 'Onbekend Station',
    departures: (data.boards?.departures || data.departures || []).map(normalizeTrain),
    arrivals: (data.boards?.arrivals || data.arrivals || []).map(normalizeTrain),
    info: data.info || {},
  };
}
// Normalize unified /api/train/{id} response for components
export function normalizeTrainDetail(data: UnsafeBackendPayload) {
  if (!data) return null;
  return {
    ...data,
    // Ensure legacy fields are present for backwards-compat components
    train: {
      id:         data.service_id,
      trainNum:   data.shortname || data.service_id,
      type:       data.train_type,
      from:       data.origin,
      to:         data.destination,
      direction:  data.direction,
      status:     data.live?.status || 'scheduled',
      delay:      data.live?.current_delay_min ?? 0,
      platform:   data.stops?.[0]?.platform_actual || '—',
      canceled:   false,
      occupancy:  data.stops?.[0]?.occupancy || 'unknown',
    },
    // Flatten stops for legacy components
    stops: (data.stops || []).map((s: UnsafeBackendPayload) => ({
      ...s,
      // Legacy field names
      stationName:      s.station,
      name:             s.station,
      isPassed:         s.left,
      departure_delay:  s.dep_delay_s,
      arrival_delay:    s.arr_delay_s,
      delay:            s.dep_delay_min,
      time:             s.sched_dep,
      departure_time:   s.sched_dep,
      arrival_time:     s.sched_arr,
      platform:         s.platform_actual || s.platform_sched,
    })),
  };
}

export function normalizeConnection(c: UnsafeBackendPayload): UnsafeBackendPayload {
  if (!c) return c;
  const rawLegs = c.segments || c.legs || c.vias || [];
  const runtimeContext = c.runtime_context || c.realtime_context || {};
  const realtimeWarnings = Array.isArray(c.realtime_warnings)
    ? c.realtime_warnings
    : Array.isArray(c.runtime_warnings)
      ? c.runtime_warnings
      : Array.isArray(runtimeContext.warnings)
        ? runtimeContext.warnings
        : [];
  const runtimeMaxDelay = delayFromFields(runtimeContext, [
    ['max_delay_minutes', 'minutes'],
    ['max_delay_min', 'minutes'],
    ['max_delay_seconds', 'seconds'],
  ]);
  const delay = Math.max(delayFromFields(c, [
    ['delay_minutes', 'minutes'],
    ['delay_min', 'minutes'],
    ['delay_seconds', 'seconds'],
    ['current_delay', 'seconds'],
    ['delay', 'seconds'],
  ]), runtimeMaxDelay);
  const transfers = Number(c.changes ?? c.transfers ?? Math.max(0, rawLegs.length - 1) ?? 0) || 0;
  const hasRuntimeConflict = Boolean(runtimeContext.has_conflict || realtimeWarnings.length > 0);
  const scorecard = c.score && typeof c.score === 'object' ? c.score : {};
  const reliability = Number(c.reliability_score ?? scorecard.overall ?? c.robustness ?? c.confidence ?? 0) || Math.max(35, 96 - delay * 2 - transfers * 8 - (hasRuntimeConflict ? 8 : 0));
  const normalizedLegs = rawLegs.map((s: UnsafeBackendPayload) => {
    const runtimeTrain = s.runtime_train || s.runtimeTrain || null;
    const legDelay = Math.max(
      delayFromFields(s, [
        ['departure_delay_min', 'minutes'],
        ['arrival_delay_min', 'minutes'],
        ['delay_minutes', 'minutes'],
        ['delay_min', 'minutes'],
        ['departure_delay', 'seconds'],
        ['arrival_delay', 'seconds'],
        ['delay_seconds', 'seconds'],
        ['delay', 'seconds'],
      ]),
      delayFromFields(runtimeTrain, [
        ['delay_minutes', 'minutes'],
        ['delay_min', 'minutes'],
        ['delay_seconds', 'seconds'],
        ['current_delay', 'seconds'],
        ['delay', 'seconds'],
      ])
    );
    return {
      ...s,
      id:            s.train_id || s.vehicle_id || s.vehicleId || s.id || runtimeTrain?.id || '',
      vehicleId:     s.train_id || s.vehicle_id || s.vehicleId || s.id || runtimeTrain?.id || '',
      vehicle_id:    s.train_id || s.vehicle_id || s.vehicleId || s.id || runtimeTrain?.id || '',
      trainType:     s.train_type || s.trainType || runtimeTrain?.type || (s.train_id || s.vehicle_id || '').split(' ')[0] || 'IC',
      from:          s.from || s.origin || s.departure_station || runtimeTrain?.origin || '',
      to:            s.to || s.destination || s.arrival_station || runtimeTrain?.destination || '',
      departureTime: s.departure_time || s.departureTime || '—',
      arrivalTime:   s.arrival_time   || s.arrivalTime   || '—',
      platform:      s.departure_platform || s.platform || s.platform_current || '?',
      departurePlatform: s.departure_platform || s.platform_origin || s.platform || s.platform_current || '',
      arrivalPlatform: s.arrival_platform || s.platform_destination || s.to_platform || s.arrivalPlatform || '',
      delay:         legDelay,
      delay_min:     legDelay,
      runtime_train: runtimeTrain,
      canceled:      Boolean(s.canceled || s.cancelled || runtimeTrain?.cancelled || runtimeTrain?.canceled),
      stops:         s.stops || [],
    };
  });
  const badges = [
    ...(Array.isArray(c.badges) ? c.badges : []),
    ...(runtimeContext.matched_segments ? [`${runtimeContext.matched_segments} live`] : []),
    ...(hasRuntimeConflict ? ['Realtime risico'] : []),
  ];

  return {
    ...c,
    // camelCase aliases for snake_case backend fields
    id:            c.id || c.irail_id || `conn-${c.index ?? 0}`,
    from:          c.departure_station || c.from || c.origin || '',
    to:            c.arrival_station   || c.to   || c.destination || '',
    departureTime: c.departure_time    || c.departureTime || c.departure || '—',
    arrivalTime:   c.arrival_time      || c.arrivalTime   || c.arrival || '—',
    duration:      c.duration_min      ? `${c.duration_min} min` : (c.duration || '—'),
    duration_min:  c.duration_min      ?? c.durationMinutes ?? 0,
    transfers,
    delay,
    delay_min:     delay,
    runtime_context: runtimeContext,
    realtime_warnings: realtimeWarnings,
    status:        c.canceled ? tr('Geannuleerd') : delay > 0 ? tr('Vertraagd') : tr('Op Tijd'),
    reliability_score: Math.max(0, Math.min(100, Math.round(reliability))),
    score: scorecard,
    score_label: c.score_label ?? scorecard.score_label,
    recommendation_level: c.recommendation_level ?? scorecard.tone,
    legs: normalizedLegs,
    badges: Array.from(new Set(badges)),
    vias:   c.vias   || [],
  };
}
