"use client";

import React, { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Database,
  Download,
  FileText,
  Info,
  Loader2,
  Lock,
  MapPinned,
  RefreshCw,
  Search,
  ShieldCheck,
  Wrench,
} from 'lucide-react';

import { api } from '@/api/client';
import { useAuth } from '@/api/hooks';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { useTranslation } from '@/context/LanguageContext';
import { formatBelgianDateTimeFromEpoch } from '@/lib/time';
import { cn } from '@/lib/utils';
import { tr } from "@/lib/phrases";
import { PageHeader, StatusBadge } from "@/components/platform/primitives";

type SourceTone = 'ok' | 'warning' | 'locked' | 'info' | 'placeholder';

type DatahubSource = {
  status?: string;
  source?: string;
  message?: string;
  count?: number;
  trips?: number;
  last_poll?: string | null;
  last_poll_ts?: number | null;
  lag_s?: number | null;
  available?: boolean;
  mode?: string;
  reason?: string | null;
  db_size_mb?: number;
  counts?: Record<string, number>;
};

type DatahubQuality = {
  id?: string;
  label?: string;
  status?: string;
  count?: number;
  message?: string | null;
};

type DatahubAction = {
  id?: string;
  label?: string;
  enabled?: boolean;
  admin_required?: boolean;
  endpoint?: string;
};

function sourceToneClass(tone: SourceTone) {
  if (tone === 'ok') return 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300';
  if (tone === 'warning') return 'bg-amber-500/10 text-amber-700 dark:text-amber-300';
  if (tone === 'locked') return 'bg-slate-500/10 text-slate-600 dark:text-slate-300';
  if (tone === 'placeholder') return 'bg-violet-500/10 text-violet-700 dark:text-violet-300';
  return 'bg-blue-500/10 text-blue-700 dark:text-blue-300';
}

function statusTone(status?: string, available?: boolean): SourceTone {
  if (available) return 'ok';
  if (status === 'ok' || status === 'healthy' || status === 'live') return 'ok';
  if (status === 'placeholder' || status === 'warming') return 'placeholder';
  if (status === 'warning' || status === 'degraded' || status === 'unavailable' || status === 'missing') return 'warning';
  return 'info';
}


function statusDisplay(value?: string, available?: boolean) {
  if (available) return 'Beschikbaar';
  const raw = String(value || '').toLowerCase();
  const labels: Record<string, string> = {
    ok: 'OK',
    healthy: 'Gezond',
    live: 'Live',
    degraded: 'Aandacht nodig',
    warning: 'Aandacht',
    unavailable: 'Niet bereikbaar',
    missing: 'Ontbreekt',
    placeholder: tr('Nog niet actief'),
    warming: 'Wordt opgebouwd',
    unknown: 'Nog niet gemeten',
    error: tr('Fout'),
  };
  return labels[raw] || value || 'Nog niet gemeten';
}

function sourceDetailDisplay(message?: string, reason?: string | null, source?: string, key?: string) {
  const raw = String(message || reason || source || '').trim();
  const sourceLabels: Record<string, string> = {
    fastapi: tr('FastAPI-backend actief'),
    irail_poller: tr('iRail-poller wordt gebruikt voor live gegevens'),
    local_traindb: tr('Lokale rittenbank beschikbaar'),
    gtfs_db: 'Lokale GTFS-database',
    placeholder_safe: 'Nog geen complete GTFS-import aanwezig',
  };
  const text = sourceLabels[raw] || raw;
  if (!text) return key ? `Bron ${key}` : tr('Status wordt opgehaald.');
  return text
    .replace(/Backend is reachable;?/i, 'Backend is bereikbaar;')
    .replace(/runtime data/gi, 'kaartdata')
    .replace(/GTFS downloader\/import is not bundled or no complete GTFS database is present\.?/i, 'GTFS-download/import is niet gebundeld of er is nog geen complete GTFS-database aanwezig.')
    .replace(/nog niet actief/gi, tr('nog niet actief'));
}

function countLabel(value: unknown, fallback = '—') {
  const num = Number(value ?? 0);
  return Number.isFinite(num) && num > 0 ? num.toLocaleString('nl-BE') : fallback;
}

