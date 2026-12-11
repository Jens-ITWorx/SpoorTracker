"use client";

import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  Clock3,
  History,
  MapPin,
  RefreshCw,
  ShieldCheck,
  TrainFront,
} from "lucide-react";

import LiveMap from "@/components/dashboard/LiveMap";
import StatsOverview from "@/components/dashboard/StatsOverview";
import { useDisturbances, useHistory, useNetworkMap, useRealtimeStatus } from "@/api/hooks";
import {
  LIVE_TRAIN_STALE_AFTER_MS,
  liveFeedDiagnostics,
  normalizeLiveTrainRuntime,
} from "@/lib/normalize";
import { railIsCanceled, railPunctualitySummary, railStatusView } from "@/lib/rail-status";
import { BELGIUM_TIME_ZONE, bestDepartureDisplay, normalizeEpochMs } from "@/lib/time";
import { getPhraseLanguage, tr } from "@/lib/phrases";
import {
  dashboardDisruptionKind,
  dashboardConnectivityPresentation,
  dashboardHistoryDelayMinutes,
  dashboardHistoryRoute,
} from "@/lib/dashboard-presenters";
import { cn } from "@/lib/utils";

const cleanText = (...values: unknown[]) => {
  for (const value of values) {
    const text = String(value ?? "").trim();
    if (text) return text;
  }
  return "";
};

const compactTrainLabel = (row: UnsafeBackendPayload) => cleanText(
  row.shortname,
  row.train_number,
  row.vehicle_id,
  row.service_id,
  row.id,
).replace("BE.NMBS.", "") || tr("Trein");

