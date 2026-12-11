import { describe, expect, it } from 'vitest';
import { busiestHour, platformTrendSummary, toOccupancyHours, toPlatformTrend } from './stationTrendData';

describe('stationTrendData', () => {
  it('normaliseert en sorteert perronwissels per dag', () => {
    const rows = toPlatformTrend([{ date: '2026-11-02', changes: 4 }, { date: '2026-11-01', changes: '6' }, { changes: 3 }]);
    expect(rows).toEqual([{ date: '2026-11-01', changes: 6 }, { date: '2026-11-02', changes: 4 }]);
    expect(platformTrendSummary(rows)).toEqual({ avgPerDay: 5, peak: { date: '2026-11-01', changes: 6 } });
  });

  it('negeert bezettingsrijen zonder geldig uur (oude NULL-bug)', () => {
    const rows = toOccupancyHours([
      { hour: null, low: 10, medium: 1, high: 1, total: 12 },
      { hour: 8, low: 2, medium: 2, high: 6, total: 10 },
      { hour: 7, low: 8, medium: 1, high: 1, total: 10 },
    ]);
    expect(rows.map((r) => r.hour)).toEqual([7, 8]);
    expect(busiestHour(rows)).toEqual({ hour: 8, highPct: 60 });
  });

  it('meldt geen drukste uur bij te weinig waarnemingen', () => {
    expect(busiestHour(toOccupancyHours([{ hour: 9, low: 0, medium: 0, high: 2, total: 2 }]))).toBeNull();
  });
});
