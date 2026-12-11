"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Search, AlertTriangle, MapPin, ChevronRight, Activity, TrainFront, Clock, ArrowLeft, ArrowRight } from 'lucide-react';
import { cn } from '@/lib/utils';
import { formatBelgianDateTimeFromEpoch, normalizeEpochMs } from '@/lib/time';
import { useDisturbances } from '@/api/hooks';
import LiveMap from '@/components/dashboard/LiveMap';
import { useTranslation } from '@/context/LanguageContext';
import { tr } from "@/lib/phrases";
import { LoadingWorkspace, PageHeader } from "@/components/platform/primitives";
import { OperationalStatus } from "@/components/ui/OperationalStatus";

type DisruptionItem = {
  id: string;
  title: string;
  description: string;
  type: string;
  active: boolean;
  severity: 'low' | 'medium' | 'high';
  affectedLines: string[];
  affectedStations: string[];
  hasReplacementBus: boolean;
  periodLabel: string;
  advice: string;
  cause: string;
  updatedLabel: string;
  sourceLabel: string;
  raw: UnsafeBackendPayload;
};

function normalizeDisruption(d: UnsafeBackendPayload, index: number): DisruptionItem {
  const title = d?.title || d?.header || d?.cause || d?.type || tr('Storing');
  const description = d?.description || d?.body || d?.message || d?.details || '';
  const text = `${title} ${description}`.toLowerCase();
  const severity: DisruptionItem['severity'] =
    text.includes('afgeschaft') || text.includes('onderbroken') || text.includes('interruption') || text.includes('major')
      ? 'high'
      : text.includes('vertraging') || text.includes('delay') || text.includes('beperkt')
        ? 'medium'
        : 'low';
  const affectedLines = d?.affectedLines || d?.affected_lines || d?.lines || d?.line ? ([] as string[]).concat(d.affectedLines || d.affected_lines || d.lines || d.line).filter(Boolean) : [];
  const affectedStations = d?.affectedStations || d?.affected_stations || d?.station || d?.affected_station ? ([] as string[]).concat(d.affectedStations || d.affected_stations || d.station || d.affected_station).filter(Boolean) : [];
  const hasReplacementBus = /bus|vervangbus|replacement/i.test(`${title} ${description}`);
  const periodLabel = d?.period || d?.duration || d?.start_time || d?.started_at || d?.from_date || d?.date || '';
  const advice = d?.advice || d?.travel_advice || d?.recommendation || d?.alternative || d?.resolution || '';
  const cause = d?.cause || d?.reason || d?.category || '';
  const updatedAt = d?.updated_at || d?.last_updated || d?.modified_at || d?.timestamp;
  const updatedLabel = formatBelgianDateTimeFromEpoch(normalizeEpochMs(updatedAt) ?? Date.parse(String(updatedAt)), '');
  const sourceLabel = d?.source || d?.provider || d?.operator || '';
  return {
    id: String(d?.id ?? "").trim() || String(d?.uuid || d?.uri || `${title}-${index}`),
    title,
    description,
    type: d?.type || d?.category || tr('Netwerkstoring'),
    active: d?.active !== false && d?.is_active !== false && d?.status !== 'resolved',
    severity,
    affectedLines,
    affectedStations,
    hasReplacementBus,
    periodLabel: String(periodLabel || '').slice(0, 48),
    advice: String(advice || ''),
    cause: String(cause || ''),
    updatedLabel: String(updatedLabel || '').slice(0, 48),
    sourceLabel: String(sourceLabel || '').slice(0, 48),
    raw: d,
  };
}


function formatDisruptionType(value: string): string {
  const raw = String(value || '').trim();
  const normalized = raw.toLowerCase();
  const labels: Record<string, string> = {
    planned: tr('Gepland'),
    info: 'Info',
    disturbance: tr('Storing'),
    disruption: tr('Storing'),
    delay: tr('Vertraging'),
    cancelled: tr('Geannuleerd'),
  };
  return labels[normalized] || raw || tr('Storing');
}

