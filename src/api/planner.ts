import { api } from './client';

export async function searchPlannerConnections(
  from: string,
  to: string,
  sortBy = 'reliable',
  options?: { date?: string; time?: string; mode?: 'depart' | 'arrive'; maxTransfers?: number; onlyDirect?: boolean; signal?: AbortSignal },
) {
  return api.planner.search({
    from_station: from,
    to_station:   to,
    sort_by:      sortBy,
    date:         options?.date,
    time:         options?.time,
    travel_mode:  options?.mode,
    max_transfers: options?.onlyDirect ? 0 : options?.maxTransfers,
    only_direct:  options?.onlyDirect,
  }, {
    signal: options?.signal,
    // A cold iRail search and live connection scoring can exceed the default 15 seconds.
    timeoutMs: 45_000,
    maxAttempts: 1,
  });
}

export async function searchPlannerAdvanced(from: string, to: string, params?: Record<string, UnsafeBackendPayload>, options?: { signal?: AbortSignal }) {
  return api.planner.advanced({
    from_station: from,
    to_station:   to,
    ...params,
  }, { signal: options?.signal });
}
