import { apiFetch, apiFetchEnvelope, apiFetchRaw, buildApiUrl, type ApiFetchOptions } from './fetch';

export { apiFetch, apiFetchEnvelope, apiFetchRaw, buildApiUrl };

export const CACHE_TTL = {
  trainDetails: 30_000,
  trainPosition: 5_000,
  trainStops: 60_000,
  networkStats: 60_000,
  board: 30_000,
  trainIntelligence: 300_000,
} as const;

export const normalizeTextParam = (value: unknown, maxLength = 512) => {
  const normalized = String(value ?? '').trim().replace(/\s+/g, ' ');
  const safeMax = Number.isFinite(Number(maxLength)) ? Math.min(2048, Math.max(1, Math.floor(Number(maxLength)))) : 512;
  return normalized.slice(0, safeMax);
};

const normalizeNumberBoundary = (value: unknown, fallback: number) => {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : fallback;
};

export const clampNumberParam = (value: unknown, min = 1, max = 1000, fallback = max) => {
  const safeMin = normalizeNumberBoundary(min, 1);
  const safeMax = normalizeNumberBoundary(max, safeMin);
  const lower = Math.min(safeMin, safeMax);
  const upper = Math.max(safeMin, safeMax);
  const safeFallback = Math.min(upper, Math.max(lower, normalizeNumberBoundary(fallback, upper)));
  if (value === undefined || value === null || value === '') return safeFallback;
  const numeric = Number(value);
  const finite = Number.isFinite(numeric) ? Math.floor(numeric) : safeFallback;
  return Math.min(upper, Math.max(lower, finite));
};

function isPlainQueryObject(value: unknown): value is Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value) || value instanceof Date) return false;
  return Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null;
}

const normalizeQueryValue = (value: UnsafeBackendPayload): UnsafeBackendPayload | undefined => {
  if (value === undefined || value === null || value === '') return undefined;
  if (typeof value === 'string') {
    const normalized = normalizeTextParam(value, 1024);
    return normalized || undefined;
  }
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : undefined;
  }
  if (typeof value === 'bigint') {
    return value.toString();
  }
  if (typeof value === 'boolean') {
    return value;
  }
  if (value instanceof Date) {
    const timestamp = value.getTime();
    return Number.isFinite(timestamp) ? value.toISOString() : undefined;
  }
  if (Array.isArray(value)) {
    const seen = new Set<string>();
    const values = value
      .slice(0, 80)
      .map((item) => normalizeQueryValue(item))
      .filter((item) => item !== undefined && item !== null && item !== '')
      .filter((item) => {
        const key = String(item);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });
    return values.length > 0 ? values : undefined;
  }
  // Query strings should never receive accidental `[object Object]` values.
  // Nested filters must be flattened deliberately by the caller.
  if (isPlainQueryObject(value)) return undefined;
  return value;
};

export const normalizeQueryParams = (params?: string | Record<string, UnsafeBackendPayload>) => {
  if (!params) return params;
  if (typeof params === 'string') {
    const raw = params.replace(/^\?/, '').trim();
    if (!raw) return '';
    const parsed = new URLSearchParams(raw);
    const normalized: Record<string, UnsafeBackendPayload[]> = {};
    parsed.forEach((value, key) => {
      const cleanKey = normalizeTextParam(key, 96);
      const cleanValue = normalizeQueryValue(value);
      if (!cleanKey || cleanValue === undefined || cleanValue === null || cleanValue === '') return;
      normalized[cleanKey] = [...(normalized[cleanKey] || []), cleanValue];
    });
    return Object.fromEntries(Object.entries(normalized).sort(([a], [b]) => a.localeCompare(b)).map(([key, values]) => [key, values.length === 1 ? values[0] : values]));
  }
  const normalized: Record<string, UnsafeBackendPayload> = {};
  Object.entries(params).sort(([a], [b]) => a.localeCompare(b)).forEach(([key, value]) => {
    const cleanKey = normalizeTextParam(key, 96);
    if (!cleanKey) return;
    const nextValue = normalizeQueryValue(value);
    if (nextValue !== undefined && nextValue !== null && nextValue !== '') normalized[cleanKey] = nextValue;
  });
  return normalized;
};

