import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, normalizeTextParam, clampNumberParam, normalizeQueryParams } from './client'
import { keepPreviousData } from '@tanstack/react-query';
import { apiFetch } from './fetch';

const POLL_30S  = 30_000;
const POLL_60S  = 60_000;
const POLL_5S   = 5_000;
const STALE_1H  = 3_600_000;
const STALE_5M  = 300_000;

const clampQueryNumber = (value: unknown, min: number, max: number, fallback = max) => clampNumberParam(value, min, max, fallback);
const normalizeQueryText = (value: unknown) => normalizeTextParam(value);

// ── Board & Network ─────────────────────────────────────────────────────────

export function useNationalBoard(params?: { limit?: number; sort_by?: string; train_type?: string; active_only?: boolean }) {
  const safeParams = params ? {
    limit: params.limit !== undefined && params.limit !== null ? clampQueryNumber(params.limit, 1, 500, 100) : undefined,
    sort_by: normalizeQueryText(params.sort_by),
    train_type: normalizeQueryText(params.train_type),
    active_only: params.active_only,
  } : params;
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['board', 'national', safeParams],
    queryFn: ({ signal }) => api.board.national(safeParams, { signal }),
    refetchInterval: POLL_30S,
    placeholderData: keepPreviousData,
  });
}

export function useAllVehicles(limit = 1000) {
  const safeLimit = clampQueryNumber(limit, 1, 1000);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['board', 'all-vehicles', safeLimit],
    queryFn: ({ signal }) => api.board.allVehicles(safeLimit, { signal }),
    refetchInterval: POLL_30S,
    placeholderData: keepPreviousData,
  });
}

export function useStationBoard(station: string) {
  const normalizedStation = normalizeQueryText(station);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['board', 'station', normalizedStation],
    queryFn: ({ signal }) => api.board.station(normalizedStation, { signal }),
    enabled: normalizedStation.length > 0,
    refetchInterval: POLL_30S,
    placeholderData: keepPreviousData,
  });
}

export function useNetworkMap(limit = 1000, options?: { enabled?: boolean; intervalMs?: number }) {
  const safeLimit = clampQueryNumber(limit, 1, 1000);
  const intervalMs = clampQueryNumber(options?.intervalMs ?? (safeLimit >= 1000 ? POLL_5S : 15_000), 5_000, 120_000, 15_000);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['network', 'live', safeLimit],
    queryFn: ({ signal }) => api.network.live(safeLimit, { signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: (query) => query.state.error ? POLL_30S : intervalMs,
    refetchIntervalInBackground: false,
    staleTime: Math.min(10_000, Math.max(4_000, intervalMs - 1_000)),
    placeholderData: keepPreviousData,
  });
}

export function useRealtimeStatus(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'status'],
    queryFn: ({ signal }) => api.realtime.status({ signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_30S,
  });
}

export function useRealtimeHealth(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'health'],
    queryFn: ({ signal }) => api.realtime.health({ signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_30S,
  });
}

export function useRealtimeIntelligence(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'intelligence'],
    queryFn: ({ signal }) => api.realtime.intelligence({ signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_30S,
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
}

export function useRealtimeAlerts(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'alerts'],
    queryFn: ({ signal }) => api.realtime.alerts({ signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_30S,
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
}

export function useRealtimeDiagnostics(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'diagnostics'],
    queryFn: ({ signal }) => api.realtime.diagnostics({ signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_30S,
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
}

export function useRealtimeObservability(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'observability'],
    queryFn: ({ signal }) => api.realtime.observability({ signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_30S,
    staleTime: 10_000,
    placeholderData: keepPreviousData,
  });
}

export function useRealtimePersistedSnapshots(limit = 20, options?: QueryEnableOptions) {
  const safeLimit = clampQueryNumber(limit, 1, 100, 20);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'persisted-snapshots', safeLimit],
    queryFn: ({ signal }) => api.realtime.persistedSnapshotIndex(safeLimit, { signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_30S,
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
}

export function useRealtimeLatestPersistedSnapshot(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'persisted-snapshot-latest'],
    queryFn: ({ signal }) => api.realtime.persistedSnapshotLatest({ signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_30S,
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
}

export function useRealtimePersistedSnapshot(snapshotId?: number | string) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'persisted-snapshot', snapshotId],
    queryFn: ({ signal }) => api.realtime.persistedSnapshotById(snapshotId as number | string, { signal }),
    enabled: snapshotId !== undefined && snapshotId !== null && snapshotId !== '',
    staleTime: STALE_5M,
  });
}

