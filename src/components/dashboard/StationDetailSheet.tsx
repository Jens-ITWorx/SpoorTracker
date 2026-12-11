"use client";

import React, { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Badge } from "@/components/ui/badge";
import { MapPin, TrainFront, TrendingUp, AlertTriangle, ArrowRight, Activity, ParkingCircle, Bike, Bus, Accessibility, Ticket, Lock, CarTaxiFront, Clock, X, RadioTower, Gauge, Signal, Loader2, RefreshCw } from 'lucide-react';
import { useStationPage, useStationRuntime } from '@/api/hooks';
import { cn } from '@/lib/utils';
import { normalizeDelayFromSource, normalizeTrain, unwrapRows } from '@/lib/normalize';
import { railStatusClass, railStatusView } from '@/lib/rail-status';
import { bestDepartureDisplay } from '@/lib/time';
import { tr } from "@/lib/phrases";
import { ErrorState, LoadingWorkspace } from '@/components/platform/primitives';
import StationTrends from './StationTrends';

interface StationDetailSheetProps {
  stationName: string;
  onClose: () => void;
}

const serviceLabels: Record<string, { label: string; icon: React.ElementType }> = {
  ticket_vending_machine: { label: 'Ticketautomaat', icon: Ticket },
  luggage_lockers: { label: 'Bagagekluizen', icon: Lock },
  free_parking: { label: 'Gratis parking', icon: ParkingCircle },
  taxi: { label: 'Taxi', icon: CarTaxiFront },
  bicycle_spots: { label: 'Fietsparking', icon: Bike },
  blue_bike: { label: 'Blue-bike', icon: Bike },
  bus: { label: 'Bus', icon: Bus },
  tram: { label: 'Tram', icon: Bus },
  metro: { label: 'Metro', icon: Bus },
  wheelchair_available: { label: 'Rolstoeltoegankelijk', icon: Accessibility },
  ramp: { label: 'Helling', icon: Accessibility },
  disabled_parking_spots: { label: 'Mindervalidenparking', icon: ParkingCircle },
  elevated_platform: { label: tr('Verhoogd perron'), icon: Accessibility },
  escalator_up: { label: 'Roltrap omhoog', icon: Accessibility },
  escalator_down: { label: 'Roltrap omlaag', icon: Accessibility },
  elevator_platform: { label: tr('Lift naar perron'), icon: Accessibility },
  audio_induction_loop: { label: 'Ringleiding', icon: Accessibility },
};

function stableStationRowKey(row: UnsafeBackendPayload, index: number, prefix = 'station-row'): string {
  const value = row?.id ?? row?.key ?? row?.title ?? row?.description ?? row?.origin ?? row?.from ?? row?.destination ?? row?.to ?? row?.name ?? row?.label;
  const normalized = String(value ?? '').trim().replace(/\s+/g, '-').toLowerCase();
  return `${prefix}-${normalized || index}`;
}

function stationDisplayName(page: UnsafeBackendPayload, fallback: string): string {
  const raw = page?.station;
  if (typeof raw === 'string') return raw;
  return raw?.name || raw?.display_name || page?.name || page?.display_name || fallback;
}

function stationId(page: UnsafeBackendPayload): string {
  const raw = page?.station;
  if (typeof raw === 'object' && raw) return raw.id || raw.station_id || '';
  return page?.station_id || page?.id || '';
}

function coordinate(page: UnsafeBackendPayload, key: 'lat' | 'lon') {
  const raw = page?.station;
  return raw?.[key] ?? page?.[key];
}

function todayOpeningHours(facilities: UnsafeBackendPayload) {
  const days = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];
  const key = days[new Date().getDay()];
  const hours = facilities?.opening_hours?.[key];
  if (!Array.isArray(hours) || !hours[0] || !hours[1]) return 'Geen loketuren gekend';
  return `${hours[0]} – ${hours[1]}`;
}

function unwrapRuntimePayload(payload: UnsafeBackendPayload): UnsafeBackendPayload {
  return payload?.data ?? payload ?? {};
}


