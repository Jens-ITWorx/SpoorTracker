"use client";

import React, { useEffect, useMemo, useState } from 'react';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Search, TrainFront, Clock, Building2, Globe, RefreshCw, SlidersHorizontal, X, Eye, Link2 } from 'lucide-react';
import { useNationalBoard, useStationBoard, useStations } from '@/api/hooks';
import { cn } from '@/lib/utils';
import { normalizeStationName, normalizeTrain, unwrapRows } from '@/lib/normalize';
import { railDelayMinutes, railPunctualitySummary, railStatusClass, railStatusTooltip, railStatusView } from '@/lib/rail-status';
import { bestDepartureDisplay, bestDepartureEpochMs, parseDisplayTimeForToday } from '@/lib/time';
import TrainDetailSheet from '@/components/dashboard/TrainDetailSheet';
import { useSearchParams } from 'react-router-dom';
import { OperationalStatus } from '@/components/ui/OperationalStatus';
import { tr } from "@/lib/phrases";
import { ErrorState, LoadingWorkspace } from '@/components/platform/primitives';
import StationPicker from '@/components/planner/StationPicker';
import { boardSharePath, copyShareLink, shareUrl } from '@/lib/share';

type BoardMode = 'national' | 'station';
type StatusFilter = 'all' | 'delayed' | 'canceled' | 'ontime' | 'stale';
type SortMode = 'departure' | 'delay_desc' | 'station' | 'type';

const TRAIN_TYPES = ['IC', 'L', 'S', 'P', 'INT'];

function friendlyBoardSource(source: string): string {
  const normalized = String(source || '').toLowerCase();
  if (!normalized) return tr('Wordt bijgewerkt');
  if (normalized.includes('traindb_departures')) return tr('Dienstregeling bevestigd');
  if (normalized.includes('mapfeed_fallback')) return tr('Actuele posities beperkt');
  if (normalized.includes('db_interpolation')) return tr('Positie wordt geschat');
  if (normalized.includes('runtime')) return tr('Live bijgewerkt');
  if (normalized.includes('irail')) return tr('Live vertrekgegevens');
  if (normalized.includes('snapshot')) return tr('Laatste bekende vertrekgegevens');
  return tr('Vertrekgegevens beschikbaar');
}

function trainDelayMinutes(train: UnsafeBackendPayload): number {
  return railDelayMinutes(train);
}

function trainStatusKey(train: UnsafeBackendPayload): Exclude<StatusFilter, 'all'> {
  const status = railStatusView(train);
  if (status.canceled) return 'canceled';
  return status.delayed ? 'delayed' : status.stale ? 'stale' : 'ontime';
}

function trainTypeLabel(train: UnsafeBackendPayload): string {
  return String(train.type || train.raw?.train_type || 'IC').toUpperCase();
}

function departureSortValue(train: UnsafeBackendPayload): number {
  return bestDepartureEpochMs(train) ?? parseDisplayTimeForToday(train.time || train.departure_time) ?? Number.MAX_SAFE_INTEGER;
}

function departureDisplay(train: UnsafeBackendPayload): string {
  return bestDepartureDisplay(train, '—');
}

function boardStationLabel(train: UnsafeBackendPayload): string {
  return train.board_station || train.station || train.departure_station || train.from || train.origin || train.previous_stop || '—';
}

function directionLabel(train: UnsafeBackendPayload): string {
  return train.to || train.direction || train.destination || train.next_stop || '-';
}

function isPlaceholderLabel(value: string): boolean {
  const normalized = String(value || '').trim();
  return !normalized || normalized === '-' || normalized === '\u2014' || normalized === '\u00e2\u20ac\u201d';
}

function routeHint(train: UnsafeBackendPayload, mode: BoardMode): string {
  const station = boardStationLabel(train);
  const direction = directionLabel(train);
  if (mode === 'national') return '';
  const from = train.from || train.origin || station;
  return !isPlaceholderLabel(from) && !isPlaceholderLabel(direction) ? `${from} naar ${direction}` : '';
}