export function useReplayPersistedRealtimeSnapshot(snapshotId?: number | string) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'persisted-snapshot-replay', snapshotId],
    queryFn: ({ signal }) => api.realtime.replayPersistedSnapshot(snapshotId as number | string, { signal }),
    enabled: snapshotId !== undefined && snapshotId !== null && snapshotId !== '',
    staleTime: STALE_5M,
  });
}

export function useRunRealtimeSnapshotMaintenance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params?: { max_age_days?: number; max_records?: number }) =>
      api.realtime.snapshotMaintenance(params),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['realtime'] });
    },
  });
}

export function useRunRealtimeCleanupStale() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.realtime.cleanupStale(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['realtime'] });
      qc.invalidateQueries({ queryKey: ['network', 'live'] });
    },
  });
}

export function useRealtimeTrainContext(trainId: string) {
  const normalizedTrainId = normalizeQueryText(trainId);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'train-context', normalizedTrainId],
    queryFn: ({ signal }) => api.realtime.trainContext(normalizedTrainId, 20, { signal }),
    enabled: normalizedTrainId.length > 0,
    refetchInterval: POLL_30S,
  });
}

export function useStationRuntime(station: string, limit = 50) {
  const normalizedStation = normalizeQueryText(station);
  const safeLimit = clampQueryNumber(limit, 1, 200, 50);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['realtime', 'station-runtime', normalizedStation, safeLimit],
    queryFn: ({ signal }) => api.realtime.stationRuntime(normalizedStation, safeLimit, { signal }),
    enabled: normalizedStation.length > 0,
    refetchInterval: POLL_30S,
  });
}

export function useNetworkStats(days = 30, options?: QueryEnableOptions) {
  const safeDays = clampQueryNumber(days, 1, 365, 30);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['network', 'stats', safeDays],
    queryFn: ({ signal }) => api.network.stats(safeDays, { signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_60S,
  });
}

export function useDisturbances(options?: QueryEnableOptions & { live?: boolean }) {
  const live = options?.live ?? true;
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['disturbances', live],
    queryFn: ({ signal }) => api.network.disturbances(live, { signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_60S,
    refetchIntervalInBackground: false,
    staleTime: 15_000,
  });
}

export function useDelayHeatmap(days = 30, options?: QueryEnableOptions) {
  const safeDays = clampQueryNumber(days, 1, 365, 30);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['network', 'delay-heatmap', safeDays],
    queryFn: ({ signal }) => api.network.delayHeatmap(safeDays, { signal }),
    enabled: options?.enabled ?? true,
    staleTime: 1_800_000,
  });
}

// ── Stations ────────────────────────────────────────────────────────────────

export function useStations() {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['stations', 'list'],
    queryFn: ({ signal }) => api.stations.list({ signal }),
    staleTime: STALE_1H,
    placeholderData: keepPreviousData,
  });
}

export function useStationSearch(query: string) {
  const normalized = normalizeQueryText(query);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['stations', 'search', normalized],
    queryFn: ({ signal }) => api.stations.search(normalized, { signal }),
    enabled: normalized.length >= 2,
    staleTime: STALE_5M,
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
  });
}

export function useStationPage(station: string, tab: 'board' | 'info' | 'overview' = 'overview') {
  const normalizedStation = normalizeQueryText(station);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['station', 'page', normalizedStation, tab],
    queryFn: ({ signal }) => api.stations.page(normalizedStation, tab, { signal, timeoutMs: 45_000, maxAttempts: 1 }),
    enabled: normalizedStation.length > 0,
    refetchInterval: POLL_60S,
    retry: false,
  });
}

/** Trends per station uit /api/analytics (perronwissels per dag, bezetting per uur). */
export function useStationTrend(view: 'platform_trend' | 'occupancy_by_hour', station: string, days = 30) {
  const normalizedStation = normalizeQueryText(station);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['station', 'trend', view, normalizedStation, days],
    queryFn: ({ signal }) => api.reports.analytics({ view, station: normalizedStation, days }, { signal }),
    enabled: normalizedStation.length > 0,
    staleTime: STALE_1H,
    retry: false,
  });
}

export function useStationInfo(station: string) {
  const normalizedStation = normalizeQueryText(station);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['station', 'info', normalizedStation],
    queryFn: ({ signal }) => api.stations.info(normalizedStation, { signal }),
    enabled: normalizedStation.length > 0,
    staleTime: STALE_1H,
    placeholderData: keepPreviousData,
  });
}

// ── Trains / Vehicles ────────────────────────────────────────────────────────

export function useVehiclePage(id: string) {
  const normalizedId = normalizeQueryText(id);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['vehicle', 'detail', normalizedId],
    queryFn: ({ signal }) => api.vehicle.detail(normalizedId, undefined, { signal, timeoutMs: 45_000, maxAttempts: 1 }),
    enabled: normalizedId.length > 0,
    refetchInterval: POLL_30S,
    staleTime: 20_000,
    retry: false,
  });
}

