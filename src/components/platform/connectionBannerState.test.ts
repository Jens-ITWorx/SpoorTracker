import { describe, expect, it } from 'vitest';
import { connectionBannerKind, STALE_AFTER_MS } from './connectionBannerState';

const now = 1_000_000;

describe('connectionBannerKind', () => {
  it('meldt offline zodra de browser offline is', () => {
    expect(connectionBannerKind({ online: false, status: 'open', lastUpdate: now, now })).toBe('offline');
  });

  it('meldt niets zonder actieve realtime-consument of bij een gezonde feed', () => {
    for (const status of ['idle', 'closed', 'open', 'polling', 'connecting'] as const) {
      expect(connectionBannerKind({ online: true, status, lastUpdate: null, now })).toBeNull();
    }
  });

  it('wacht met "verouderd" tot de laatste update lang genoeg geleden is', () => {
    expect(connectionBannerKind({ online: true, status: 'stale', lastUpdate: now - 5_000, now })).toBeNull();
    expect(connectionBannerKind({ online: true, status: 'stale', lastUpdate: now - STALE_AFTER_MS, now })).toBe('stale');
    expect(connectionBannerKind({ online: true, status: 'error', lastUpdate: null, now })).toBe('stale');
  });
});
