/** Pure helpers voor de stationstrends (los van React, zodat ze testbaar zijn). */
export type PlatformTrendRow = { date: string; changes: number };
export type OccupancyHourRow = { hour: number; low: number; medium: number; high: number; total: number };

export function toPlatformTrend(rows: unknown): PlatformTrendRow[] {
  if (!Array.isArray(rows)) return [];
  return rows
    .map((r) => ({ date: String((r as { date?: unknown })?.date ?? ''), changes: Number((r as { changes?: unknown })?.changes) || 0 }))
    .filter((r) => r.date)
    .sort((a, b) => a.date.localeCompare(b.date));
}

export function toOccupancyHours(rows: unknown): OccupancyHourRow[] {
  if (!Array.isArray(rows)) return [];
  return rows
    .map((r) => {
      const row = (r ?? {}) as Record<string, unknown>;
      return {
        hour: row.hour == null ? NaN : Number(row.hour),
        low: Number(row.low) || 0,
        medium: Number(row.medium) || 0,
        high: Number(row.high) || 0,
        total: Number(row.total) || 0,
      };
    })
    .filter((r) => Number.isInteger(r.hour) && r.hour >= 0 && r.hour <= 23 && r.total > 0)
    .sort((a, b) => a.hour - b.hour);
}

export function platformTrendSummary(rows: PlatformTrendRow[]): { avgPerDay: number; peak: PlatformTrendRow | null } {
  if (!rows.length) return { avgPerDay: 0, peak: null };
  const total = rows.reduce((sum, r) => sum + r.changes, 0);
  const peak = rows.reduce((best, r) => (r.changes > best.changes ? r : best), rows[0]);
  return { avgPerDay: Math.round((total / rows.length) * 10) / 10, peak };
}

/** Uur met het hoogste aandeel "druk" (minstens 5 waarnemingen om ruis te vermijden). */
export function busiestHour(rows: OccupancyHourRow[]): { hour: number; highPct: number } | null {
  const candidates = rows.filter((r) => r.total >= 5);
  if (!candidates.length) return null;
  const best = candidates.reduce((a, b) => (b.high / b.total > a.high / a.total ? b : a));
  return { hour: best.hour, highPct: Math.round((best.high / best.total) * 100) };
}