export function useVehicleRoute(id: string) {
  const normalizedId = normalizeQueryText(id);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['vehicle', 'route', normalizedId],
    queryFn: ({ signal }) => api.vehicle.route(normalizedId, undefined, { signal }),
    enabled: normalizedId.length > 0,
    refetchOnWindowFocus: false,
    staleTime: STALE_5M,
    gcTime: STALE_1H,
    placeholderData: keepPreviousData,
  });
}

export function useTrainDetail(serviceId: string, date?: string) {
  const normalizedServiceId = normalizeQueryText(serviceId);
  const normalizedDate = normalizeQueryText(date);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['train', 'detail', normalizedServiceId, normalizedDate],
    queryFn: ({ signal }) => api.vehicle.detail(normalizedServiceId, normalizedDate || undefined, { signal }),
    enabled: normalizedServiceId.length > 0,
    refetchInterval: POLL_30S,
  });
}

export function useTrainComposition(trainId: string, date?: string) {
  const normalizedTrainId = normalizeQueryText(trainId);
  const normalizedDate = normalizeQueryText(date);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['train', 'composition', normalizedTrainId, normalizedDate],
    queryFn: ({ signal }) => api.vehicle.composition(normalizedTrainId, normalizedDate || undefined, { signal }),
    enabled: normalizedTrainId.length > 0,
    staleTime: STALE_1H,
  });
}

export function useTrainIntelligence(serviceId: string, days = 60) {
  const normalizedServiceId = normalizeQueryText(serviceId);
  const safeDays = clampQueryNumber(days, 1, 365, 60);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['train', 'intelligence', normalizedServiceId, safeDays],
    queryFn: ({ signal }) => api.vehicle.intelligence(normalizedServiceId, safeDays, { signal }),
    enabled: normalizedServiceId.length > 0,
    staleTime: STALE_5M,
  });
}

export function useTrainStopsHistory(serviceId: string, date?: string) {
  const normalizedServiceId = normalizeQueryText(serviceId);
  const normalizedDate = normalizeQueryText(date);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['train', 'stops', normalizedServiceId, normalizedDate],
    queryFn: ({ signal }) => api.vehicle.stopsHistory(normalizedServiceId, normalizedDate || undefined, { signal }),
    enabled: normalizedServiceId.length > 0,
    staleTime: POLL_60S,
  });
}

export function useCompositionHistory(trainId: string, days = 90) {
  const normalizedTrainId = normalizeQueryText(trainId);
  const safeDays = clampQueryNumber(days, 1, 365, 90);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['train', 'composition', 'history', normalizedTrainId, safeDays],
    queryFn: ({ signal }) => api.vehicle.compositionHistory(normalizedTrainId, safeDays, { signal }),
    enabled: normalizedTrainId.length > 0,
    staleTime: STALE_1H,
  });
}

export function useCompositionStats(days = 30, options?: QueryEnableOptions) {
  const safeDays = clampQueryNumber(days, 1, 365, 30);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['composition', 'stats', safeDays],
    queryFn: ({ signal }) => api.network.compositionStats(safeDays, { signal }),
    enabled: options?.enabled ?? true,
    staleTime: 1_800_000,
  });
}

// ── History & Rapport ───────────────────────────────────────────────────────

export function useHistory(params: string | Record<string, UnsafeBackendPayload> = '') {
  const safeParams = normalizeQueryParams(typeof params === 'string' ? normalizeQueryText(params) : params);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['history', safeParams],
    queryFn: ({ signal }) => api.history.list(safeParams, { signal }),
    staleTime: POLL_30S,
    placeholderData: keepPreviousData,
  });
}

export function useHistoryStats() {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['history', 'stats'],
    queryFn: ({ signal }) => api.history.stats({ signal }),
    staleTime: STALE_5M,
  });
}

export function useRapport(params?: Record<string, UnsafeBackendPayload>) {
  const safeParams = normalizeQueryParams(params) as Record<string, UnsafeBackendPayload> | undefined;
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['rapport', safeParams],
    queryFn: ({ signal }) => api.history.rapport(safeParams, { signal }),
    staleTime: STALE_5M,
    placeholderData: keepPreviousData,
  });
}

// ── Planner ─────────────────────────────────────────────────────────────────

