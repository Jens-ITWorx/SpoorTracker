"use client";

import { useLocation } from "react-router-dom";
import React, { useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Search, Loader2, ChevronLeft, ChevronRight, TrendingUp, Clock, History as HistoryIcon, AlertTriangle, CalendarDays, Download, SlidersHorizontal, Route, MapPin, Activity, Gauge, TimerReset, Flag, Eye, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { belgianDateTimeToEpochMs, formatBelgianDateInput, formatBelgianTimeFromEpoch, formatBelgianTimeFromIso } from '@/lib/time';
import { useHistory } from '@/api/hooks';
import { api } from '@/api/client';
import { normalizeDelayFromSource } from '@/lib/normalize';
import { tr } from "@/lib/phrases";
import { ErrorState, LoadingWorkspace } from "@/components/platform/primitives";
import { OperationalStatus } from "@/components/ui/OperationalStatus";
import { useDebouncedValue } from '@/hooks/useDebouncedValue';
import { Sheet, SheetClose, SheetContent, SheetTitle } from "@/components/ui/sheet";

const PAGE_SIZE = 40;

function todayIso(offsetDays = 0) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return formatBelgianDateInput(d);
}

function parseTripTimestamp(row: UnsafeBackendPayload): number {
  const ts = Number(row.sched_dep_ts || row.departure_ts || row.timestamp || 0);
  if (Number.isFinite(ts) && ts > 0) return ts < 10_000_000_000 ? ts * 1000 : ts;
  const date = row.trip_date || row.date || row.service_date || '';
  const time = row.departure_time || row.time || row.sched_dep || row.scheduled_departure_time || '00:00';
  return belgianDateTimeToEpochMs(date, time, 0) ?? 0;
}

function delayMinutes(value: UnsafeBackendPayload): number {
  // History table values named `delay` are report/table minutes unless an explicit *_s field is used elsewhere.
  return minutesValue(value, 'minutes');
}

function minutesValue(value: UnsafeBackendPayload, unit: 'minutes' | 'seconds' = 'minutes'): number {
  const raw = Number(value ?? 0);
  if (!Number.isFinite(raw)) return 0;
  return Math.max(0, Math.round(unit === 'seconds' ? raw / 60 : raw));
}

function signedDelayMinutes(value: UnsafeBackendPayload): number {
  const raw = Number(value ?? 0);
  if (!Number.isFinite(raw)) return 0;
  if (Math.abs(raw) >= 60) return Math.round(raw / 60);
  return Math.round(raw);
}

function firstText(...values: UnsafeBackendPayload[]): string {
  for (const value of values) {
    const text = String(value ?? '').trim();
    if (!text || ['unknown', 'onbekend', '-', 'null', 'undefined'].includes(text.toLowerCase())) continue;
    return text;
  }
  return '';
}

function formatDateTime(value: UnsafeBackendPayload): string {
  if (!value) return '';
  if (String(value).includes(':') && !String(value).includes('T')) return String(value).slice(0, 5);
  const n = Number(value);
  if (Number.isFinite(n) && n > 0) return formatBelgianTimeFromEpoch(n, '');
  return formatBelgianTimeFromIso(value, String(value).slice(0, 5));
}

function formatDurationSeconds(value: UnsafeBackendPayload): string {
  const seconds = Number(value ?? 0);
  if (!Number.isFinite(seconds) || seconds <= 0) return '-';
  const minutes = Math.round(seconds / 60);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h > 0 ? `${h}u ${String(m).padStart(2, '0')}m` : `${m}m`;
}

function routeOf(row: UnsafeBackendPayload) {
  return {
    origin: firstText(row?.origin, row?.origin_name, row?.from_station, row?.departure_station),
    destination: firstText(row?.destination, row?.dest_name, row?.to_station, row?.arrival_station, row?.direction),
  };
}


function routeCompleteness(row: UnsafeBackendPayload): 'complete' | 'partial' | 'missing' {
  const route = routeOf(row);
  if (route.origin && route.destination) return 'complete';
  if (route.origin || route.destination) return 'partial';
  return 'missing';
}

function routeMissingReason(row: UnsafeBackendPayload): string {
  const route = routeOf(row);
  if (route.origin && route.destination && route.origin === route.destination) return 'Deze bron toont een passage of keerpunt op hetzelfde station.';
  if (route.origin && route.destination) return '';
  if (route.origin) return 'Bestemming ontbreekt in deze historische rit.';
  if (route.destination) return 'Vertrekstation ontbreekt in deze historische rit.';
  return 'Traject niet beschikbaar in deze historische bron.';
}

function routeDisplay(row: UnsafeBackendPayload): string {
  const route = routeOf(row);
  if (route.origin && route.destination && route.origin === route.destination) return `Passage · ${route.origin}`;
  if (route.origin && route.destination) return `${route.origin} → ${route.destination}`;
  if (route.origin) return `Rit vanaf ${route.origin}`;
  if (route.destination) return `Rit richting ${route.destination}`;
  return 'Traject niet geregistreerd';
}


function effectiveStopDelayMinutes(row: UnsafeBackendPayload): number {
  const values = [
    row?.dep_delay_min != null ? minutesValue(row.dep_delay_min) : null,
    row?.departure_delay_min != null ? minutesValue(row.departure_delay_min) : null,
    row?.arr_delay_min != null ? minutesValue(row.arr_delay_min) : null,
    row?.arrival_delay_min != null ? minutesValue(row.arrival_delay_min) : null,
    row?.departure_delay != null ? minutesValue(row.departure_delay, 'seconds') : null,
    row?.arrival_delay != null ? minutesValue(row.arrival_delay, 'seconds') : null,
    row?.delay_seconds != null ? minutesValue(row.delay_seconds, 'seconds') : null,
    row?.delay != null || row?.delay_min != null ? delayMinutes(row.delay ?? row.delay_min) : null,
  ].filter((value): value is number => typeof value === 'number' && Number.isFinite(value));
  return Math.max(0, ...values);
}

