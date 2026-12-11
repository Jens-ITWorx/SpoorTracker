"use client";

import React, { useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Accessibility,
  Activity,
  AlertTriangle,
  ArrowRight,
  Bike,
  BrainCircuit,
  Clock,
  Coffee,
  Gauge,
  MapPin,
  Route,
  ShieldCheck,
  Snowflake,
  Toilet,
  TrainFront,
  TrendingUp,
  Link2,
  Users,
  VolumeX,
  X,
  Zap,
} from 'lucide-react';
import { useVehiclePage } from '@/api/hooks';
import { api } from '@/api/client';
import { cn } from '@/lib/utils';
import { type DelayFieldSpec, delayFromFields, findDelayFromFields } from '@/lib/normalize';
import { formatBelgianTimeFromEpoch } from '@/lib/time';
import { tr } from "@/lib/phrases";
import { copyShareLink, shareUrl, trainSharePath } from "@/lib/share";
import TrainComposition from "@/components/trains/TrainComposition";
import { useIsMobile } from '@/hooks/use-mobile';

interface TrainDetailSheetProps {
  trainId: string;
  onClose: () => void;
  defaultTab?: 'overview' | 'route' | 'analysis';
  /** Optional row/context from the page that opened the sheet.
   * Used as a temporary live snapshot so list badges and detail header cannot contradict each other
   * while the richer train detail endpoint is still resolving or has less realtime data.
   */
  train?: UnsafeBackendPayload;
}

function stableTrainRowKey(row: UnsafeBackendPayload, index: number, prefix = 'train-row'): string {
  const value = row?.id ?? row?.key ?? row?.station ?? row?.stationName ?? row?.name ?? row?.title ?? row?.material ?? row?.material_sub ?? row?.unit_id;
  const normalized = String(value ?? '').trim().replace(/\s+/g, '-').toLowerCase();
  return `${prefix}-${normalized || index}`;
}

function formatStopTime(stop: UnsafeBackendPayload, kind: 'dep' | 'arr' = 'dep') {
  const direct = kind === 'dep'
    ? (stop.realtime_departure_time || stop.departure_time || stop.scheduled_departure_time || stop.sched_dep || stop.sched_departure || stop.time)
    : (stop.realtime_arrival_time || stop.arrival_time || stop.scheduled_arrival_time || stop.sched_arr || stop.sched_arrival);

  if (direct && String(direct).includes(':')) return String(direct).slice(0, 5);

  const ts = kind === 'dep'
    ? (stop.realtime_dep_ts || stop.sched_dep_ts)
    : (stop.realtime_arr_ts || stop.sched_arr_ts);

  if (ts) return formatBelgianTimeFromEpoch(ts, '-');

  return '-';
}

function occupancyLabel(value: UnsafeBackendPayload, source?: UnsafeBackendPayload) {
  const text = String(value || '').trim();
  const sourceText = String(source || '').trim().toLowerCase();
  if (['estimated', 'estimate', 'inferred', 'fallback'].includes(sourceText)) return 'Onbekend';
  if (!text || ['unknown', '-', 'null', 'undefined'].includes(text.toLowerCase())) return 'Onbekend';

  const map: Record<string, string> = {
    low: 'Laag',
    medium: tr('Gemiddeld'),
    high: 'Hoog',
  };
  const label = map[text.toLowerCase()] || text;
  return label;
}

function liveStatusLabel(status: unknown): string | null {
  const normalized = String(status || '').trim().toLowerCase();
  const labels: Record<string, string> = {
    scheduled: tr('Gepland'), planned: tr('Gepland'), not_started: tr('Gepland'),
    active: tr('Onderweg'), running: tr('Onderweg'), moving: tr('Onderweg'), en_route: tr('Onderweg'),
    at_station: tr('Aan station'), stopped: tr('Aan station'), dwell: tr('Aan station'),
    arrived: tr('Aangekomen'), completed: tr('Aangekomen'), finished: tr('Aangekomen'),
    cancelled: tr('Geannuleerd'), canceled: tr('Geannuleerd'),
  };
  return labels[normalized] || null;
}

function cleanLabel(...values: UnsafeBackendPayload[]) {
  for (const value of values) {
    const text = String(value ?? '').trim();
    if (!text || ['unknown', 'onbekend', '-', 'null', 'undefined'].includes(text.toLowerCase())) continue;
    return text;
  }
  return '-';
}

function asArray(value: UnsafeBackendPayload): UnsafeBackendPayload[] {
  return Array.isArray(value) ? value : [];
}