export function usePlannerSearch(params: Record<string, UnsafeBackendPayload>) {
  const fromStation = normalizeQueryText(params.from_station);
  const toStation = normalizeQueryText(params.to_station);
  const safeParams = normalizeQueryParams({ ...params, from_station: fromStation, to_station: toStation }) as Record<string, UnsafeBackendPayload>;
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['planner', 'search', safeParams],
    queryFn: ({ signal }) => api.planner.search(safeParams, { signal }),
    enabled: Boolean(fromStation && toStation),
    placeholderData: keepPreviousData,
  });
}

export function usePlannerRecent(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['planner', 'recent'],
    queryFn: ({ signal }) => api.planner.recent({ signal }),
    staleTime: POLL_60S,
    enabled: options?.enabled ?? true,
  });
}

// ── User / Personal ──────────────────────────────────────────────────────────

type QueryEnableOptions = { enabled?: boolean };

export function useUserTrips(params?: Record<string, UnsafeBackendPayload>, options?: QueryEnableOptions) {
  const safeParams = normalizeQueryParams(params) as Record<string, UnsafeBackendPayload> | undefined;
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['user', 'trips', safeParams],
    queryFn: ({ signal }) => api.trips.list(safeParams, { signal }),
    staleTime: POLL_60S,
    enabled: options?.enabled ?? true,
  });
}

export function useUserTrip(tripId?: number | string | null, options?: QueryEnableOptions) {
  const normalizedTripId = normalizeQueryText(tripId);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['user', 'trips', 'detail', normalizedTripId],
    queryFn: ({ signal }) => api.trips.detail(normalizedTripId, { signal }),
    staleTime: POLL_60S,
    enabled: normalizedTripId.length > 0 && (options?.enabled ?? true),
  });
}

export function useAddUserTrip() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, UnsafeBackendPayload>) => api.trips.add(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['user', 'trips'] }),
  });
}

export function useUpdateUserTrip() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ tripId, body }: { tripId: number; body: Record<string, UnsafeBackendPayload> }) =>
      api.trips.update(tripId, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['user', 'trips'] }),
  });
}

export function useDeleteUserTrip() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (tripId: number) => api.trips.delete(tripId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['user', 'trips'] }),
  });
}

export function useUserFavorites(type?: string, options?: QueryEnableOptions) {
  const normalizedType = normalizeQueryText(type);
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['user', 'favorites', normalizedType],
    queryFn: ({ signal }) => api.user.favorites(normalizedType || undefined, { signal }),
    staleTime: STALE_5M,
    enabled: options?.enabled ?? true,
  });
}


/** Live vertragingen op favoriete trajecten/treinen (belletje). Alleen voor ingelogde gebruikers. */
export function useUserNotifications(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['user', 'notifications'],
    queryFn: ({ signal }) => api.user.notifications({ signal }),
    enabled: options?.enabled ?? true,
    refetchInterval: POLL_60S,
    refetchIntervalInBackground: false,
    staleTime: 30_000,
    retry: false,
  });
}

export function useAddUserFavorite() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, UnsafeBackendPayload>) => api.user.addFavorite(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['user', 'favorites'] });
      qc.invalidateQueries({ queryKey: ['user', 'dashboard'] });
    },
  });
}

export function useDeleteUserFavorite() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ type, value }: { type: string; value: string }) => api.user.deleteFavorite(normalizeQueryText(type), normalizeQueryText(value)),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['user', 'favorites'] });
      qc.invalidateQueries({ queryKey: ['user', 'dashboard'] });
    },
  });
}

export function useUserInsights(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['user', 'insights'],
    queryFn: ({ signal }) => api.user.insights({ signal }),
    staleTime: STALE_5M,
    enabled: options?.enabled ?? true,
  });
}

export function useUserDashboard(options?: QueryEnableOptions) {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['user', 'dashboard'],
    queryFn: ({ signal }) => api.user.dashboard({ signal }),
    staleTime: STALE_5M,
    enabled: options?.enabled ?? true,
  });
}

// ── Auth & System ────────────────────────────────────────────────────────────

export function useBackendStatus() {
  const { isError, isFetching, dataUpdatedAt } = useQuery<UnsafeBackendPayload>({
    queryKey: ['backend', 'health'],
    queryFn: ({ signal }) => apiFetch('/health', { signal }),
    refetchInterval: 30_000,
    retry: 2,
    retryDelay: (attempt) => Math.min(1000 * 2 ** attempt, 5000),
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
  return {
    offline: isError && !isFetching,
    checking: isFetching && !dataUpdatedAt,
    lastSeen: dataUpdatedAt ? new Date(dataUpdatedAt) : null,
  };
}

export function useAuth() {
  return useQuery<UnsafeBackendPayload>({
    queryKey: ['auth', 'me'],
    queryFn: ({ signal }) => api.auth.me({ signal }),
    retry: false,
    staleTime: STALE_5M,
  });
}
