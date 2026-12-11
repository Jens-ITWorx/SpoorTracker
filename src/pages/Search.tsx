"use client";

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { ErrorState, LoadingWorkspace, PageHeader, Surface } from '@/components/platform/primitives';
import { Badge } from '@/components/ui/badge';
import { Search as SearchIcon, TrainFront, MapPin, X, Clock, Trash2, ArrowRight } from 'lucide-react';
import { useStationSearch, useNetworkMap } from '@/api/hooks';
import { normalizeTrain, unwrapLiveTrainPayload } from '@/lib/normalize';
import { railStatusClass, railStatusView } from '@/lib/rail-status';
import { useTranslation } from '@/context/LanguageContext';
import TrainDetailSheet from '@/components/dashboard/TrainDetailSheet';
import StationDetailSheet from '@/components/dashboard/StationDetailSheet';
import { clearRecentSearches, getRecentSearches, rememberSearch } from '@/lib/recent-searches';
import { tr } from "@/lib/phrases";

const trainResultId = (train: UnsafeBackendPayload) => String(
  train.id ||
  train.trainNum ||
  train.serviceId ||
  train.vehicleId ||
  train.train_id ||
  train.name ||
  ''
).trim();

const stationResultName = (station: UnsafeBackendPayload) => {
  const raw = typeof station === 'string' ? station : station?.display_name || station?.name || station?.id;
  return String(raw || '').trim().replace(/\s+/g, ' ');
};

