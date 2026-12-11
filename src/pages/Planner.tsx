"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "@/context/LanguageContext";
import { useLocation } from "react-router-dom";
import { useAddUserTrip, useAuth, usePlannerRecent, useStationSearch } from "@/api/hooks";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { DEFAULT_FILTERS, type PlannerFilters } from "@/components/planner/preferences";
import StationPicker from "@/components/planner/StationPicker";
import {
  AlertTriangle,
  ArrowRight,
  ArrowRightLeft,
  Clock,
  Info,
  Loader2,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  TrainFront,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { toast } from "sonner";
import { normalizeConnection, normalizeDelayFromSource, normalizeStationName, unwrapRows } from "@/lib/normalize";
import { formatBelgianDateInput, formatBelgianTimeInput } from "@/lib/time";
import { searchPlannerConnections } from "@/api/planner";
import AdvancedFilters from "@/components/planner/AdvancedFilters";
import TrainDetailSheet from "@/components/dashboard/TrainDetailSheet";
import { OperationalStatus } from "@/components/ui/OperationalStatus";
import { tr } from "@/lib/phrases";
import { PageHeader } from "@/components/platform/primitives";

type TravelMode = "depart" | "arrive";
type SortMode = "reliable" | "duration" | "fewest_transfers";

const DEFAULT_QUICK_ROUTES = [
  { from: "Brussel-Centraal", to: "Gent-Sint-Pieters" },
  { from: "Antwerpen-Centraal", to: "Brussel-Zuid" },
  { from: "Leuven", to: "Brussel-Centraal" },
  { from: "Oostende", to: "Brussel-Centraal" },
];

function stationSuggestionsOf(data: UnsafeBackendPayload): string[] {
  const raw = unwrapRows(data, ["results", "stations", "data", "items"]);
  return Array.from(new Set(raw.map(normalizeStationName).filter(Boolean))).slice(0, 6);
}

function runtimeContextOf(conn: UnsafeBackendPayload): UnsafeBackendPayload {
  return conn?.runtime_context || conn?.realtime_context || {};
}

function realtimeWarningsOf(conn: UnsafeBackendPayload): UnsafeBackendPayload[] {
  return unwrapRows(conn?.realtime_warnings || conn?.runtime_warnings || runtimeContextOf(conn)?.warnings, ["warnings", "data", "items", "rows"]);
}

function routeDelayMinutes(conn: UnsafeBackendPayload): number {
  const runtime = runtimeContextOf(conn);
  return Math.max(
    normalizeDelayFromSource(conn),
    normalizeDelayFromSource(runtime, [["max_delay_minutes", "minutes"]]),
  );
}

function legRuntimeDelayMinutes(leg: UnsafeBackendPayload): number {
  const runtime = leg?.runtime_train || leg?.runtimeTrain || {};
  return Math.max(
    normalizeDelayFromSource(leg, [["departure_delay_min", "minutes"]]),
    normalizeDelayFromSource(runtime),
  );
}

function runtimeTrainId(leg: UnsafeBackendPayload): string {
  return String(leg?.runtime_train?.id || leg?.runtimeTrain?.id || leg?.vehicle_id || leg?.vehicleId || leg?.id || "").replace("BE.NMBS.", "");
}

function plannerSegmentsForTrip(conn: UnsafeBackendPayload, fallbackFrom: string, fallbackTo: string): UnsafeBackendPayload[] {
  const legs = Array.isArray(conn.legs) ? conn.legs : Array.isArray(conn.segments) ? conn.segments : [];
  return legs.map((leg: UnsafeBackendPayload, index: number) => {
    const runtime = leg?.runtime_train || leg?.runtimeTrain || {};
    const trainId = runtimeTrainId(leg);
    return {
      segment_index: leg.segment_index || leg.index || index + 1,
      from: leg.from || leg.origin || conn.from || fallbackFrom,
      to: leg.to || leg.destination || conn.to || fallbackTo,
      departure_time: leg.departureTime || leg.departure_time || leg.departure || '',
      arrival_time: leg.arrivalTime || leg.arrival_time || leg.arrival || '',
      train_id: trainId ? `BE.NMBS.${trainId.replace('BE.NMBS.', '')}` : (leg.vehicle_id || runtime.id || ''),
      train_number: trainId || leg.train_number || leg.id || '',
      train_type: leg.trainType || leg.train_type || leg.type || '',
      platform: leg.platform || leg.platform_origin || leg.departure_platform || '',
      delay_minutes: legRuntimeDelayMinutes(leg),
      wait_min: leg.wait_min || leg.waitMin || null,
      connection_risk: leg.connection_risk || leg.risk || null,
      transfer_score: leg.transfer_score || null,
      runtime_matched: Boolean(runtime && Object.keys(runtime).length),
    };
  });
}

function currentDateInputValue() {
  return formatBelgianDateInput();
}

function currentTimeInputValue() {
  return formatBelgianTimeInput();
}

function humanTravelDate(value: string) {
  if (!value) return tr("vandaag");
  const today = currentDateInputValue();
  if (value === today) return tr("vandaag");
  try {
    return new Intl.DateTimeFormat("nl-BE", { weekday: "short", day: "2-digit", month: "short" }).format(new Date(`${value}T12:00:00`));
  } catch {
    return value;
  }
}


function plannerScoreOf(conn: UnsafeBackendPayload): UnsafeBackendPayload {
  const score = conn?.score && typeof conn.score === "object" ? conn.score : {};
  const components = score?.components && typeof score.components === "object" ? score.components : {};
  const overall = Number(score?.overall ?? conn?.reliability_score ?? 0) || 0;
  return {
    ...score,
    overall: Math.max(0, Math.min(100, Math.round(overall))),
    label: score?.score_label || conn?.score_label || conn?.explanation?.label || "Alternatief",
    tone: score?.tone || conn?.recommendation_level || "neutral",
    primary_reason: score?.primary_reason || conn?.explanation?.primary_reason || conn?.explanation?.summary || tr("Gebalanceerde reisoptie"),
    components: {
      speed: Number(components.speed ?? 0) || 0,
      reliability: Number(components.reliability ?? 0) || 0,
      transfer: Number(components.transfer ?? 0) || 0,
      comfort: Number(components.comfort ?? 0) || 0,
      live: Number(components.live ?? 0) || 0,
    },
    explanation: score?.explanation || conn?.explanation || {},
  };
}

function scoreToneClass(tone: UnsafeBackendPayload): string {
  const value = String(tone || "").toLowerCase();
  if (value === "strong") return "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/40 dark:bg-emerald-900/20 dark:text-emerald-200";
  if (value === "good") return "border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-900/40 dark:bg-blue-900/20 dark:text-blue-200";
  if (value === "warning") return "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900/40 dark:bg-amber-900/20 dark:text-amber-200";
  if (value === "critical") return "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/40 dark:bg-rose-900/20 dark:text-rose-200";
  return "border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-800 dark:text-slate-300";
}

function scoreBarClass(value: number): string {
  if (value >= 80) return "bg-emerald-500";
  if (value >= 65) return "bg-blue-500";
  if (value >= 45) return "bg-amber-500";
  return "bg-rose-500";
}

function scoreComponentLabel(key: string): string {
  return ({
    speed: "Snelheid",
    reliability: tr("Betrouwbaar"),
    transfer: tr("Overstap"),
    live: "Live",
  } as Record<string, string>)[key] || key;
}

function connectionWarnings(conn: UnsafeBackendPayload): string[] {
  const warnings: string[] = realtimeWarningsOf(conn)
    .map((warning: UnsafeBackendPayload) => warning?.message || warning?.description || warning?.title || warning?.type)
    .filter(Boolean);
  const transfers = Number(conn.transfers || 0);
  const delay = routeDelayMinutes(conn);
  const reliability = Number(conn.reliability_score || 0);
  if (conn.canceled || String(conn.status || "").toLowerCase().includes("geannuleerd")) warnings.push("Een onderdeel van deze verbinding is geannuleerd.");
  if (delay >= 10) warnings.push(`Hoge actuele vertraging: +${delay} minuten.`);
  else if (delay > 0) warnings.push(`Actuele vertraging: +${delay} minuten.`);
  if (transfers >= 2) warnings.push(tr("Meerdere overstappen: verhoogd overstaprisico."));
  if (reliability > 0 && reliability < 75) warnings.push(tr("Lagere betrouwbaarheid op basis van beschikbare data."));
  if (!conn.legs?.length) warnings.push(tr("Beperkte detaildata beschikbaar voor deze verbinding."));
  return Array.from(new Set(warnings));
}

function sortConnections(items: UnsafeBackendPayload[], sortBy: SortMode): UnsafeBackendPayload[] {
  const copy = [...items];
  if (sortBy === "duration") return copy.sort((a, b) => Number(a.duration_min || 9999) - Number(b.duration_min || 9999));
  if (sortBy === "fewest_transfers") {
    return copy.sort((a, b) => {
      const transfers = Number(a.transfers || 0) - Number(b.transfers || 0);
      if (transfers !== 0) return transfers;
      return Number(a.duration_min || 9999) - Number(b.duration_min || 9999);
    });
  }
  return copy.sort((a, b) => Number(b.reliability_score || 0) - Number(a.reliability_score || 0));
}

function firstTrainId(conn: UnsafeBackendPayload): string {
  const leg = conn?.legs?.find((item: UnsafeBackendPayload) => runtimeTrainId(item)) || conn?.legs?.[0];
  return runtimeTrainId(leg || {});
}

function departurePlatformOf(leg: UnsafeBackendPayload): string {
  return String(leg?.departurePlatform || leg?.departure_platform || leg?.platform_origin || leg?.platform || '').trim();
}

function arrivalPlatformOf(leg: UnsafeBackendPayload): string {
  return String(leg?.arrivalPlatform || leg?.arrival_platform || leg?.platform_destination || leg?.to_platform || '').trim();
}

const Planner = () => {
  const { t } = useTranslation();
  const location = useLocation();
  const urlParams = new URLSearchParams(location.search);
  const [from, setFrom] = useState(urlParams.get("from") ?? "");
  const [to, setTo] = useState(urlParams.get("to") ?? "");
  const [sortBy, setSortBy] = useState<SortMode>("reliable");
  const [travelMode, setTravelMode] = useState<TravelMode>("depart");
  const [travelDate, setTravelDate] = useState(currentDateInputValue);
  const [travelTime, setTravelTime] = useState(currentTimeInputValue);
  const [filters, setFilters] = useState<PlannerFilters>(DEFAULT_FILTERS);
  const [results, setResults] = useState<UnsafeBackendPayload[]>([]);
  const [loading, setLoading] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selectedTrainId, setSelectedTrainId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const fromInput = useRef<HTMLInputElement>(null);
  const toInput = useRef<HTMLInputElement>(null);
  const [showAllResults, setShowAllResults] = useState(false);
  const [hasValidSearch, setHasValidSearch] = useState(false);
  const [submitted, setSubmitted] = useState<{
    from: string; to: string; date: string; time: string; mode: TravelMode; sort: SortMode; filters: PlannerFilters;
  } | null>(null);
  const resultSection = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!submitted || !window.matchMedia("(max-width: 767px)").matches) return;
    resultSection.current?.focus({ preventScroll: true });
    resultSection.current?.scrollIntoView({ block: "start" });
  }, [submitted]);
  useEffect(() => {
    const section = resultSection.current;
    if (!loading && section && document.activeElement === section && window.matchMedia("(max-width: 767px)").matches) {
      section.scrollIntoView({ block: "start" });
    }
  }, [loading]);
  const lastSearchLabel = submitted && `${submitted.from} → ${submitted.to} · ${submitted.mode === "depart" ? tr("vertrek") : tr("aankomst")} ${humanTravelDate(submitted.date)} ${submitted.time}`;
  const searchAbortRef = useRef<AbortController | null>(null);

  useEffect(() => () => searchAbortRef.current?.abort(), []);
  const authQuery = useAuth();
  const addTrip = useAddUserTrip();
  const isAuthenticated = Boolean((authQuery.data as UnsafeBackendPayload)?.authenticated);
  const recentQuery = usePlannerRecent({ enabled: Boolean(authQuery.data?.authenticated) });
  const fromSuggestionsQuery = useStationSearch(from.trim());
  const toSuggestionsQuery = useStationSearch(to.trim());
  const fromSuggestions = useMemo(() => stationSuggestionsOf(fromSuggestionsQuery.data), [fromSuggestionsQuery.data]);
  const toSuggestions = useMemo(() => stationSuggestionsOf(toSuggestionsQuery.data), [toSuggestionsQuery.data]);

  const fromStation = from.trim();
  const toStation = to.trim();
  const validationMessage = useMemo(() => {
    if (!fromStation && !toStation) return null;
    if (!fromStation || !toStation) return "Vul een vertrekstation en bestemming in.";
    if (!travelDate || !travelTime) return tr("Vul een reisdatum en tijdstip in.");
    if (fromStation.toLowerCase() === toStation.toLowerCase()) return "Kies twee verschillende stations.";
    return null;
  }, [fromStation, toStation, travelDate, travelTime]);

  const sortedResults = useMemo(() => sortConnections(results, sortBy), [results, sortBy]);
  const visibleResults = showAllResults ? sortedResults : sortedResults.slice(0, 6);
  const hiddenResults = Math.max(0, sortedResults.length - visibleResults.length);

  const recentRoutes = useMemo(() => {
    const d = recentQuery.data as UnsafeBackendPayload;
    return unwrapRows(d, ["items", "routes", "recent", "data", "rows"]).slice(0, 4);
  }, [recentQuery.data]);

  const quickRoutes = useMemo(() => {
    if (recentRoutes.length > 0) {
      return recentRoutes.map((route: UnsafeBackendPayload, i: number) => ({
        from: route.from_station || route.from || route.origin || "",
        to: route.to_station || route.to || route.destination || "",
        key: `recent-${i}`,
      })).filter((route) => route.from && route.to);
    }
    return DEFAULT_QUICK_ROUTES.map((route, i) => ({ ...route, key: `default-${i}` }));
  }, [recentRoutes]);

  const routeSummary = useMemo(() => {
    if (!sortedResults.length) return null;
    const delays = sortedResults
      .filter((connection) => !connection.canceled && (routeDelayMinutes(connection) > 0 || Number(runtimeContextOf(connection).matched_segments) > 0))
      .map(routeDelayMinutes);
    const best = sortedResults[0];
    const directCount = sortedResults.filter((r) => Number(r.transfers || 0) === 0).length;
    const conflictCount = sortedResults.filter((r) => runtimeContextOf(r)?.has_conflict || realtimeWarningsOf(r).length > 0).length;
    const avgDelay = delays.length ? Math.round(delays.reduce((a, b) => a + b, 0) / delays.length) : null;
    return {
      total: sortedResults.length,
      directCount,
      conflictCount,
      avgDelay,
      bestDeparture: best?.departureTime || "—",
      bestArrival: best?.arrivalTime || "—",
    };
  }, [sortedResults]);

  const submitSearch = async (searchFilters: PlannerFilters = filters) => {
    if (validationMessage) {
      setError(validationMessage);
      setResults([]);
      setHasValidSearch(false);
      return;
    }
    if (!fromStation || !toStation) return;

    searchAbortRef.current?.abort();
    const searchController = new AbortController();
    searchAbortRef.current = searchController;

    setLoading(true);
    setError(null);
    setMessage(null);
    setShowAllResults(false);
    setHasValidSearch(true);
    setResults([]);
    setSubmitted({ from: fromStation, to: toStation, date: travelDate, time: travelTime, mode: travelMode, sort: sortBy, filters: searchFilters });
    try {
      const data = await searchPlannerConnections(fromStation, toStation, sortBy, {
        date: travelDate,
        time: travelTime,
        mode: travelMode,
        maxTransfers: searchFilters.maxTransfers,
        onlyDirect: searchFilters.onlyDirect,
        signal: searchController.signal,
      });
      if (searchController.signal.aborted) return;
      const conns = unwrapRows(data, ["connections", "journeys", "routes", "results", "data", "items"]);
      const payload = data as UnsafeBackendPayload;
      const upstreamStatus = String(payload?.meta?.upstream_status || "").toLowerCase();
      const upstreamError = String(payload?.meta?.upstream_error || payload?.message || "").trim();
      const upstreamUnavailable = upstreamStatus === "unavailable";
      const emptyReason = String(payload?.meta?.empty_reason || "").toLowerCase();
      const normalized = conns.map(normalizeConnection);
      const visibleConnections = normalized.filter((conn) => {
        const legs = conn.legs || [];
        if (searchFilters.trainTypes.length < DEFAULT_FILTERS.trainTypes.length &&
          (!legs.length || !legs.every((leg: UnsafeBackendPayload) => searchFilters.trainTypes.includes(String(leg.trainType).toUpperCase())))) return false;
        if (!searchFilters.platformBuffer || !conn.transfers) return true;
        const transfers = legs.slice(0, -1);
        return transfers.length >= conn.transfers && transfers.every((leg: UnsafeBackendPayload) =>
          Number(leg.transfer_score?.wait_min) >= searchFilters.platformBuffer);
      });
      setResults(visibleConnections);
      if (upstreamUnavailable && conns.length === 0) {
        setError(upstreamError || tr("De routeplannerbron antwoordt momenteel niet. Probeer opnieuw of gebruik tijdelijk de officiele planner."));
        setHasValidSearch(false);
      } else if (conns.length === 0) {
        if (emptyReason === "upstream_unavailable") {
          setError(upstreamError || tr("De routeplannerbron levert tijdelijk geen data op."));
          setHasValidSearch(false);
        } else {
          setMessage(tr("Er zijn geen verbindingen gevonden voor dit traject. Probeer een ander tijdstip of versoepel je filters."));
        }
      } else if (conns.length > 0 && visibleConnections.length === 0) {
        setMessage(tr("Er zijn verbindingen gevonden, maar je huidige filters verbergen alle resultaten."));
      } else if (upstreamUnavailable && upstreamError) {
        setMessage(`Bronwaarschuwing: ${upstreamError}`);
      } else if (payload?.message) {
        setMessage(String(payload.message));
      }
    } catch (err) {
      if (searchController.signal.aborted) return;
      if ((err as { isCancelled?: boolean; name?: string })?.isCancelled || (err as { name?: string })?.name === 'AbortError') return;
      setError(tr("Routeplannerbron antwoordt momenteel niet of kon geen gegevens ophalen. Probeer opnieuw of controleer de stationsnamen."));
      setResults([]);
      setHasValidSearch(false);
    } finally {
      if (searchAbortRef.current === searchController) {
        searchAbortRef.current = null;
        setLoading(false);
      }
    }
  };

  const applyQuickRoute = (origin: string, destination: string) => {
    setFrom(origin);
    setTo(destination);
    setError(null);
    setMessage(null);
  };

  const handleAdvancedApply = (value: PlannerFilters) => {
    setFilters(value);
    if (submitted && fromStation && toStation && !validationMessage) void submitSearch(value);
    setShowAllResults(false);
  };

  const saveConnectionAsTrip = async (conn: UnsafeBackendPayload) => {
    if (!isAuthenticated) {
      toast.info(tr("Meld je aan om deze verbinding op te slaan bij Mijn Ritten."));
      return;
    }

    if (!submitted) return;
    const segments = plannerSegmentsForTrip(conn, submitted.from, submitted.to);
    const firstLeg = segments[0] || (Array.isArray(conn.legs) ? conn.legs[0] || {} : {});
    const lastLeg = segments.length ? segments[segments.length - 1] : (Array.isArray(conn.legs) ? conn.legs[conn.legs.length - 1] || firstLeg : firstLeg);
    const trainId = firstTrainId(conn);
    const score = plannerScoreOf(conn);
    const payload = {
      origin_name: conn.from || firstLeg.from || submitted.from,
      destination_name: conn.to || lastLeg.to || submitted.to,
      trip_date: submitted.date,
      planned_departure: conn.departureTime || firstLeg.departureTime || submitted.time,
      planned_arrival: conn.arrivalTime || lastLeg.arrivalTime || "",
      vehicle_id: trainId ? `BE.NMBS.${trainId.replace("BE.NMBS.", "")}` : "",
      train_number: trainId || "",
      train_type: firstLeg.trainType || conn.trainType || tr("Trein"),
      delay_minutes: routeDelayMinutes(conn),
      status: "planned",
      source: "planner",
      notes: `Opgeslagen vanuit routeplanner · ${submitted.mode === "depart" ? "vertrek" : "aankomst"} ${humanTravelDate(submitted.date)} ${submitted.time} · score ${score.overall || "n.b."}%`,
      segments,
      planner_score: score,
      planner_context: {
        travel_mode: submitted.mode,
        travel_date: submitted.date,
        travel_time: submitted.time,
        sort_by: submitted.sort,
        filters: submitted.filters,
        duration_min: conn.duration_min || conn.durationMin || null,
        transfers: conn.transfers ?? conn.changes ?? null,
        saved_from: 'planner_result',
      },
    };

    try {
      await addTrip.mutateAsync(payload);
      toast.success(tr("Verbinding opgeslagen bij Mijn Ritten."));
    } catch {
      toast.error(tr("Kon deze verbinding niet opslaan."));
    }
  };

  const sortOptions: Array<{ value: SortMode; label: string; hint: string }> = [
    { value: "reliable", label: tr("Aanbevolen"), hint: tr("balans tussen reistijd en zekerheid") },
    { value: "duration", label: tr("Snelste"), hint: tr("kortste reistijd") },
    { value: "fewest_transfers", label: tr("Minst overstappen"), hint: tr("rustigste reis") },
  ];

  return (
    <div className="spoor-page spoor-planner-page animate-fade-in-up">
      <div className="spoor-page-inner spoor-page-stack">
        <PageHeader
          className="spoor-planner-header max-lg:[&>.spoor-page-actions]:hidden"
          title={t.planner.title}
          description={tr("Vergelijk vertrektijden, perrons en overstappen voor je reis.")}
          actions={<div className="spoor-planner-header__promise">
            <span><Clock size={14} />{tr("Live vertragingen")}</span>
            <span><ShieldCheck size={14} />{tr("Overstapzekerheid")}</span>
          </div>}
        />

        <Card className="spoor-surface spoor-planner-search">
          <CardContent className="space-y-4 p-4 md:p-5">
            <div className="grid grid-cols-[minmax(0,1fr)_auto] items-end gap-x-2 gap-y-3 [&>:first-child]:col-start-1 [&>:last-child]:col-start-1 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] sm:[&>:last-child]:col-start-3">
              <StationPicker
                id="planner-from" inputRef={fromInput} label={tr("Van")} placeholder={tr("Van waar vertrek je?")}
                value={from} suggestions={fromSuggestionsQuery.isPlaceholderData ? [] : fromSuggestions} loading={fromSuggestionsQuery.isFetching} failed={fromSuggestionsQuery.isError}
                onChange={setFrom} onSelect={setFrom} onSubmit={() => void submitSearch()}
              />
              <div className="col-start-2 row-span-2 row-start-1 self-center sm:row-span-1 sm:self-end">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => { setFrom(to); setTo(from); setError(null); }}
                  className="h-11 w-11 rounded-full border border-border bg-surface-muted text-primary hover:bg-accent"
                  aria-label={tr("Vertrek en bestemming wisselen")}
                >
                  <ArrowRightLeft size={18} className="rotate-90 sm:rotate-0" />
                </Button>
              </div>
              <StationPicker
                id="planner-to" inputRef={toInput} label={tr("Naar")} placeholder={tr("Waar ga je naartoe?")}
                value={to} suggestions={toSuggestionsQuery.isPlaceholderData ? [] : toSuggestions} loading={toSuggestionsQuery.isFetching} failed={toSuggestionsQuery.isError}
                onChange={setTo} onSelect={setTo} onSubmit={() => void submitSearch()}
              />
            </div>

            <div className="grid gap-3 border-t border-slate-100 pt-4 dark:border-slate-800 lg:grid-cols-[minmax(0,1fr)_auto]">
              <div className="grid grid-cols-2 items-start gap-2 md:grid-cols-[auto_9rem_7rem_minmax(0,1fr)]">
                <div className="col-span-2 flex rounded-xl border border-slate-200 bg-white p-1 md:col-span-1 dark:border-slate-800 dark:bg-slate-900">
                  <button type="button" aria-pressed={travelMode === "depart"} onClick={() => setTravelMode("depart")} className={cn("min-h-11 flex-1 rounded-lg px-3 py-1.5 text-sm font-semibold md:min-h-8", travelMode === "depart" ? "bg-blue-600 text-white" : "text-slate-500 hover:text-slate-900 dark:hover:text-white")}>{tr("Vertrek")}</button>
                  <button type="button" aria-pressed={travelMode === "arrive"} onClick={() => setTravelMode("arrive")} className={cn("min-h-11 flex-1 rounded-lg px-3 py-1.5 text-sm font-semibold md:min-h-8", travelMode === "arrive" ? "bg-blue-600 text-white" : "text-slate-500 hover:text-slate-900 dark:hover:text-white")}>{tr("Aankomst")}</button>
                </div>
                <Input aria-label={tr("Reisdatum")} type="date" value={travelDate} onChange={(event) => setTravelDate(event.target.value)} className="h-11 min-w-0 rounded-xl border-input px-2 text-sm tabular-nums md:h-9" />
                <Input aria-label={tr("Reistijdstip")} type="time" value={travelTime} onChange={(event) => setTravelTime(event.target.value)} className="h-11 min-w-0 rounded-xl border-input px-2 text-sm tabular-nums md:h-9" />
                <div className="col-span-2 flex flex-wrap gap-1.5 md:col-span-1">
                  {sortOptions.map((option) => (
                    <button
                      key={option.value}
                      type="button"
                      onClick={() => { setSortBy(option.value); setShowAllResults(false); }}
                      aria-pressed={sortBy === option.value} title={option.hint}
                      className={cn("min-h-11 rounded-full border px-3 py-1.5 text-xs font-semibold md:min-h-8", sortBy === option.value ? "border-blue-600 bg-blue-600 text-white" : "border-slate-200 text-slate-500 hover:text-slate-900 dark:border-slate-800 dark:hover:text-white")}
                    >
                      {option.label}
                    </button>
                  ))}
                  <Button variant="outline" onClick={() => setFiltersOpen(true)} className="h-11 gap-2 rounded-full border-border text-sm font-medium md:h-8 md:text-xs">
                    <SlidersHorizontal size={14} />{tr("Reisvoorkeuren")}</Button>
                </div>
              </div>

              <Button
                type="button"
                onClick={() => void submitSearch()}
                disabled={Boolean(validationMessage) || loading || !fromStation || !toStation}
                className="h-11 rounded-xl bg-blue-600 px-4 text-sm font-black text-white shadow-[var(--spoor-shadow-subtle)] hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50 lg:h-9 lg:min-w-44"
              >
                {loading ? <Loader2 size={18} className="animate-spin" /> : <Search size={18} />}
                {tr("Zoek verbinding")}
              </Button>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs font-bold text-slate-500 dark:text-slate-400">
              <span>{travelMode === "depart" ? tr("Vertrek") : tr("Aankomst")} {humanTravelDate(travelDate)} {tr("om")} {travelTime}</span>
              <span className="hidden text-slate-300 sm:inline">•</span>
              <span>{filters.onlyDirect ? tr("Alleen direct") : `Max. ${filters.maxTransfers} ${tr("overstappen")}`}</span>
              {filters.trainTypes.length > 0 && <span className="hidden text-slate-300 sm:inline">•</span>}
              {filters.trainTypes.length > 0 && <span>{filters.trainTypes.join(", ")}</span>}
              {filters.platformBuffer > 0 && <span>· {tr("Minimale overstaptijd")} {filters.platformBuffer} min</span>}
            </div>
          </CardContent>
        </Card>

        {validationMessage && (fromStation || toStation) && !loading && (
          <OperationalStatus
            tone="warning"
            icon={Info}
            title="Route nog niet volledig"
            description={validationMessage}
            compact
            actions={[
              ...(fromStation && !toStation ? [{ label: 'Bestemming invullen', onClick: () => toInput.current?.focus() }] : []),
              ...(toStation && !fromStation ? [{ label: tr('Vertrek invullen'), onClick: () => fromInput.current?.focus() }] : []),
            ]}
          />
        )}

        {quickRoutes.length > 0 && results.length === 0 && !loading && !submitted && (
          <section>
            <h2 className="mb-2 text-sm font-semibold text-foreground">{recentRoutes.length ? tr("Recente trajecten") : tr("Voorbeeldtrajecten")}</h2>
          <div className="spoor-planner-quick-routes grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-4">
            {quickRoutes.map((route) => {
              const fromLabel = route.from;
              const toLabel = route.to;
              if (!fromLabel || !toLabel) return null;
              return (
                <button type="button"
                  key={route.key}
                  onClick={() => applyQuickRoute(fromLabel, toLabel)}
                  className="min-w-0 rounded-xl border border-slate-100 bg-white p-3 text-left transition-colors hover:border-blue-300 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-blue-700"
                >
                  <p className="mb-1 flex items-center gap-2 text-xs font-medium text-muted-foreground"><TrainFront size={14} aria-hidden="true" />{fromLabel}</p>
                  <p className="flex items-center gap-2 text-base font-semibold text-foreground"><ArrowRight size={14} className="shrink-0 text-primary" />{toLabel}</p>
                </button>
              );
            })}
            </div>
          </section>
        )}

        {submitted && <section ref={resultSection} tabIndex={-1} aria-label={tr("Zoekresultaten")} className="space-y-3 scroll-mt-3">
        {routeSummary && (
          <dl className="grid grid-cols-3 gap-px overflow-hidden rounded-xl border border-border bg-border md:grid-cols-5">
            {[
              [tr("Opties"), routeSummary.total],
              [tr("Direct"), routeSummary.directCount],
              [tr("Risico"), routeSummary.conflictCount],
              [tr("Gem. vertraging"), routeSummary.avgDelay === null ? "—" : `${routeSummary.avgDelay} min`],
              [tr("Beste optie"), `${routeSummary.bestDeparture} → ${routeSummary.bestArrival}`],
            ].map(([label, value], index) => (
              <div key={label} className={cn("bg-surface px-3 py-2", index === 4 && "col-span-2 md:col-span-1")}>
                <dt className="text-[11px] font-medium text-muted-foreground">{label}</dt>
                <dd className="font-bold tabular-nums text-foreground">{value}</dd>
              </div>
            ))}
          </dl>
        )}

        <div className="spoor-planner-results space-y-3">
          {lastSearchLabel && !loading && (results.length > 0 || error || message) && (
            <p className="text-xs font-bold text-slate-400">Laatste zoekopdracht: {lastSearchLabel}</p>
          )}
          {error && (
            <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-100 bg-rose-50 p-3 text-rose-700 dark:border-rose-900/40 dark:bg-rose-900/20 dark:text-rose-200">
              <AlertTriangle size={18} className="mt-0.5 shrink-0" />
              <p className="text-sm font-bold">{error}</p>
            </div>
          )}
          {message && !error && results.length > 0 && (
            <div className="flex items-start gap-2 rounded-xl border border-blue-100 bg-blue-50 p-3 text-blue-700 dark:border-blue-900/40 dark:bg-blue-900/20 dark:text-blue-200">
              <Info size={18} className="mt-0.5 shrink-0" />
              <p className="text-sm font-bold">{message}</p>
            </div>
          )}

          {loading ? (
            <div role="status" className="min-h-36 space-y-2 rounded-xl border border-slate-100 bg-white py-8 text-center dark:border-slate-800 dark:bg-slate-900">
              <div className="inline-flex rounded-full bg-blue-50 p-2.5 dark:bg-blue-900/20">
                <Loader2 size={22} className="animate-spin text-blue-500" />
              </div>
              <p className="text-xs font-bold uppercase tracking-widest text-slate-500">{tr("Verbindingen ophalen en live risico's controleren...")}</p>
            </div>
          ) : sortedResults.length > 0 ? (
            <div className="grid grid-cols-1 gap-3">
              {visibleResults.map((conn, idx) => {
                const runtime = runtimeContextOf(conn);
                const score = plannerScoreOf(conn);
                const scoreComponents = score.components || {};
                const scoreExplanation = score.explanation || {};
                const warnings = Array.from(new Set([
                  ...connectionWarnings(conn),
                  ...((Array.isArray(scoreExplanation.warnings) ? scoreExplanation.warnings : []) as string[]),
                ]));
                const delay = routeDelayMinutes(conn);
                const hasRuntimeMatch = Number(runtime?.matched_segments || 0) > 0;
                const trainId = firstTrainId(conn);
                const recommended = idx === 0 && sortBy === "reliable";
                const legs = conn.legs?.length ? conn.legs : [{ from: conn.from, to: conn.to, departureTime: conn.departureTime, arrivalTime: conn.arrivalTime, trainType: tr("Trein"), delay }];
                const firstLeg = legs[0] || {};
                const lastLeg = legs[legs.length - 1] || firstLeg;
                const departurePlatform = departurePlatformOf(firstLeg);
                const arrivalPlatform = arrivalPlatformOf(lastLeg);
                return (
                  <Card key={conn.id || idx} className="spoor-planner-result overflow-hidden rounded-xl border border-slate-100 bg-white shadow-sm transition-all duration-200 hover:shadow-[var(--spoor-shadow-subtle)] dark:border-slate-800 dark:bg-slate-900">
                    <CardContent className="p-0">
                      <div className="grid gap-0 md:grid-cols-[11rem_minmax(0,1fr)]">
                        <div className="border-b border-slate-100 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50 md:border-b-0 md:border-r">
                          <div className="flex items-center justify-between gap-2 md:block md:space-y-2">
                            <div>
                              <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Vertrek")}</p>
                              <div className="mt-1 flex items-center gap-2 md:block">
                                <p className="text-2xl font-bold tracking-tight tabular-nums text-foreground">{conn.departureTime}</p>
                                <ArrowRight size={15} className="text-slate-300 md:my-1" />
                                <p className="text-2xl font-bold tracking-tight tabular-nums text-foreground">{conn.arrivalTime}</p>
                              </div>
                            </div>
                            <Badge variant="secondary" className="bg-white text-[10px] font-black dark:bg-slate-700">
                              {conn.duration || "—"}
                            </Badge>
                          </div>
                        </div>

                        <div className="min-w-0 p-3">
                          <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <Badge className={cn("border text-[10px] font-black", scoreToneClass(score.tone))}>{recommended ? tr("Aanbevolen") : tr(score.label)}</Badge>
                                <Badge className="bg-slate-900 text-[10px] font-black text-white dark:bg-white dark:text-slate-900">
                                  {Number(conn.transfers || 0) === 0 ? tr("Direct") : `${conn.transfers} overstap${Number(conn.transfers) !== 1 ? "pen" : ""}`}
                                </Badge>
                                {(conn.canceled || delay > 0 || hasRuntimeMatch) && (
                                  <Badge className={cn("text-[10px] font-black", conn.canceled ? "bg-rose-500" : delay > 0 ? "bg-amber-500" : "bg-emerald-500")}>
                                    {conn.canceled ? tr("Geannuleerd") : delay > 0 ? `+${delay} min` : tr("Op tijd")}
                                  </Badge>
                                )}
                              </div>
                              <p className="mt-2 break-words text-base font-black text-slate-900 dark:text-white">
                                {conn.from || submitted?.from} <ArrowRight size={14} className="mx-1 inline opacity-40" /> {conn.to || submitted?.to}
                              </p>
                              <p className="mt-1 text-xs font-bold text-slate-500">
                                {score.primary_reason || conn.explanation?.summary || conn.explanation?.label || tr("SpoorTracker kiest deze optie op basis van reistijd, overstappen en live context.")}
                              </p>
                            </div>
                            <div className="flex shrink-0 flex-wrap gap-2 sm:justify-end">
                              {(departurePlatform || arrivalPlatform) && (
                                <div className="spoor-planner-platforms" aria-label={`${tr("Perron")} ${departurePlatform || tr("onbekend")} ${tr("naar")} ${arrivalPlatform || tr("onbekend")}`}>
                                  <span><small>{tr("Spoor")}</small><strong>{departurePlatform || "?"}</strong></span>
                                  <ArrowRight size={15} aria-hidden="true" />
                                  <span><small>{tr("Spoor")}</small><strong>{arrivalPlatform || "?"}</strong></span>
                                </div>
                              )}
                              <div className={cn(
                                "rounded-lg px-2.5 py-1.5 text-xs font-bold",
                                hasRuntimeMatch
                                  ? "bg-blue-50 text-blue-700 dark:bg-blue-900/20 dark:text-blue-200"
                                  : "bg-slate-50 text-slate-500 dark:bg-slate-800 dark:text-slate-300"
                              )}>
                                <TrainFront size={13} className="mr-1 inline" />
                                {hasRuntimeMatch ? tr("Live bevestigd") : tr("Volgens dienstregeling")}
                              </div>
                            </div>
                          </div>

                          {warnings.length > 0 && (
                            <div className="mt-3 rounded-lg border border-amber-100 bg-amber-50 p-2 dark:border-amber-900/40 dark:bg-amber-900/20">
                              {warnings.slice(0, 2).map((warning) => (
                                <p key={warning} className="flex items-start gap-2 text-xs font-bold text-amber-700 dark:text-amber-200">
                                  <AlertTriangle size={13} className="mt-0.5 shrink-0" /> {warning}
                                </p>
                              ))}
                            </div>
                          )}

                          <details className="mt-3 rounded-lg border border-slate-100 bg-slate-50/60 dark:border-slate-800 dark:bg-slate-800/40">
                            <summary className="min-h-11 cursor-pointer px-3 py-3 text-sm font-semibold text-foreground md:min-h-9 md:py-2">{tr("Details en overstappen")}</summary>
                            <div className="border-t border-slate-100 dark:border-slate-800">
                              {legs.map((leg: UnsafeBackendPayload, legIdx: number) => {
                                const legDelay = legRuntimeDelayMinutes(leg);
                                const liveTrainId = runtimeTrainId(leg);
                                return (
                                  <div key={legIdx} className="border-b border-slate-100 p-3 last:border-b-0 dark:border-slate-800">
                                    <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
                                      <div className="flex min-w-0 items-start gap-2.5">
                                        <div className={cn("flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-white", legDelay > 0 ? "bg-amber-500" : "bg-blue-600")}><TrainFront size={15} /></div>
                                        <div className="min-w-0">
                                          <p className="text-xs font-black uppercase tracking-widest text-slate-400">{leg.trainType || tr("Trein")} {liveTrainId}</p>
                                          <p className="font-black text-slate-900 dark:text-white">{leg.from || conn.from} <ArrowRight size={13} className="inline mx-1 opacity-40" /> {leg.to || conn.to}</p>
                                          <p className="mt-1 text-[11px] font-bold text-slate-500">
                                            {tr("Spoor")} {departurePlatformOf(leg) || "?"} <ArrowRight size={11} className="mx-1 inline opacity-40" /> {tr("Spoor")} {arrivalPlatformOf(leg) || "?"}
                                          </p>
                                          {leg.transfer_score && <p className="mt-1 text-[11px] font-bold text-slate-500">Overstapbuffer: {leg.transfer_score.buffer_min} min · {tr(leg.transfer_score.label)}</p>}
                                        </div>
                                      </div>
                                      <div className="shrink-0 text-left sm:text-right">
                                        <p className="font-mono font-black text-slate-900 dark:text-white">{leg.departureTime || "—"} → {leg.arrivalTime || "—"}</p>
                                        <p className={cn("text-xs font-semibold", leg.canceled ? "text-rose-600" : legDelay > 0 ? "text-amber-600" : "text-muted-foreground")}>
                                          {leg.canceled ? tr("Geannuleerd") : legDelay > 0 ? `+${legDelay} min` : leg.runtime_train ? tr("op tijd") : tr("Volgens dienstregeling")}
                                        </p>
                                      </div>
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          <div className="grid gap-2 border-t border-border p-3 sm:grid-cols-3">
                            {(["reliability", "transfer", "live"] as const).map((key) => {
                              const value = Math.max(0, Math.min(100, Math.round(Number(scoreComponents[key] || 0))));
                              const decisionLabel = key === "reliability"
                                ? value >= 70 ? tr("Betrouwbare keuze") : tr("Normale betrouwbaarheid")
                                : key === "transfer"
                                  ? Number(conn.transfers || 0) === 0 ? tr("Geen overstap nodig") : value >= 70 ? tr("Overstap haalbaar") : tr("Krappe overstap")
                                  : hasRuntimeMatch ? tr("Actuele ritinformatie") : tr("Dienstregeling beschikbaar");
                              return (
                                <div key={key} className="flex items-center gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-800/50">
                                  <span className={cn("h-2 w-2 shrink-0 rounded-full", scoreBarClass(value))} />
                                  <div className="min-w-0">
                                    <p className="text-[10px] font-black uppercase tracking-wider text-slate-400">{scoreComponentLabel(key)}</p>
                                    <p className="truncate text-xs font-bold text-slate-700 dark:text-slate-200">{decisionLabel}</p>
                                  </div>
                                </div>
                              );
                            })}
                          </div>

                          </details>

                          <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:justify-end">
                            <Button
                              type="button"
                              variant="outline"
                              onClick={() => void saveConnectionAsTrip(conn)}
                              disabled={addTrip.isPending}
                              className="h-10 w-full rounded-xl px-3 text-sm font-black sm:h-8 sm:w-auto sm:rounded-full sm:text-xs"
                            >
                              {addTrip.isPending ? <Loader2 size={14} className="animate-spin" /> : tr("Opslaan als rit")}
                            </Button>
                            {trainId && (
                              <Button type="button" variant="ghost" onClick={() => setSelectedTrainId(trainId)} className="h-10 w-full rounded-xl px-3 text-sm font-black text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-900/30 sm:h-8 sm:w-auto sm:rounded-full sm:text-xs">{tr("Treindetails openen")}<ArrowRight size={14} />
                              </Button>
                            )}
                          </div>
                        </div>
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
              {hiddenResults > 0 && (
                <div className="flex justify-center">
                  <Button variant="outline" onClick={() => setShowAllResults(true)} className="h-10 w-full rounded-xl px-3 text-sm font-black sm:h-8 sm:w-auto sm:rounded-full sm:text-xs">
                    Toon {hiddenResults} extra verbindingen
                  </Button>
                </div>
              )}
            </div>
          ) : hasValidSearch && !error && !loading ? (
            <div role="status" className="flex min-h-36 flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 bg-white px-4 py-8 text-center dark:border-slate-800 dark:bg-slate-900">
              <Info size={26} className="mb-2 text-slate-200" />
              <h3 className="text-base font-bold text-slate-900 dark:text-white">{tr("Geen verbindingen gevonden")}</h3>
              <p className="mt-1 text-sm text-slate-500">{message || tr("Probeer een ander tijdstip of versoepel je filters.")}</p>
            </div>
          ) : null}
        </div>
        </section>}
      </div>

      <AdvancedFilters
        isOpen={filtersOpen}
        onClose={() => setFiltersOpen(false)}
        onApply={handleAdvancedApply}
        value={filters}
      />

      {selectedTrainId && (
        <TrainDetailSheet
          trainId={selectedTrainId}
          onClose={() => setSelectedTrainId(null)}
        />
      )}
    </div>
  );
};

export default Planner;