function contextTripStops(payload: UnsafeBackendPayload, context: UnsafeBackendPayload): UnsafeBackendPayload[] {
  const rows = asArray(payload).length
    ? asArray(payload)
    : asArray(payload?.stops).length
      ? asArray(payload?.stops)
      : asArray(payload?.rows);
  if (!rows.length) return [];

  const epoch = finiteNumber(context?.sched_dep_ts ?? context?.departure_ts ?? context?.raw?.sched_dep_ts, 0);
  const dateKey = epoch > 0
    ? new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Brussels', year: 'numeric', month: '2-digit', day: '2-digit' })
      .format(new Date(epoch * 1000))
      .split('-').join('')
    : '';
  const serviceNumber = String(context?.raw?.train_number || context?.trainNum || context?.shortname || '')
    .match(/\d{2,6}/)?.[0] || '';
  const routeRows = rows.filter((stop) => {
    const connection = String(stop?.departure_connection || '');
    if (!connection) return false;
    const matchesDate = !dateKey || connection.includes(`/${dateKey}/`);
    const connectionService = connection.split('/').pop() || '';
    const matchesService = !serviceNumber || connectionService.includes(serviceNumber);
    return matchesDate && matchesService;
  });
  const selected = routeRows.length > 1 ? routeRows : rows;
  const seen = new Set<string>();
  return [...selected]
    .sort((a, b) => finiteNumber(a?.stop_seq, 0) - finiteNumber(b?.stop_seq, 0))
    .filter((stop) => {
      const key = `${stop?.station_id || stop?.standard_name || stop?.station}-${stop?.sched_dep_ts || stop?.sched_arr_ts || stop?.stop_seq}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .map((stop) => ({
      ...stop,
      station: stop?.station || stop?.standard_name,
      platform_actual: stop?.platform_current || stop?.platform_actual,
      platform_sched: stop?.platform_normal || stop?.platform_scheduled,
      left: Boolean(stop?.left_station ?? stop?.left),
      occupancy: stop?.occupancy_level || stop?.occupancy,
      occupancy_source: stop?.occupancy_level ? 'measured' : stop?.occupancy_source,
    }));
}

function finiteNumber(value: UnsafeBackendPayload, fallback = 0) {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

function firstPresentDelay(...values: Array<number | null>): number {
  const value = values.find((item) => item !== null && Number.isFinite(item));
  return Math.max(0, value ?? 0);
}

const LIVE_DELAY_FIELDS: DelayFieldSpec[] = [
  ['current_delay_min', 'minutes'],
  ['delay_minutes', 'minutes'],
  ['delay_min', 'minutes'],
  ['current_delay', 'seconds'],
  ['delay_seconds', 'seconds'],
  ['delay'],
];

const CONTEXT_DELAY_FIELDS: DelayFieldSpec[] = [
  ['delayMinutes', 'minutes'],
  ['delay_minutes', 'minutes'],
  ['delay_min', 'minutes'],
  ['current_delay_min', 'minutes'],
  ['delay_seconds', 'seconds'],
  ['delay_sec', 'seconds'],
  ['delay'],
];

export function trainReliabilityScore(
  reliability: UnsafeBackendPayload,
  intelligenceReliability: UnsafeBackendPayload,
  fallbackScore: number,
): number {
  const explicit = finiteNumber(reliability, NaN);
  if (Number.isFinite(explicit)) return Math.max(0, Math.min(100, explicit));
  const intelligence = finiteNumber(intelligenceReliability, NaN);
  if (Number.isFinite(intelligence)) return Math.max(0, Math.min(100, intelligence));
  return Math.max(0, Math.min(100, finiteNumber(fallbackScore, 0)));
}

function stopName(stop: UnsafeBackendPayload) {
  return cleanLabel(stop?.station, stop?.stationName, stop?.name, stop?.standard_name);
}

function normalizeStopLabel(value: UnsafeBackendPayload): string {
  return String(value ?? '')
    .trim()
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/bruxelles/g, 'brussel')
    .replace(/liege/g, 'luik')
    .replace(/[^a-z0-9]+/g, '');
}

function stopIndexByLabel(stops: UnsafeBackendPayload[], ...labels: UnsafeBackendPayload[]): number {
  const needles = labels
    .map(normalizeStopLabel)
    .filter(Boolean);
  if (!needles.length) return -1;
  return stops.findIndex((stop) => {
    const haystack = normalizeStopLabel(stopName(stop));
    return needles.some((needle) => haystack === needle || haystack.includes(needle) || needle.includes(haystack));
  });
}

function stopEpochMs(stop: UnsafeBackendPayload, kind: 'dep' | 'arr' = 'dep'): number | null {
  const direct = kind === 'dep'
    ? finiteNumber(stop?.realtime_dep_ts ?? stop?.sched_dep_ts, NaN)
    : finiteNumber(stop?.realtime_arr_ts ?? stop?.sched_arr_ts, NaN);
  if (Number.isFinite(direct) && direct > 0) return direct * 1000;
  return null;
}

export function estimateCurrentStopIndex(stops: UnsafeBackendPayload[], context: UnsafeBackendPayload, live: UnsafeBackendPayload, train: UnsafeBackendPayload): number {
  if (!stops.length) return 0;
  const contextIndex = stopIndexByLabel(stops, context?.board_station, context?.station, context?.departure_station);
  if (contextIndex >= 0) return contextIndex;

  const explicitIndex = stopIndexByLabel(stops, live?.current_stop, train?.current_station, train?.previous_stop);
  const nextIndex = stopIndexByLabel(stops, live?.next_stop, train?.next_station, train?.next_stop);
  const liveLooksPinnedAtOrigin = explicitIndex === 0 && nextIndex === 0 && stops.length > 1;
  if (explicitIndex >= 0 && !liveLooksPinnedAtOrigin) return explicitIndex;
  if (nextIndex > 0) return Math.max(0, nextIndex - 1);

  const leftCount = finiteNumber(live?.left_count, NaN);
  if (Number.isFinite(leftCount) && leftCount > 0) {
    return Math.max(0, Math.min(stops.length - 1, leftCount - 1));
  }

  const now = Date.now();
  let latestPassed = -1;
  stops.forEach((stop, index) => {
    const ts = stopEpochMs(stop, 'dep') ?? stopEpochMs(stop, 'arr');
    if (ts !== null && ts <= now) latestPassed = index;
  });
  return latestPassed >= 0 ? Math.min(latestPassed, stops.length - 1) : 0;
}

function lifecycleLabel(value: UnsafeBackendPayload, canceled: boolean, delayed: boolean) {
  if (canceled) return 'Geannuleerd';
  const key = String(value || '').trim().toLowerCase();
  const labels: Record<string, string> = {
    active: tr('Actief'),
    arrived: tr('Aangekomen'),
    at_station: tr('Aan perron'),
    cancelled: tr('Geannuleerd'),
    canceled: tr('Geannuleerd'),
    delayed: tr('Vertraagd'),
    live: 'Live',
    moving: tr('Onderweg'),
    running: tr('Onderweg'),
    scheduled: tr('Gepland'),
    stale: 'Verouderd',
  };
  if (labels[key]) return labels[key];
  if (delayed) return 'Vertraagd';
  return cleanLabel(value, tr('Gepland'));
}

function delayTrendLabel(value: number, delayMinutes: number) {
  if (value >= 1) return { label: `+${value.toFixed(1)}m oplopend`, tone: 'text-rose-300' };
  if (value <= -1) return { label: `${value.toFixed(1)}m herstel`, tone: 'text-emerald-300' };
  if (delayMinutes > 0) return { label: tr('vertraging stabiel'), tone: 'text-amber-300' };
  return { label: tr('geen vertragingstrend'), tone: 'text-emerald-300' };
}

export function trainDetailName(trainId: string, context: UnsafeBackendPayload, detail: UnsafeBackendPayload): string {
  const vehicle = detail?.train || detail?.vehicle || detail;
  // A board row carries the identity of the service the traveller actually selected.
  const shortName = cleanLabel(context?.raw?.shortname, context?.shortname, context?.trainNum,
    detail?.shortname, vehicle?.shortname, vehicle?.trainNum, vehicle?.id, trainId).replace(/^BE\.NMBS\./i, '');
  if (!shortName || !/^\d/.test(shortName)) return shortName;
  const type = cleanLabel(context?.raw?.train_type, context?.raw?.type, context?.raw ? '' : context?.type,
    detail?.train_type, vehicle?.train_type, vehicle?.type);
  return type === '-' ? shortName : `${type} ${shortName}`;
}

const TrainDetailSheet = ({ trainId, onClose, train: contextTrain, defaultTab = 'overview' }: TrainDetailSheetProps) => {
  const isMobile = useIsMobile();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { data: pageData, isLoading, isError } = useVehiclePage(trainId);

  const unified = pageData as UnsafeBackendPayload;
  const availability = (unified?.availability || {}) as Record<string, boolean>;
  const missingReasons = (unified?.missing_reasons || {}) as Record<string, string>;
  const rawContractMessages = asArray(unified?.messages).filter((item: UnsafeBackendPayload) => item?.message);
  const live = unified?.live || {};
  const train = unified?.train || unified?.vehicle || unified || {};
  const context = useMemo(() => contextTrain || {}, [contextTrain]);
  const contextTripId = String(context?.trip_id || context?.raw?.trip_id || '').trim();
  const contextStopsQuery = useQuery({
    queryKey: ['train-detail', 'trip-stops', contextTripId],
    queryFn: ({ signal }) => api.history.stops(contextTripId, { signal }),
    enabled: Boolean(trainId && contextTripId),
    staleTime: 5 * 60_000,
  });
  const storedTripStops = useMemo(
    () => contextTripStops(contextStopsQuery.data, context),
    [context, contextStopsQuery.data],
  );
  const stops = useMemo(() => [
    storedTripStops,
    context?.stops,
    context?.route?.stops,
    context?.raw?.stops,
    unified?.stops,
    unified?.route?.stops,
    live?.stops,
    train?.stops,
  ].map(asArray).find((items) => items.length > 0) || [], [
    context?.raw?.stops,
    context?.route?.stops,
    context?.stops,
    live?.stops,
    storedTripStops,
    train?.stops,
    unified?.route?.stops,
    unified?.stops,
  ]);
  const contractMessages = rawContractMessages.filter((item, index, all) => {
    const message = String(item?.message || '');
    if (storedTripStops.length > 0 && /halte-|routegegevens/i.test(message)) return false;
    return all.findIndex((candidate) => String(candidate?.message || '') === message) === index;
  });
  const comp = unified?.composition || {};
  const fac = unified?.facilities || comp?.facilities || comp || {};
  const intel = (unified?.history?.insights || unified?.insights || {}) as UnsafeBackendPayload;
  const alerts = Array.isArray(unified?.alerts)
    ? unified.alerts
    : Array.isArray(unified?.disturbances)
      ? unified.disturbances
      : Array.isArray(train?.alerts)
        ? train.alerts
        : [];

  const detailDelayMinutes = firstPresentDelay(
    findDelayFromFields(live, LIVE_DELAY_FIELDS),
    findDelayFromFields(train, LIVE_DELAY_FIELDS),
  );
  const contextDelayMinutes = firstPresentDelay(
    findDelayFromFields(context, CONTEXT_DELAY_FIELDS),
    findDelayFromFields(context?.raw || {}, CONTEXT_DELAY_FIELDS),
  );
  const detailHasDelayMeasurement = findDelayFromFields(live, LIVE_DELAY_FIELDS) !== null
    || findDelayFromFields(train, LIVE_DELAY_FIELDS) !== null;
  const delayMinutes = detailHasDelayMeasurement ? detailDelayMinutes : contextDelayMinutes;
  const hasDelaySourceMismatch = Boolean(contextDelayMinutes > 0 && detailDelayMinutes === 0 && !isLoading && !isError);
  const isDelayed = delayMinutes > 0;
  const rawLifecycle = live.lifecycle || train?.lifecycle || unified?.lifecycle || train?.status || live.status;
  const isCanceled = Boolean(train?.canceled || train?.status === 'cancelled' || rawLifecycle === 'cancelled' || rawLifecycle === 'canceled' || unified?.canceled);
  const displayName = trainDetailName(trainId, context, unified);
  const origin = cleanLabel(context?.from, context?.origin, context?.raw?.origin, unified?.origin, train.from, train.origin_name);
  const destination = cleanLabel(context?.to, context?.destination, context?.direction, context?.raw?.destination, unified?.destination, train.to, train.dest_name, train.direction);
  const reportedTotalStops = finiteNumber(live.total_stops ?? unified?.route?.stop_count, 0);
  const totalStops = reportedTotalStops > 0 ? reportedTotalStops : stops.length;
  const reliability = unified?.reliability;
  const reliabilityScore = trainReliabilityScore(
    reliability,
    intel?.reliability_score,
    isCanceled ? 15 : Math.max(45, 96 - Math.max(0, delayMinutes) * 3 - (alerts.length * 8)),
  );
  const prediction = intel?.prediction || unified?.prediction || (isCanceled ? tr('Geannuleerd') : delayMinutes >= 15 ? tr('Risico op impact') : delayMinutes >= 5 ? tr('Lichte verstoring mogelijk') : 'Stabiel');
  const explanation = intel?.explanation || unified?.ai_explanation || `Score gebaseerd op actuele vertraging, meldingen en historische ritinformatie. ${alerts.length ? tr('Er zijn relevante meldingen aan deze rit gekoppeld.') : tr('Er zijn geen directe meldingen gekoppeld.')}`;

  const currentStopIndex = estimateCurrentStopIndex(stops, context, live, train);
  const nextStopIndex = Math.max(0, Math.min(Math.max(stops.length - 1, 0), currentStopIndex + 1));
  const leftCount = stops.length ? Math.min(stops.length, currentStopIndex + 1) : Math.max(0, Math.min(totalStops, finiteNumber(live.left_count, 0)));
  const detailProgressPct = Math.max(0, Math.min(100, Number(live.progress_pct ?? 0)));
  const inferredProgressPct = stops.length > 1 ? Math.round((currentStopIndex / Math.max(1, stops.length - 1)) * 100) : 0;
  const progressPct = Math.max(detailProgressPct, inferredProgressPct);
  const currentStop = useMemo(() => stops[currentStopIndex] || {}, [currentStopIndex, stops]);
  const nextStop = useMemo(() => stops[nextStopIndex] || {}, [nextStopIndex, stops]);
  const currentStopLabel = cleanLabel(stopName(currentStop), context?.board_station, context?.station, context?.departure_station, live.current_stop, train.current_station, train.previous_stop, context?.from, train.platform);
  const nextStopLabel = cleanLabel(stopName(nextStop), context?.next_stop, live.next_stop, train.next_stop, train.next_station, destination);
  const lifecycle = lifecycleLabel(rawLifecycle, isCanceled, isDelayed);
  const delayChanges = stops
    .map((stop: UnsafeBackendPayload) => finiteNumber(stop.delay_change_min, NaN))
    .filter((value: number) => Number.isFinite(value));
  const nearbyDelayChange = Number.isFinite(finiteNumber(nextStop?.delay_change_min, NaN))
    ? finiteNumber(nextStop?.delay_change_min)
    : delayChanges.slice(Math.max(0, leftCount - 2), leftCount + 2).reduce((sum: number, value: number) => sum + value, 0);
  const delayTrend = delayTrendLabel(nearbyDelayChange, delayMinutes);
  const platformChanges = stops.filter((stop: UnsafeBackendPayload) => stop.platform_changed);
  const routeFallbackStops = [origin, currentStopLabel, nextStopLabel, destination]
    .filter((value, index, all) => value !== '-' && all.indexOf(value) === index);
  const riskItems = [
    ...(isCanceled ? [{ label: tr('Rit geannuleerd'), detail: tr('Controleer alternatief vervoer of een latere verbinding.'), tone: 'rose' }] : []),
    ...(delayMinutes >= 15 ? [{ label: tr('Zware vertraging'), detail: `Actueel ongeveer +${delayMinutes} minuten.`, tone: 'rose' }] : delayMinutes >= 5 ? [{ label: tr('Vertraging'), detail: `Actueel ongeveer +${delayMinutes} minuten.`, tone: 'amber' }] : []),
    ...(hasDelaySourceMismatch ? [{ label: tr('Vertraging volgens vertrekbord'), detail: `Het detailendpoint meldt nog geen vertraging, maar de geopende rij gaf +${contextDelayMinutes} minuten door. De sheet gebruikt tijdelijk de meest conservatieve livewaarde.`, tone: 'amber' }] : []),
    ...(String(rawLifecycle || '').toLowerCase() === 'stale' ? [{ label: 'Livebeeld verouderd', detail: 'De laatste realtime-update lijkt niet recent.', tone: 'amber' }] : []),
    ...(platformChanges.length > 0 ? [{ label: tr('Spoorwijziging'), detail: `${platformChanges.length} halte${platformChanges.length === 1 ? '' : 's'} met gewijzigd spoor.`, tone: 'amber' }] : []),
  ];
  const units = Array.isArray(fac.units) ? fac.units : Array.isArray(comp.units) ? comp.units : [];
  const wagonCount = Number(fac.wagons || comp.wagons || units.length || 0);
  const showOnMap = () => {
    void queryClient.prefetchQuery({
      queryKey: ['vehicle', 'route', trainId.trim()],
      queryFn: ({ signal }) => api.vehicle.route(trainId.trim(), undefined, { signal }),
      staleTime: 300_000,
    });
    onClose();
    navigate(`/map?train=${encodeURIComponent(trainId)}&mode=focus&route=1`);
  };

  const stats = useMemo(() => ([
    {
      icon: Users,
      label: tr('Bezetting'),
      value: occupancyLabel(currentStop?.occupancy || train.occupancy || unified?.occupancy, currentStop?.occupancy_source || unified?.occupancy_source),
    },
    {
      icon: MapPin,
      label: tr('Huidig'),
      value: currentStopLabel,
    },
    {
      icon: Activity,
      label: tr('Volgende'),
      value: nextStopLabel,
    },
    {
      icon: Zap,
      label: tr('Voortgang'),
      value: progressPct ? `${progressPct}%` : (liveStatusLabel(live.status) || cleanLabel(live.status, tr('Gepland'))),
    },
  ]), [currentStop, currentStopLabel, live.status, nextStopLabel, progressPct, train.occupancy, unified?.occupancy, unified?.occupancy_source]);

  if (!trainId) return null;

  return (
    <Sheet modal={isMobile} open={!!trainId} onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        side={isMobile ? 'bottom' : 'right'}
        hideClose
        overlayClassName="spoor-map-detail-overlay"
        className="spoor-map-detail-sheet spoor-side-sheet-compact spoor-bottom-safe w-full overflow-y-auto border-l border-border bg-drawer p-0 sm:max-w-lg lg:max-w-xl"
      >
        <SheetTitle className="sr-only">{`${tr('Treindetails')} ${displayName}`}</SheetTitle>
        {isLoading ? (
          <div className="flex h-full flex-col items-center justify-center gap-3" role="status">
            <div className="h-8 w-8 rounded-full border-2 border-primary/20 border-b-primary motion-safe:animate-spin" aria-hidden="true" />
            <p className="text-sm font-bold text-muted-foreground">{tr("Ritgegevens ophalen...")}</p>
          </div>
        ) : (isError && !contextTrain) || ((!train || (typeof train === 'object' && Object.keys(train).length <= 2)) && !contextTrain) ? (
          <div className="flex h-full flex-col items-center justify-center p-5 text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-warning/15">
              <AlertTriangle className="text-[color:hsl(var(--warning-text))]" size={24} />
            </div>
            <h3 className="text-lg font-black text-foreground">{tr("Geen gegevens gevonden")}</h3>
            <p className="text-muted-foreground mt-2 max-w-xs mx-auto">{tr("Geen actieve ritinformatie gevonden voor trein")}<span className="font-mono font-bold text-foreground">{trainId.replace('BE.NMBS.', '')}</span>.
            </p>
            <button type="button" onClick={onClose} className="mt-6 px-6 py-2 bg-surface-muted hover:bg-accent rounded-xl text-sm font-bold transition-colors">
              Sluiten
            </button>
          </div>
        ) : (
          <div className="flex min-h-full flex-col">
            <div className="relative overflow-hidden bg-sidebar p-4 text-sidebar-primary-foreground">
              <button type="button" onClick={onClose} className="spoor-sheet-close" aria-label="Sluit detailpaneel">
                <X size={16} />
              </button>
              <button type="button" onClick={() => void copyShareLink(shareUrl(trainSharePath(trainId)))}
                className="spoor-sheet-close spoor-sheet-share" aria-label={`${tr('Kopieer link naar')} ${displayName}`} title={tr('Kopieer link')}>
                <Link2 size={16} />
              </button>
              <TrainFront className="pointer-events-none absolute -right-4 top-8 text-white/5" size={92} />

              <div className="relative z-10 space-y-3">
                <div className="flex flex-wrap items-center gap-2 pr-24">
                  <Badge className="bg-blue-500/20 text-blue-200 border-blue-400/30 px-3 py-1 font-black">
                    {displayName}
                  </Badge>
                  <Badge className={cn(
                    "border-none px-3 py-1 font-black",
                    isCanceled ? "bg-rose-500 text-white" : isDelayed ? "bg-amber-500 text-slate-950" : "bg-emerald-500 text-slate-950"
                  )}>
                    {isCanceled ? tr('GEANNULEERD') : isDelayed ? `+${Math.round(delayMinutes)}m` : tr('OP TIJD')}
                  </Badge>
                </div>

                <div>
                  <h2 className="text-xl font-black leading-tight tracking-normal sm:text-2xl">
                    {origin} <span className="text-sidebar-foreground">-&gt;</span> {destination}
                  </h2>
                  <div className="mt-3 h-1 overflow-hidden rounded-full bg-white/10">
                    <div className="h-full rounded-full bg-blue-400 transition-all duration-500" style={{ width: `${progressPct}%` }} />
                  </div>
                  <div className="mt-2 grid gap-2 text-[10px] font-black uppercase tracking-wider text-sidebar-foreground sm:grid-cols-3">
                    <div className="flex items-center gap-2 rounded-xl border border-white/10 bg-white/10 px-3 py-2">
                      <Activity size={13} className="text-blue-300" />
                      {lifecycle}
                    </div>
                    <div className="flex items-center gap-2 rounded-xl border border-white/10 bg-white/10 px-3 py-2">
                      <Gauge size={13} className={delayTrend.tone} />
                      <span className={delayTrend.tone}>{delayTrend.label}</span>
                    </div>
                    <div className="flex items-center gap-2 rounded-xl border border-white/10 bg-white/10 px-3 py-2">
                      <Route size={13} className="text-emerald-300" />
                      {totalStops ? `${Math.min(leftCount, totalStops)}/${totalStops} haltes` : 'Route beperkt'}
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {stats.map((stat) => (
                    <div key={stat.label} className="rounded-xl border border-white/10 bg-white/8 p-2.5">
                      <stat.icon size={17} className="text-sidebar-foreground" aria-hidden="true" />
                      <p className="mt-2 text-[9px] font-black uppercase tracking-widest text-sidebar-foreground">{stat.label}</p>
                      <p className="mt-1 truncate text-sm font-black">{stat.value}</p>
                    </div>
                  ))}
                </div>

                <button type="button"
                  onClick={showOnMap}
                  className="inline-flex items-center gap-2 rounded-xl bg-white/10 hover:bg-white/15 border border-white/15 px-3 py-2 text-xs font-black uppercase tracking-wider text-white transition-colors"
                >
                  <MapPin size={14} />{tr("Toon op kaart")}</button>
              </div>
            </div>

            <Tabs defaultValue={defaultTab} className="flex-1">
              <div className="sticky top-0 z-10 border-b border-border bg-drawer/95 px-3 py-2 backdrop-blur">
                <TabsList className="grid h-10 w-full grid-cols-3 rounded-xl bg-surface-muted p-1">
                  <TabsTrigger value="overview" className="rounded-xl text-xs font-black">{tr("Overzicht")}</TabsTrigger>
                  <TabsTrigger value="route" className="rounded-xl text-xs font-black">Route</TabsTrigger>
                  <TabsTrigger value="analysis" className="rounded-xl text-xs font-black">{tr("Analyse")}</TabsTrigger>
                </TabsList>
              </div>

              <div className="p-3">
                {contractMessages.length > 0 && (
                  <div className="mb-4 rounded-xl border border-border bg-surface-muted p-3 text-xs text-muted-foreground">
                    <p className="mb-2 font-black uppercase tracking-wider text-muted-foreground">Datadekking</p>
                    <div className="space-y-1.5">
                      {contractMessages.slice(0, 3).map((message: UnsafeBackendPayload, index: number) => (
                        <p key={`${message.section || 'section'}-${index}`} className="flex gap-2 leading-relaxed">
                          <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-warning" />
                          <span>{String(message.message || '')}</span>
                        </p>
                      ))}
                    </div>
                  </div>
                )}
                <TabsContent value="overview" className="mt-0 space-y-4">
                  <div className="rounded-xl border border-border bg-surface p-4">
                    <div className="mb-4 flex items-center justify-between gap-3">
                      <div>
                        <p className="text-[10px] font-black uppercase tracking-widest text-muted-foreground">Realtime context</p>
                        <h3 className="mt-1 text-lg font-black text-foreground">{lifecycle}</h3>
                      </div>
                      <Badge className={cn(
                        "border-none px-3 py-1 font-black",
                        isCanceled ? "bg-danger/10 text-[color:hsl(var(--danger-text))]" : isDelayed ? "bg-warning/10 text-[color:hsl(var(--warning-text))]" : "bg-success/10 text-[color:hsl(var(--success-text))]"
                      )}>
                        {isCanceled ? 'Ritimpact' : isDelayed ? `+${delayMinutes}m` : 'Normaal'}
                      </Badge>
                    </div>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="rounded-xl bg-surface-muted p-4">
                        <p className="flex items-center gap-2 text-[10px] font-black uppercase tracking-widest text-muted-foreground">
                          <MapPin size={13} /> Nu
                        </p>
                        <p className="mt-2 truncate text-sm font-black text-foreground">{currentStopLabel}</p>
                      </div>
                      <div className="rounded-xl bg-surface-muted p-4">
                        <p className="flex items-center gap-2 text-[10px] font-black uppercase tracking-widest text-muted-foreground">
                          <ArrowRight size={13} /> Straks
                        </p>
                        <p className="mt-2 truncate text-sm font-black text-foreground">{nextStopLabel}</p>
                      </div>
                    </div>
                    <div className="mt-4 flex flex-wrap items-center gap-2 text-xs font-bold text-muted-foreground">
                      <span className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-1", isDelayed ? "bg-warning/10 text-[color:hsl(var(--warning-text))]" : "bg-success/10 text-[color:hsl(var(--success-text))]")}>
                        <Gauge size={13} /> {delayTrend.label}
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-full bg-surface-muted px-2.5 py-1">
                        <Clock size={13} /> {progressPct ? `${progressPct}% onderweg` : tr('Voortgang onbekend')}
                      </span>
                    </div>
                  </div>

                  {riskItems.length > 0 && (
                    <div className="rounded-2xl border border-warning/30 bg-warning/10 p-5">
                      <h3 className="mb-3 flex items-center gap-2 text-sm font-black uppercase tracking-wider text-[color:hsl(var(--warning-text))]">
                        <AlertTriangle size={16} />{tr("Risico's")}</h3>
                      <div className="space-y-3">
                        {riskItems.map((item, i) => (
                          <div key={`${item.label}-${i}`} className={cn(
                            "rounded-xl border bg-surface/75 p-3 text-sm text-foreground",
                            item.tone === 'rose' ? "border-danger/30" : "border-warning/30"
                          )}>
                            <p className="font-black">{item.label}</p>
                            <p className="mt-1 text-xs leading-relaxed opacity-80">{item.detail}</p>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="rounded-2xl border border-diagnostic/20 bg-diagnostic/10 p-5">
                    <div className="flex items-start justify-between gap-4">
                      <div>
                        <p className="text-[10px] font-black uppercase tracking-widest text-foreground">{tr("Systeemintelligentie")}</p>
                        <h3 className="mt-1 text-lg font-black text-foreground">{prediction}</h3>
                      </div>
                      <BrainCircuit className="text-diagnostic" size={22} />
                    </div>
                    <div className="mt-4 grid grid-cols-2 gap-3">
                      <div className="rounded-xl border border-border bg-surface p-4">
                        <div className="flex items-center gap-2">
                          <ShieldCheck className="text-[color:hsl(var(--success-text))]" size={17} />
                          <span className="text-xl font-black">{Math.round(reliabilityScore)}%</span>
                        </div>
                        <p className="mt-1 text-[10px] font-bold uppercase text-muted-foreground">{tr("Betrouwbaarheid")}</p>
                      </div>
                      <div className="rounded-xl border border-border bg-surface p-4">
                        <div className="flex items-center gap-2">
                          <TrendingUp className="text-diagnostic" size={17} />
                          <span className="text-xl font-black">{alerts.length}</span>
                        </div>
                        <p className="mt-1 text-[10px] font-bold uppercase text-muted-foreground">{tr("Meldingen")}</p>
                      </div>
                    </div>
                    <p className="mt-4 text-sm leading-relaxed text-muted-foreground">{explanation}</p>
                  </div>

                  {alerts.length > 0 && (
                    <div className="rounded-2xl border border-warning/30 bg-warning/10 p-5">
                      <h3 className="mb-3 flex items-center gap-2 text-sm font-black uppercase tracking-wider text-[color:hsl(var(--warning-text))]">
                        <AlertTriangle size={16} />{tr("Storingen")}</h3>
                      <div className="space-y-3">
                        {alerts.map((a: UnsafeBackendPayload, i: number) => (
                          <div key={stableTrainRowKey(a, i, 'train-alert')} className="text-sm text-foreground">
                            <p className="font-black">{a.header || a.title || tr('Melding')}</p>
                            {(a.body || a.description) && <p className="mt-1 text-xs leading-relaxed opacity-80">{a.body || a.description}</p>}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </TabsContent>

                <TabsContent value="route" className="mt-0">
                  {stops.length > 0 ? (
                    <div className="space-y-5">
                      <div className="rounded-2xl border border-border bg-surface p-4">
                        <div className="flex flex-wrap items-center justify-between gap-3">
                          <div>
                            <p className="text-[10px] font-black uppercase tracking-widest text-muted-foreground">{tr("Trajectstatus")}</p>
                            <p className="mt-1 text-sm font-black text-foreground">
                              {currentStopLabel} <span className="text-muted-foreground">-&gt;</span> {nextStopLabel}
                            </p>
                          </div>
                          <Badge className="border-none bg-surface-muted px-3 py-1 font-black text-muted-foreground">
                            {Math.min(leftCount, totalStops)}/{totalStops || stops.length}
                          </Badge>
                        </div>
                      </div>
                      <div className="relative pl-6 space-y-6 before:absolute before:left-[7px] before:top-2 before:bottom-2 before:w-[2px] before:bg-border">
                        {stops.map((stop: UnsafeBackendPayload, idx: number) => {
                        const isPassed = stop.left || stop.isPassed;
                        const stopDelay = delayFromFields(stop, [
                          ['dep_delay_min', 'minutes'],
                          ['departure_delay_min', 'minutes'],
                          ['arr_delay_min', 'minutes'],
                          ['arrival_delay_min', 'minutes'],
                          ['dep_delay_s', 'seconds'],
                          ['departure_delay', 'seconds'],
                          ['arr_delay_s', 'seconds'],
                          ['arrival_delay', 'seconds'],
                          ['delay'],
                        ]);
                        const name = stopName(stop);
                        const platform = stop.platform_actual || stop.platform_sched || stop.platform;
                        const isCurrent = idx === currentStopIndex && currentStopLabel === name;
                        const isNext = idx === nextStopIndex && nextStopLabel === name;
                        const delayChange = finiteNumber(stop.delay_change_min, 0);

                        return (
                          <div key={`${name}-${idx}`} className={cn("relative", isPassed && !isCurrent && "opacity-55")}>
                            <div className={cn(
                              "absolute -left-[23px] top-1.5 z-10 h-4 w-4 rounded-full border-2 border-drawer",
                              isCurrent ? "bg-success ring-4 ring-success/15" : isPassed ? "bg-border-strong" : "bg-primary ring-4 ring-primary/10"
                            )} />
                            <div className="flex items-start justify-between gap-4">
                              <div className="min-w-0">
                                <div className="flex min-w-0 flex-wrap items-center gap-2">
                                  <p className="truncate text-sm font-black text-foreground">{name}</p>
                                  {isCurrent && <Badge className="border-none bg-success/10 px-2 py-0.5 text-[9px] font-black text-[color:hsl(var(--success-text))]">nu</Badge>}
                                  {!isCurrent && isNext && <Badge className="border-none bg-primary/10 px-2 py-0.5 text-[9px] font-black text-foreground">volgende</Badge>}
                                </div>
                                <p className="mt-1 text-[10px] font-bold uppercase text-muted-foreground">
                                  Spoor {platform || '-'}{stop.platform_changed ? ' gewijzigd' : ''} - bezetting {occupancyLabel(stop.occupancy, stop.occupancy_source)}
                                </p>
                              </div>
                              <div className="shrink-0 text-right">
                                <p className="font-mono text-sm font-black">{formatStopTime(stop, 'dep')}</p>
                                {stopDelay > 0 && <p className="text-[10px] font-black text-[color:hsl(var(--warning-text))]">+{stopDelay}m</p>}
                                {delayChange > 0.5 && <p className="text-[10px] font-black text-[color:hsl(var(--danger-text))]">+{delayChange.toFixed(1)}m erbij</p>}
                                {delayChange < -0.5 && <p className="text-[10px] font-black text-[color:hsl(var(--success-text))]">{delayChange.toFixed(1)}m herstel</p>}
                              </div>
                            </div>
                          </div>
                        );
                        })}
                      </div>
                    </div>
                  ) : (
                    <div className="rounded-2xl border border-border bg-surface p-5">
                      <div className="mb-4 flex items-center justify-between gap-3">
                        <div>
                          <p className="text-[10px] font-black uppercase tracking-widest text-muted-foreground">{tr("Traject beperkt beschikbaar")}</p>
                          <h3 className="mt-1 text-lg font-black text-foreground">{origin} -&gt; {destination}</h3>
                        </div>
                        <Route className="text-diagnostic" size={22} />
                      </div>
                      {routeFallbackStops.length > 1 ? (
                        <div className="flex flex-wrap items-center gap-2 text-sm font-black text-foreground">
                          {routeFallbackStops.map((label, index) => (
                            <React.Fragment key={`${label}-${index}`}>
                              {index > 0 && <ArrowRight size={14} className="text-muted-foreground" />}
                              <span className="rounded-xl bg-surface-muted px-3 py-2">{label}</span>
                            </React.Fragment>
                          ))}
                        </div>
                      ) : (
                        <p className="rounded-xl bg-surface-muted p-4 text-sm font-bold text-muted-foreground">{tr("Geen halte-informatie beschikbaar. Live context blijft beperkt tot de gekende ritrichting.")}</p>
                      )}
                      <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
                        {totalStops ? `De backend meldt ${totalStops} haltes, maar leverde geen detailstops mee.` : tr('Er is geen stoplijst voor deze rit meegestuurd.')}
                      </p>
                    </div>
                  )}
                </TabsContent>

                <TabsContent value="analysis" className="mt-0 space-y-5">
                  {(unified?.insights?.delay_generators?.length > 0 || unified?.insights?.delay_absorbers?.length > 0) && (
                    <div className="space-y-4">
                      {unified.insights.delay_generators?.length > 0 && (
                        <div>
                          <p className="mb-2 text-[10px] font-black uppercase tracking-widest text-[color:hsl(var(--danger-text))]">Probleemzones</p>
                          <div className="space-y-2">
                            {unified.insights.delay_generators.map((s: UnsafeBackendPayload, i: number) => (
                              <div key={stableTrainRowKey(s, i, 'delay-generator')} className="flex items-center justify-between rounded-xl bg-danger/10 px-3 py-2 text-xs">
                                <span className="font-bold text-foreground">{s.stop_name || s.standard_name}</span>
                                <span className="font-black text-[color:hsl(var(--danger-text))]">+{Number(s.avg_delay_change_min ?? 0).toFixed(1)}m gem.</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                      {unified.insights.delay_absorbers?.length > 0 && (
                        <div>
                          <p className="mb-2 text-[10px] font-black uppercase tracking-widest text-[color:hsl(var(--success-text))]">Herstelzones</p>
                          <div className="space-y-2">
                            {unified.insights.delay_absorbers.map((s: UnsafeBackendPayload, i: number) => (
                              <div key={stableTrainRowKey(s, i, 'delay-absorber')} className="flex items-center justify-between rounded-xl bg-success/10 px-3 py-2 text-xs">
                                <span className="font-bold text-foreground">{s.stop_name || s.standard_name}</span>
                                <span className="font-black text-[color:hsl(var(--success-text))]">{Number(s.avg_delay_change_min ?? 0).toFixed(1)}m gem.</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {(wagonCount > 0 || fac.has_bike || fac.has_toilet || fac.has_ac || fac.has_bar || fac.has_prm || fac.has_quiet_zone) && (
                    <div className="rounded-2xl border border-border bg-surface p-5">
                      <div className="mb-4 flex items-center justify-between gap-3">
                        <div>
                          <p className="text-[10px] font-black uppercase tracking-widest text-muted-foreground">Samenstelling</p>
                          <p className="text-sm font-black text-foreground">{wagonCount || units.length || 0} wagons</p>
                        </div>
                        <Zap className="text-warning" size={20} />
                      </div>

                      {(units.length > 0 || wagonCount > 0) && (
                        <div className="mb-4">
                          <TrainComposition composition={comp as UnsafeBackendPayload} wagonFallback={wagonCount} />
                        </div>
                      )}

                      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                        {[
                          { key: 'has_bike', label: 'Fiets', icon: Bike },
                          { key: 'has_toilet', label: 'Toilet', icon: Toilet },
                          { key: 'has_ac', label: 'Airco', icon: Snowflake },
                          { key: 'has_bar', label: 'Bar', icon: Coffee },
                          { key: 'has_prm', label: 'PRM', icon: Accessibility },
                          { key: 'has_quiet_zone', label: 'Stilte', icon: VolumeX },
                        ].map((feature) => {
                          const Icon = feature.icon;
                          const active = Boolean((fac as UnsafeBackendPayload)[feature.key]);
                          return (
                            <div key={feature.key} className={cn(
                              'flex items-center gap-2 rounded-xl p-2.5 text-xs font-bold',
                              active ? 'bg-success/10 text-[color:hsl(var(--success-text))]' : 'bg-surface-muted text-muted-foreground'
                            )}>
                              <Icon size={14} /> {feature.label}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {!(unified?.insights?.delay_generators?.length || unified?.insights?.delay_absorbers?.length || wagonCount > 0) && (
                    <p className="rounded-2xl bg-surface-muted p-8 text-center text-sm font-bold text-muted-foreground">{tr("Geen aanvullende analyse beschikbaar voor deze rit.")}</p>
                  )}
                </TabsContent>
              </div>
            </Tabs>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
};

export default TrainDetailSheet;