function compareText(a: string, b: string): number {
  return a.localeCompare(b, 'nl-BE', { sensitivity: 'base' });
}

const NationalBoard = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedStation = searchParams.get('station')?.trim() || '';
  const [choosingStation, setChoosingStation] = useState(false);
  const mode: BoardMode = selectedStation || choosingStation ? 'station' : 'national';
  const [query, setQuery] = useState('');
  const [stationInput, setStationInput] = useState(selectedStation);
  useEffect(() => setStationInput(selectedStation), [selectedStation]);
  const [trainTypeFilter, setTrainTypeFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [sortMode, setSortMode] = useState<SortMode>('departure');
  const [selectedTrainId, setSelectedTrainId] = useState<string | null>(null);
  const [selectedTrainContext, setSelectedTrainContext] = useState<UnsafeBackendPayload | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const boardStation = mode === 'station' ? selectedStation.trim() : '';

  const chooseBoard = (station: string) => {
    const next = new URLSearchParams(searchParams);
    if (station.trim()) next.set('station', station.trim());
    else next.delete('station');
    next.delete('train');
    setChoosingStation(false);
    setFiltersOpen(false);
    setShowAll(false);
    setStationInput(station.trim());
    setSearchParams(next);
  };

  useEffect(() => {
    const trainParam = searchParams.get('train');
    setSelectedTrainId(trainParam ? trainParam : null);
  }, [searchParams]);

  const openTrainDetails = (trainId: string, train?: UnsafeBackendPayload) => {
    setSelectedTrainId(trainId);
    setSelectedTrainContext(train || null);
    const next = new URLSearchParams(searchParams);
    next.set('train', trainId);
    setSearchParams(next, { replace: true });
  };

  const closeTrainDetails = () => {
    setSelectedTrainId(null);
    setSelectedTrainContext(null);
    const next = new URLSearchParams(searchParams);
    next.delete('train');
    setSearchParams(next, { replace: true });
  };

  const nationalQuery = useNationalBoard({ limit: 1000, active_only: true });
  const stationQuery  = useStationBoard(mode === 'station' ? selectedStation : '');
  const { data: stationsData, isFetching: stationsLoading, isError: stationsFailed } = useStations();

  // Station autocomplete suggestions
  const stationSuggestions = useMemo(() => {
    if (stationInput.length < 2) return [];
    const raw = unwrapRows(stationsData, ['stations', 'results', 'data', 'items']);
    const term = stationInput.trim().toLowerCase();
    return raw
      .map(normalizeStationName)
      .filter(Boolean)
      .filter((n: string) => n.toLowerCase().includes(term))
      .slice(0, 8);
  }, [stationInput, stationsData]);



  const nationalTrains = useMemo(() => {
    const data = nationalQuery.data as UnsafeBackendPayload;
    const list = unwrapRows(data?.boards?.departures || data, ['departures', 'trains', 'rows', 'data', 'items']);
    return list.map((item: UnsafeBackendPayload) => {
      const normalized = normalizeTrain(item);
      const delay = trainDelayMinutes({ ...normalized, raw: item });
      return { ...normalized, delay, delayMinutes: delay };
    });
  }, [nationalQuery.data]);

  const stationDepartures = useMemo(() => {
    const data = stationQuery.data as UnsafeBackendPayload;
    if (!selectedStation || stationQuery.isPlaceholderData || !data) return [];
    const deps = unwrapRows(data?.boards?.departures || data, ['departures', 'trains', 'rows', 'data', 'items']);
    return deps.map((item: UnsafeBackendPayload) => {
      const normalized = normalizeTrain(item);
      const delay = trainDelayMinutes({ ...normalized, raw: item });
      return { ...normalized, delay, delayMinutes: delay };
    });
  }, [stationQuery.data, stationQuery.isPlaceholderData, selectedStation]);

  const trains = mode === 'national' ? nationalTrains : stationDepartures;

  const trainTypeOptions = useMemo(() => {
    const discovered = Array.from(new Set(trains.map(trainTypeLabel).filter(Boolean)));
    const cleanDiscovered = discovered.filter((value): value is string => Boolean(value));
    return Array.from(new Set([...TRAIN_TYPES, ...cleanDiscovered])).sort(compareText);
  }, [trains]);

  const filtered = useMemo(() => {
    let list = trains;
    if (trainTypeFilter !== 'all') {
      list = list.filter(t => trainTypeLabel(t) === trainTypeFilter);
    }
    if (statusFilter !== 'all') {
      list = list.filter(t => trainStatusKey(t) === statusFilter);
    }
    if (query.trim()) {
      const needle = query.trim().toLowerCase();
      list = list.filter(t =>
        [t.trainNum, directionLabel(t), t.from, t.direction, t.type, t.platform, boardStationLabel(t), t.status]
          .some(v => String(v ?? '').toLowerCase().includes(needle))
      );
    }
    return [...list].sort((a, b) => {
      if (sortMode === 'delay_desc') {
        const delayDiff = trainDelayMinutes(b) - trainDelayMinutes(a);
        return delayDiff || departureSortValue(a) - departureSortValue(b);
      }
      if (sortMode === 'station') {
        return compareText(boardStationLabel(a), boardStationLabel(b)) || departureSortValue(a) - departureSortValue(b);
      }
      if (sortMode === 'type') {
        return compareText(trainTypeLabel(a), trainTypeLabel(b)) || departureSortValue(a) - departureSortValue(b);
      }
      return departureSortValue(a) - departureSortValue(b);
    });
  }, [trains, query, trainTypeFilter, statusFilter, sortMode]);

  const isLoading = mode === 'national' ? nationalQuery.isLoading : Boolean(selectedStation) && (stationQuery.isLoading || stationQuery.isPlaceholderData);
  const activeBoard = mode === 'national' ? nationalQuery : stationQuery;
  const missingPayload = activeBoard.isSuccess && activeBoard.data == null && (mode === 'national' || Boolean(selectedStation));
  const isError = activeBoard.isError || missingPayload;
  const error     = mode === 'national' ? nationalQuery.error : stationQuery.error;
  const refetch   = mode === 'national' ? nationalQuery.refetch : stationQuery.refetch;
  const canRefresh = mode === 'national' || Boolean(selectedStation);
  const refreshing = mode === 'national' ? nationalQuery.isFetching : stationQuery.isFetching;
  const boardMeta = (mode === 'national' ? nationalQuery.data : selectedStation && !stationQuery.isPlaceholderData ? stationQuery.data : null) as UnsafeBackendPayload;
  const source = boardMeta?.meta?.source || boardMeta?.source || '';
  const updatedAt = boardMeta?.meta?.updated_at || boardMeta?.updated_at || boardMeta?.timestamp || '';
  const visibleLimit = 80;
  const visibleRows = showAll ? filtered : filtered.slice(0, visibleLimit);
  const hiddenCount = Math.max(0, filtered.length - visibleRows.length);
  const boardSourceLabel = source ? friendlyBoardSource(source) : tr('bron wordt bepaald');

  const selectedTrain = useMemo(() => {
    if (!selectedTrainId) return null;
    if (selectedTrainContext && String(selectedTrainContext.id || selectedTrainContext.trainNum || selectedTrainContext.shortname || '') === selectedTrainId) {
      return selectedTrainContext;
    }
    return trains.find((train: UnsafeBackendPayload) => String(train.id || train.trainNum || train.shortname || '') === selectedTrainId)
      || trains.find((train: UnsafeBackendPayload) => String(train.id || '').includes(selectedTrainId) || selectedTrainId.includes(String(train.id || '')))
      || null;
  }, [selectedTrainId, selectedTrainContext, trains]);
  const activeFilterCount = [
    query.trim() !== '',
    trainTypeFilter !== 'all',
    statusFilter !== 'all',
    sortMode !== 'departure',
  ].filter(Boolean).length;
  const resetBoardFilters = () => {
    setQuery('');
    setTrainTypeFilter('all');
    setStatusFilter('all');
    setSortMode('departure');
    setShowAll(false);
  };

  const kpis = useMemo(() => {
    const statuses = filtered.map(t => railStatusView(t));
    const punctuality = railPunctualitySummary(statuses);
    return punctuality;
  }, [filtered]);

  return (
    <div className="spoor-page spoor-board-page animate-fade-in-up">
      <div className="spoor-page-inner spoor-page-stack">

        {/* Header */}
        <div className="spoor-page-header">
          <div className="space-y-1">
            <h1 className="spoor-page-title">{tr("Vertrekbord")}</h1>
            <p className="spoor-page-copy hidden sm:block">{tr("Nationaal overzicht of per station — klik een rit aan voor details.")}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              aria-pressed={mode === 'national'}
              variant={mode === 'national' ? 'default' : 'outline'}
              onClick={() => { chooseBoard(''); }}
              className={cn('rounded-xl h-11 sm:h-9 px-3 text-sm font-bold gap-2', mode === 'national' && 'bg-primary text-primary-foreground')}
            >
              <Globe size={15} />{tr("Nationaal")}</Button>
            <Button
              aria-pressed={mode === 'station'}
              variant={mode === 'station' ? 'default' : 'outline'}
              onClick={() => { setChoosingStation(true); setFiltersOpen(false); setShowAll(false); }}
              className={cn('rounded-xl h-11 sm:h-9 px-3 text-sm font-bold gap-2', mode === 'station' && 'bg-primary text-primary-foreground')}
            >
              <Building2 size={15} />{tr("Per Station")}</Button>
            <Button
              variant="outline"
              onClick={() => void copyShareLink(shareUrl(boardSharePath(boardStation)))}
              className="h-11 w-11 rounded-xl p-0 text-sm font-bold sm:h-9 sm:w-auto sm:gap-2 sm:px-3"
              aria-label={boardStation ? `${tr('Kopieer link naar bord')} ${boardStation}` : tr('Kopieer link naar bord')}
            >
              <Link2 size={15} /><span className="hidden sm:inline">{tr("Kopieer link")}</span></Button>
          </div>
        </div>

        {/* Station picker (only in station mode) */}
        {mode === 'station' && (
          <div className="spoor-surface relative p-3">
            <div className="flex items-end gap-2">
              <div className="min-w-0 flex-1">
                <StationPicker id="board-station" label={tr("Station kiezen")} placeholder={tr("Typ een stationsnaam...")}
                  value={stationInput} suggestions={stationSuggestions} loading={stationsLoading} failed={stationsFailed}
                  onChange={setStationInput} onSelect={chooseBoard} onSubmit={() => { if (stationInput.trim()) chooseBoard(stationInput); }}
                />
              </div>
              <Button onClick={() => chooseBoard(stationInput)} disabled={!stationInput.trim()} className="h-11 rounded-xl">
                {tr("Zoeken")}
              </Button>
            </div>
            {selectedStation && stationInput.trim() !== selectedStation && (
              <p className="text-xs text-slate-400 mt-2">{tr("Vertrektijden voor")} <span className="font-bold text-slate-700 dark:text-slate-200">{selectedStation}</span>
              </p>
            )}
          </div>
        )}

        {/* Filter + Search bar */}
        <div className="spoor-surface spoor-board-shell">
          <div className="flex flex-col gap-2 border-b border-slate-100 p-3 dark:border-slate-800 lg:flex-row">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={16} />
              <Input
                aria-label={tr("Vertrekken doorzoeken")} placeholder={tr("Zoek op trein, station, richting, perron...")}
                className="h-11 rounded-xl border-none bg-slate-50 pl-10 pr-10 text-sm dark:bg-slate-800 lg:h-9"
                value={query}
                onChange={e => { setQuery(e.target.value); setShowAll(false); }}
              />
              {query && (
                <button
                  type="button"
                  onClick={() => { setQuery(''); setShowAll(false); }}
                  className="absolute right-2 top-1/2 inline-flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-200 hover:text-slate-700 dark:hover:bg-slate-700 dark:hover:text-white"
                  aria-label={tr("Zoekterm wissen")}
                >
                  <X size={14} />
                </button>
              )}
            </div>
            <div className="flex gap-2 lg:hidden">
              <Button
                variant="outline"
                onClick={() => setFiltersOpen((value) => !value)}
                className="h-11 flex-1 rounded-xl border-slate-200 font-bold dark:border-slate-700"
                aria-expanded={filtersOpen}
              >
                <SlidersHorizontal size={15} className="mr-2" /> Filters
                {activeFilterCount > 0 && (
                  <span className="ml-2 rounded-full bg-blue-600 px-1.5 py-0.5 text-[10px] font-black text-white">{activeFilterCount}</span>
                )}
              </Button>
              <Button
                variant="outline"
                size="icon"
                onClick={() => refetch()}
                disabled={!canRefresh || refreshing}
                className="h-11 w-11 shrink-0 rounded-xl border-slate-200 dark:border-slate-700"
                aria-label={tr("Verversen")} title={tr("Verversen")}
              >
                <RefreshCw size={16} className={cn(refreshing && 'animate-spin')} />
              </Button>
            </div>
            <div className={cn("grid gap-2 lg:flex lg:items-center", filtersOpen ? "grid" : "hidden lg:flex")}>
              <Select value={trainTypeFilter} onValueChange={setTrainTypeFilter}>
                <SelectTrigger aria-label={tr("Treintype")} className="h-10 w-full rounded-xl border-slate-200 dark:border-slate-700 lg:h-9 lg:w-36">
                  <SelectValue placeholder="Type" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">Alle types</SelectItem>
                  {trainTypeOptions.map(tt => <SelectItem key={tt} value={tt}>{tt}</SelectItem>)}
                </SelectContent>
              </Select>
              <Select value={statusFilter} onValueChange={(value) => setStatusFilter(value as StatusFilter)}>
                <SelectTrigger aria-label={tr("Status")} className="h-10 w-full rounded-xl border-slate-200 dark:border-slate-700 lg:h-9 lg:w-40">
                  <SelectValue placeholder={tr("Status")} />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">{tr("Alle statussen")}</SelectItem>
                  <SelectItem value="ontime">{tr("Op tijd")}</SelectItem>
                  <SelectItem value="delayed">{tr("Vertraagd")}</SelectItem>
                  <SelectItem value="stale">{tr("Livebeeld verouderd")}</SelectItem>
                  <SelectItem value="canceled">{tr("Geannuleerd")}</SelectItem>
                </SelectContent>
              </Select>
              <Select value={sortMode} onValueChange={(value) => setSortMode(value as SortMode)}>
                <SelectTrigger aria-label={tr("Sortering")} className="h-10 w-full rounded-xl border-slate-200 dark:border-slate-700 lg:h-9 lg:w-40">
                  <SelectValue placeholder="Sortering" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="departure">{tr("Vertrektijd")}</SelectItem>
                  <SelectItem value="delay_desc">{tr("Meeste vertraging")}</SelectItem>
                  <SelectItem value="station">{tr("Station")}</SelectItem>
                  <SelectItem value="type">Type</SelectItem>
                </SelectContent>
              </Select>
              {activeFilterCount > 0 && (
                <Button
                  type="button"
                  variant="ghost"
                  onClick={resetBoardFilters}
                  className="h-10 rounded-xl text-xs font-black text-slate-500 hover:text-slate-950 dark:text-slate-400 dark:hover:text-white lg:h-9"
                >
                  Reset
                </Button>
              )}
            </div>
            <Button
              variant="outline"
              size="icon"
              onClick={() => refetch()}
              disabled={!canRefresh || refreshing}
              className="hidden h-9 w-9 shrink-0 rounded-xl border-slate-200 dark:border-slate-700 lg:inline-flex"
              aria-label={tr("Verversen")} title={tr("Verversen")}
            >
              <RefreshCw size={16} className={cn(refreshing && 'animate-spin')} />
            </Button>
            <div className="flex min-w-0 items-center gap-2 rounded-xl bg-blue-50 px-3 py-2 text-[10px] font-black uppercase tracking-[0.08em] text-blue-600 dark:bg-blue-900/30 dark:text-blue-400 lg:h-9 lg:py-0">
              <span>{filtered.length}/{trains.length} {tr('treinen')}</span>
              {source && <span className="hidden truncate text-slate-400 sm:inline">{tr('Bron:')} {friendlyBoardSource(source)}</span>}
              {updatedAt && <span className="hidden truncate text-slate-400 xl:inline">Update: {String(updatedAt).slice(0, 16)}</span>}
            </div>
          </div>

          {/* Table */}
          {isError ? (
            <ErrorState
              className="m-4"
              title={tr("Vertrekbord kon niet worden geladen.")}
              description={missingPayload ? tr('De bron heeft geen vertrekbord teruggestuurd. Probeer opnieuw te verversen.') : error instanceof Error ? error.message : tr('Probeer opnieuw te verversen.')}
              retry={() => refetch()}
            />
          ) : isLoading && !filtered.length ? (
            <LoadingWorkspace title={tr("Vertrekbord wordt bijgewerkt...")}
              description={tr("We halen live vertrektijden en perroninformatie op. De tabel blijft stabiel terwijl de bron antwoordt.")} />
          ) : !filtered.length ? (
            <div className="p-4">
              <OperationalStatus
                tone={mode === 'station' && !selectedStation ? 'info' : trains.length === 0 ? 'info' : 'warning'}
                icon={TrainFront}
                title={mode === 'station' && !selectedStation
                  ? tr('Kies een station')
                  : trains.length === 0
                    ? tr('Geen vertrekken in dit venster')
                    : tr('Geen resultaten met deze filters')}
                description={mode === 'station' && !selectedStation
                  ? tr('Typ een station om actuele vertrektijden te zien.')
                  : trains.length === 0
                    ? tr('Dat kan kloppen op rustige momenten of wanneer de livebron geen actieve vertrekken doorgeeft. Probeer te verversen of bekijk storingen.')
                    : tr('De bron bevat vertrekken, maar de huidige zoekterm of filters verbergen alles.')}
                details={[`${tr('Bron:')} ${boardSourceLabel}`]}
                actions={[
                  ...(activeFilterCount > 0 ? [{ label: tr('Filters wissen'), onClick: resetBoardFilters }] : []),
                  ...(canRefresh ? [{ label: tr('Verversen'), onClick: () => refetch(), variant: 'outline' as const }] : []),
                ]}
              />
            </div>
          ) : (
            <>
            <div className="space-y-2 p-3 md:hidden">
              {visibleRows.map((train, index) => {
                const trainId = train.id || train.trainNum || '';
                const displayId = String(train.trainNum || trainId).replace('BE.NMBS.', '');
                const statusView = railStatusView(train);
                const statusLabel = statusView.canceled ? tr('Geannuleerd') : statusView.delayed ? `+${statusView.delayMinutes}m` : statusView.stale ? 'Verouderd' : tr('Op tijd');
                const typeLabel = trainTypeLabel(train);
                return (
                  <button
                    key={`${trainId}-${index}`}
                    type="button"
                    onClick={() => { if (trainId) openTrainDetails(trainId, train); }}
                    className="w-full rounded-xl border border-border bg-surface p-3 text-left transition-colors active:bg-accent"
                  >
                    <div className="grid grid-cols-[4rem_minmax(0,1fr)_auto] items-start gap-3">
                      <div className="border-r border-border pr-2">
                        <span className="sr-only">{tr("Vertrek")} </span>
                        <strong className="block text-xl font-bold tracking-tight tabular-nums text-foreground">{departureDisplay(train)}</strong>
                        <span className="mt-1 block text-xs font-medium text-muted-foreground">{typeLabel}</span>
                      </div>
                      <div className="min-w-0">
                        <strong className="block break-words text-base leading-tight text-foreground">{directionLabel(train)}</strong>
                        <span className="mt-1 block text-xs text-muted-foreground">
                          {mode === 'national' ? boardStationLabel(train) + ' · ' : ''}{displayId}
                        </span>
                        <Badge className={cn('mt-2 rounded-full px-2 text-xs', railStatusClass(statusView, 'soft'))} title={railStatusTooltip(statusView)}>
                          {statusLabel}
                        </Badge>
                      </div>
                      <div className="min-w-10 rounded-lg border border-border bg-surface-muted px-2 py-1 text-center">
                        <span className="block text-[11px] text-muted-foreground">{tr("Perron")}</span>
                        <strong className="block text-base tabular-nums text-foreground">{train.platform || '—'}</strong>
                      </div>
                    </div>
                  </button>
                );
              })}
              {hiddenCount > 0 && (
                <Button
                  variant="outline"
                  onClick={() => setShowAll(true)}
                  className="mt-1 h-11 w-full rounded-xl text-sm font-black"
                >
                  Toon {hiddenCount} extra treinen
                </Button>
              )}
            </div>
            <div className="hidden overflow-x-auto md:block">
              <Table className="spoor-board-table">
                <TableHeader>
                  <TableRow className="bg-slate-50/50 dark:bg-slate-800/30 border-b border-slate-100 dark:border-slate-800">
                    <TableHead className="px-3 py-2 font-bold text-[10px] uppercase tracking-[0.14em] text-slate-400">{tr("Vertrek")}</TableHead>
                    <TableHead className="px-3 py-2 font-bold text-[10px] uppercase tracking-[0.14em] text-slate-400">{tr("Trein")}</TableHead>
                    {mode === 'national' && (
                      <TableHead className="px-3 py-2 font-bold text-[10px] uppercase tracking-[0.14em] text-slate-400">{tr("Station")}</TableHead>
                    )}
                    <TableHead className="px-3 py-2 font-bold text-[10px] uppercase tracking-[0.14em] text-slate-400">Bestemming</TableHead>
                    <TableHead className="px-3 py-2 font-bold text-[10px] uppercase tracking-[0.14em] text-slate-400">{tr("Perron")}</TableHead>
                    <TableHead className="px-3 py-2 font-bold text-[10px] uppercase tracking-[0.14em] text-slate-400">{tr("Vertraging")}</TableHead>
                    <TableHead className="px-3 py-2 font-bold text-[10px] uppercase tracking-[0.14em] text-slate-400">{tr("Status")}</TableHead>
                    <TableHead className="w-20 px-3 py-2 text-right font-bold text-[10px] uppercase tracking-[0.14em] text-slate-400">Details</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {visibleRows.map((train, index) => {
                    const trainId  = train.id || train.trainNum || '';
                    const displayId = String(train.trainNum || trainId).replace('BE.NMBS.', '');
                    const statusView = railStatusView(train);
                    const statusLabel = statusView.canceled ? tr('GEANNULEERD') : statusView.delayed ? `VERTRAAGD +${statusView.delayMinutes}m` : statusView.stale ? 'STALE' : tr('OP TIJD');
                    const typeLabel = trainTypeLabel(train);
                    return (
                      <TableRow
                        key={`${trainId}-${index}`}
                        className="hover:bg-blue-50/30 dark:hover:bg-blue-900/10 cursor-pointer transition-all group border-b border-slate-50 dark:border-slate-800/50"
                        onClick={() => { if (trainId) openTrainDetails(trainId, train); }}
                      >
                        <TableCell className="px-3 py-2">
                          <div className="flex items-center gap-2">
                            <Clock size={13} className="text-slate-300" />
                            <span className="font-mono font-bold text-slate-700 dark:text-slate-300">{departureDisplay(train)}</span>
                          </div>
                        </TableCell>
                        <TableCell className="px-3 py-2">
                          <div className="flex items-center gap-2.5">
                            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-800">
                              <span className="text-[9px] font-black text-slate-500">{typeLabel}</span>
                            </div>
                            <div className="min-w-0">
                              <span className="block truncate text-sm font-black tracking-normal text-slate-900 dark:text-white">{displayId}</span>
                              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">{typeLabel}</p>
                            </div>
                          </div>
                        </TableCell>
                        {mode === 'national' && (
                          <TableCell className="max-w-[12rem] px-3 py-2 text-sm font-medium text-slate-500">
                            <span className="block truncate" title={boardStationLabel(train)}>{boardStationLabel(train)}</span>
                          </TableCell>
                        )}
                        <TableCell className="max-w-[18rem] px-3 py-2">
                          <span className="block truncate font-bold text-slate-900 transition-colors group-hover:text-blue-600 dark:text-white" title={directionLabel(train)}>
                            {directionLabel(train)}
                          </span>
                          {mode === 'station' && routeHint(train, mode) && (
                            <p className="mt-0.5 truncate text-[11px] text-slate-400">{routeHint(train, mode)}</p>
                          )}
                        </TableCell>
                        <TableCell className="px-3 py-2">
                          <Badge variant="outline" className="rounded-lg border-slate-200 px-2 text-[10px] font-bold dark:border-slate-700">
                            {train.platform || '—'}
                          </Badge>
                        </TableCell>
                        <TableCell className="px-3 py-2">
                          <span className={cn(
                            'font-mono text-xs font-black',
                            statusView.canceled ? 'text-rose-600 dark:text-rose-300' : statusView.delayed ? 'text-amber-600 dark:text-amber-300' : 'text-emerald-600 dark:text-emerald-300',
                          )}>
                            {statusView.canceled ? 'N/A' : statusView.delayed ? `+${statusView.delayMinutes}m` : '—'}
                          </span>
                        </TableCell>
                        <TableCell className="px-3 py-2">
                          <Badge className={cn(
                            'rounded-full border-none px-2.5 py-1 text-[10px] font-bold',
                            railStatusClass(statusView, 'soft')
                          )} title={railStatusTooltip(statusView)}>
                            {statusLabel}
                          </Badge>
                        </TableCell>
                        <TableCell className="px-3 py-2 text-right">
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            className="h-9 w-9 rounded-lg text-blue-600 hover:bg-blue-50 dark:text-blue-300 dark:hover:bg-blue-950/40"
                            aria-label={`${tr("Ritdetails openen")} ${/^\d/.test(displayId) ? `${typeLabel} ${displayId}` : displayId}`}
                            onClick={(event) => {
                              event.stopPropagation();
                              if (trainId) openTrainDetails(trainId, train);
                            }}
                          >
                            <Eye size={16} />
                          </Button>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
              {hiddenCount > 0 && (
                <div className="flex justify-center border-t border-slate-100 p-3 dark:border-slate-800">
                  <Button
                    variant="outline"
                    onClick={() => setShowAll(true)}
                    className="h-8 rounded-full px-3 text-xs font-black"
                  >
                    Toon {hiddenCount} extra vertrekken
                  </Button>
                </div>
              )}
            </div>
            </>
          )}
          {!isLoading && !isError && filtered.length > 0 && (
            <div className="spoor-board-footer">
              <div>
                <span data-tone="success"><i />{kpis.onTime} {tr('Op tijd')}</span>
                <span data-tone="warning"><i />{kpis.delayed} {tr('Vertraagd')}</span>
                <span data-tone="danger"><i />{kpis.canceled} {tr('Geannuleerd')}</span>
              </div>
              <p>{visibleRows.length} van {filtered.length} {tr('vertrekken getoond')}</p>
            </div>
          )}
        </div>
      </div>

      <TrainDetailSheet trainId={selectedTrainId || ''} train={selectedTrain || undefined} defaultTab="route" onClose={closeTrainDetails} />
    </div>
  );
};

export default NationalBoard;
