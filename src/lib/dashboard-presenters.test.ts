import { describe, expect, it } from 'vitest';

import {
  dashboardConnectivityPresentation,
  dashboardDisruptionKind,
  dashboardHistoryDelayMinutes,
  dashboardHistoryRoute,
} from './dashboard-presenters';

describe('dashboard presenters', () => {
  it('uses the real history destination when the origin is unavailable', () => {
    expect(dashboardHistoryRoute({ origin_name: '', dest_name: 'Namur', direction: 'Dinant' })).toEqual({
      origin: '',
      destination: 'Namur',
      completeness: 'destination-only',
    });
  });

  it('keeps complete route data intact', () => {
    expect(dashboardHistoryRoute({ origin_name: 'Leuven', dest_name: 'Oostende' })).toEqual({
      origin: 'Leuven',
      destination: 'Oostende',
      completeness: 'complete',
    });
  });

  it('normalizes history delay fields without mixing seconds and minutes', () => {
    expect(dashboardHistoryDelayMinutes({ last_delay_s: 125, current_delay: 12 })).toBe(2);
    expect(dashboardHistoryDelayMinutes({ current_delay: 4 })).toBe(4);
    expect(dashboardHistoryDelayMinutes({ peak_delay_min: 8 })).toBeNull();
    expect(dashboardHistoryDelayMinutes({})).toBeNull();
    expect(dashboardHistoryDelayMinutes({ dest_delay_min: 0, peak_delay_min: 8 })).toBe(0);
  });

  it('does not present planned works as a critical disruption', () => {
    expect(dashboardDisruptionKind({ type: 'planned', description: 'Een bus vervangt alle treinen.' })).toBe('planned');
    expect(dashboardDisruptionKind({ type: 'disturbance', description: 'Het treinverkeer is onderbroken.' })).toBe('critical');
  });

  it('does not claim the backend is live when both status requests failed', () => {
    const presentation = dashboardConnectivityPresentation(undefined, {
      realtimeError: true,
      mapError: true,
      hasMapPayload: false,
    });

    expect(presentation.tone).toBe('offline');
    expect(presentation.badgeLabel).toBe('Offline');
    expect(presentation.sources.find((source) => source.key === 'backend')?.value).toBe('Niet bereikbaar');
    expect(presentation.sources.find((source) => source.key === 'transport')?.value).toBe('Niet beschikbaar');
  });

  it('does not infer a live runtime from map data when connectivity details are absent', () => {
    const presentation = dashboardConnectivityPresentation(undefined, {
      hasMapPayload: true,
      visibleTrainCount: 12,
    });

    expect(presentation.tone).toBe('degraded');
    expect(presentation.badgeLabel).toBe('Beperkt');
    expect(presentation.sources.find((source) => source.key === 'backend')?.value).toBe('Backend bereikbaar');
    expect(presentation.sources.find((source) => source.key === 'transport')?.value).toBe('Status onbekend');
  });

  it('keeps usable cached map data explicit when realtime refresh fails', () => {
    const presentation = dashboardConnectivityPresentation(undefined, {
      realtimeError: true,
      mapError: true,
      hasMapPayload: true,
      visibleTrainCount: 12,
    });

    expect(presentation.tone).toBe('degraded');
    expect(presentation.badgeLabel).toBe('Beperkt');
    expect(presentation.sources.find((source) => source.key === 'backend')?.value).toBe('Niet bereikbaar');
    expect(presentation.sources.find((source) => source.key === 'transport')?.value).toBe('Niet beschikbaar');
    expect(presentation.sources.find((source) => source.key === 'map')?.value).toBe('Laatste kaartdata');
    expect(presentation.sources.find((source) => source.key === 'upstream')?.value).toBe('Niet gemeten');
  });

  it('uses the layered backend labels for degraded upstream data', () => {
    const presentation = dashboardConnectivityPresentation({
      data: {
        connectivity: {
          status: 'degraded',
          backend: { label: 'Backend bereikbaar' },
          transport: { label: 'Polling fallback beschikbaar' },
          data: { label: 'Runtime data is verouderd' },
          upstream: { label: 'iRail/poller vertraagd' },
        },
      },
    }, { hasMapPayload: true });

    expect(presentation.tone).toBe('degraded');
    expect(presentation.sources.find((source) => source.key === 'upstream')).toMatchObject({
      value: 'Vertraagd',
      detail: 'iRail/poller vertraagd',
    });
  });

  it('treats a runtime error reported by a reachable backend as degraded, not offline', () => {
    const presentation = dashboardConnectivityPresentation({
      data: {
        connectivity: {
          status: 'error',
          backend: { status: 'online', label: 'Backend bereikbaar' },
          transport: { status: 'idle', label: 'Stand-by' },
          data: { status: 'error', label: 'Runtime niet beschikbaar' },
          upstream: { status: 'unavailable', label: 'iRail niet beschikbaar' },
        },
      },
    }, { hasMapPayload: true });

    expect(presentation.tone).toBe('degraded');
    expect(presentation.badgeLabel).toBe('Beperkt');
    expect(presentation.sources.find((source) => source.key === 'backend')?.value).toBe('Bereikbaar');
  });
});
