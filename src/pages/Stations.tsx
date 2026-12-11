"use client";

import React, { useMemo, useState } from "react";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Search, MapPin, Loader2, ArrowRight, Building2, Star, X } from "lucide-react";
import { useStationSearch, useStations } from "@/api/hooks";
import StationDetailSheet from "@/components/dashboard/StationDetailSheet";
import { useTranslation } from "@/context/LanguageContext";
import { normalizeStationName, unwrapRows } from "@/lib/normalize";
import { tr } from "@/lib/phrases";
import { ErrorState, PageHeader } from "@/components/platform/primitives";

type StationViewItem = { name: string; score?: number };

const FEATURED_STATION_ALIASES = [
  ["Brussel-Centraal", "Bruxelles-Central"],
  ["Brussel-Zuid", "Bruxelles-Midi"],
  ["Brussel-Noord", "Bruxelles-Nord"],
  ["Antwerpen-Centraal"],
  ["Gent-Sint-Pieters"],
  ["Leuven"],
  ["Mechelen"],
  ["Brugge"],
  ["Hasselt"],
  ["Liege-Guillemins", "Luik-Guillemins"],
  ["Namur", "Namen"],
  ["Kortrijk"],
] as const;

function searchableStationName(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

function stationMatchesAlias(stationName: string, alias: string): boolean {
  const normalizedAlias = searchableStationName(alias);
  return searchableStationName(stationName)
    .split("/")
    .map((part) => part.trim())
    .some((part) => part === normalizedAlias);
}

const Stations = () => {
  const { t } = useTranslation();
  const [query, setQuery] = useState("");
  const [selectedStation, setSelectedStation] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const directory = useStations();
  const search = useStationSearch(query);
  const searchTerm = query.trim();
  const isRemoteSearch = searchTerm.length >= 2;
  const useSearchRanking = isRemoteSearch && !search.isError;
  const activeQuery = useSearchRanking ? search : directory;
  const searching = useSearchRanking && search.isFetching;
  const unavailable = isRemoteSearch && search.isError && !directory.data ? search : activeQuery;

  const stations = useMemo(() => {
    const rawStations = unwrapRows(directory.data, ['stations', 'data', 'items', 'results']);
    const rawSearchResults = unwrapRows(search.isPlaceholderData ? null : search.data, ['results', 'stations', 'data', 'items']);
    const raw = useSearchRanking ? rawSearchResults : rawStations;
    const seen = new Set<string>();
    const mapped: StationViewItem[] = raw
      .map((item: UnsafeBackendPayload) => ({ name: normalizeStationName(item), score: Number.isFinite(Number(item?.score)) ? Number(item.score) : undefined }))
      .filter((item) => {
        if (!item.name || seen.has(item.name)) return false;
        seen.add(item.name);
        return true;
      });
    return useSearchRanking
      ? mapped.sort((a, b) => Number(b.score ?? 0) - Number(a.score ?? 0))
      : mapped.sort((a, b) => a.name.localeCompare(b.name));
  }, [useSearchRanking, search.data, search.isPlaceholderData, directory.data]);

  const filtered = useMemo(() => {
    const term = searchableStationName(searchTerm);
    if (!term || useSearchRanking) return stations;
    return stations.filter((s) => searchableStationName(s.name).includes(term));
  }, [stations, searchTerm, useSearchRanking]);

  const featuredStations = useMemo(() => {
    if (!stations.length) return [];
    const featured = FEATURED_STATION_ALIASES
      .map((aliases) => stations.find((station) => aliases.some((alias) => stationMatchesAlias(station.name, alias))))
      .filter((station): station is StationViewItem => Boolean(station));
    return featured.length ? featured : stations.slice(0, 12);
  }, [stations]);

  const isLanding = !searchTerm && !showAll;
  const loading = useSearchRanking ? searching && !filtered.length : directory.isLoading;
  const visibleLimit = isRemoteSearch ? 36 : 48;
  const visibleStations = isLanding ? featuredStations : showAll ? filtered : filtered.slice(0, visibleLimit);
  const hiddenCount = isLanding ? Math.max(0, filtered.length - featuredStations.length) : Math.max(0, filtered.length - visibleStations.length);
  const statusText = loading
    ? tr('Stations laden')
    : isRemoteSearch
      ? `${filtered.length} zoekresultaten`
      : `${filtered.length} stations beschikbaar`;
  const listTitle = isRemoteSearch
    ? `Zoeken naar "${searchTerm}"`
    : isLanding
      ? tr('Aanbevolen stations')
      : tr('Alle stations');
  const listSubtitle = isRemoteSearch
    ? tr('Resultaten zijn beperkt zodat de lijst scanbaar blijft.')
    : isLanding
      ? tr('Begin met een veelgebruikte hub of typ minstens twee letters om gericht te zoeken.')
      : tr('Klik op een rij voor vertrekbord en stationsdetails.');

  return (
    <div className="spoor-page animate-fade-in-up">
      <div className="spoor-page-inner spoor-page-stack">
        <PageHeader
          eyebrow={tr("Infrastructuur")}
          eyebrowIcon={Building2}
          title={tr("Stationsoverzicht")}
          description={tr("Ontdek alle stations in het Belgische spoornetwerk. Bekijk live vertrektijden, perroninformatie en faciliteiten.")}
          actions={<div className="w-full md:w-[22rem]">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={16} />
              <input
                type="text"
                aria-label={tr("Zoek station, stad of halte")}
                placeholder={tr("Zoek station, stad of halte...")}
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setShowAll(false);
                }}
                className="h-11 w-full rounded-xl border border-slate-200 bg-white pl-9 pr-10 text-sm font-semibold shadow-sm outline-none transition-all placeholder:text-slate-400 focus:border-blue-300 focus:ring-2 focus:ring-blue-500/20 dark:border-slate-800 dark:bg-slate-900"
              />
              {query && (
                <button
                  type="button"
                  aria-label={tr("Zoekterm wissen")}
                  onClick={() => {
                    setQuery("");
                    setShowAll(false);
                  }}
                  className="absolute right-2 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                >
                  <X size={14} />
                </button>
              )}
            </div>
            <div className="mt-1.5 flex min-w-0 items-center justify-between gap-2 text-[10px] font-black uppercase tracking-[0.08em] text-slate-400">
              <span className="truncate" role="status">{statusText}</span>
              {isRemoteSearch && !useSearchRanking && directory.data && <span>{tr("Uit de stationslijst")}</span>}
            </div>
          </div>}
        />

        {/* Main Content */}
        <Card className="spoor-surface">
          <CardHeader className="border-b border-slate-100 px-4 py-3 dark:border-slate-800/70">
            <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="text-sm font-black text-slate-900 dark:text-white">
                  {listTitle}
                </p>
                <p className="mt-0.5 text-xs font-medium text-slate-500">
                  {searching && filtered.length > 0 ? tr("Resultaten worden bijgewerkt zonder de lijst te verbergen.") : listSubtitle}
                </p>
              </div>
              {searching && filtered.length > 0 && (
                <Badge variant="secondary" className="h-6 gap-1 rounded-full text-[10px] font-black uppercase">
                  <Loader2 size={11} className="animate-spin" />
                  Bijwerken
                </Badge>
              )}
            </div>
          </CardHeader>
          <CardContent className="p-3 md:p-4">
            {loading ? (
              <div className="flex min-h-36 flex-col items-center justify-center gap-2 text-slate-400">
                <Loader2 size={20} className="animate-spin text-blue-500" />
                <p className="font-bold uppercase tracking-widest text-xs">{tr("Stationslijst bijwerken...")}</p>
              </div>
            ) : unavailable.isError && !filtered.length ? (
              <ErrorState title={tr("Fout bij laden van stations")} description={tr("Controleer je verbinding en probeer opnieuw te zoeken.")} retry={() => void unavailable.refetch()} />
            ) : filtered.length === 0 ? (
              <div className="flex min-h-36 flex-col items-center justify-center text-center text-slate-400">
                <Search size={24} className="mb-2 opacity-20" />
                <p className="font-bold">{searchTerm ? tr("Geen stations gevonden") : tr("Nog geen stations geladen")}</p>
                <p className="text-sm">{searchTerm ? tr("Probeer een stationsnaam, stad of kortere zoekterm.") : tr("Typ minstens twee letters om gericht te zoeken.")}</p>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="grid min-w-0 grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
                  {visibleStations.map((station) => (
                    <button
                      key={station.name}
                      type="button"
                      title={station.name}
                      onClick={() => setSelectedStation(station.name)}
                      className="group flex min-h-14 min-w-0 items-center justify-between gap-3 rounded-xl border border-slate-100 bg-slate-50/75 px-3.5 py-2.5 text-left transition-colors hover:border-blue-200 hover:bg-white dark:border-slate-800 dark:bg-slate-800/50 dark:hover:border-blue-900/50 dark:hover:bg-slate-800"
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white shadow-sm dark:bg-slate-700">
                          {isLanding ? <Star size={14} className="text-amber-500" /> : <MapPin size={14} className="text-blue-500" />}
                        </div>
                        <div className="min-w-0">
                          <span className="block truncate text-sm font-black text-slate-700 transition-colors group-hover:text-blue-600 dark:text-slate-200 dark:group-hover:text-blue-400">
                            {station.name}
                          </span>

                        </div>
                      </div>
                      <ArrowRight size={15} className="shrink-0 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-blue-400" />
                    </button>
                  ))}
                </div>
                {hiddenCount > 0 && (
                  <div className="flex justify-center">
                    <button
                      type="button"
                      onClick={() => setShowAll(true)}
                      className="h-8 rounded-full border border-slate-200 bg-white px-3 text-xs font-black text-slate-600 shadow-sm transition-colors hover:border-blue-200 hover:text-blue-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300"
                    >
                      Toon {isLanding ? tr('alle stations') : `${hiddenCount} extra stations`}
                    </button>
                  </div>
                )}
              </div>
            )}
          </CardContent>
        </Card>

      </div>

      {selectedStation && (
        <StationDetailSheet stationName={selectedStation} onClose={() => setSelectedStation(null)} />
      )}
    </div>
  );
};

export default Stations;
