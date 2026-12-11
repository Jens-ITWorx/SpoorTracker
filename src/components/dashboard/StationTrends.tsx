import { useMemo } from 'react';
import { useStationTrend } from '@/api/hooks';
import { tr } from '@/lib/phrases';
import { busiestHour, platformTrendSummary, toOccupancyHours, toPlatformTrend } from './stationTrendData';

const hh = (hour: number) => String(hour).padStart(2, '0');

/**
 * Perronwissels per dag en bezetting per uur voor één station (laatste 30 dagen).
 * Lichte CSS-staafjes i.p.v. recharts, zodat het stationsblad geen chart-chunk laadt.
 */
export default function StationTrends({ station }: { station: string }) {
  const platformQuery = useStationTrend('platform_trend', station);
  const occupancyQuery = useStationTrend('occupancy_by_hour', station);

  const platformRows = useMemo(() => toPlatformTrend(platformQuery.data?.data), [platformQuery.data]);
  const occupancyRows = useMemo(() => toOccupancyHours(occupancyQuery.data?.data), [occupancyQuery.data]);
  const platformSummary = platformTrendSummary(platformRows);
  const busiest = busiestHour(occupancyRows);
  const maxChanges = Math.max(1, ...platformRows.map((r) => r.changes));

  if (platformQuery.isLoading || occupancyQuery.isLoading) {
    return <p className="text-xs text-slate-500">{tr('Trends laden…')}</p>;
  }
  if (!platformRows.length && !occupancyRows.length) return null;

  return (
    <section aria-labelledby="station-trends-title" className="space-y-3">
      <p id="station-trends-title" className="text-[10px] font-bold uppercase tracking-widest text-slate-400">
        {tr('Trends (30 dagen)')}
      </p>

      {platformRows.length > 0 && (
        <div className="rounded-xl bg-slate-50 p-4 dark:bg-slate-800">
          <p className="text-xs font-black text-slate-700 dark:text-slate-200">{tr('Perronwissels per dag')}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {tr('Gemiddeld')} {platformSummary.avgPerDay} {tr('per dag')}
            {platformSummary.peak && <> · {tr('piek')} {platformSummary.peak.changes} ({platformSummary.peak.date})</>}
          </p>
          <div className="mt-3 flex h-16 items-end gap-px" role="img"
            aria-label={`${tr('Perronwissels per dag')}: ${tr('Gemiddeld')} ${platformSummary.avgPerDay} ${tr('per dag')}`}>
            {platformRows.map((r) => (
              <div key={r.date} title={`${r.date}: ${r.changes}`} className="flex-1 rounded-t-sm"
                style={{ height: `${Math.max(4, (r.changes / maxChanges) * 100)}%`, background: 'var(--map-delayed, hsl(38 92% 50%))' }} />
            ))}
          </div>
        </div>
      )}

      {occupancyRows.length > 0 && (
        <div className="rounded-xl bg-slate-50 p-4 dark:bg-slate-800">
          <p className="text-xs font-black text-slate-700 dark:text-slate-200">{tr('Bezetting per uur')}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {busiest
              ? <>{tr('Drukst rond')} {hh(busiest.hour)}:00 ({busiest.highPct}% {tr('druk')})</>
              : tr('Nog te weinig waarnemingen per uur.')}
          </p>
          <div className="mt-3 flex h-16 items-end gap-0.5" role="img"
            aria-label={busiest ? `${tr('Bezetting per uur')}: ${tr('Drukst rond')} ${hh(busiest.hour)}:00` : tr('Bezetting per uur')}>
            {occupancyRows.map((r) => (
              <div key={r.hour} className="flex h-full flex-1 flex-col-reverse overflow-hidden rounded-sm"
                title={`${hh(r.hour)}:00 · ${tr('rustig')} ${r.low} · ${tr('matig')} ${r.medium} · ${tr('druk')} ${r.high}`}>
                <div style={{ height: `${(r.low / r.total) * 100}%`, background: 'var(--map-on-time, hsl(160 84% 39%))' }} />
                <div style={{ height: `${(r.medium / r.total) * 100}%`, background: 'var(--map-delayed, hsl(38 92% 50%))' }} />
                <div style={{ height: `${(r.high / r.total) * 100}%`, background: 'var(--map-severe, hsl(0 84% 60%))' }} />
              </div>
            ))}
          </div>
          <div className="mt-1 flex justify-between text-[9px] font-bold text-slate-400" aria-hidden="true">
            <span>{hh(occupancyRows[0].hour)}u</span>
            <span>{hh(occupancyRows[occupancyRows.length - 1].hour)}u</span>
          </div>
        </div>
      )}
    </section>
  );
}