const Disruptions = () => {
  const { t } = useTranslation();
  const [search, setSearch] = useState('');
  const [severityFilter, setSeverityFilter] = useState<'all' | 'high' | 'medium' | 'low'>('all');
  const [scopeFilter, setScopeFilter] = useState<'all' | 'active' | 'bus'>('active');
  const [params, setParams] = useSearchParams();
  const selectedId = params.get('alert');
  const opener = useRef<HTMLElement | null>(null);
  const detailClose = useRef<HTMLButtonElement | null>(null);
  const searchInput = useRef<HTMLInputElement | null>(null);
  const setSelectedId = useCallback((id: string | null) => {
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      if (id) next.set('alert', id);
      else next.delete('alert');
      return next;
    }, { replace: true });
  }, [setParams]);
  const openDisruption = useCallback((id: string, trigger?: HTMLElement) => {
    opener.current = trigger ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    setSelectedId(id);
  }, [setSelectedId]);
  const closeDisruption = () => {
    setSelectedId(null);
    const target = opener.current?.isConnected ? opener.current : searchInput.current;
    target?.focus({ preventScroll: true });
    opener.current = null;
  };
  const { data, isLoading, isError, refetch, isFetching } = useDisturbances();
  const unavailable = (!data && isError) || data?.meta?.provenance?.quality === 'unavailable';
  const stale = !unavailable && (isError || data?.meta?.provenance?.freshness === 'stale');

  const allItems = useMemo(() => {
    const raw = (data as UnsafeBackendPayload)?.disturbances ?? (data as UnsafeBackendPayload)?.alerts ?? (Array.isArray(data) ? data : []);
    return Array.isArray(raw) ? raw.map(normalizeDisruption) : [];
  }, [data]);

  const items = useMemo(() => {
    const q = search.trim().toLowerCase();
    return allItems.filter((d) => {
      if (severityFilter !== 'all' && d.severity !== severityFilter) return false;
      if (scopeFilter === 'active' && !d.active) return false;
      if (scopeFilter === 'bus' && !d.hasReplacementBus) return false;
      if (!q) return true;
      return [d.title, d.description, d.type, ...d.affectedLines, ...d.affectedStations]
        .some((v) => (v ?? '').toLowerCase().includes(q));
    });
  }, [allItems, search, severityFilter, scopeFilter]);

  const selectedDisruption = useMemo(() => allItems.find(d => d.id === selectedId), [allItems, selectedId]);
  const detailsOpen = Boolean(selectedDisruption);
  useEffect(() => {
    if (detailsOpen) detailClose.current?.focus({ preventScroll: true });
  }, [detailsOpen, selectedId]);
  const selectedIndex = useMemo(() => items.findIndex(d => d.id === selectedId), [items, selectedId]);
  const selectSibling = (direction: -1 | 1) => {
    if (items.length === 0) return;
    const current = selectedIndex >= 0 ? selectedIndex : 0;
    const next = Math.min(items.length - 1, Math.max(0, current + direction));
    setSelectedId(items[next]?.id ?? null);
  };
  const stats = useMemo(() => ({
    total: allItems.length,
    active: allItems.filter(d => d.active).length,
    high: allItems.filter(d => d.severity === 'high').length,
    medium: allItems.filter(d => d.severity === 'medium').length,
  }), [allItems]);

  return (
    <div className="spoor-page spoor-disruptions-page">
      <div className="spoor-surface spoor-disruption-shell grid overflow-hidden lg:grid-cols-[420px_minmax(0,1fr)]">
        <div className="spoor-disruption-list spoor-scroll-panel min-h-0 w-full overflow-visible border-b border-slate-200 bg-slate-50/35 p-3 space-y-3 dark:border-slate-800 dark:bg-slate-900/30 lg:overflow-y-auto lg:border-b-0 lg:border-r">
          <div className="spoor-disruption-list-intro">
            <PageHeader
              eyebrow={tr("Netwerkmeldingen")}
              eyebrowIcon={AlertTriangle}
              title={t.nav.disruptions}
              description={tr("Actuele storingen, geplande werken en impact op het netwerk.")}
            />
            <div className="relative mt-4 w-full">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" size={14} />
              <input
                ref={searchInput}
                type="text"
                aria-label={tr("Zoek storingen")}
                placeholder={tr("Zoek storingen...")}
                className="h-10 w-full rounded-lg border border-border bg-surface-muted pl-9 pr-11 text-sm outline-none focus:ring-2 focus:ring-focus"
                value={search}
                onChange={e => setSearch(e.target.value)}
              />
              <Badge variant="secondary" className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full bg-primary/10 px-2 text-[10px] font-black text-primary">{isLoading || unavailable ? '—' : items.length}</Badge>
            </div>
          </div>

          <div className="grid grid-cols-2 overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900 2xl:grid-cols-4">
            {[
              { label: tr('Totaal'), value: stats.total, icon: Activity },
              { label: tr('Actief'), value: stats.active, icon: AlertTriangle },
              { label: 'Ernstig', value: stats.high, icon: TrainFront },
              { label: tr('Vertraagd'), value: stats.medium, icon: Clock },
            ].map(s => {
              const Icon = s.icon;
              return (
                <div key={s.label} className="flex min-w-0 items-center gap-2 border-b border-r border-slate-100 px-2.5 py-2 last:border-r-0 dark:border-slate-800 2xl:border-b-0">
                  <Icon size={13} className="shrink-0 text-slate-400" />
                  <div className="min-w-0">
                    <p className="text-sm font-black leading-none text-slate-900 dark:text-white">{isLoading || unavailable ? '—' : s.value}</p>
                    <p className="mt-1 truncate text-[9px] font-bold uppercase tracking-wider text-slate-400">{s.label}</p>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="spoor-no-scrollbar flex gap-2 overflow-x-auto">
            {(['active', 'all', 'bus'] as const).map(filter => (
              <button type="button"
                key={filter}
                aria-pressed={scopeFilter === filter}
                onClick={() => setScopeFilter(filter)}
                className={cn(
                  'shrink-0 px-3 py-2 rounded-xl text-[10px] font-black uppercase tracking-widest transition-colors',
                  scopeFilter === filter ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900' : 'bg-white dark:bg-slate-900 text-slate-500 border border-slate-100 dark:border-slate-800'
                )}
              >
                {filter === 'active' ? tr('Nu actief') : filter === 'bus' ? 'Met vervangbus' : tr('Alles')}
              </button>
            ))}
          </div>

          <div className="spoor-no-scrollbar flex gap-2 overflow-x-auto">
            {(['all', 'high', 'medium', 'low'] as const).map(filter => (
              <button type="button"
                key={filter}
                aria-pressed={severityFilter === filter}
                onClick={() => setSeverityFilter(filter)}
                className={cn(
                  'shrink-0 px-3 py-2 rounded-xl text-[10px] font-black uppercase tracking-widest transition-colors',
                  severityFilter === filter ? 'bg-blue-600 text-white' : 'bg-white dark:bg-slate-900 text-slate-500 border border-slate-100 dark:border-slate-800'
                )}
              >
                {filter === 'all' ? 'Alle' : filter === 'high' ? 'Ernstig' : filter === 'medium' ? tr('Vertraging') : 'Info'}
              </button>
            ))}
          </div>

          {stale && <OperationalStatus role="status" compact tone="warning" title={tr("Laatste bekende stand")} />}
          {unavailable ? (
            <OperationalStatus role="status" compact tone="warning" title={tr("Storingen niet beschikbaar")}
              actions={isFetching ? [] : [{ label: tr("Opnieuw proberen"), onClick: () => void refetch() }]} />
          ) : isLoading ? (
            <LoadingWorkspace className="min-h-[24rem]" descriptionClassName="" title={tr("Storingen laden...")}
              description={tr("Actuele meldingen worden geordend op impact en locatie.")} />
          ) : items.length > 0 ? (
            items.map((d) => (
              <button
                key={d.id}
                type="button"
                className={cn(
                  "spoor-compact-list-card spoor-disruption-card block w-full cursor-pointer p-2.5 text-left group",
                  selectedId === d.id ? "border-blue-300 bg-white ring-2 ring-blue-500/20 dark:border-blue-500/50 dark:bg-slate-900" : "bg-white/70 dark:bg-slate-900/60"
                )}
                data-severity={d.severity}
                aria-current={selectedId === d.id ? 'true' : undefined}
                onClick={(event) => openDisruption(d.id, event.currentTarget)}
              >
                  <div className="flex justify-between items-start mb-2">
                    <div className="flex items-center gap-2">
                      <Badge className={cn("text-[10px] font-bold uppercase border-none", 
                        d.active === false ? "bg-emerald-500" : d.severity === 'high' ? "bg-rose-500" : d.severity === 'medium' ? "bg-amber-500" : "bg-blue-500"
                      )}>
                        {d.active === false ? 'Opgelost' : d.severity === 'high' ? 'Ernstig' : d.severity === 'medium' ? tr('Vertraging') : 'Info'}
                      </Badge>
                      <span className="text-[10px] font-bold uppercase text-slate-400">{formatDisruptionType(d.type)}</span>
                    </div>
                    <ChevronRight size={14} className={cn("text-slate-300 transition-transform", selectedId === d.id && "rotate-90 text-blue-500")} />
                  </div>
                  <p className="font-bold text-sm text-slate-900 dark:text-white leading-tight group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors">{d.title}</p>
                  <p className="text-xs text-slate-500 mt-2 line-clamp-2 leading-relaxed">{d.description || tr('Geen extra omschrijving beschikbaar.')}</p>
                  {(d.affectedLines.length > 0 || d.affectedStations.length > 0) && (
                    <div className="flex flex-wrap gap-1 mt-3">
                      {d.hasReplacementBus && <span className="text-[9px] font-bold px-2 py-1 rounded-full bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-200">Vervangbus</span>}
                      {d.periodLabel && <span className="text-[9px] font-bold px-2 py-1 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-500">{d.periodLabel}</span>}
                      {[...d.affectedStations, ...d.affectedLines].slice(0, 3).map((item) => (
                        <span key={item} className="text-[9px] font-bold px-2 py-1 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-500">{item}</span>
                      ))}
                    </div>
                  )}
              </button>
            ))
          ) : (
            <OperationalStatus role="status" title={stale ? tr("Geen meldingen in de laatste momentopname") : tr("Geen actuele storingen gevonden.")} compact />
          )}
        </div>

        <div className="spoor-disruption-map relative min-h-[330px] flex-1 overflow-hidden lg:min-h-0">
          <LiveMap fullPage showDisruptions showTrains={false} selectedDisruptionId={selectedId} onDisruptionSelect={openDisruption} />
          
          {selectedDisruption && (
            <aside className="spoor-disruption-detail-wrap absolute bottom-4 left-4 right-4 z-20 animate-fade-in-up sm:left-auto sm:w-[min(42rem,calc(100%-2rem))]" role="dialog" aria-label={tr('Storingsdetails')}
              onKeyDown={(event) => {
                if (event.key === 'Escape') {
                  event.stopPropagation();
                  closeDisruption();
                }
              }}>
              <Card className="spoor-disruption-detail h-full rounded-2xl border border-slate-200 bg-white/95 shadow-[var(--spoor-shadow-elevated)] backdrop-blur-sm dark:border-slate-800 dark:bg-slate-900/95">
                <CardContent className="spoor-disruption-detail__content h-full overflow-y-auto p-5">
                  <div className="mb-3 flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
                    <div className="min-w-0 space-y-1">
                      <p className={cn(
                        "text-[10px] font-black uppercase tracking-[0.16em]",
                        selectedDisruption.severity === 'high' ? "text-rose-600 dark:text-rose-300" : selectedDisruption.severity === 'medium' ? "text-amber-600 dark:text-amber-300" : "text-blue-600 dark:text-blue-300",
                      )}>
                        {selectedDisruption.severity === 'high' ? tr('Kritieke storing') : selectedDisruption.severity === 'medium' ? tr('Waarschuwing') : tr('Netwerkinformatie')}
                      </p>
                      <h3 className="line-clamp-3 text-2xl font-black leading-tight text-slate-900 dark:text-white">{selectedDisruption.title}</h3>
                      <div className="flex flex-wrap items-center gap-3">
                        <p className="flex min-w-0 items-center gap-1 truncate text-xs text-slate-500">
                          <MapPin size={12} className="shrink-0 text-blue-500" />
                          <span className="truncate">{selectedDisruption.affectedStations.join(', ') || selectedDisruption.affectedLines.join(', ') || 'Netwerkbreed'}</span>
                        </p>
                        <p className="flex items-center gap-1 text-xs text-slate-500">
                          <AlertTriangle size={12} className="text-amber-500" />
                          {formatDisruptionType(selectedDisruption.type)}
                        </p>
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-2 self-end sm:self-auto">
                      <button type="button"
                        onClick={() => selectSibling(-1)}
                        disabled={selectedIndex <= 0}
                        className="flex h-8 w-8 items-center justify-center rounded-xl border border-slate-200 transition-colors hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-30 dark:border-slate-700 dark:hover:bg-slate-800"
                        title={tr("Vorige storing")}
                      >
                        <ArrowLeft size={14} className="text-slate-500" />
                      </button>
                      <button type="button"
                        onClick={() => selectSibling(1)}
                        disabled={selectedIndex < 0 || selectedIndex >= items.length - 1}
                        className="flex h-8 w-8 items-center justify-center rounded-xl border border-slate-200 transition-colors hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-30 dark:border-slate-700 dark:hover:bg-slate-800"
                        title={tr("Volgende storing")}
                      >
                        <ArrowRight size={14} className="text-slate-500" />
                      </button>
                      <button ref={detailClose} type="button" onClick={closeDisruption} className="h-10 rounded-xl border border-border px-3 text-xs font-semibold text-foreground hover:bg-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-focus">
                        {tr('Sluiten')}
                      </button>
                    </div>
                  </div>
                  <div className="border-y border-slate-100 py-4 text-sm leading-relaxed text-slate-700 dark:border-slate-700 dark:text-slate-300">
                    {selectedDisruption.description || tr('Geen extra omschrijving beschikbaar.')}
                  </div>
                  <div className="mt-4 grid gap-3 sm:grid-cols-2">
                    <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                      <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr('Impact')}</p>
                      <p className="mt-2 text-sm font-bold text-slate-800 dark:text-slate-100">
                        {selectedDisruption.affectedStations.join(', ') || tr('Netwerkbreed')}
                      </p>
                    </div>
                    <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                      <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr('Lijnen en alternatief')}</p>
                      <p className="mt-2 text-sm font-bold text-slate-800 dark:text-slate-100">
                        {selectedDisruption.affectedLines.join(', ') || tr('Geen lijnnummer vermeld')}{selectedDisruption.hasReplacementBus ? ` · ${tr('Vervangbus voorzien')}` : ''}
                      </p>
                    </div>
                  </div>
                  {(selectedDisruption.cause || selectedDisruption.advice) && (
                    <div className="mt-4 space-y-3 border-t border-slate-100 pt-4 dark:border-slate-800">
                      {selectedDisruption.cause && (
                        <div>
                          <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr('Oorzaak')}</p>
                          <p className="mt-1 text-sm font-bold leading-relaxed text-slate-700 dark:text-slate-200">{selectedDisruption.cause}</p>
                        </div>
                      )}
                      {selectedDisruption.advice && (
                        <div className="rounded-xl border border-blue-100 bg-blue-50 p-3 dark:border-blue-900/40 dark:bg-blue-950/30">
                          <p className="text-[10px] font-black uppercase tracking-widest text-blue-600 dark:text-blue-300">{tr('Reisadvies')}</p>
                          <p className="mt-1 text-sm font-bold leading-relaxed text-slate-700 dark:text-slate-200">{selectedDisruption.advice}</p>
                        </div>
                      )}
                    </div>
                  )}
                  {(selectedDisruption.updatedLabel || selectedDisruption.sourceLabel) && (
                    <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-4 text-[10px] font-bold uppercase tracking-wider text-slate-400 dark:border-slate-800">
                      <span>{selectedDisruption.updatedLabel ? `${tr('Bijgewerkt')} ${selectedDisruption.updatedLabel}` : tr('Actualiteit onbekend')}</span>
                      {selectedDisruption.sourceLabel && <span>{tr('Bron')}: {selectedDisruption.sourceLabel}</span>}
                    </div>
                  )}
                </CardContent>
              </Card>
            </aside>
          )}
        </div>
      </div>
    </div>
  );
};

export default Disruptions;