export const toQueryString = (params?: string | Record<string, UnsafeBackendPayload>) => {
  const normalizedParams = normalizeQueryParams(params);
  if (!normalizedParams) return '';
  if (typeof normalizedParams === 'string') return normalizedParams;
  const p = new URLSearchParams();
  Object.entries(normalizedParams).forEach(([k, v]) => {
    if (v === undefined || v === null || v === '') return;
    const appendValue = (value: UnsafeBackendPayload) => {
      const normalized = normalizeQueryValue(value);
      if (normalized === undefined || normalized === null || normalized === '') return;
      p.append(k, String(normalized));
    };
    if (Array.isArray(v)) {
      v.forEach(appendValue);
      return;
    }
    appendValue(v);
  });
  return p.toString();
};

const qs = (params?: string | Record<string, UnsafeBackendPayload>) => {
  const query = toQueryString(params);
  return query ? `?${query}` : '';
};

const clampLimit = clampNumberParam;
const clampDays = (value: unknown, min = 1, max = 365) => clampLimit(value, min, max, 30);
const cleanTextParam = normalizeTextParam;

const dateQs = (date?: unknown) => {
  const cleanDate = cleanTextParam(date);
  return qs(cleanDate ? { date: cleanDate } : undefined);
};

const sanitizeDaysParam = (params?: Record<string, UnsafeBackendPayload>) => {
  if (!params) return params;
  return {
    ...params,
    days: params.days !== undefined && params.days !== null ? clampDays(params.days) : undefined,
    limit: params.limit !== undefined && params.limit !== null ? clampLimit(params.limit, 1, 1000) : undefined,
  };
};