function numericPercent(value: UnsafeBackendPayload): number | null {
  if (value == null) return null;
  if (typeof value === 'number') return Number.isFinite(value) ? Math.round(value) : null;
  if (typeof value === 'string') {
    const parsed = Number(value.replace('%', '').trim());
    return Number.isFinite(parsed) ? Math.round(parsed) : null;
  }
  if (typeof value === 'object') {
    const record = value as Record<string, UnsafeBackendPayload>;
    return numericPercent(record.score ?? record.value ?? record.percent ?? record.percentage ?? record.reliability ?? record.reliability_score);
  }
  return null;
}

function runtimeDelayMinutes(train: UnsafeBackendPayload): number {
  return normalizeDelayFromSource(train);
}

function runtimeTrainLabel(train: UnsafeBackendPayload): string {
  return String(train?.shortname || train?.train_type || train?.type || train?.train_id || train?.id || tr('TREIN')).replace('BE.NMBS.', '');
}

function runtimeStationMatchLabel(train: UnsafeBackendPayload): string {
  const match = String(train?.station_match || train?.match || '').toLowerCase();
  if (match === 'current_stop') return 'aan perron';
  if (match === 'next_stop') return 'volgende halte';
  if (match === 'previous_stop') return 'net vertrokken';
  if (match === 'origin') return 'vertrekstation';
  if (match === 'destination') return 'bestemming';
  return 'live gekoppeld';
}

function formatRuntimeAge(train: UnsafeBackendPayload): string {
  const age = Number(train?.freshness_s ?? train?.age_seconds ?? train?.seconds_since_update);
  if (!Number.isFinite(age)) return '';
  if (age < 60) return `${Math.max(0, Math.round(age))}s geleden`;
  return `${Math.round(age / 60)}m geleden`;
}