function asRecord(value: unknown): UnsafeBackendPayload {
  return value && typeof value === 'object' ? (value as UnsafeBackendPayload) : {};
}

const sourceIconByKey: Record<string, React.ComponentType<{ size?: number | string; className?: string }>> = {
  backend: ShieldCheck,
  realtime: Activity,
  irail: Clock,
  station_index: MapPinned,
  traindb: Database,
  gtfs: FileText,
};

const sourceLabelByKey: Record<string, string> = {
  backend: 'Backend',
  realtime: 'Realtime',
  irail: 'iRail / poller',
  station_index: tr('Stationindex'),
  traindb: tr('Lokale rittenbank'),
  gtfs: 'GTFS-feed',
};

const primarySourceKeys = new Set(Object.keys(sourceLabelByKey));

export default function GTFS() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data: authData, isLoading: authLoading } = useAuth();
  const isAuthenticated = Boolean((authData as UnsafeBackendPayload)?.authenticated);
  const [lookupTrain, setLookupTrain] = useState('');
  const [submittedLookup, setSubmittedLookup] = useState('');

  const datahubQuery = useQuery({
    queryKey: ['datahub', 'status'],
    queryFn: ({ signal }) => api.gtfs.datahub({ signal, timeoutMs: 12_000, maxAttempts: 1 }),
    staleTime: 30_000,
    retry: 1,
  });
  const statusQuery = useQuery({
    queryKey: ['gtfs', 'status'],
    queryFn: ({ signal }) => api.gtfs.status({ signal }),
    staleTime: 60_000,
    retry: false,
    enabled: isAuthenticated,
  });
  const scheduleQuery = useQuery({
    queryKey: ['gtfs', 'schedule', submittedLookup],
    queryFn: ({ signal }) => api.gtfs.schedule(submittedLookup, { signal }),
    staleTime: 60_000,
    retry: false,
    enabled: submittedLookup.trim().length >= 2,
  });
  const refreshMutation = useMutation({
    mutationFn: () => api.gtfs.refresh(false),
    onSuccess: (payload) => {
      const result = asRecord(payload);
      const skipped = Boolean(result.skipped || asRecord(result.result).skipped);
      toast.success(skipped ? tr('GTFS-refresh gecontroleerd: er is nog geen importbron actief.') : 'GTFS-refresh aangevraagd.');
    },
    onError: () => toast.error(tr('GTFS-refresh mislukt.')),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['gtfs'] });
      queryClient.invalidateQueries({ queryKey: ['datahub'] });
    },
  });

  const datahub = asRecord(datahubQuery.data);
  const sourcesPayload = asRecord(datahub.sources);
  const gtfsStatus = asRecord(statusQuery.data || sourcesPayload.gtfs || {});
  const schedule = asRecord(scheduleQuery.data);
  const scheduleStops = Array.isArray(schedule.stops) ? schedule.stops : [];
  const quality = Array.isArray(datahub.quality) ? (datahub.quality as DatahubQuality[]) : [];
  const actions = Array.isArray(datahub.actions) ? (datahub.actions as DatahubAction[]) : [];
  const gtfsSkipped = gtfsStatus.available === false || gtfsStatus.mode === 'placeholder' || gtfsStatus.skipped;

  const sourceCards = useMemo(() => {
    const entries = (Object.entries(sourcesPayload) as Array<[string, DatahubSource]>)
      .filter(([key]) => primarySourceKeys.has(key));
    if (!entries.length) {
      return [
        {
          key: 'backend',
          label: datahubQuery.isError ? 'Datahub' : 'Backend',
          value: datahubQuery.isError ? 'Niet bereikbaar' : datahubQuery.isLoading ? tr('Laden') : tr('Onbekend'),
          detail: datahubQuery.isError ? 'De bronstatus kon niet worden opgehaald. Probeer opnieuw.' : tr('Datahubstatus wordt opgehaald.'),
          icon: datahubQuery.isError ? AlertTriangle : ShieldCheck,
          tone: datahubQuery.isError ? 'warning' as SourceTone : 'info' as SourceTone,
        },
      ];
    }
    return entries.map(([key, source]) => {
      const Icon = sourceIconByKey[key] || Database;
      const tone = statusTone(source.status || source.mode, source.available);
      const value = statusDisplay(source.mode || source.status, source.available);
      const detail = sourceDetailDisplay(source.message, source.reason, source.source, key);
      return {
        key,
        label: sourceLabelByKey[key] || key,
        value,
        detail,
        icon: Icon,
        tone,
      };
    });
  }, [datahubQuery.isError, datahubQuery.isLoading, sourcesPayload]);

  const statusCounts = asRecord(gtfsStatus.counts);

  return (
    <div className="spoor-page">
      <div className="spoor-page-inner spoor-page-stack">
        <PageHeader
          eyebrow={tr("Datahub")}
          eyebrowIcon={Database}
          title={t.nav.gtfs}
          description={tr("Operationele datahub voor live iRail-data, realtime snapshots, stationreferenties, lokale TrainDB-data en de optionele GTFS-dienstregeling.")}
          actions={<StatusBadge tone={isAuthenticated ? "success" : "stale"}>{isAuthenticated ? 'Adminmodus' : tr('Gastweergave')}</StatusBadge>}
        />

        {datahubQuery.isError && (
          <div className="spoor-surface flex flex-col gap-3 border-amber-200 bg-amber-50/70 p-4 text-sm text-amber-950 dark:border-amber-900/50 dark:bg-amber-950/20 dark:text-amber-100 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-3">
              <AlertTriangle size={19} className="mt-0.5 shrink-0" />
              <div>
                <p className="font-black">De Datahub antwoordt momenteel niet</p>
                <p className="mt-0.5 text-xs opacity-80">Je kunt de overige beheerpagina's blijven gebruiken en deze controle opnieuw starten.</p>
              </div>
            </div>
            <Button variant="outline" size="sm" className="shrink-0 gap-2 rounded-xl" onClick={() => datahubQuery.refetch()} disabled={datahubQuery.isFetching}>
              {datahubQuery.isFetching ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} Opnieuw proberen
            </Button>
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {sourceCards.map((source) => {
            const Icon = source.icon;
            return (
              <Card key={source.key} className="spoor-surface">
                <CardContent className="p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-[10px] font-black uppercase tracking-[0.12em] text-slate-400">{source.label}</p>
                      <p className="mt-1 truncate text-lg font-black text-slate-900 dark:text-white">{source.value}</p>
                      <p className="mt-1 line-clamp-2 text-xs text-slate-500">{source.detail}</p>
                    </div>
                    <div className={cn('rounded-xl p-2', sourceToneClass(source.tone))}><Icon size={18} /></div>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>

        <div className="grid grid-cols-1 gap-3 xl:grid-cols-[minmax(0,1.15fr)_minmax(320px,0.85fr)]">
          <Card className="spoor-surface">
            <CardHeader className="flex flex-row items-center justify-between gap-3 px-4 py-3">
              <div className="flex items-center gap-2">
                <FileText size={20} className="text-blue-500" />
                <CardTitle className="text-base font-black">GTFS-dienstregeling</CardTitle>
              </div>
              <Badge className={gtfsStatus.available ? 'bg-emerald-500' : 'bg-amber-500'}>
                {gtfsStatus.available ? tr('Feed actief') : tr('Nog niet actief')}
              </Badge>
            </CardHeader>
            <CardContent className="space-y-4 p-4">
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-500">{tr("Haltes")}</p>
                  <p className="mt-2 text-lg font-black">{countLabel(statusCounts.stops)}</p>
                </div>
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-500">{tr("Ritten")}</p>
                  <p className="mt-2 text-lg font-black">{countLabel(statusCounts.trips)}</p>
                </div>
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-500">Stopmomenten</p>
                  <p className="mt-2 text-lg font-black">{countLabel(statusCounts.stop_times)}</p>
                </div>
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-500">{tr("Laatste wijziging")}</p>
                  <p className="mt-2 text-sm font-black">{formatBelgianDateTimeFromEpoch(gtfsStatus.last_modified, tr('Onbekend'))}</p>
                </div>
              </div>

              {gtfsSkipped && (
                <div className="flex gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-900/40 dark:bg-amber-900/15 dark:text-amber-100">
                  <AlertTriangle size={18} className="mt-0.5 shrink-0" />
                  <p><span className="font-bold">{tr("GTFS is nog geen actieve route-engine.")}</span>{tr("Er is nog geen complete GTFS-database geïmporteerd. Configureer")}<code className="rounded bg-amber-100 px-1 py-0.5 text-[11px] font-black dark:bg-amber-900/40">GTFS_FEED_PATH</code> of <code className="rounded bg-amber-100 px-1 py-0.5 text-[11px] font-black dark:bg-amber-900/40">GTFS_FEED_URL</code>{tr("en start daarna een refresh. SpoorTracker gebruikt ondertussen live iRail-data, lokale snapshots en stationreferenties.")}</p>
                </div>
              )}

              <div className="space-y-2">
                <label htmlFor="gtfs-train-number" className="block text-[10px] font-black uppercase tracking-widest text-muted-foreground">{tr("Treinnummer")}</label>
                <form className="flex flex-col gap-2 sm:flex-row" onSubmit={event => {
                  event.preventDefault();
                  if (!scheduleQuery.isFetching && lookupTrain.trim().length >= 2) setSubmittedLookup(lookupTrain.trim());
                }}>
                  <Input id="gtfs-train-number" value={lookupTrain} onChange={(event) => setLookupTrain(event.target.value)} placeholder={tr("Treinnummer, bv. IC1234")} className="h-11 rounded-xl" />
                  <Button type="submit" variant="outline" className="h-11 gap-2 rounded-xl" disabled={scheduleQuery.isFetching || lookupTrain.trim().length < 2}>
                    {scheduleQuery.isFetching ? <Loader2 size={15} className="animate-spin" /> : <Search size={15} />} {tr("Zoek")}
                  </Button>
                </form>
                <div className="rounded-xl border border-slate-100 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-900">
                  {scheduleQuery.isFetching ? (
                    <p className="text-sm text-slate-500">{tr("Dienstregeling laden...")}</p>
                  ) : scheduleStops.length ? (
                    <div className="max-h-72 space-y-2 overflow-y-auto">
                      {scheduleStops.slice(0, 30).map((stop: UnsafeBackendPayload, index: number) => (
                        <div key={`${stop.stop_name}-${index}`} className="flex items-center justify-between gap-3 rounded-lg bg-white px-3 py-2 text-sm dark:bg-slate-950">
                          <span className="min-w-0 truncate font-bold">{String(stop.stop_name || tr('Onbekende halte'))}</span>
                          <span className="shrink-0 font-mono text-xs text-slate-500">{String(stop.departure_time || stop.arrival_time || '—')}</span>
                        </div>
                      ))}
                    </div>
                  ) : !submittedLookup ? (
                    <p className="text-sm text-slate-500">{tr("Vul een treinnummer in en klik op Zoek. De dienstregeling wordt niet automatisch geladen, zodat deze pagina snel opent.")}</p>
                  ) : (
                    <p className="text-sm text-slate-500">{tr("Geen lokale GTFS-dienstregeling gevonden voor deze zoekterm. Dit is verwacht zolang er geen complete GTFS-import aanwezig is of de zoekterm niet met een geïmporteerde rit matcht.")}</p>
                  )}
                </div>
              </div>
            </CardContent>
          </Card>

          <div className="space-y-4">
            <Card className="spoor-surface">
              <CardHeader className="px-4 py-3">
                <CardTitle className="flex items-center gap-2 text-base font-black"><CheckCircle2 size={18} className="text-emerald-500" /> Datakwaliteit</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 p-4 pt-0">
                {quality.length ? quality.slice(0, 5).map((check) => (
                  <div key={check.id || check.label} className="rounded-xl border border-slate-100 bg-white p-3 text-sm dark:border-slate-800 dark:bg-slate-950">
                    <div className="flex items-center justify-between gap-3">
                      <span className="font-bold">{check.label || check.id}</span>
                      <Badge variant="outline" className={cn('shrink-0 rounded-full text-[10px]', sourceToneClass(statusTone(check.status)))}>{check.status || 'onbekend'}</Badge>
                    </div>
                    <p className="mt-1 text-xs text-slate-500">{check.message || (typeof check.count === 'number' ? `${check.count.toLocaleString('nl-BE')} records` : tr('Geen extra details.'))}</p>
                  </div>
                )) : (
                  <p className="rounded-xl bg-slate-50 p-3 text-sm text-slate-500 dark:bg-slate-900">{tr("Datakwaliteit wordt geladen of is nog niet beschikbaar.")}</p>
                )}
              </CardContent>
            </Card>

            <Card className="spoor-surface">
              <CardHeader className="px-4 py-3">
                <CardTitle className="flex items-center gap-2 text-base font-black"><Wrench size={18} className="text-blue-500" />{tr("Acties")}</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 p-4 pt-0">
                <div className="rounded-xl border border-blue-100 bg-blue-50/70 p-3 text-xs text-blue-900 dark:border-blue-900/30 dark:bg-blue-900/10 dark:text-blue-100">
                  <p className="font-black">{tr("Volgende stap")}</p>
                  <p className="mt-1 leading-relaxed">{tr("Koppel een GTFS zip/map via")}<span className="font-bold">GTFS_FEED_PATH</span> of <span className="font-bold">GTFS_FEED_URL</span>. Daarna kan deze pagina lokale dienstregelingen, haltes en datakwaliteit tonen.</p>
                </div>
                {authLoading ? (
                  <div className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Toegang controleren...</div>
                ) : !isAuthenticated ? (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-900/40 dark:bg-amber-900/15 dark:text-amber-100">
                    <div className="flex gap-2"><Lock size={16} className="mt-0.5 shrink-0" /><span>{tr("Beheeracties zoals refresh en onderhoud vereisen admin-login.")}</span></div>
                  </div>
                ) : null}
                <Button className="h-9 w-full gap-2 rounded-xl" onClick={() => refreshMutation.mutate()} disabled={!isAuthenticated || refreshMutation.isPending}>
                  {refreshMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />} GTFS-import/refresh starten
                </Button>
                <a href={api.gtfs.scheduleUrl(submittedLookup || lookupTrain.trim() || 'IC1234')} className="inline-flex h-9 w-full items-center justify-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-bold dark:border-slate-700">
                  <Download size={15} /> Dienstregeling JSON openen
                </a>
                {actions.length > 0 && (
                  <details className="rounded-xl border border-slate-200 p-3 text-xs dark:border-slate-800">
                    <summary className="cursor-pointer font-black text-slate-700 dark:text-slate-200">Meer beheeracties ({actions.length})</summary>
                    <div className="mt-3 space-y-2">
                      {actions.map((action) => (
                        <div key={action.id || action.label} className="flex items-center justify-between gap-3 rounded-lg bg-slate-50 p-2.5 dark:bg-slate-900">
                          <p className="font-bold text-slate-700 dark:text-slate-200">{action.label || action.id}</p>
                          <Badge variant="outline" className="shrink-0 rounded-full text-[10px]">{action.enabled ? tr('Beschikbaar') : tr('Later')}</Badge>
                        </div>
                      ))}
                    </div>
                  </details>
                )}
              </CardContent>
            </Card>
          </div>
        </div>

        <Card className="spoor-surface">
          <CardContent className="p-4">
            <div className="flex items-start gap-3 text-sm text-slate-600 dark:text-slate-300">
              <Info size={18} className="mt-0.5 shrink-0 text-blue-500" />
              <div>
                <p className="font-black text-slate-800 dark:text-white">Over deze datahub</p>
                <p className="mt-1 leading-relaxed">Hier controleer je of de databronnen voor live informatie, stations en dienstregelingen beschikbaar zijn. Een eigen routeberekening wordt automatisch beschikbaar zodra een complete dienstregeling is geïmporteerd.</p>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