function tripDelayMetrics(row: UnsafeBackendPayload) {
  const endDelay = row?.last_delay_s != null ? minutesValue(row.last_delay_s, 'seconds')
    : row?.delay_at_dest_s != null ? minutesValue(row.delay_at_dest_s, 'seconds')
    : row?.dest_delay_min != null ? minutesValue(row.dest_delay_min)
    : effectiveStopDelayMinutes(row);
  const peakDelay = row?.max_delay_s != null ? minutesValue(row.max_delay_s, 'seconds')
    : row?.peak_delay_s != null ? minutesValue(row.peak_delay_s, 'seconds')
    : row?.peak_delay_min != null ? minutesValue(row.peak_delay_min)
    : row?.max_delay_min != null ? minutesValue(row.max_delay_min)
    : endDelay;
  const departureDelay = row?.dep_delay_min != null ? minutesValue(row.dep_delay_min)
    : row?.delay_departure_minutes != null ? minutesValue(row.delay_departure_minutes)
    : row?.departure_delay != null ? minutesValue(row.departure_delay, 'seconds')
    : 0;
  const recovery = Math.max(0, peakDelay - endDelay);
  return { endDelay, peakDelay, departureDelay, recovery };
}

function isLiveTrip(row: UnsafeBackendPayload): boolean {
  if (row.completed === true || row.finished === true || statusOf(row) === 'canceled') return false;
  const lifecycle = String(row.lifecycle || row.trip_state || row.state || row.status || '').toLowerCase();
  if (['active', 'running', 'live'].includes(lifecycle)) return true;
  const ts = parseTripTimestamp(row);
  const now = Date.now();
  return ts > 0 && ts <= now && ts >= now - 45 * 60 * 1000;
}

function statusOf(row: UnsafeBackendPayload): 'canceled' | 'delayed' | 'ontime' {
  const canceled = row.destination_canceled ?? (row.canceled || row.cancelled || row.status === 'cancelled');
  if (canceled) return 'canceled';
  return tripDelayMetrics(row).endDelay > 0 ? 'delayed' : 'ontime';
}

function trainTypeOf(row: UnsafeBackendPayload): string {
  const raw = String(row.train_type || row.type || row.shortname || row.vehicle_id || row.train_number || '').toUpperCase();
  if (raw.includes('ICE') || raw.includes('TGV') || raw.includes('EUR') || raw.includes('EUROSTAR') || raw.includes('THA') || raw.includes('EC')) return 'INT';
  if (/^ICTR\b/.test(raw) || raw.startsWith('ICTR ')) return 'IC';
  for (const t of ['IC', 'S', 'L', 'P']) if (raw.includes(t)) return t;
  return row.train_type || 'IC';
}

function trainNumberOf(row: UnsafeBackendPayload): string {
  const type = trainTypeOf(row);
  const raw = firstText(row.shortname, row.train_number, row.vehicle_id, row.service_id, row.train_id).replace('BE.NMBS.', '');
  const withoutUri = raw.replace('http://irail.be/vehicle/', '');
  const numeric = withoutUri.match(/\d{2,6}/)?.[0];
  const duplicatePrefix = new RegExp(`^${type}\\s*${type}\\s*`, 'i');
  const singlePrefix = new RegExp(`^${type}\\s*`, 'i');
  const cleaned = withoutUri.replace(duplicatePrefix, '').replace(singlePrefix, '').trim();
  if (/^[A-Z]/i.test(cleaned) && numeric) return numeric;
  return cleaned || numeric || withoutUri || '-';
}

function displayTime(row: UnsafeBackendPayload): string {
  const direct = row.departure_time || row.time || row.sched_dep || row.scheduled_departure_time;
  if (direct && String(direct).includes(':')) return String(direct).slice(0, 5);
  const ts = Number(row.sched_dep_ts || row.departure_ts || 0);
  if (ts > 0) return formatBelgianTimeFromEpoch(ts, '—');
  return '—';
}


function tripStopsKey(row: UnsafeBackendPayload): string {
  return String(row?.trip_id || row?.id || row?.service_id || row?.vehicle_id || '').trim();
}

function normalizeStopsPayload(payload: UnsafeBackendPayload): UnsafeBackendPayload[] {
  const raw = Array.isArray(payload) ? payload : payload?.stops || payload?.rows || payload?.data || payload?.route?.stops || [];
  if (!Array.isArray(raw)) return [];
  return raw
    .map((s: UnsafeBackendPayload, index: number) => ({
      index: Number(s.stop_seq ?? s.sequence ?? s.index ?? index),
      name: firstText(s.station, s.station_name, s.standard_name, s.name, s.display_name, s.stop_name) || '-',
      planned: formatDateTime(s.planned_time ?? s.scheduled_time ?? s.time ?? s.departure_time ?? s.arrival_time ?? s.sched_dep ?? s.sched_arr ?? s.sched_dep_ts ?? s.sched_arr_ts),
      actual: formatDateTime(s.actual_dep_ts ?? s.actual_arr_ts ?? s.realtime_departure_time ?? s.realtime_arrival_time),
      delay: effectiveStopDelayMinutes(s),
      delayChange: signedDelayMinutes(s.delay_change_min ?? s.delay_change_s),
      platform: firstText(s.platform_actual, s.platform_current, s.platform_normal, s.platform_sched, s.platform, s.platforminfo),
      canceled: Boolean(s.canceled || s.cancelled || s.dep_canceled || s.arr_canceled),
      passed: Boolean(s.left || s.left_station || s.passed || s.isPassed),
      dwell: s.dwell_time_min,
      role: s.role || (index === 0 ? 'origin' : ''),
      derived: Boolean(s.derived),
    }))
    .filter((s: UnsafeBackendPayload) => s.name && s.name !== '-')
    .sort((a: UnsafeBackendPayload, b: UnsafeBackendPayload) => a.index - b.index);
}

