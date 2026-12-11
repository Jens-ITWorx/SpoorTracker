export type DashboardRoutePresentation = {
  origin: string;
  destination: string;
  completeness: 'complete' | 'destination-only' | 'origin-only' | 'missing';
};

export type DashboardDisruptionKind = 'planned' | 'critical' | 'warning' | 'current';

export type DashboardConnectivityTone = 'healthy' | 'warming' | 'degraded' | 'offline';

export type DashboardConnectivitySource = {
  key: 'backend' | 'transport' | 'map' | 'upstream';
  label: string;
  value: string;
  detail?: string;
};

export type DashboardConnectivityPresentation = {
  badgeLabel: 'Live' | 'Opwarmend' | 'Beperkt' | 'Offline';
  tone: DashboardConnectivityTone;
  sources: DashboardConnectivitySource[];
};

type DashboardConnectivityOptions = {
  realtimeError?: boolean;
  realtimePending?: boolean;
  mapError?: boolean;
  mapPending?: boolean;
  hasMapPayload?: boolean;
  visibleTrainCount?: number;
};

function firstText(...values: unknown[]): string {
  for (const value of values) {
    const text = String(value ?? '').trim();
    if (text && !['unknown', 'onbekend', 'null', 'undefined', '-'].includes(text.toLowerCase())) return text;
  }
  return '';
}

function firstFiniteNumber(...values: unknown[]): number | null {
  for (const value of values) {
    if (value === '' || value === null || value === undefined) continue;
    const numeric = Number(value);
    if (Number.isFinite(numeric)) return numeric;
  }
  return null;
}

export function dashboardHistoryRoute(row: UnsafeBackendPayload): DashboardRoutePresentation {
  const origin = firstText(row.origin, row.from, row.origin_name, row.from_station, row.departure_station);
  const destination = firstText(
    row.destination,
    row.to,
    row.destination_name,
    row.dest_name,
    row.to_station,
    row.arrival_station,
    row.direction,
  );

  return {
    origin,
    destination,
    completeness: origin && destination
      ? 'complete'
      : destination
        ? 'destination-only'
        : origin
          ? 'origin-only'
          : 'missing',
  };
}

export function dashboardHistoryDelayMinutes(row: UnsafeBackendPayload): number | null {
  const secondsValue = firstFiniteNumber(row.last_delay_s, row.delay_at_dest_s);
  if (secondsValue !== null) return Math.max(0, Math.round(secondsValue / 60));

  const minutesValue = firstFiniteNumber(
    row.dest_delay_min,
    row.current_delay,
    row.delay_minutes,
    row.delay_min,
  );
  return minutesValue === null ? null : Math.max(0, Math.round(minutesValue));
}

export function dashboardDisruptionKind(item: UnsafeBackendPayload): DashboardDisruptionKind {
  const type = firstText(item.type, item.category).toLowerCase();
  if (['planned', 'work', 'works', 'maintenance'].includes(type)) return 'planned';

  const text = `${firstText(item.title, item.header)} ${firstText(item.description, item.message)}`.toLowerCase();
  if (/afgeschaft|onderbroken|interruption|major|kritiek|critical/.test(text)) return 'critical';
  if (/vertraging|delay|beperkt|hinder/.test(text)) return 'warning';
  return 'current';
}

/**
 * Present backend connectivity without inferring a healthy system from a
 * missing payload. The backend owns the layered status model; this helper only
 * chooses honest fallbacks for request/loading failures in the dashboard.
 */