const Index = () => {
  const navigate = useNavigate();
  const {
    data: board,
    dataUpdatedAt,
    isError: boardError,
    isFetching: boardFetching,
    isPending: boardPending,
    refetch: refetchBoard,
  } = useNetworkMap(1000, { intervalMs: 20_000 });
  const {
    data: disturbances,
    isFetching: disturbancesFetching,
    isPending: disturbancesPending,
    isError: disturbancesError,
    refetch: refetchDisturbances,
  } = useDisturbances();
  const { data: history, isLoading: historyLoading, isError: historyError, isFetching: historyFetching, refetch: refetchHistory } = useHistory("limit=6&sort_by=date_desc&section=rows");
  const {
    data: realtime,
    isError: realtimeError,
    isFetching: realtimeFetching,
    isPending: realtimePending,
    refetch: refetchRealtime,
  } = useRealtimeStatus();

  const trains = useMemo(() => normalizeLiveTrainRuntime(board, {
    maxAgeMs: LIVE_TRAIN_STALE_AFTER_MS,
    referenceNow: Date.now(),
    fallbackTimestampMs: dataUpdatedAt,
  }), [board, dataUpdatedAt]);
  const diagnostics = useMemo(() => liveFeedDiagnostics(board, trains.length), [board, trains.length]);
  const provenance = board?.meta?.provenance ?? board?.stats?.provenance;
  const mapStale = diagnostics.isStale || provenance?.freshness === 'stale' || (Boolean(board) && boardError);
  const statuses = useMemo(() => {
    if (mapStale || provenance?.quality === 'unavailable') return [];
    return trains.flatMap((train) => {
      const state = railStatusView(train);
      return state.stale || railStatusView(train.raw ?? train).source === 'none' ? [] : [state];
    });
  }, [trains, mapStale, provenance?.quality]);
  const punctuality = useMemo(() => railPunctualitySummary(statuses), [statuses]);
  const averageDelay = useMemo(() => {
    const operational = statuses.filter((status) => !status.canceled);
    if (operational.length === 0) return null;
    return Math.round((operational.reduce((total, status) => total + status.delayMinutes, 0) / operational.length) * 10) / 10;
  }, [statuses]);
  const isRefreshing = boardFetching || disturbancesFetching || realtimeFetching || historyFetching;
  const timestamp = [provenance?.last_updated, board?.last_updated, mapStale ? null : board?.stats?.generated_at, mapStale ? null : board?.meta?.generated_at]
    .map((value) => normalizeEpochMs(value) ?? Date.parse(String(value ?? '')))
    .find(Number.isFinite) ?? (mapStale || !board ? 0 : dataUpdatedAt);
  const lastUpdatedLabel = timestamp > 0
    ? new Intl.DateTimeFormat(getPhraseLanguage(), { timeZone: BELGIUM_TIME_ZONE, hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(timestamp)
    : boardPending ? tr('Laden...') : tr('Niet beschikbaar');

  const activeDisturbances = useMemo(() => {
    const rows = Array.isArray(disturbances?.disturbances) ? disturbances.disturbances : [];
    return rows.filter((item: UnsafeBackendPayload) => {
      const status = String(item.status || item.state || item.phase || "").toLowerCase();
      if (["resolved", "closed", "inactive", "ended", "cleared", "archived"].includes(status)) return false;
      if (item.resolved_at || item.ended_at || item.closed_at) return false;
      return item.active !== false && item.is_active !== false;
    });
  }, [disturbances]);

  const visibleTrainCount = board == null ? null : diagnostics.visibleTrainCount;
  const disruptionCount = Array.isArray(disturbances?.disturbances) && disturbances?.meta?.provenance?.quality !== "unavailable" ? activeDisturbances.length : null;
  const alertsStale = disturbancesError || disturbances?.meta?.provenance?.quality === "unavailable" || disturbances?.meta?.provenance?.freshness === 'stale';
  const recentRows = Array.isArray(history?.rows) ? history.rows.slice(0, 4) : [];
  const connectivityPresentation = dashboardConnectivityPresentation(realtime, {
    realtimeError,
    realtimePending,
    mapError: boardError,
    mapPending: boardPending,
    hasMapPayload: board !== undefined && board !== null,
    visibleTrainCount: diagnostics.visibleTrainCount,
  });
  const connectivityDetail = connectivityPresentation.sources
    .map((item) => `${tr(item.label)}: ${tr(item.detail || item.value)}`)
    .join(" · ");

  const refresh = () => {
    void refetchBoard();
    void refetchDisturbances();
    void refetchRealtime();
    void refetchHistory();
  };

  return (
    <div className="spoor-page stitch-dashboard-page">
      <div className="spoor-page-inner spoor-page-stack">
        <header className="stitch-page-intro">
          <div>
            <time className="dashboard-date" dateTime={new Intl.DateTimeFormat('sv-SE', { timeZone: BELGIUM_TIME_ZONE }).format(new Date())}>
              {new Intl.DateTimeFormat(getPhraseLanguage(), { timeZone: BELGIUM_TIME_ZONE, weekday: 'long', day: 'numeric', month: 'long' }).format(new Date())}
            </time>
            <h1>{tr("Netwerkoverzicht")}</h1>
          </div>
          <button type="button" onClick={refresh} aria-label={tr("Overzicht vernieuwen")} className="stitch-update-pill" disabled={isRefreshing} aria-busy={isRefreshing}>
            <RefreshCw size={17} aria-hidden="true" className={cn(isRefreshing && 'animate-spin')} />
            <span>{mapStale ? tr("Laatste bekende stand") : tr("Laatste update")}</span>
            <strong>{isRefreshing ? tr('Vernieuwen...') : lastUpdatedLabel}</strong>
          </button>
        </header>

        <StatsOverview
          visibleTrainCount={visibleTrainCount}
          punctualityPct={punctuality.operational ? punctuality.pct : null}
          operationalCount={punctuality.operational}
          averageDelay={averageDelay}
          disruptionCount={disruptionCount}
          mapPending={boardPending}
          mapStale={mapStale}
          alertsPending={disturbancesPending}
          alertsStale={alertsStale}
        />

        <section className="stitch-dashboard-grid">
          <article className="stitch-panel stitch-map-panel">
            <div className="stitch-panel-heading">
              <div><MapPin size={20} aria-hidden="true" /><h2>{tr("Live netwerkkaart")}</h2></div>
              <button type="button" onClick={() => navigate("/map")}>{tr("Kaart uitvouwen")}<ArrowRight size={15} /></button>
            </div>
            <div className="stitch-map-panel__canvas"><LiveMap /></div>
            <div className="stitch-map-panel__footer">
              <span>{visibleTrainCount ?? "—"} {tr("zichtbare treinen")}</span>
              <span
                className="stitch-live-badge"
                data-tone={connectivityPresentation.tone}
                title={connectivityDetail}
              >
                <i />{tr(connectivityPresentation.badgeLabel)}
              </span>
              <span>{timestamp > 0 && tr("Bijgewerkt om")} {lastUpdatedLabel}</span>
            </div>
          </article>

          <article className="stitch-panel stitch-disruption-panel">
            <div className="stitch-panel-heading is-alert">
              <div><AlertTriangle size={20} aria-hidden="true" /><h2>{tr("Actuele Storingen")}</h2></div>
              <strong>{disruptionCount ?? "—"}</strong>
            </div>
            <div className="stitch-disruption-panel__list">
              {alertsStale && <div className="dashboard-source-note" role="status"><AlertTriangle size={15} />{disruptionCount === null ? tr("Storingen niet beschikbaar") : tr("Laatste bekende stand")}</div>}
              {disturbancesPending ? <div className="stitch-empty-inline" role="status">{tr("Meldingen ophalen")}</div> : activeDisturbances.length > 0 ? activeDisturbances.slice(0, 3).map((item: UnsafeBackendPayload, index: number) => {
                const kind = dashboardDisruptionKind(item);
                const label = kind === 'planned' ? tr('Gepland') : kind === 'critical' ? tr('Hoog') : kind === 'warning' ? tr('Vertraging') : tr('Actueel');
                return (
                  <button type="button" key={cleanText(item.id, item.title, index)} onClick={() => {
                    const id = cleanText(item.id, item.uuid, item.uri);
                    navigate(!id ? "/disruptions" : `/disruptions?${new URLSearchParams({ alert: String(id) })}`);
                  }}>
                    <span data-tone={kind}>{label}</span>
                    <strong>{cleanText(item.title, item.header, tr("Netwerkmelding"))}</strong>
                    <p>{cleanText(item.description, item.message, tr("Bekijk de actuele reisinformatie."))}</p>
                  </button>
                );
              }) : disruptionCount !== null && !alertsStale && (
                <div className="stitch-empty-inline"><ShieldCheck size={21} /><strong>{tr("Geen actieve storingen")}</strong></div>
              )}
            </div>
            <button type="button" className="stitch-panel-action" onClick={() => navigate("/disruptions")}>{tr("Volledig overzicht")}<ArrowRight size={15} /></button>
          </article>

          <article className="stitch-panel stitch-recent-panel">
            <div className="stitch-panel-heading">
              <div><History size={20} aria-hidden="true" /><h2>{tr("Recente Ritten")}</h2></div>
              <button type="button" onClick={() => navigate("/history")}>{tr("Historiek")}</button>
            </div>
            <div className="stitch-recent-panel__list">
              {historyError && <div className="dashboard-source-note" role="status"><AlertTriangle size={15} />{recentRows.length ? tr("Laatste bekende stand") : tr("Historiek niet beschikbaar")}</div>}
              {historyLoading ? <div className="stitch-loading-lines" role="status" aria-label={tr("Ritten laden")} /> : recentRows.length > 0 ? recentRows.map((row: UnsafeBackendPayload, index: number) => {
                const delay = dashboardHistoryDelayMinutes(row);
                const canceled = railIsCanceled(row);
                const delayLabel = canceled ? tr("Geannuleerd") : delay === null ? tr("Niet gemeten") : delay > 0 ? `+${delay} min` : tr("Op tijd");
                const route = dashboardHistoryRoute(row);
                const routeLabel = route.completeness === 'complete'
                  ? `${route.origin} → ${route.destination}`
                  : route.completeness === 'destination-only'
                    ? `${tr('Richting')} ${route.destination}`
                    : route.completeness === 'origin-only'
                      ? `${tr('Vanaf')} ${route.origin}`
                      : tr('Traject niet beschikbaar');
                const routeQuality = route.completeness === 'destination-only'
                  ? tr('Vertrekstation niet beschikbaar')
                  : route.completeness === 'origin-only'
                    ? tr('Bestemming niet beschikbaar')
                    : route.completeness === 'missing'
                      ? tr('Geen trajectdata in de bron')
                      : '';
                return (
                  <button type="button" key={cleanText(row.id, row.trip_id, `${compactTrainLabel(row)}-${index}`)} onClick={() => navigate("/history", { state: { recentTrip: row } })}>
                    <span className="stitch-train-tile"><TrainFront size={18} /></span>
                    <span><strong>{routeLabel}</strong><small>{compactTrainLabel(row)}{routeQuality && <em> · {routeQuality}</em>}</small></span>
                    <span className="stitch-recent-panel__time"><strong>{bestDepartureDisplay(row)}</strong><small className={canceled || (delay ?? 0) > 0 ? "is-late" : delay === 0 ? "is-on-time" : undefined}>{delayLabel}</small></span>
                  </button>
                );
              }) : !historyError && <div className="stitch-empty-inline"><Clock3 size={21} /><strong>{tr("Nog geen recente ritten")}</strong></div>}
            </div>
          </article>

        </section>
      </div>
    </div>
  );
};

export default Index;