export const api = {
  auth: {
    login: (credentials: { username: string; password: string }) =>
      apiFetch('/api/auth/login', { method: 'POST', body: credentials }),
    logout: (options?: ApiFetchOptions) => apiFetch('/api/auth/logout', { ...options, method: 'POST' }),
    me: (options?: ApiFetchOptions) => apiFetch('/api/auth/me', options),
    changePassword: (body: { current_password: string; new_password: string }, options?: ApiFetchOptions) =>
      apiFetch('/api/auth/change-password', { ...options, method: 'POST', body }),
  },

  board: {
    // Nationaal bord: alle actieve treinen in het netwerk
    national: (params?: { limit?: number; sort_by?: string; train_type?: string; active_only?: boolean }, options?: ApiFetchOptions) =>
      apiFetch(`/api/board/national${qs(params ? { ...params, limit: params.limit !== undefined && params.limit !== null ? clampLimit(params.limit, 1, 500, 100) : undefined } : undefined)}`, options),
    // Stationsspecifiek vertrekbord
    station: (station: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/liveboard${qs({ station: cleanTextParam(station) })}`, options),
    allVehicles: (limit = 1000, options?: ApiFetchOptions) => apiFetch(`/api/map/live?limit=${clampLimit(limit)}`, options),
  },

  stations: {
    list: (options?: ApiFetchOptions) => apiFetch('/api/stations-list', options),
    search: (q: string, options?: ApiFetchOptions) => apiFetch(`/api/station-search${qs({ q: cleanTextParam(q) })}`, options),
    page: (station: string, tab = 'overview', options?: ApiFetchOptions) =>
      apiFetch(`/api/station-page${qs({ station: cleanTextParam(station), tab })}`, options),
    info: (station: string, options?: ApiFetchOptions) => apiFetch(`/api/station-info${qs({ station: cleanTextParam(station) })}`, options),
  },

  vehicle: {
    // Unified endpoint: live + stops + composition + insights in één call
    detail: (serviceId: string, date?: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/train/${encodeURIComponent(cleanTextParam(serviceId))}${dateQs(date)}`, options),
    // Backwards compat aliases
    page: (id: string, date?: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/train/${encodeURIComponent(cleanTextParam(id))}${dateQs(date)}`, options),
    details: (serviceId: string, date?: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/train/${encodeURIComponent(cleanTextParam(serviceId))}${dateQs(date)}`, options),
    route: (serviceId: string, date?: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/train/${encodeURIComponent(cleanTextParam(serviceId))}/route${dateQs(date)}`, options),
    insights: (serviceId: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/train-insights/${encodeURIComponent(cleanTextParam(serviceId))}`, options),
    intelligence: (serviceId: string, days = 60, options?: ApiFetchOptions) =>
      apiFetch(`/api/train-intelligence-deep${qs({ service_id: cleanTextParam(serviceId), days: clampDays(days) })}`, options),
    composition: (trainId: string, date?: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/composition/${encodeURIComponent(cleanTextParam(trainId))}/detail${dateQs(date)}`, options),
    compositionHistory: (trainId: string, days = 90, options?: ApiFetchOptions) =>
      apiFetch(`/api/composition/${encodeURIComponent(cleanTextParam(trainId))}/history${qs({ days: clampDays(days) })}`, options),
    stopsHistory: (serviceId: string, date?: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/train/${encodeURIComponent(cleanTextParam(serviceId))}/stops${dateQs(date)}`, options),
  },

  network: {
    live: (limit = 1000, options?: ApiFetchOptions) => apiFetch(`/api/map/live?limit=${clampLimit(limit)}`, options),
    stats: (days = 30, options?: ApiFetchOptions) => apiFetch(`/api/network-stats${qs({ days: clampDays(days) })}`, options),
    delayHeatmap: (days = 30, options?: ApiFetchOptions) => apiFetch(`/api/network-stats/delay-heatmap${qs({ days: clampDays(days) })}`, options),
    disturbances: (live = true, options?: ApiFetchOptions) => apiFetch(`/api/disturbances${qs({ live })}`, options),
    vehicleAlerts: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch(`/api/vehicle-alerts${qs(params)}`, options),
    border: (options?: ApiFetchOptions) => apiFetch('/api/belgium-border', options),
    compositionStats: (days = 30, options?: ApiFetchOptions) => apiFetch(`/api/composition-stats${qs({ days: clampDays(days) })}`, options),
  },

  realtime: {
    status: (options?: ApiFetchOptions) => apiFetch('/api/realtime/status', options),
    health: (options?: ApiFetchOptions) => apiFetch('/api/realtime/health', options),
    capabilities: (options?: ApiFetchOptions) => apiFetch('/api/realtime/capabilities', options),
    intelligence: (options?: ApiFetchOptions) => apiFetch('/api/realtime/intelligence', options),
    alerts: (options?: ApiFetchOptions) => apiFetch('/api/realtime/alerts', options),
    diagnostics: (options?: ApiFetchOptions) => apiFetch('/api/realtime/diagnostics', options),
    observability: (options?: ApiFetchOptions) => apiFetchRaw('/api/realtime/observability', options),
    observabilityData: (options?: ApiFetchOptions) => apiFetch('/api/realtime/observability', options),
    persistedSnapshots: (limit = 20, options?: ApiFetchOptions) =>
      apiFetch(`/api/realtime/snapshots/persisted${qs({ limit: clampLimit(limit, 1, 100) })}`, options),
    persistedSnapshotIndex: (limit = 20, options?: ApiFetchOptions) =>
      apiFetch(`/api/realtime/snapshots/persisted/index${qs({ limit: clampLimit(limit, 1, 100) })}`, options),
    persistedSnapshotLatest: (options?: ApiFetchOptions) => apiFetch('/api/realtime/snapshots/persisted/latest', options),
    persistedSnapshotById: (snapshotId: number | string, options?: ApiFetchOptions) =>
      apiFetch(`/api/realtime/snapshots/persisted/${encodeURIComponent(cleanTextParam(snapshotId))}`, options),
    replayPersistedSnapshot: (snapshotId: number | string, options?: ApiFetchOptions) =>
      apiFetch(`/api/realtime/snapshots/persisted/${encodeURIComponent(cleanTextParam(snapshotId))}/replay`, options),
    snapshotMaintenance: (params?: { max_age_days?: number; max_records?: number }, options?: ApiFetchOptions) =>
      apiFetch(`/api/realtime/snapshots/maintenance${qs(params ? {
        max_age_days: params.max_age_days !== undefined && params.max_age_days !== null ? clampDays(params.max_age_days, 1, 3650) : undefined,
        max_records: params.max_records !== undefined && params.max_records !== null ? clampLimit(params.max_records, 1, 10000, 5000) : undefined,
      } : undefined)}`, { ...options, method: 'POST' }),
    cleanupStale: (options?: ApiFetchOptions) => apiFetch('/api/realtime/cleanup-stale', { ...options, method: 'POST' }),
    trainContext: (trainId: string, eventLimit = 20, options?: ApiFetchOptions) =>
      apiFetch(`/api/realtime/train/${encodeURIComponent(cleanTextParam(trainId))}${qs({ event_limit: clampLimit(eventLimit, 1, 100) })}`, options),
    stationRuntime: (station: string, limit = 50, options?: ApiFetchOptions) =>
      apiFetch(`/api/station-runtime${qs({ station: cleanTextParam(station), limit: clampLimit(limit, 1, 200) })}`, options),
  },

  planner: {
    search: (params: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/connections${qs(normalizeQueryParams(params))}`, options),
    advanced: (params: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/planner/advanced${qs(normalizeQueryParams(params))}`, options),
    recent: (options?: ApiFetchOptions) => apiFetch('/api/planner/recent', options),
    saveRecent: (body: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch('/api/planner/recent', { ...options, method: 'POST', body }),
  },

  history: {
    list: (params: string | Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch(`/api/history${qs(params)}`, options),
    stats: (options?: ApiFetchOptions) => apiFetch('/api/history/stats', options),
    stops: (tripId: string | number, options?: ApiFetchOptions) => apiFetch(`/api/trip-stops/${encodeURIComponent(cleanTextParam(tripId))}`, options),
    export: (params?: Record<string, UnsafeBackendPayload>) => buildApiUrl(`/api/history/export${qs(params)}`),
    exportXlsx: (params?: Record<string, UnsafeBackendPayload>) => buildApiUrl(`/api/history/export/xlsx${qs(params)}`),
    rapport: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/rapport${qs(sanitizeDaysParam(params))}`, options),
  },

  // Personal trips — user-specific, requires auth
  trips: {
    list: (params?: string | Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetchRaw(`/api/user/trips${qs(params)}`, options),
    detail: (tripId: number | string, options?: ApiFetchOptions) =>
      apiFetchRaw(`/api/user/trips/${encodeURIComponent(cleanTextParam(tripId))}`, options),
    add: (body: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch('/api/user/trips', { ...options, method: 'POST', body }),
    update: (tripId: number, body: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch(`/api/user/trips/${encodeURIComponent(cleanTextParam(tripId))}`, { ...options, method: 'PATCH', body }),
    delete: (tripId: number, options?: ApiFetchOptions) =>
      apiFetch(`/api/user/trips/${encodeURIComponent(cleanTextParam(tripId))}`, { ...options, method: 'DELETE' }),
    exportJson: () => buildApiUrl('/api/user/trips/export/json'),
    exportCsv: () => buildApiUrl('/api/user/trips/export/csv'),
    // Nationaal/historisch - niet user-specifiek
    history: (params?: string | Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch(`/api/history${qs(params)}`, options),
    alerts: (options?: ApiFetchOptions) => apiFetch('/api/trips/alerts', options),
  },

  // User profile, favorites, routines
  user: {
    me: (options?: ApiFetchOptions) => apiFetch('/api/auth/me', options),
    profile: (options?: ApiFetchOptions) => apiFetch('/api/user/profile', options),
    insights: (options?: ApiFetchOptions) => apiFetch('/api/user/insights', options),
    dashboard: (options?: ApiFetchOptions) => apiFetch('/api/user/personal-dashboard', options),
    favorites: (type?: string, options?: ApiFetchOptions) =>
      apiFetchRaw(`/api/user/favorites${qs(type ? { type: cleanTextParam(type) } : undefined)}`, options),
    addFavorite: (body: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch('/api/user/favorites', { ...options, method: 'POST', body }),
    deleteFavorite: (type: string, value: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/user/favorites${qs({ type: cleanTextParam(type), value: cleanTextParam(value) })}`,
        { ...options, method: 'DELETE' }),
    notifications: (options?: ApiFetchOptions) => apiFetch('/api/user/notifications', options),
    routines: (options?: ApiFetchOptions) => apiFetch('/api/user/routines', options),
    searchHistory: (limit = 20, options?: ApiFetchOptions) => apiFetch(`/api/user/history${qs({ limit: clampLimit(limit, 1, 100) })}`, options),
    addSearchHistory: (body: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch('/api/user/history', { ...options, method: 'POST', body }),
    recentSearches: (options?: ApiFetchOptions) => apiFetch('/api/user/recent-searches', options),
    stats: (options?: ApiFetchOptions) => apiFetch('/api/user/stats', options),
  },

  reports: {
    capabilities: (options?: ApiFetchOptions) => apiFetch('/api/reports/capabilities', options),
    dashboard: (days = 30, options?: ApiFetchOptions) => apiFetch(`/api/reports/dashboard${qs({ days: clampDays(days) })}`, options),
    analytics: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch(`/api/analytics${qs(sanitizeDaysParam(params))}`, options),
    rapport: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/rapport${qs(sanitizeDaysParam(params))}`, options),
    typed: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) =>
      apiFetch(`/api/rapport/typed${qs(sanitizeDaysParam(params))}`, options),
    network: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/reports/network${qs(sanitizeDaysParam(params))}`, options),
    station: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/reports/station${qs(sanitizeDaysParam(params))}`, options),
    route: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/reports/route${qs(sanitizeDaysParam(params))}`, options),
    personal: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/reports/personal${qs(sanitizeDaysParam(params))}`, options),
    delays: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/reports/delays${qs(sanitizeDaysParam(params))}`, options),
    trainTypes: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions) => apiFetch(`/api/reports/train-types${qs(sanitizeDaysParam(params))}`, options),
  },

  admin: {
    systemStatus: (options?: ApiFetchOptions) => apiFetch('/api/system/status', options),
    cacheStats: (options?: ApiFetchOptions) => apiFetch('/api/cache/stats', options),
    cacheInvalidate: (prefix = '', options?: ApiFetchOptions) =>
      apiFetch('/api/cache/invalidate', { ...options, method: 'POST', body: { prefix } }),
    logsStats: (options?: ApiFetchOptions) => apiFetch('/api/logs/stats', options),
    logs: (level = 'INFO', limit = 200, options?: ApiFetchOptions) => apiFetch(`/api/logs${qs({ level, limit: clampLimit(limit, 1, 1000) })}`, options),
    logsDownloadUrl: () => buildApiUrl('/api/logs/download'),
    maintenance: (force = false, options?: ApiFetchOptions) =>
      apiFetch('/api/admin/maintenance', { ...options, method: 'POST', body: { force } }),
    computeStats: (date?: string, options?: ApiFetchOptions) =>
      apiFetch('/api/admin/compute-stats', { ...options, method: 'POST', body: { date } }),
    users: (options?: ApiFetchOptions) => apiFetch('/api/admin/users', options),
    createUser: (body: { username: string; password: string; role: 'user' | 'admin'; display_name?: string }, options?: ApiFetchOptions) =>
      apiFetch('/api/admin/users', { ...options, method: 'POST', body }),
    updateUser: (userId: number, body: { role?: 'user' | 'admin'; is_active?: boolean; display_name?: string }, options?: ApiFetchOptions) =>
      apiFetch(`/api/admin/users/${encodeURIComponent(String(userId))}`, { ...options, method: 'PATCH', body }),
    deleteUser: (userId: number, options?: ApiFetchOptions) =>
      apiFetch(`/api/admin/users/${encodeURIComponent(String(userId))}`, { ...options, method: 'DELETE' }),
    resetUserPassword: (userId: number, password: string, options?: ApiFetchOptions) =>
      apiFetch(`/api/admin/users/${encodeURIComponent(String(userId))}/reset-password`, { ...options, method: 'POST', body: { password } }),
    sessions: (options?: ApiFetchOptions) => apiFetch('/api/admin/sessions', options),
    cleanupSessions: (options?: ApiFetchOptions) => apiFetch('/api/admin/sessions/cleanup', { ...options, method: 'POST' }),
    loginLog: (options?: ApiFetchOptions) => apiFetch('/api/admin/login-log', options),
    healthMetrics: (options?: ApiFetchOptions) => apiFetch('/api/health/metrics', options),
  },

  gtfs: {
    datahub: (options?: ApiFetchOptions) => apiFetchRaw('/api/datahub/status', options),
    status: (options?: ApiFetchOptions) => apiFetch('/api/gtfs/status', options),
    refresh: (force = false, options?: ApiFetchOptions) =>
      apiFetch('/api/gtfs/refresh', { ...options, method: 'POST', body: { force } }),
    stationCoords: (options?: ApiFetchOptions) => apiFetch('/api/gtfs/station-coords', options),
    scheduleUrl: (num: string) => buildApiUrl(`/api/gtfs/schedule/${encodeURIComponent(cleanTextParam(num))}`),
    schedule: (num: string, options?: ApiFetchOptions) => apiFetch(`/api/gtfs/schedule/${encodeURIComponent(cleanTextParam(num))}`, options),
  },
};

export default api;