const StationPanel = ({ stationName, onClose }: StationDetailSheetProps) => {
  const navigate = useNavigate();
  const [tab, setTab] = useState<'departures' | 'operations' | 'info'>('departures');
  const { data, isLoading, isError, isFetching, refetch } = useStationPage(stationName, 'board');
  const [historyRequested, setHistoryRequested] = useState(false);
  const info = useStationPage(tab === 'info' ? stationName : '', 'info');
  const overview = useStationPage(tab === 'info' && historyRequested ? stationName : '', 'overview');
  const { data: runtimeData, isFetching: runtimeFetching } = useStationRuntime(stationName, 30);

  const page = (tab === 'info' ? info.data ?? data : data) as UnsafeBackendPayload;
  const availability = (page?.availability || {}) as Record<string, boolean>;
  const missingReasons = (page?.missing_reasons || {}) as Record<string, string>;
  const contractMessages = unwrapRows(page?.messages, ['messages', 'data', 'items', 'rows']).filter((item: UnsafeBackendPayload) => item?.message);
  const boards = page?.boards || page?.raw?.board || {};
  const stationLabel = stationDisplayName(page, stationName);
  const sid = stationId(page);
  const reliability = numericPercent(page?.reliability ?? page?.station?.reliability_score ?? page?.summary?.reliability_score);
  const facilities = page?.facilities || {};
  const historical = overview.data || page;
  const summary = historical?.summary || historical?.intelligence?.stats || {};
  const intelligence = historical?.intelligence || {};
  const alerts = unwrapRows(page?.alerts || page?.disturbances, ['alerts', 'disturbances', 'data', 'items', 'rows']);
  const trendingRoutes = unwrapRows(historical?.trending_routes, ['trending_routes', 'routes', 'data', 'items', 'rows']);
  const busyHours = unwrapRows(historical?.busy_hours || intelligence?.busy_hours, ['busy_hours', 'hours', 'data', 'items', 'rows']);
  const platformChanges = unwrapRows(page?.platform_changes || page?.platform_intel?.changes, ['changes', 'platform_changes', 'data', 'items', 'rows']);
  const availableServices = unwrapRows(facilities?.available_services, ['available_services', 'services', 'data', 'items', 'rows']);
  const runtimePayload = unwrapRuntimePayload(runtimeData);
  const embeddedRuntime = page?.runtime_context || {};
  const runtimeContext = Object.keys(runtimePayload || {}).length ? runtimePayload : embeddedRuntime;
  const runtimeInsights = runtimeContext?.insights || {};
  const runtimeWarnings = unwrapRows(runtimeContext?.warnings, ['warnings', 'data', 'items', 'rows']).length ? unwrapRows(runtimeContext?.warnings, ['warnings', 'data', 'items', 'rows']) : unwrapRows(page?.runtime_warnings, ['warnings', 'runtime_warnings', 'data', 'items', 'rows']);
  const runtimeTrains = unwrapRows(runtimeContext?.trains || runtimeContext, ['trains', 'vehicles', 'rows', 'data', 'items']);
  const activeRuntimeCount = Number(runtimeInsights.active_count ?? runtimeContext?.count ?? runtimeTrains.length ?? 0);
  const delayedRuntimeCount = Number(runtimeInsights.delayed_count ?? runtimeTrains.filter((train: UnsafeBackendPayload) => runtimeDelayMinutes(train) > 0).length);
  const delayDensity = Number(runtimeInsights.delay_density ?? (activeRuntimeCount ? delayedRuntimeCount / activeRuntimeCount : 0));

  const departures: UnsafeBackendPayload[] = useMemo(() => {
    const raw = unwrapRows(boards?.departures, ['departures', 'data', 'items', 'rows']).length ? unwrapRows(boards?.departures, ['departures', 'data', 'items', 'rows']) : unwrapRows(page?.departures, ['departures', 'data', 'items', 'rows']);
    const stationKey = stationLabel.trim().toLowerCase();
    const seen = new Map<string, UnsafeBackendPayload>();
    raw.map(normalizeTrain).forEach((train: UnsafeBackendPayload) => {
      const destination = String(train.to || train.direction || '').trim();
      if (!destination || destination.toLowerCase() === stationKey) return;
      const trainNo = String(train.trainNum || train.id || train.shortname || '').replace('BE.NMBS.', '');
      const key = `${trainNo || destination}|${train.time || train.departure_time || train.sched_dep_ts || ''}|${destination}`.toLowerCase();
      const current = seen.get(key);
      const currentStatus = railStatusView(current || {});
      const trainStatus = railStatusView(train);
      if (!current || (!current.platform && train.platform) || (!currentStatus.delayed && trainStatus.delayed)) {
        seen.set(key, train);
      }
    });
    return Array.from(seen.values()).sort((a: UnsafeBackendPayload, b: UnsafeBackendPayload) => {
      const ta = String(a.time || a.departure_time || '99:99').slice(0, 5);
      const tb = String(b.time || b.departure_time || '99:99').slice(0, 5);
      return ta.localeCompare(tb);
    });
  }, [boards?.departures, page?.departures, stationLabel]);

  return (
    <Sheet open={!!stationName} onOpenChange={open => !open && onClose()}>
      <SheetContent hideClose className="spoor-side-sheet-compact spoor-bottom-safe sm:max-w-xl overflow-y-auto border-l border-slate-200 dark:border-slate-800 p-0">
        <SheetTitle className="sr-only">{`Stationdetails ${stationLabel}`}</SheetTitle>
        {isLoading ? (
          <div className="flex h-full flex-col bg-slate-50 dark:bg-slate-950">
            <div className="relative shrink-0 bg-gradient-to-br from-slate-900 to-slate-800 p-5 text-white sm:p-6">
              <button type="button" onClick={onClose} className="spoor-sheet-close" aria-label="Sluit detailpaneel"><X size={16} /></button>
              <div className="flex items-center gap-3">
                <div className="rounded-xl bg-blue-500/20 p-2"><MapPin className="text-blue-300" size={22} /></div>
                <div><h2 className="text-xl font-black tracking-tight sm:text-2xl">{stationName}</h2><p className="text-sm text-slate-400">Stationgegevens ophalen</p></div>
              </div>
            </div>
            <LoadingWorkspace className="flex-1" descriptionClassName="max-w-sm" title={tr("Live vertrekbord en stationinformatie laden")}
              description={tr("Je kunt het paneel intussen sluiten; de kaart en navigatie blijven beschikbaar.")} />
          </div>
        ) : isError && !data ? (
          <div className="flex h-full flex-col bg-slate-50 dark:bg-slate-950">
            <div className="relative shrink-0 bg-gradient-to-br from-slate-900 to-slate-800 p-5 text-white sm:p-6">
              <button type="button" onClick={onClose} className="spoor-sheet-close" aria-label="Sluit detailpaneel"><X size={16} /></button>
              <h2 className="text-xl font-black tracking-tight sm:text-2xl">{stationName}</h2>
              <p className="mt-1 text-sm text-slate-400">Stationdetails</p>
            </div>
            <div className="flex flex-1 flex-col items-center gap-8 overflow-y-auto p-6">
              <div className="max-w-sm pt-6 text-center">
                <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300"><AlertTriangle size={22} /></span>
                <h3 className="mt-4 text-lg font-black text-slate-900 dark:text-white">Stationgegevens niet beschikbaar</h3>
                <p className="mt-2 text-sm leading-relaxed text-slate-500">De live bron antwoordde niet op tijd. Probeer opnieuw zonder de kaart te verlaten.</p>
                <button type="button" onClick={() => refetch()} disabled={isFetching} className="mt-5 inline-flex h-10 items-center gap-2 rounded-xl bg-blue-600 px-4 text-sm font-black text-white hover:bg-blue-700 disabled:opacity-60">
                  {isFetching ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />} Opnieuw proberen
                </button>
              </div>
              {/* Trends komen uit de eigen historiek, niet uit de live bron: toon ze ook als die faalt. */}
              <div className="w-full max-w-md">
                <StationTrends station={stationName} />
              </div>
            </div>
          </div>
        ) : (
          <div className="flex flex-col h-full">
            <div className="relative shrink-0 overflow-hidden bg-gradient-to-br from-slate-900 to-slate-800 p-5 text-white sm:p-6">
              <button type="button" onClick={onClose} className="spoor-sheet-close" aria-label="Sluit detailpaneel">
                <X size={16} />
              </button>
              <div className="flex items-center gap-3 mb-2">
                <div className="p-2 bg-blue-500/20 rounded-xl">
                  <MapPin className="text-blue-300" size={22} />
                </div>
                <div>
                  <h2 className="text-xl font-black tracking-tight sm:text-2xl">{stationLabel}</h2>
                  <p className="text-slate-400 text-sm">{sid || facilities?.address?.city || tr('Belgisch spoorstation')}</p>
                </div>
              </div>
              <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-xl bg-white/10 p-2.5">
                  <p className="text-[9px] uppercase tracking-widest text-slate-400 font-bold">{tr("Volgende")}</p>
                  <p className="text-lg font-black">{departures[0]?.time || '—'}</p>
                </div>
                <div className="rounded-xl bg-white/10 p-2.5">
                  <p className="text-[9px] uppercase tracking-widest text-slate-400 font-bold">{tr("Live bord")}</p>
                  <p className="text-lg font-black">{departures.length}</p>
                </div>
                <div className="rounded-xl bg-white/10 p-2.5">
                  <p className="text-[9px] uppercase tracking-widest text-slate-400 font-bold">{tr("Live treinen")}</p>
                  <p className="text-lg font-black">{Number.isFinite(activeRuntimeCount) ? activeRuntimeCount : runtimeTrains.length || '-'}</p>
                </div>
                <div className="rounded-xl bg-white/10 p-2.5">
                  <p className="text-[9px] uppercase tracking-widest text-slate-400 font-bold">{tr("Betrouwbaar")}</p>
                  <p className={cn('text-lg font-black', reliability >= 90 ? 'text-emerald-400' : reliability >= 75 ? 'text-amber-400' : reliability ? 'text-rose-400' : 'text-white')}>
                    {reliability != null ? `${reliability}%` : '—'}
                  </p>
                </div>
              </div>
            </div>

            {alerts.length > 0 && (
              <div className="bg-amber-50 dark:bg-amber-900/20 border-b border-amber-200 dark:border-amber-800 px-6 py-3 shrink-0">
                {alerts.slice(0, 2).map((a: UnsafeBackendPayload, i: number) => (
                  <div key={stableStationRowKey(a, i, 'alert')} className="flex items-start gap-2 text-sm text-amber-800 dark:text-amber-200">
                    <AlertTriangle size={14} className="mt-0.5 shrink-0" />
                    <span>{a.title || a.header || a.description || String(a)}</span>
                  </div>
                ))}
              </div>
            )}

            <div className="flex border-b border-slate-200 dark:border-slate-800 shrink-0">
              {(['departures', 'operations', 'info'] as const).map(t => (
                <button type="button"
                  key={t}
                  aria-pressed={tab === t}
                  onClick={() => setTab(t)}
                  className={cn(
                    'flex-1 py-3 text-xs font-bold uppercase tracking-wider transition-colors',
                    tab === t
                      ? 'border-b-2 border-blue-500 text-blue-600 dark:text-blue-400'
                      : 'text-slate-400 hover:text-slate-600 dark:hover:text-slate-200'
                  )}
                >
                  {t === 'departures' ? tr('Vertrek & passages') : t === 'operations' ? tr('Live treinen') : 'Info'}
                  {t === 'departures' && departures.length > 0 && (
                    <span className="ml-1 text-[10px] opacity-60">({departures.length})</span>
                  )}
                  {t === 'operations' && runtimeTrains.length > 0 && (
                    <span className="ml-1 text-[10px] opacity-60">({runtimeTrains.length})</span>
                  )}
                </button>
              ))}
            </div>

            <div className="flex-1 overflow-y-auto">
              {contractMessages.length > 0 && (
                <div className="mx-4 mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900/70 dark:text-slate-300">
                  <p className="mb-2 font-black uppercase tracking-wider text-slate-400">Datadekking</p>
                  <div className="space-y-1.5">
                    {contractMessages.slice(0, 3).map((message: UnsafeBackendPayload, index: number) => (
                      <p key={`${message.section || 'section'}-${index}`} className="flex gap-2 leading-relaxed">
                        <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" />
                        <span>{String(message.message || '')}</span>
                      </p>
                    ))}
                  </div>
                </div>
              )}
              {tab === 'departures' && (
                !departures.length && page?.meta?.board_status?.departures === 'unavailable' ? (
                  <ErrorState className="m-4" title={tr("Het vertrekbord is tijdelijk niet beschikbaar.")} retry={() => void refetch()} />
                ) : !departures.length ? (
                  <div className="py-8 text-center text-slate-400">
                    <TrainFront size={32} className="mx-auto opacity-20 mb-3" />
                    <p className="text-sm">{missingReasons.departures || tr('Geen live vertrekken beschikbaar.')}</p>
                    <p className="text-xs mt-1">{missingReasons.liveboard || tr('De backend toont momenteel geen actieve of eerstvolgende ritten voor dit station.')}</p>
                  </div>
                ) : (
                  <div className="divide-y divide-slate-50 dark:divide-slate-800">
                    {departures.slice(0, 36).map((train: UnsafeBackendPayload, i: number) => (
                      <div key={`${train.id}-${train.time}-${i}`} className="flex items-center gap-3 px-4 py-2.5 hover:bg-slate-50 dark:hover:bg-slate-800/30">
                        <div className="w-8 h-8 rounded-xl bg-slate-100 dark:bg-slate-800 flex items-center justify-center shrink-0">
                          <span className="text-[9px] font-black text-slate-500">{train.type || 'IC'}</span>
                        </div>
                        <div className="flex-1 min-w-0">
                          <p className="font-bold text-sm text-slate-900 dark:text-white truncate">{train.to || train.direction || '—'}</p>
                          <p className="text-[10px] text-slate-400 flex items-center gap-2">
                            <span>{String(train.trainNum || train.id || '').replace('BE.NMBS.', '')}</span>
                            {train.canceled && <span className="text-rose-500 font-bold">afgeschaft</span>}
                          </p>
                        </div>
                        <div className="text-right shrink-0">
                          <p className="font-mono font-bold text-sm text-slate-700 dark:text-slate-300">{bestDepartureDisplay(train, '—')}</p>
                          {(() => {
                            const status = railStatusView(train);
                            return (
                              <p className={cn("text-[10px] font-bold", railStatusClass(status, 'text'))}>
                                {status.delayed ? `+${status.delayMinutes}m` : status.canceled ? 'afgeschaft' : status.stale ? 'verouderd' : tr('op tijd')}
                              </p>
                            );
                          })()}
                        </div>
                        <Badge variant="outline" className="text-[10px] font-bold shrink-0">Spoor {train.platform || '?'}</Badge>
                      </div>
                    ))}
                  </div>
                )
              )}

              {tab === 'operations' && (
                <div className="p-6 space-y-5">
                  <div className="grid grid-cols-2 gap-3">
                    {[
                      { label: tr('Actieve treinen'), val: Number.isFinite(activeRuntimeCount) ? activeRuntimeCount : runtimeTrains.length || 0, icon: RadioTower },
                      { label: tr('Vertraagd'), val: Number.isFinite(delayedRuntimeCount) ? delayedRuntimeCount : 0, icon: AlertTriangle },
                      { label: 'Aandeel vertraagd', val: `${Math.round(Math.max(0, Number.isFinite(delayDensity) ? delayDensity : 0) * 100)}%`, icon: Gauge },
                      { label: tr('Max vertraging'), val: `${Math.round(Number(runtimeInsights.max_delay_minutes ?? 0))}m`, icon: Signal },
                    ].map(item => {
                      const Icon = item.icon;
                      return (
                        <div key={item.label} className="bg-slate-50 dark:bg-slate-800 rounded-xl p-4">
                          <div className="flex items-center gap-2 mb-1 text-slate-400">
                            <Icon size={13} />
                            <p className="text-[10px] font-bold uppercase tracking-widest">{item.label}</p>
                          </div>
                          <p className="text-xl font-black text-slate-900 dark:text-white">{item.val}</p>
                        </div>
                      );
                    })}
                  </div>

                  {runtimeWarnings.length > 0 && (
                    <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 dark:border-amber-900/60 dark:bg-amber-950/20">
                      <p className="mb-3 flex items-center gap-2 text-[10px] font-black uppercase tracking-widest text-amber-700 dark:text-amber-300">
                        <AlertTriangle size={14} />{tr("Live waarschuwingen")}</p>
                      <div className="space-y-2">
                        {runtimeWarnings.slice(0, 4).map((warning: UnsafeBackendPayload, index: number) => (
                          <div key={`${warning?.code || warning?.type || 'warning'}-${index}`} className="text-sm text-amber-900 dark:text-amber-100">
                            <p className="font-bold">{warning?.title || warning?.code || warning?.type || 'Aandachtspunt'}</p>
                            {(warning?.message || warning?.description) && (
                              <p className="text-xs opacity-80">{warning.message || warning.description}</p>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {runtimeFetching && runtimeTrains.length === 0 ? (
                    <div className="py-14 text-center text-slate-400">
                      <div className="mx-auto mb-3 h-9 w-9 animate-spin rounded-full border-b-2 border-blue-500" />
                      <p className="text-sm">Runtimecontext wordt opgehaald.</p>
                    </div>
                  ) : runtimeTrains.length === 0 ? (
                    <div className="rounded-2xl bg-slate-50 p-8 text-center text-slate-400 dark:bg-slate-800">
                      <RadioTower size={30} className="mx-auto mb-3 opacity-30" />
                      <p className="text-sm font-bold text-slate-600 dark:text-slate-300">{missingReasons.runtime || tr('Geen actieve runtime-matches')}</p>
                      <p className="mt-1 text-xs">{tr("De centrale registry koppelt momenteel geen live trein aan dit station.")}</p>
                    </div>
                  ) : (
                    <div>
                      <div className="mb-3 flex items-center justify-between">
                        <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">{tr("Actieve treincontext")}</p>
                        <Badge variant="secondary" className="text-[10px] font-bold">
                          {runtimeTrains.length} matches
                        </Badge>
                      </div>
                      <div className="space-y-2">
                        {runtimeTrains.slice(0, 24).map((train: UnsafeBackendPayload, index: number) => {
                          const delay = runtimeDelayMinutes(train);
                          const age = formatRuntimeAge(train);
                          return (
                            <div key={`${train.train_id || train.id || train.shortname}-${index}`} className="rounded-2xl border border-slate-100 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                              <div className="flex items-start gap-3">
                                <div className={cn(
                                  'flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-[9px] font-black',
                                  delay > 0 ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-200' : 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-200'
                                )}>
                                  {runtimeTrainLabel(train)}
                                </div>
                                <div className="min-w-0 flex-1">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <p className="truncate text-sm font-black text-slate-900 dark:text-white">
                                      {train.destination || train.to || train.next_stop || train.direction || tr('Bestemming onbekend')}
                                    </p>
                                    <Badge variant="outline" className="text-[10px] font-bold">
                                      {runtimeStationMatchLabel(train)}
                                    </Badge>
                                  </div>
                                  <p className="mt-1 text-[11px] text-slate-500">
                                    {train.current_stop || train.previous_stop || tr('positie onbekend')}
                                    {train.next_stop && train.next_stop !== train.current_stop ? ` -> ${train.next_stop}` : ''}
                                  </p>
                                </div>
                                <div className="shrink-0 text-right">
                                  {delay > 0 ? (
                                    <p className="text-sm font-black text-amber-600">+{delay}m</p>
                                  ) : (
                                    <p className="text-sm font-black text-emerald-600">{tr("op tijd")}</p>
                                  )}
                                  {age && <p className="text-[10px] font-bold text-slate-400">{age}</p>}
                                </div>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {tab === 'info' && !info.data && (info.isError
                ? <ErrorState className="m-4" title={tr("Stationinformatie kon niet worden geladen.")} retry={() => void info.refetch()} />
                : <LoadingWorkspace title={tr("Stationinformatie ophalen")} />)}
              {tab === 'info' && info.data && (
                <div className="p-6 space-y-5">
                  <div className="bg-slate-50 dark:bg-slate-800 rounded-2xl p-5">
                    <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">{tr("Station")}</p>
                    <p className="font-semibold text-foreground">{stationLabel}</p>
                    {(facilities?.address?.street || facilities?.address?.city) && (
                      <p className="text-xs text-slate-500 mt-3 flex items-center gap-2">
                        <MapPin size={13} /> {[facilities.address.street, facilities.address.zip, facilities.address.city].filter(Boolean).join(', ')}
                      </p>
                    )}
                    <button type="button"
                      onClick={() => { onClose(); navigate(`/map?station=${encodeURIComponent(stationLabel)}`); }}
                      className="mt-4 inline-flex items-center gap-2 rounded-xl bg-blue-600 hover:bg-blue-700 px-4 py-2 text-xs font-black uppercase tracking-wider text-white transition-colors"
                    >
                      <MapPin size={14} />{tr("Toon station op kaart")}</button>
                  </div>

                  {info.data.meta?.history_status === 'deferred' && !overview.data && (
                    overview.isError
                      ? <ErrorState title={tr("Stationhistoriek kon niet worden geladen.")} retry={() => void overview.refetch()} />
                      : <button type="button" disabled={overview.isFetching} onClick={() => setHistoryRequested(true)}
                          className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-border bg-surface px-3 text-sm font-semibold text-foreground">
                          {overview.isFetching ? <Loader2 size={16} className="animate-spin" /> : <TrendingUp size={16} />}
                          {overview.isFetching ? tr("Stationhistoriek ophalen") : tr("Toon stationhistoriek")}
                        </button>
                  )}
                  <div className="grid grid-cols-2 gap-3">
                    {[
                      { label: tr('Ritten historiek'), val: summary.total ?? intelligence?.stats?.total ?? '—', icon: Activity },
                      { label: tr('Op tijd'), val: summary.pct_on_time != null ? `${summary.pct_on_time}%` : intelligence?.stats?.pct_on_time != null ? `${intelligence.stats.pct_on_time}%` : '—', icon: TrendingUp },
                      { label: tr('Gem. vertraging'), val: summary.avg_peak_delay_min != null ? `${summary.avg_peak_delay_min}m` : summary.avg_delay_min != null ? `${summary.avg_delay_min}m` : '—', icon: Clock },
                      { label: tr('Perronwijzigingen'), val: page?.meta?.platform_changes_status === 'unavailable' ? '—' : platformChanges.length, icon: AlertTriangle },
                    ].map(s => {
                      const Icon = s.icon;
                      return (
                        <div key={s.label} className="bg-slate-50 dark:bg-slate-800 rounded-xl p-4">
                          <div className="flex items-center gap-2 mb-1 text-slate-400">
                            <Icon size={13} />
                            <p className="text-[10px] font-bold uppercase tracking-widest">{s.label}</p>
                          </div>
                          <p className="text-xl font-black text-slate-900 dark:text-white">{s.val}</p>
                        </div>
                      );
                    })}
                  </div>

                  <StationTrends station={stationLabel} />

                  <div>
                    <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-3">Faciliteiten</p>
                    {availableServices.length > 0 ? (
                      <div className="grid grid-cols-2 gap-2">
                        {availableServices.slice(0, 12).map((key: string) => {
                          const meta = serviceLabels[key] || { label: key.replace(/_/g, ' '), icon: Activity };
                          const Icon = meta.icon;
                          return (
                            <div key={key} className="flex items-center gap-2 rounded-xl bg-slate-50 dark:bg-slate-800 px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">
                              <Icon size={14} className="text-blue-500 shrink-0" />
                              <span className="truncate">{meta.label}</span>
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="text-sm text-slate-400 bg-slate-50 dark:bg-slate-800 rounded-xl p-4">{missingReasons.facilities || tr('Geen faciliteiteninformatie beschikbaar voor dit station.')}</p>
                    )}
                  </div>

                  <div className="bg-slate-50 dark:bg-slate-800 rounded-xl p-4">
                    <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">{tr("Loket / verkoop vandaag")}</p>
                    <p className="text-sm font-bold text-slate-700 dark:text-slate-300">{todayOpeningHours(facilities)}</p>
                  </div>

                  {trendingRoutes.length > 0 && (
                    <div>
                      <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-3">{tr("Belangrijke verbindingen")}</p>
                      <div className="space-y-2">
                        {trendingRoutes.slice(0, 5).map((r: UnsafeBackendPayload, i: number) => (
                          <div key={stableStationRowKey(r, i, 'route')} className="flex items-center justify-between rounded-xl bg-slate-50 dark:bg-slate-800 px-4 py-3">
                            <div className="text-sm font-bold text-slate-700 dark:text-slate-300 truncate">
                              {r.origin || r.from || stationLabel} <ArrowRight size={13} className="inline mx-1 opacity-40" /> {r.destination || r.dest || r.to || r.dest_name || '—'}
                            </div>
                            <Badge variant="secondary" className="text-[10px] shrink-0">{r.count ?? r.cnt ?? r.total ?? '—'}</Badge>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {busyHours.length > 0 && (
                    <div>
                      <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-3">Drukke momenten</p>
                      <div className="space-y-2">
                        {busyHours.slice(0, 6).map((h: UnsafeBackendPayload, i: number) => {
                          const count = Number(h.count ?? h.total ?? h.departures ?? 0);
                          const max = Math.max(...busyHours.map((x: UnsafeBackendPayload) => Number(x.count ?? x.total ?? x.departures ?? 0)), 1);
                          return (
                            <div key={h.hour ?? i} className="flex items-center gap-3">
                              <span className="text-xs font-mono w-10 text-slate-500">{String(h.hour ?? i).padStart(2,'0')}:00</span>
                              <div className="flex-1 bg-slate-100 dark:bg-slate-800 rounded-full h-2 overflow-hidden">
                                <div className="h-full bg-blue-500 rounded-full" style={{ width: `${Math.min(100, (count / max) * 100)}%` }} />
                              </div>
                              <span className="text-xs font-bold text-slate-500 w-10 text-right">{count}</span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {(coordinate(page, 'lat') || coordinate(page, 'lon')) && (
                    <div className="bg-slate-50 dark:bg-slate-800 rounded-xl p-4">
                      <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Coördinaten</p>
                      <p className="font-mono text-sm text-slate-700 dark:text-slate-300">
                        {Number(coordinate(page, 'lat')).toFixed(5)}, {Number(coordinate(page, 'lon')).toFixed(5)}
                      </p>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
};

export default function StationDetailSheet(props: StationDetailSheetProps) {
  return <StationPanel key={props.stationName} {...props} />;
}