const SearchPage = () => {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const query = new URLSearchParams(location.search).get('q') || '';
  const normalizedQuery = query.trim().replace(/\s+/g, ' ');
  
  const [selectedTrain, setSelectedTrain] = useState<string | null>(null);
  const [selectedStation, setSelectedStation] = useState<string | null>(null);
  const [searchInput, setSearchInput] = useState(query);
  const [showAllStations, setShowAllStations] = useState(false);
  const [showAllTrains, setShowAllTrains] = useState(false);
  const [recentSearches, setRecentSearches] = useState<string[]>(() => getRecentSearches());

  useEffect(() => {
    setSearchInput(normalizedQuery || query);
    setShowAllStations(false);
    setShowAllTrains(false);
    setSelectedTrain(null);
    setSelectedStation(null);
  }, [normalizedQuery, query]);

  const submitSearch = (event: React.FormEvent) => {
    event.preventDefault();
    const value = searchInput.trim().replace(/\s+/g, ' ');
    if (value) setRecentSearches(rememberSearch(value));
    navigate(value ? `/search?q=${encodeURIComponent(value)}` : '/search');
  };

  const clearSearch = () => {
    setSearchInput('');
    setShowAllStations(false);
    setShowAllTrains(false);
    setSelectedTrain(null);
    setSelectedStation(null);
    if (query) navigate('/search');
  };

  const runQuickSearch = (value: string) => {
    const normalized = value.trim().replace(/\s+/g, ' ');
    if (!normalized) return;
    setSearchInput(normalized);
    setRecentSearches(rememberSearch(normalized));
    navigate(`/search?q=${encodeURIComponent(normalized)}`);
  };

  const inputRef = useRef<HTMLInputElement>(null);
  const searchStations = normalizedQuery.length >= 2;
  const stationSearch = useStationSearch(normalizedQuery);
  const searchTrains = /^[slp]$/i.test(normalizedQuery)
    || (searchStations && /\d|\b(ic|int|ec|ice|tgv|icb|eurocity|eurostar)\b/i.test(normalizedQuery));
  const trainSearch = useNetworkMap(1000, { enabled: searchTrains, intervalMs: 30_000 });
  const boardData = trainSearch.data;
  const stationResults = stationSearch.isPlaceholderData ? undefined : stationSearch.data;

  const filteredTrains = useMemo(() => {
    if (!searchTrains || !boardData) return [];
    const q = normalizedQuery.toLowerCase();
    const serviceQuery = q.replace(/\s+/g, '');
    const seen = new Set<string>();
    return unwrapLiveTrainPayload(boardData)
      .map(normalizeTrain)
      .filter(t => {
        const key = trainResultId(t).toLowerCase();
        if (!key || !t.active || seen.has(key)) return false;
        const numbers = [key.replace(/^be\.nmbs\./, ''), t.trainNum, `${t.type}${t.trainNum}`];
        const matchesType = String(t.type).toLowerCase() === q;
        const matchesService = serviceQuery.length > 1 && (key === serviceQuery || numbers.some(
          value => String(value).toLowerCase().replace(/\s+/g, '').includes(serviceQuery),
        ));
        if (!matchesType && !matchesService) return false;
        seen.add(key);
        return true;
      });
  }, [boardData, normalizedQuery, searchTrains]);

  const stations = useMemo(() => {
    const raw = (stationResults as UnsafeBackendPayload)?.results || (Array.isArray(stationResults) ? stationResults : []);
    const seen = new Set<string>();
    return raw
      .map(stationResultName)
      .filter(Boolean)
      .filter((name: string) => {
        const key = name.trim().toLowerCase();
        if (!key || seen.has(key)) return false;
        seen.add(key);
        return true;
      });
  }, [stationResults]);

  const visibleStations = showAllStations ? stations : stations.slice(0, 12);
  const visibleTrains = showAllTrains ? filteredTrains : filteredTrains.slice(0, 12);
  const hiddenStations = Math.max(0, stations.length - visibleStations.length);
  const hiddenTrains = Math.max(0, filteredTrains.length - visibleTrains.length);
  const openMapClass = "inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-lg text-primary hover:bg-primary/10";
  const rowClass = "flex items-center gap-2 border-b border-border px-3 last:border-0 focus-within:bg-surface-muted hover:bg-surface-muted";
  const detailClass = "flex min-h-14 min-w-0 flex-1 items-center gap-3 rounded-lg py-2 text-left font-semibold text-foreground";
  const chipClass = "min-h-11 rounded-full border border-border bg-surface px-4 text-sm font-semibold text-foreground hover:border-primary hover:text-primary";

  return (
    <div className="spoor-page">
      <div className="spoor-page-inner spoor-page-stack max-w-5xl">
        <PageHeader
          title={normalizedQuery ? `${tr("Zoekresultaten voor")} “${normalizedQuery}”` : tr("Zoeken in SpoorTracker")}
          description={tr("Zoek een station, treintype of treinnummer.")}
        />
        <form role="search" onSubmit={submitSearch} className="flex gap-2 rounded-2xl border border-border bg-surface p-2 shadow-sm">
          <div className="relative min-w-0 flex-1">
            <SearchIcon aria-hidden="true" size={18} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <input
              ref={inputRef} value={searchInput}
              aria-label={tr("Zoeken in SpoorTracker")} placeholder={t.header.searchPlaceholder}
              onChange={event => setSearchInput(event.target.value)}
              onKeyDown={event => { if (event.key === "Escape") clearSearch(); }}
              className="h-12 w-full rounded-xl border border-border bg-surface-muted pl-10 pr-11 text-base font-semibold text-foreground"
            />
            {searchInput && <button type="button" aria-label={tr("Zoekveld wissen")} className={`${openMapClass} absolute right-0 top-1/2 -translate-y-1/2`} onClick={() => { clearSearch(); inputRef.current?.focus(); }}><X size={16} /></button>}
          </div>
          <button type="submit" className="flex min-h-11 items-center gap-2 rounded-xl bg-primary px-4 text-sm font-bold text-primary-foreground">{tr("Zoek")}<ArrowRight size={16} aria-hidden="true" /></button>
        </form>

        {!normalizedQuery ? (
          <Surface className="space-y-5 p-5">
            <div>
              <h2 className="mb-2 text-base font-bold">{tr("Snel zoeken")}</h2>
              <div className="flex flex-wrap gap-2">
                {["Gent", "IC", "Brussel"].map(chip => <button key={chip} type="button" aria-label={`${tr("Snel zoeken")} · ${chip}`} className={chipClass} onClick={() => runQuickSearch(chip)}>{chip}</button>)}
              </div>
            </div>
            {recentSearches.length > 0 && <div className="border-t border-border pt-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="flex items-center gap-2 text-base font-bold"><Clock size={16} />{tr("Recent gezocht")}</h2>
                <button type="button" className={openMapClass} aria-label={tr("Recente zoekopdrachten wissen")} onClick={() => { clearRecentSearches(); setRecentSearches([]); }}><Trash2 size={16} /></button>
              </div>
              <div className="flex flex-wrap gap-2">{recentSearches.map(item => <button key={item} type="button" className={chipClass} onClick={() => runQuickSearch(item)}>{item}</button>)}</div>
            </div>}
          </Surface>
        ) : !searchStations && !searchTrains ? (
          <p role="status" className="rounded-xl border border-border bg-surface-muted p-4 text-sm">{tr("Typ minstens 2 tekens")}</p>
        ) : (
          <div className={searchTrains && searchStations ? "grid items-start gap-4 lg:grid-cols-2" : "grid gap-4"}>
            {searchStations && <section className="min-w-0">
              <h2 className="mb-2 flex items-center gap-2 text-lg font-bold"><MapPin size={18} className="text-primary" />{tr("Stations")}</h2>
              {stationSearch.isError && <ErrorState title={tr("Stations konden niet worden opgehaald.")} retry={() => { void stationSearch.refetch(); }} />}
              {stationSearch.isLoading || stationSearch.isPlaceholderData ? <LoadingWorkspace title={tr("Netwerk doorzoeken...")} /> : (
                stations.length > 0 ? <Surface>
                  {visibleStations.map((name: string) => <div key={name} className={rowClass}>
                    <button type="button" className={detailClass} aria-label={`${tr("Open stationdetails voor")} ${name}`} onClick={() => setSelectedStation(name)}>{name}</button>
                    <button type="button" className={openMapClass} title={tr("Toon op kaart")} aria-label={`${tr("Toon op kaart")} · ${name}`} onClick={() => navigate(`/map?station=${encodeURIComponent(name)}`)}><MapPin size={18} /></button>
                  </div>)}
                  {hiddenStations > 0 && <button type="button" className="min-h-11 w-full text-sm font-bold text-primary" onClick={() => setShowAllStations(true)}>{tr("Toon meer")} ({hiddenStations})</button>}
                </Surface> : !stationSearch.isError && <p role="status" className="rounded-xl border border-border bg-surface-muted p-4 text-sm text-muted-foreground">{tr("Geen stations gevonden.")}</p>
              )}
            </section>}

            {searchTrains && <section className="min-w-0">
              <h2 className="mb-2 flex items-center gap-2 text-lg font-bold"><TrainFront size={18} className="text-primary" />{tr("Actieve treinen")}</h2>
              {trainSearch.isError && <ErrorState title={tr("Actieve treinen konden niet worden opgehaald.")} retry={() => { void trainSearch.refetch(); }} />}
              {trainSearch.isLoading ? <LoadingWorkspace title={tr("Netwerk doorzoeken...")} /> : (
                filteredTrains.length > 0 ? <Surface>
                  {visibleTrains.map(train => {
                    const id = trainResultId(train);
                    const status = railStatusView(train);
                    return <div key={id} className={rowClass}>
                      <button type="button" className={detailClass} aria-label={`${tr("Open treindetails voor")} ${train.trainNum}`} onClick={() => setSelectedTrain(id)}>
                        <span className="min-w-0 flex-1">
                          <span className="block">{train.trainNum}</span>
                          {train.to && <span className="block truncate text-xs font-normal text-muted-foreground">{train.to}</span>}
                        </span>
                        <Badge className={railStatusClass(status)}>{status.shortLabel}</Badge>
                      </button>
                      <button type="button" className={openMapClass} title={tr("Toon op kaart")} aria-label={`${tr("Toon op kaart")} · ${train.trainNum}`} onClick={() => navigate(`/map?train=${encodeURIComponent(id)}`)}><MapPin size={18} /></button>
                    </div>;
                  })}
                  {hiddenTrains > 0 && <button type="button" className="min-h-11 w-full text-sm font-bold text-primary" onClick={() => setShowAllTrains(true)}>{tr("Toon meer")} ({hiddenTrains})</button>}
                </Surface> : !trainSearch.isError && <p role="status" className="rounded-xl border border-border bg-surface-muted p-4 text-sm text-muted-foreground">{tr("Geen actieve treinen gevonden.")}</p>
              )}
            </section>}
          </div>
        )}
      </div>
      {selectedTrain && <TrainDetailSheet trainId={selectedTrain} onClose={() => setSelectedTrain(null)} />}
      {selectedStation && <StationDetailSheet stationName={selectedStation} onClose={() => setSelectedStation(null)} />}
    </div>
  );
};

export default SearchPage;