function exportUrl(params: URLSearchParams, kind: 'csv' | 'xlsx') {
  const payload = params.toString() ? Object.fromEntries(params.entries()) : undefined;
  return kind === 'xlsx' ? api.history.exportXlsx(payload) : api.history.export(payload);
}

const History = () => {
  const location = useLocation();
  const [search, setSearch] = useState('');
  const searchValue = search.trim();
  const debouncedSearch = useDebouncedValue(searchValue, 350);
  const appliedSearch = searchValue ? debouncedSearch : '';
  const searchPending = appliedSearch !== searchValue;
  const [pagination, setPagination] = useState({ search: '', offset: 0 });
  const offset = pagination.search === appliedSearch ? pagination.offset : 0;
  const setOffset = (nextOffset: number) => setPagination({ search: appliedSearch, offset: nextOffset });
  const [filter, setFilter] = useState<'all' | 'delayed' | 'canceled' | 'recovered'>('all');
  const [trainType, setTrainType] = useState('all');
  const [fromDate, setFromDate] = useState(todayIso(-30));
  const [toDate, setToDate] = useState(todayIso(0));
  const [minDelay, setMinDelay] = useState('');
  const [showFilters, setShowFilters] = useState(false);
  const [selectedTrip, setSelectedTrip] = useState<UnsafeBackendPayload | null>(() => location.state?.recentTrip ?? null);
  const tripOpener = useRef<HTMLButtonElement | null>(null);
  const historyTitle = useRef<HTMLHeadingElement | null>(null);
  const openTrip = (button: HTMLButtonElement, row: UnsafeBackendPayload) => {
    tripOpener.current = button;
    setSelectedTrip(row);
  };
  const selectedTripKey = tripStopsKey(selectedTrip);
  const { data: selectedTripStopsData, isLoading: selectedTripStopsLoading } = useQuery({
    queryKey: ['history', 'trip-stops', selectedTripKey],
    queryFn: ({ signal }) => api.history.stops(selectedTripKey, { signal }),
    enabled: !!selectedTripKey,
    staleTime: 5 * 60_000,
  });
  const selectedTripStops = useMemo(() => {
    const backendStops = normalizeStopsPayload(selectedTripStopsData);
    if (backendStops.length > 0) return backendStops;
    const inline = normalizeStopsPayload(selectedTrip?.stops || selectedTrip?.route?.stops || selectedTrip?.route_snapshot || selectedTrip?.stop_snapshot);
    if (inline.length > 0) return inline;
    const { origin, destination } = routeOf(selectedTrip);
    const fallbackDelay = tripDelayMetrics(selectedTrip).endDelay;
    return [origin, destination].filter(Boolean).map((name, index, arr) => ({
      index,
      name,
      planned: index === 0 ? displayTime(selectedTrip) : '',
      actual: '',
      delay: index === arr.length - 1 ? fallbackDelay : 0,
      delayChange: 0,
      platform: index === 0 ? firstText(selectedTrip?.platform, selectedTrip?.platform_current) : '',
      canceled: selectedTrip ? statusOf(selectedTrip) === 'canceled' : false,
      passed: false,
      dwell: undefined,
      role: index === 0 ? 'origin' : 'destination',
      derived: true,
    }));
  }, [selectedTripStopsData, selectedTrip]);

  const selectedTripContext = useMemo(() => {
    if (!selectedTrip) return null;
    const route = routeOf(selectedTrip);
    const metrics = tripDelayMetrics(selectedTrip);
    const status = statusOf(selectedTrip);
    const observedStops = selectedTripStops.filter((stop: UnsafeBackendPayload) => !stop.derived);
    const confirmedPassages = observedStops.filter((stop: UnsafeBackendPayload) => stop.passed && !stop.canceled).length;
    const worstStop = firstText(
      selectedTrip.worst_stop_name,
      selectedTripStops.reduce((worst: UnsafeBackendPayload, stop: UnsafeBackendPayload) => (normalizeDelayFromSource(stop) > normalizeDelayFromSource(worst || {}) ? stop : worst), selectedTripStops[0])?.name,
    );
    const delayEvolution = selectedTripStops.map((stop: UnsafeBackendPayload) => ({
      name: stop.name,
      delay: normalizeDelayFromSource(stop),
      change: Number(stop.delayChange || 0),
    }));
    const maxEvolutionDelay = Math.max(1, ...delayEvolution.map((stop: UnsafeBackendPayload) => Math.abs(stop.delay)));
    return { route, metrics, status, observedStops: observedStops.length, confirmedPassages, worstStop, delayEvolution, maxEvolutionDelay };
  }, [selectedTrip, selectedTripStops]);

  const queryParams = useMemo(() => {
    const p = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), sort_by: 'date_desc' });
    if (filter === 'delayed') p.append('delayed_only', 'true');
    if (filter === 'canceled') p.append('canceled_only', 'true');
    if (filter === 'recovered') p.append('recovered_only', 'true');
    if (appliedSearch) p.append('station', appliedSearch);
    if (trainType !== 'all') p.append('train_type', trainType);
    if (fromDate) p.append('from_dt', fromDate);
    if (toDate) p.append('to_dt', toDate);
    if (minDelay) p.append('min_delay', minDelay);
    return p;
  }, [filter, offset, appliedSearch, trainType, fromDate, toDate, minDelay]);

  const { data, isLoading, isError, isPlaceholderData, refetch } = useHistory(`${queryParams}&section=rows`);
  const resultsPending = searchPending || isLoading || isPlaceholderData;
  const summaryParams = new URLSearchParams(queryParams);
  for (const key of ['offset', 'limit', 'sort_by']) summaryParams.delete(key);
  summaryParams.set('section', 'summary');
  const summaryQuery = useQuery({
    queryKey: ['history', 'summary', summaryParams.toString()],
    queryFn: ({ signal }) => api.history.list(summaryParams.toString(), { signal, timeoutMs: 60_000, maxAttempts: 1 }),
    enabled: Boolean(data) && !resultsPending && !isError,
    staleTime: 300_000,
    retry: false,
  });

  const rows = useMemo(() => {
    const raw = ((data as UnsafeBackendPayload)?.rows ?? []) as UnsafeBackendPayload[];
    return [...raw]
      .filter((row: UnsafeBackendPayload) => {
        // Alleen nog-niet-vertrokken ritten verbergen. Actieve/recente ritten
        // wegfilteren ná server-side paginering maakte pagina 1 overdag leeg
        // ("0 resultaten" bij 80k ritten); die tonen we nu met een live-badge.
        const lifecycle = String(row.lifecycle || row.trip_state || row.state || row.status || '').toLowerCase();
        return !['planned', 'scheduled', 'not_started'].includes(lifecycle);
      })
      .sort((a, b) => parseTripTimestamp(b) - parseTripTimestamp(a));
  }, [data]);

  const total = Number((data as UnsafeBackendPayload)?.total ?? rows.length ?? 0);
  const summary = ((summaryQuery.data as UnsafeBackendPayload)?.summary ?? {}) as UnsafeBackendPayload;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const maxPage = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const activeFilters = [filter !== 'all', trainType !== 'all', Boolean(minDelay), fromDate !== todayIso(-30) || toDate !== todayIso(0)].filter(Boolean).length;
  const resetFilters = () => {
    setSearch('');
    setFilter('all');
    setTrainType('all');
    setFromDate(todayIso(-30));
    setToDate(todayIso(0));
    setMinDelay('');
    setPagination({ search: '', offset: 0 });
  };

  const punctuality = summary.pct_on_time ?? summary.punctuality;
  const averageDelay = summary.avg_delay ?? summary.avg_delay_min ?? summary.avg_arrival_delay_min;
  const kpis = [
    { label: tr('Ritten'), value: resultsPending || isError ? '—' : total.toLocaleString('nl-BE'), icon: HistoryIcon, tone: 'text-blue-500' },
    { label: tr('Op tijd'), value: resultsPending || punctuality == null ? '—' : `${punctuality}%`, icon: TrendingUp, tone: 'text-emerald-500' },
    { label: tr('Gem. vertraging'), value: resultsPending || averageDelay == null ? '—' : `${averageDelay}m`, icon: Clock, tone: 'text-amber-500' },
    { label: tr('Geannuleerd'), value: resultsPending || summary.canceled_count == null ? '—' : String(summary.canceled_count), icon: AlertTriangle, tone: 'text-rose-500' },
  ];

  return (
    <div className="spoor-page spoor-page-stack spoor-history-page">
      <header className="spoor-page-header flex flex-col xl:flex-row xl:items-center justify-between gap-4">
        <div className="space-y-1">
          <h1 ref={historyTitle} tabIndex={-1} className="spoor-page-title flex items-center gap-3">
            <HistoryIcon size={28} className="text-blue-600" />{tr("Rithistoriek")}</h1>
          <p className="spoor-page-copy">{tr("Bekijk eerdere ritten, vertragingen en annuleringen.")}</p>
        </div>
        <div className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-2 sm:w-auto">
          <div className="relative min-w-0 sm:w-72">
            <Search aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" size={16} />
            <Input type="search" aria-label={tr("Zoek station of trein")} placeholder={tr("Zoek station of trein")} className="h-11 pl-9" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          <Button variant={showFilters || activeFilters ? "secondary" : "outline"} className="h-11 gap-2 px-3" aria-expanded={showFilters} aria-controls="history-filters" onClick={() => setShowFilters(v => !v)}>
            <SlidersHorizontal size={16} aria-hidden="true" />{tr("Filters")}{activeFilters > 0 && <span className="rounded-full bg-primary px-1.5 text-xs text-primary-foreground">{activeFilters}</span>}
          </Button>
        </div>
      </header>

      <div id="history-filters" hidden={!showFilters}>
        <Card>
          <CardContent className="grid grid-cols-2 gap-3 p-4 xl:grid-cols-4">
            <label className="grid min-w-0 gap-1 text-xs font-semibold">{tr('Begindatum')}<Input type="date" value={fromDate} onChange={(e) => { setFromDate(e.target.value); setOffset(0); }} className="min-w-0" /></label>
            <label className="grid min-w-0 gap-1 text-xs font-semibold">{tr('Einddatum')}<Input type="date" value={toDate} onChange={(e) => { setToDate(e.target.value); setOffset(0); }} className="min-w-0" /></label>
            <div className="grid min-w-0 gap-1"><label htmlFor="history-train-type" className="text-xs font-semibold">{tr("Treintype")}</label><Select value={trainType} onValueChange={(v) => { setTrainType(v); setOffset(0); }}><SelectTrigger id="history-train-type"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="all">{tr('Alle types')}</SelectItem><SelectItem value="IC">IC</SelectItem><SelectItem value="S">S</SelectItem><SelectItem value="L">L</SelectItem><SelectItem value="P">P</SelectItem><SelectItem value="INT">{tr("Internationaal")}</SelectItem></SelectContent></Select></div>
            <label className="grid min-w-0 gap-1 text-xs font-semibold">{tr("Min. vertraging")}<Input type="number" min="0" placeholder="min" value={minDelay} onChange={(e) => { setMinDelay(e.target.value); setOffset(0); }} /></label>
            <fieldset className="col-span-full min-w-0">
              <legend className="mb-1.5 text-xs font-semibold">{tr('Ritstatus')}</legend>
              <div className="flex flex-wrap gap-1.5">
                {([
                  ['all', 'Alles'], ['delayed', 'Vertraagd'], ['recovered', 'Hersteld'], ['canceled', 'Geannuleerd'],
                ] as const).map(([value, label]) => (
                  <Button key={value} type="button" size="sm" variant={filter === value ? 'default' : 'outline'} aria-pressed={filter === value} onClick={() => { setFilter(value); setOffset(0); }}>{tr(label)}</Button>
                ))}
              </div>
            </fieldset>
            {(activeFilters > 0 || search) && <Button variant="ghost" size="sm" className="col-span-full w-fit" onClick={resetFilters}>{tr('Filters wissen')}</Button>}
          </CardContent>
        </Card>
      </div>

      <dl className="spoor-history-metrics grid grid-cols-2 sm:grid-cols-4" aria-busy={resultsPending || summaryQuery.isFetching}>
        {kpis.map((item) => (
          <div key={item.label}>
            <dt><item.icon aria-hidden="true" size={15} className={item.tone} />{item.label}</dt>
            <dd>{item.value}</dd>
          </div>
        ))}
      </dl>

      {summaryQuery.isError && !resultsPending && <div role="status" className="flex items-center gap-3 text-sm">
        {tr('Samenvatting niet beschikbaar')}
        <Button variant="outline" size="sm" onClick={() => void summaryQuery.refetch()}>{tr('Opnieuw proberen')}</Button>
      </div>}

      <Card className="spoor-history-table border-none shadow-xl bg-white dark:bg-slate-900 rounded-2xl overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-100 px-4 py-3 dark:border-slate-800 sm:px-5 md:flex-row md:items-center md:justify-between">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <CalendarDays size={16} aria-hidden="true" className="shrink-0 text-blue-500" />
            <h2 className="text-sm font-bold">{tr("Netwerkritten")}</h2>
            {!resultsPending && !isError && total > 0 && <Badge variant="outline">{tr('pagina')} {page}/{maxPage}</Badge>}
          </div>
          <div className="flex flex-wrap gap-2">
            {(['csv', 'xlsx'] as const).map((format) => (
              resultsPending || isError || !total
                ? <Button key={format} size="sm" variant="outline" disabled><Download size={14} aria-hidden="true" />{format.toUpperCase()}</Button>
                : <Button key={format} size="sm" variant="outline" asChild><a href={exportUrl(queryParams, format)}><Download size={14} aria-hidden="true" />{format.toUpperCase()}</a></Button>
            ))}
          </div>
        </div>
        {resultsPending ? (
          <LoadingWorkspace
            title={tr("Historiek en ritgegevens laden...")}
          />
        ) : isError ? (
          <ErrorState className="m-4" title={tr("Historiek kon niet geladen worden.")} retry={() => refetch()} />
        ) : rows.length === 0 ? (
          <OperationalStatus role="status" className="m-4" title={tr("Geen ritten gevonden voor deze selectie.")} compact />
        ) : (
          <>
          <div className="space-y-2 p-3 md:hidden">
            {rows.map((row: UnsafeBackendPayload, idx: number) => {
              const status = statusOf(row);
              const delay = tripDelayMetrics(row).endDelay;
              const limitedSource = routeCompleteness(row) !== 'complete' && delay === 0 && status !== 'canceled';
              const trainId = row.vehicle_id || row.service_id || row.train_id || row.shortname || row.train_number || `trip-${idx}`;
              const { origin, destination } = routeOf(row);
              return (
                <button
                  key={`${row.trip_id || trainId}-${idx}`}
                  type="button"
                  onClick={(event) => openTrip(event.currentTarget, row)}
                  className="w-full rounded-xl border border-slate-100 bg-white p-3 text-left shadow-sm transition-colors active:bg-blue-50 dark:border-slate-800 dark:bg-slate-900 dark:active:bg-blue-950/30"
                >
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <Badge variant="secondary" className="rounded-lg px-2 text-[11px] font-black">{trainTypeOf(row)}</Badge>
                    <span className="text-base font-black text-slate-900 dark:text-white">{trainNumberOf(row)}</span>
                    {isLiveTrip(row) && <Badge className="rounded-lg bg-blue-600 px-1.5 text-[10px] font-black text-white">{tr('Onderweg')}</Badge>}
                    <Badge className={cn(
                      'ml-auto rounded-full border-none px-2.5 py-1 text-[11px] font-black',
                      status === 'canceled' ? 'bg-rose-500/10 text-rose-700 dark:text-rose-300'
                        : status === 'delayed' ? 'bg-amber-500/10 text-amber-800 dark:text-amber-300'
                        : limitedSource ? 'bg-muted text-muted-foreground' : 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                    )}>
                      {status === 'canceled' ? tr('Geannuleerd') : status === 'delayed' ? `+${delay}m` : limitedSource ? tr('Bron onvolledig') : tr('Op tijd')}
                    </Badge>
                  </div>
                  <p className="mt-2 break-words text-sm font-bold text-slate-800 dark:text-slate-100">{routeDisplay(row)}</p>
                  {routeCompleteness(row) !== 'complete' && (
                    <p className="mt-1 text-xs text-muted-foreground">{routeMissingReason(row)}</p>
                  )}
                  <p className="mt-1 text-xs font-mono text-muted-foreground">{row.trip_date || row.date || row.service_date || '—'} · {displayTime(row)}</p>
                </button>
              );
            })}
          </div>
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 dark:bg-slate-800/60"><tr>{['Datum','Tijd',tr('Trein'),'Traject',tr('Vertraging'),tr('Status')].map(h => <th key={h} className="text-left px-5 py-3 text-[10px] font-black uppercase tracking-widest text-slate-400">{h}</th>)}<th className="px-5 py-3 text-right text-[10px] font-black uppercase tracking-widest text-slate-400">{tr('Actie')}</th></tr></thead>
              <tbody>
                {rows.map((row: UnsafeBackendPayload, idx: number) => {
                  const status = statusOf(row);
                  const delay = tripDelayMetrics(row).endDelay;
                  const limitedSource = routeCompleteness(row) !== 'complete' && delay === 0 && status !== 'canceled';
                  const trainId = row.vehicle_id || row.service_id || row.train_id || row.shortname || row.train_number || `trip-${idx}`;
                  return <tr key={`${row.trip_id || trainId}-${idx}`} className="group border-b border-slate-100 dark:border-slate-800 hover:bg-blue-50/40 dark:hover:bg-blue-900/10 transition-colors">
                    <td className="px-5 py-3 font-mono text-xs text-slate-500">{row.trip_date || row.date || row.service_date || '—'}</td>
                    <td className="px-5 py-3 font-mono font-bold">{displayTime(row)}</td>
                    <td className="px-5 py-3"><Badge variant="secondary" className="mr-2">{trainTypeOf(row)}</Badge>{' '}<span className="font-black">{trainNumberOf(row)}</span>{isLiveTrip(row) && <Badge className="ml-2 rounded-lg bg-blue-600 px-1.5 text-[10px] font-black text-white">{tr('Onderweg')}</Badge>}</td>
                    <td className="px-5 py-3"><div className="font-bold text-slate-700 dark:text-slate-200">{routeDisplay(row)}</div>{routeCompleteness(row) !== 'complete' && <div className="mt-1 text-[11px] font-bold text-amber-600">{routeMissingReason(row)}</div>}</td>
                    <td className={cn('px-5 py-3 font-black', delay > 0 ? 'text-amber-600' : limitedSource ? 'text-slate-400' : 'text-emerald-600')}>{delay > 0 ? `+${delay}m` : limitedSource ? '—' : '0m'}</td>
                    <td className="px-5 py-3"><Badge className={cn('text-[10px] font-black rounded-full', status === 'canceled' ? 'bg-rose-500/10 text-rose-600' : status === 'delayed' ? 'bg-amber-500/10 text-amber-600' : limitedSource ? 'bg-slate-500/10 text-slate-500' : 'bg-emerald-500/10 text-emerald-600')}>{status === 'canceled' ? tr('GEANNULEERD') : status === 'delayed' ? 'VERTRAAGD' : limitedSource ? tr('BRON ONVOLLEDIG') : tr('OP TIJD')}</Badge></td>
                    <td className="px-5 py-3 text-right">
                      <button
                        type="button"
                        onClick={(event) => openTrip(event.currentTarget, row)}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-blue-50 hover:text-blue-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 dark:hover:bg-blue-900/30"
                        aria-label={`${tr('Ritdetails openen')} ${trainTypeOf(row)} ${trainNumberOf(row)}`}
                      >
                        <Eye size={17} />
                      </button>
                    </td>
                  </tr>;
                })}
              </tbody>
            </table>
          </div>
          </>
        )}
        {!resultsPending && !isError && total > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-3">
            <p className="text-xs text-muted-foreground">{total.toLocaleString('nl-BE')} {tr('resultaten')}</p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}><ChevronLeft size={16} aria-hidden="true" />{tr("Vorige")}</Button>
              <Button variant="outline" size="sm" disabled={page >= maxPage} onClick={() => setOffset(offset + PAGE_SIZE)}>{tr("Volgende")}<ChevronRight size={16} aria-hidden="true" /></Button>
            </div>
          </div>
        )}
      </Card>

      <Sheet open={Boolean(selectedTrip)} onOpenChange={(open) => { if (!open) setSelectedTrip(null); }}>
        {selectedTrip && selectedTripContext && (
          <SheetContent
            hideClose
            overlayClassName="z-[90] bg-slate-950/40"
            className="spoor-history-detail z-[91] h-full w-full overflow-y-auto bg-background p-0 sm:w-full sm:max-w-4xl"
            aria-describedby={undefined}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              const target = tripOpener.current?.isConnected ? tripOpener.current : historyTitle.current;
              target?.focus({ preventScroll: true });
            }}
          >
            <SheetTitle className="sr-only">{tr('Historische ritdetails')}</SheetTitle>
            <div className="spoor-history-detail__header p-6 border-b border-slate-100 dark:border-slate-800 flex items-start justify-between gap-4">
              <div>
                <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Historische rit")}</p>
                <h2 className="text-2xl font-black text-slate-900 dark:text-white">{trainNumberOf(selectedTrip)}</h2>
                <p className="text-sm text-slate-500 mt-1">{selectedTrip.trip_date || selectedTrip.date || '—'} · {displayTime(selectedTrip)}</p>
              </div>
              <SheetClose asChild><Button variant="outline" size="icon" className="rounded-xl" aria-label={tr('Sluiten')}><X size={17} /></Button></SheetClose>
            </div>
            <div className="spoor-history-detail__content p-6 space-y-5">
              <div className="spoor-history-detail__hero rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-slate-800 text-white border border-slate-800 p-5 overflow-hidden relative">
                <Route className="absolute -right-6 top-4 text-white/10" size={140} />
                <div className="relative z-10 space-y-5">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge className="bg-blue-500/20 text-blue-100 border-blue-400/30 font-black">{trainTypeOf(selectedTrip)}</Badge>
                    <Badge className={cn(
                      "border-none font-black",
                      selectedTripContext.status === 'canceled' ? 'bg-rose-500 text-white' : selectedTripContext.status === 'delayed' ? 'bg-amber-400 text-slate-950' : 'bg-emerald-400 text-slate-950'
                    )}>
                      {selectedTripContext.status === 'canceled' ? tr('GEANNULEERD') : selectedTripContext.status === 'delayed' ? `+${selectedTripContext.metrics.endDelay}m eindvertraging` : tr('OP TIJD')}
                    </Badge>
                    {Boolean(selectedTrip.recovered || selectedTripContext.metrics.recovery > 0) && (
                      <Badge className="bg-emerald-500/20 text-emerald-100 border-emerald-400/30 font-black">HERSTEL +{selectedTripContext.metrics.recovery}m</Badge>
                    )}
                  </div>

                  <div>
                    <p className="text-[10px] font-black uppercase tracking-widest text-slate-400 mb-2">Traject</p>
                    <div className="grid grid-cols-[1fr_auto_1fr] gap-3 items-center">
                      <div><p className="text-xs text-slate-500 font-bold uppercase">Van</p><p className="text-xl font-black leading-tight">{selectedTripContext.route.origin || '—'}</p></div>
                      <ChevronRight className="text-blue-300" size={24} />
                      <div><p className="text-xs text-slate-500 font-bold uppercase">Naar</p><p className="text-xl font-black leading-tight">{selectedTripContext.route.destination || '—'}</p></div>
                    </div>
                  </div>

                  {selectedTripContext.observedStops > 0 && <div>
                    <div className="flex items-center justify-between text-[10px] font-black uppercase tracking-widest text-slate-400 mb-2">
                      <span>{tr('Bevestigde passages')}</span>
                      <span>{selectedTripContext.confirmedPassages}/{selectedTripContext.observedStops}</span>
                    </div>
                    <div role="progressbar" aria-label={tr('Bevestigde passages')} aria-valuenow={selectedTripContext.confirmedPassages}
                      aria-valuemax={selectedTripContext.observedStops} className="h-2 rounded-full bg-white/10 overflow-hidden">
                      <div className="h-full rounded-full bg-blue-400" style={{ width: `${100 * selectedTripContext.confirmedPassages / selectedTripContext.observedStops}%` }} />
                    </div>
                  </div>}
                </div>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {[
                  { label: tr('Vertrek'), value: displayTime(selectedTrip), icon: Clock, tone: 'text-blue-500' },
                  { label: tr('Eindvertraging'), value: `${selectedTripContext.metrics.endDelay}m`, icon: Gauge, tone: selectedTripContext.metrics.endDelay > 0 ? 'text-amber-600' : 'text-emerald-600' },
                  { label: tr('Piekvertraging'), value: `${selectedTripContext.metrics.peakDelay}m`, icon: AlertTriangle, tone: selectedTripContext.metrics.peakDelay > 0 ? 'text-rose-500' : 'text-emerald-600' },
                  { label: tr('Reistijd'), value: formatDurationSeconds(selectedTrip.total_travel_time_s), icon: TimerReset, tone: 'text-slate-500' },
                ].map((item) => (
                  <div key={item.label} className="rounded-2xl border border-slate-100 dark:border-slate-800 p-4 bg-white dark:bg-slate-950">
                    <item.icon size={16} className={item.tone} />
                    <p className="mt-2 text-[10px] font-black uppercase text-slate-400">{item.label}</p>
                    <p className={cn("text-xl font-black truncate", item.tone)}>{item.value}</p>
                  </div>
                ))}
              </div>

              <div className="grid gap-3 sm:grid-cols-3">
                <div className="rounded-2xl bg-slate-50 dark:bg-slate-900 border border-slate-100 dark:border-slate-800 p-4">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Slechtste halte")}</p>
                  <p className="mt-2 text-sm font-black text-slate-900 dark:text-white truncate">{selectedTripContext.worstStop || 'Niet bepaald'}</p>
                </div>
                <div className="rounded-2xl bg-slate-50 dark:bg-slate-900 border border-slate-100 dark:border-slate-800 p-4">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Perron vertrek")}</p>
                  <p className="mt-2 text-sm font-black text-slate-900 dark:text-white">{firstText(selectedTrip.platform, selectedTrip.platform_current) || tr('Onbekend')}</p>
                </div>
                <div className="rounded-2xl bg-slate-50 dark:bg-slate-900 border border-slate-100 dark:border-slate-800 p-4">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Gegevens")}</p>
                  <p className="mt-2 text-sm font-black text-slate-900 dark:text-white">{selectedTripStops.some((stop: UnsafeBackendPayload) => stop.derived) ? tr('Enkele passages aangevuld') : selectedTripStops.length ? tr('Volledige haltegegevens') : tr('Basisgegevens beschikbaar')}</p>
                </div>
              </div>

              <div className="rounded-2xl bg-white dark:bg-slate-950 border border-slate-100 dark:border-slate-800 p-4">
                <div className="flex items-center justify-between gap-3 mb-4">
                  <div>
                    <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">Delay-evolutie</p>
                    <p className="text-xs text-slate-500">{tr("Vertraging per halte, inclusief herstel of bijkomende delay waar beschikbaar.")}</p>
                  </div>
                  <Activity size={18} className="text-blue-500" />
                </div>
                {selectedTripContext.delayEvolution.length > 0 ? (
                  <div className="flex items-end gap-1.5 h-24 px-1 border-b border-slate-100 dark:border-slate-800">
                    {selectedTripContext.delayEvolution.map((point: UnsafeBackendPayload, i: number) => {
                      const height = Math.max(8, Math.round((Math.abs(point.delay) / selectedTripContext.maxEvolutionDelay) * 76));
                      return (
                        <div key={`${point.name}-${i}`} className="flex-1 min-w-[10px] flex flex-col items-center justify-end gap-1" title={`${point.name}: ${point.delay > 0 ? '+' : ''}${point.delay}m`}>
                          <div className={cn(
                            "w-full max-w-5 rounded-t-md",
                            point.delay > 10 ? 'bg-rose-500' : point.delay > 0 ? 'bg-amber-500' : 'bg-emerald-500'
                          )} style={{ height }} />
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="rounded-xl border border-dashed border-slate-200 dark:border-slate-800 p-4 text-sm text-slate-500">{tr("Geen stopdata om een evolutie te tekenen.")}</div>
                )}
                <div className="mt-3 grid grid-cols-3 gap-2 text-[10px] font-black uppercase tracking-wider text-slate-400">
                  <span>0m groen</span>
                  <span className="text-center">+ delay amber</span>
                  <span className="text-right">+10m rood</span>
                </div>
              </div>

              <div className="rounded-2xl bg-slate-50 dark:bg-slate-900 border border-slate-100 dark:border-slate-800 p-4">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">Timeline en stop-progressie</p>
                    <p className="text-xs text-slate-500">{tr("Snapshot van de afgesloten rit, met geplande tijd, vertraging en halte-impact.")}</p>
                  </div>
                  {selectedTripStopsLoading && <Loader2 className="animate-spin text-blue-500" size={16} />}
                </div>
                {selectedTripStops.length > 0 ? (
                  <div className="relative pl-4 space-y-3 before:absolute before:left-[23px] before:top-3 before:bottom-3 before:w-[2px] before:bg-slate-200 dark:before:bg-slate-800">
                    {selectedTripStops.map((stop: UnsafeBackendPayload, i: number) => {
                      const isEndpoint = i === 0 || i === selectedTripStops.length - 1;
                      return (
                      <div key={`${stop.name}-${i}`} className="relative grid grid-cols-[auto_1fr_auto] gap-3 items-center rounded-xl bg-white dark:bg-slate-950 border border-slate-100 dark:border-slate-800 px-3 py-3">
                        <div className={cn("relative z-10 w-7 h-7 rounded-full flex items-center justify-center text-[10px] font-black border-2 border-white dark:border-slate-950", i === 0 ? 'bg-blue-100 text-blue-700' : i === selectedTripStops.length - 1 ? 'bg-emerald-100 text-emerald-700' : stop.delay > 0 ? 'bg-amber-100 text-amber-700' : 'bg-slate-100 dark:bg-slate-800 text-slate-500')}>
                          {isEndpoint ? (i === 0 ? <MapPin size={13} /> : <Flag size={13} />) : i + 1}
                        </div>
                        <div className="min-w-0">
                          <p className="text-sm font-bold truncate text-slate-900 dark:text-white">{stop.name}{stop.derived ? <span className="ml-2 text-[10px] font-black text-slate-400">afgeleid</span> : null}</p>
                          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-slate-400">
                            <span>{stop.platform ? `Perron ${stop.platform}` : tr('Perron onbekend')}</span>
                            {stop.actual && <span>Werkelijk {stop.actual}</span>}
                            {stop.dwell != null && <span>Halteertijd {stop.dwell}m</span>}
                          </div>
                        </div>
                        <div className="text-right">
                          <p className="text-xs font-mono font-bold text-slate-600 dark:text-slate-300">{stop.planned || '—'}</p>
                          {stop.canceled ? <p className="text-[10px] font-black text-rose-500">afgeschaft</p> : stop.delay > 0 ? <p className="text-[10px] font-black text-amber-500">+{stop.delay}m</p> : <p className="text-[10px] font-black text-emerald-500">{tr("op tijd")}</p>}
                          {stop.delayChange !== 0 && <p className={cn("text-[10px] font-black", stop.delayChange > 0 ? 'text-rose-500' : 'text-emerald-600')}>{stop.delayChange > 0 ? '+' : ''}{stop.delayChange}m impact</p>}
                        </div>
                      </div>
                    );})}
                  </div>
                ) : (
                  <div className="rounded-xl bg-white dark:bg-slate-950 border border-dashed border-slate-200 dark:border-slate-800 p-4 text-sm text-slate-500">{tr("Geen gedetailleerde halte-snapshot beschikbaar in de backend. De detailweergave gebruikt dan alleen ritniveau-velden zoals traject, status en eindvertraging.")}</div>
                )}
              </div>
            </div>
          </SheetContent>
        )}
      </Sheet>
    </div>
  );
};

export default History;