export function dashboardConnectivityPresentation(
  realtime: UnsafeBackendPayload | null | undefined,
  options: DashboardConnectivityOptions = {},
): DashboardConnectivityPresentation {
  const payload = ((realtime?.data as UnsafeBackendPayload | undefined) || realtime || {}) as UnsafeBackendPayload;
  const connectivity = (payload.connectivity || {}) as UnsafeBackendPayload;
  const backend = (connectivity.backend || {}) as UnsafeBackendPayload;
  const transport = (connectivity.transport || {}) as UnsafeBackendPayload;
  const data = (connectivity.data || {}) as UnsafeBackendPayload;
  const upstream = (connectivity.upstream || {}) as UnsafeBackendPayload;
  const overall = firstText(connectivity.status).toLowerCase();
  const hasMapPayload = Boolean(options.hasMapPayload);
  const hasRealtimePayload = Boolean(firstText(connectivity.status, backend.status, transport.status, data.status));
  const mapUnavailable = Boolean(options.mapError && !hasMapPayload);
  const fullyOffline = Boolean(options.realtimeError && mapUnavailable);
  const backendUnreachable = Boolean(options.realtimeError && options.mapError);

  let tone: DashboardConnectivityTone;
  if (fullyOffline) tone = 'offline';
  else if (options.realtimeError || options.mapError || overall === 'degraded' || overall === 'error') tone = 'degraded';
  else if (options.realtimePending || options.mapPending || overall === 'warming' || (!hasRealtimePayload && !hasMapPayload)) tone = 'warming';
  else if (!hasRealtimePayload) tone = 'degraded';
  else tone = 'healthy';

  const badgeLabel = tone === 'offline'
    ? 'Offline'
    : tone === 'degraded'
      ? 'Beperkt'
      : tone === 'warming'
        ? 'Opwarmend'
        : 'Live';

  const pendingLabel = options.realtimePending || options.mapPending ? 'Controleren…' : 'Status onbekend';
  const backendValue = backendUnreachable
    ? 'Niet bereikbaar'
    : firstText(backend.label, backend.status)
      || (hasMapPayload ? 'Backend bereikbaar' : fullyOffline ? 'Niet bereikbaar' : pendingLabel);
  const transportValue = options.realtimeError
    ? 'Niet beschikbaar'
    : firstText(transport.label, transport.status) || pendingLabel;
  const mapValue = options.mapError
    ? (hasMapPayload ? 'Laatste kaartdata' : 'Niet beschikbaar')
    : firstText(data.label, data.status)
      || ((options.visibleTrainCount || 0) > 0 ? 'Kaartfeed bruikbaar' : options.mapPending ? 'Kaartfeed laden' : 'Geen live posities');
  const upstreamValue = options.realtimeError
    ? 'Niet gemeten'
    : firstText(upstream.label, upstream.status) || pendingLabel;
  const backendStatus = firstText(backend.status).toLowerCase();
  const transportStatus = firstText(transport.status).toLowerCase();
  const dataStatus = firstText(data.status).toLowerCase();
  const upstreamStatus = firstText(upstream.status).toLowerCase();
  const backendDisplay = backendUnreachable
    ? backendValue
    : backendStatus === 'online' ? 'Bereikbaar' : backendValue;
  const transportDisplay = options.realtimeError
    ? transportValue
    : ({
      websocket: 'WebSocket live',
      polling_ready: 'Polling klaar',
      idle: 'Stand-by',
    } as Record<string, string>)[transportStatus] || transportValue;
  const mapDisplay = options.mapError ? mapValue : ({
    live: 'Live',
    stale: 'Oude data',
    snapshot: 'Snapshot',
    snapshot_stale: 'Oude data',
    empty: 'Geen posities',
    error: 'Fout',
  } as Record<string, string>)[dataStatus] || mapValue;
  const upstreamDisplay = options.realtimeError
    ? upstreamValue
    : ({
      ok: 'Beschikbaar',
      degraded: 'Vertraagd',
      unavailable: 'Niet beschikbaar',
      unknown: 'Onbekend',
    } as Record<string, string>)[upstreamStatus]
      || (/vertraagd|degraded/i.test(upstreamValue) ? 'Vertraagd' : upstreamValue);

  return {
    badgeLabel,
    tone,
    sources: [
      { key: 'backend', label: 'Backend', value: backendDisplay, detail: backendValue },
      { key: 'transport', label: 'Realtime', value: transportDisplay, detail: transportValue },
      { key: 'map', label: 'Kaartdata', value: mapDisplay, detail: mapValue },
      { key: 'upstream', label: 'iRail', value: upstreamDisplay, detail: upstreamValue },
    ],
  };
}
