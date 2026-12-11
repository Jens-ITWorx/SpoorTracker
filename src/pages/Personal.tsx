"use client";

import React, { useMemo, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { AlertCircle, MapPin, Clock, TrendingUp, Calendar, History, Route, Plus, Trash2, Star, BookmarkPlus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { api } from '@/api/client';
import { useAuth, useUserTrips, useUserFavorites, useAddUserFavorite, useDeleteUserFavorite } from "@/api/hooks";
import { useTranslation } from "@/context/LanguageContext";
import { useNavigate } from "react-router-dom";
import { cn } from "@/lib/utils";
import TrainDetailSheet from "@/components/dashboard/TrainDetailSheet";
import { normalizeDelayFromSource, normalizeFavorite, normalizeUserTrip, unwrapRows } from "@/lib/normalize";
import { AuthStatePanel, OperationalStatus } from "@/components/ui/OperationalStatus";
import { tr } from "@/lib/phrases";
import { ErrorState, PageHeader, LoadingWorkspace } from "@/components/platform/primitives";

const InsightCard = ({ navigate, total, observed, average }: {
  navigate: (path: string) => void;
  total: number;
  observed: number;
  average: number | null;
}) => {
  if (total === 0) {
    return (
      <div className="spoor-surface overflow-hidden border-blue-200 bg-blue-50/70 p-4 dark:border-blue-900/50 dark:bg-blue-950/20">
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-blue-100 text-blue-600 dark:bg-blue-900/50 dark:text-blue-200">
            <TrendingUp size={17} />
          </div>
          <div className="min-w-0">
            <h3 className="text-sm font-black text-slate-950 dark:text-white">{tr("Persoonlijk Inzicht")}</h3>
            <p className="mt-1 text-sm leading-relaxed text-slate-600 dark:text-slate-300">{tr("Plan of voeg je eerste rit toe. Daarna verschijnen hier punctualiteit, vertraging en favoriete trajecten.")}</p>
          </div>
        </div>
        <button type="button" onClick={() => navigate('/planner')} className="mt-4 w-full rounded-lg bg-blue-600 py-2 text-sm font-bold text-white transition-colors hover:bg-blue-700">{tr("Plan je eerste rit")}</button>
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl bg-blue-600 p-3 text-white">
      <div className="mb-2 flex h-8 w-8 items-center justify-center rounded-lg bg-white/20">
        <TrendingUp size={16} />
      </div>
      <h3 className="text-sm font-black tracking-tight">{tr("Persoonlijk Inzicht")}</h3>
      <p className="mt-2 text-sm text-blue-100">{tr("Gemiddelde vertraging:")} <strong className="text-white">{average !== null ? `${average} min` : '—'}</strong></p>
      <p className="mt-1 text-sm text-blue-100">{tr("Ritten")} · {observed}</p>
      <button type="button" onClick={() => navigate('/reports')} className="mt-3 w-full rounded-xl bg-white py-2 text-sm font-bold text-blue-600 transition-colors hover:bg-blue-50">{tr("Bekijk Rapport")}</button>
    </div>
  );
};

function hasRegisteredDelay(row: UnsafeBackendPayload): boolean {
  // Older manual trips default to zero even when no arrival was recorded.
  return typeof row.delay_minutes === 'number' && Number.isFinite(row.delay_minutes)
    && (row.delay_minutes !== 0 || Boolean(row.actual_arrival));
}

function tripCompletenessLabel(row: UnsafeBackendPayload): string {
  const completeness = String(row.completeness || 'complete');
  if (completeness === 'minimal') return 'Minimale info';
  if (completeness === 'partial') return 'Onvolledig';
  return 'Compleet';
}

function primaryMissingReason(row: UnsafeBackendPayload): string {
  const reasons = row.missing_reasons && typeof row.missing_reasons === 'object' ? row.missing_reasons as Record<string, string> : {};
  return reasons.route || reasons.origin || reasons.destination || reasons.timing || reasons.train_reference || '';
}

const Personal = () => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const authQuery = useAuth();
  const authData = authQuery.data;
  const isAuthenticated = Boolean((authData as UnsafeBackendPayload)?.authenticated);
  const isAuthLoading = authQuery.isLoading;
  const tripsQuery = useUserTrips({ limit: 50, sort_by: 'date_desc' }, { enabled: isAuthenticated });
  const favoritesQuery = useUserFavorites('route', { enabled: isAuthenticated });
  const userTripsData = tripsQuery.data;
  const favoriteData = favoritesQuery.data;
  const addFavorite = useAddUserFavorite();
  const deleteFavorite = useDeleteUserFavorite();
  const [selectedTripId, setSelectedTripId] = useState<string | null>(null);

  // Persoonlijke pagina toont geen nationale historiek als fallback: gast = leeg, user = eigen ritten
  const userRows = useMemo(() => unwrapRows(userTripsData, ['data', 'trips', 'items', 'rows']).map(normalizeUserTrip), [userTripsData]);
  // Gebruik enkel eigen ritten. Geen publieke/nationale fallback op deze persoonlijke pagina.
  const personalRows = useMemo(() => isAuthenticated ? userRows : [], [isAuthenticated, userRows]);
  
  const stats = useMemo(() => {
    const allRows = personalRows;
    const totalTrips = userTripsData?.meta?.count ?? allRows.length;
    const completed = allRows.filter((row: UnsafeBackendPayload) => row.status === 'completed' && hasRegisteredDelay(row));
    const onTimeTrips = completed.filter((row: UnsafeBackendPayload) => row.delay_minutes <= 0).length;
    const punctuality = completed.length ? `${Math.round((onTimeTrips / completed.length) * 100)}%` : '—';
    const stations = new Map<string, number>();
    allRows.forEach((row: UnsafeBackendPayload) => {
      const origin = row.origin_name || row.from_station || row.from || row.origin || '';
      const dest = row.dest_name || row.destination_name || row.destination || row.direction || '';
      if (origin) stations.set(origin, (stations.get(origin) ?? 0) + 1);
      if (dest) stations.set(dest, (stations.get(dest) ?? 0) + 1);
    });
    const favouriteStation = [...stations.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? tr('Nog geen data');
    const delayedTrips = completed.length - onTimeTrips;
    const sum = completed.reduce((minutes: number, row: UnsafeBackendPayload) => minutes + Math.max(0, row.delay_minutes), 0);
    const average = completed.length ? Math.round(sum / completed.length * 10) / 10 : null;
    return { totalTrips, punctuality, favouriteStation, delayedTrips, observed: completed.length, average };
  }, [personalRows, userTripsData]);

  const favouriteRoutes = useMemo(() => {
    const routeCounts = new Map<string, { count: number; from: string; to: string }>();
    personalRows.forEach((row: UnsafeBackendPayload) => {
      const from = row.origin_name || row.from_station || row.from || row.origin;
      const to = row.dest_name || row.destination_name || row.destination || row.direction;
      if (!from || !to) return;
      const key = `${from}__${to}`;
      const current = routeCounts.get(key) ?? { count: 0, from, to };
      current.count += 1;
      routeCounts.set(key, current);
    });
    return [...routeCounts.values()].sort((a, b) => b.count - a.count).slice(0, 6);
  }, [personalRows]);

  const savedFavorites = useMemo(() => {
    return unwrapRows(favoriteData, ['favorites', 'data', 'items', 'rows'])
      .map(normalizeFavorite)
      .filter((f: UnsafeBackendPayload) => f.value || f.label);
  }, [favoriteData]);

  const markRouteFavorite = (from: string, to: string) => {
    if (!isAuthenticated || !from || !to) return;
    addFavorite.mutate({ type: 'route', value: `${from}__${to}`, label: `${from} → ${to}`, meta: { origin: from, destination: to } });
  };

  const removeRouteFavorite = (value: string, type = 'route') => {
    if (!isAuthenticated || !value) return;
    deleteFavorite.mutate({ type, value });
  };

  const handlePlanRoute = (from: string, to: string) => {
    navigate(`/planner?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`);
  };

  return (
    <div className="spoor-page">
      <div className="spoor-page-inner spoor-page-stack">
        <PageHeader
          eyebrow={tr("Persoonlijke werkruimte")}
          title={t.nav.personal}
          description={tr("Favoriete trajecten, eigen ritten en persoonlijke inzichten.")}
          actions={<>
            <Button variant="outline" disabled={!isAuthenticated || personalRows.length === 0} onClick={() => window.open(api.trips.exportCsv(), '_blank', 'noopener,noreferrer')} className="h-9 rounded-xl gap-2 border-slate-200 dark:border-slate-800">
              <Calendar size={16} /> Export CSV
            </Button>
            <Button onClick={() => navigate('/planner')} className="h-9 rounded-xl gap-2 bg-blue-600 hover:bg-blue-700 shadow-[var(--spoor-shadow-subtle)]">
              <Plus size={16} />{tr("Nieuwe Rit")}</Button>
          </>}
        />


        <AuthStatePanel loading={isAuthLoading} authenticated={isAuthenticated} onSignIn={() => navigate('/settings')} />

        {/* Stats Grid */}
        {isAuthenticated && personalRows.length > 0 && (
        <div className="space-y-2">
        <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
          {[
            { label: tr('Totaal ritten'), val: stats.totalTrips, icon: TrendingUp, color: 'text-blue-600', bg: 'bg-blue-50 dark:bg-blue-900/20' },
            { label: tr('Punctualiteit'), val: stats.punctuality, icon: Clock, color: 'text-emerald-600', bg: 'bg-emerald-50 dark:bg-emerald-900/20' },
            { label: tr('Top Station'), val: stats.favouriteStation, icon: MapPin, color: 'text-amber-600', bg: 'bg-amber-50 dark:bg-amber-900/20' },
            { label: tr('Vertragingen'), val: stats.delayedTrips, icon: Route, color: 'text-rose-600', bg: 'bg-rose-50 dark:bg-rose-900/20' },
          ].map((item) => (
            <Card key={item.label} className="border border-slate-100 dark:border-slate-800 shadow-sm bg-white dark:bg-slate-900 rounded-xl overflow-hidden group hover:shadow-[var(--spoor-shadow-subtle)] transition-all">
              <CardContent className="p-3">
                <div className={cn("mb-2 flex h-8 w-8 items-center justify-center rounded-lg", item.bg)}>
                  <item.icon className={item.color} size={16} />
                </div>
                <p className="text-xs font-bold text-slate-400 uppercase tracking-widest mb-1">{item.label}</p>
                <p className="truncate text-lg font-black tracking-tight">{item.val}</p>
              </CardContent>
            </Card>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">{tr("Laatste 50 ritten · alleen voltooide ritten met geregistreerde vertraging tellen mee voor punctualiteit.")}</p>
        </div>
        )}

        <div className="grid min-w-0 grid-cols-1 gap-3 lg:grid-cols-12">
          {/* Left Column: History */}
          <div className="min-w-0 space-y-3 lg:col-span-8">
            <Card className="spoor-surface">
              <CardHeader className="px-4 py-3 border-b border-slate-50 dark:border-slate-800/50 flex flex-row items-center justify-between">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <History size={18} className="text-blue-500" />{tr("Laatste Ritten")}</CardTitle>
                <Button variant="ghost" size="sm" onClick={() => navigate('/trips')} className="text-blue-600 font-bold">{tr("Bekijk alles")}</Button>
              </CardHeader>
              <CardContent className="p-0">
                <div className="divide-y divide-slate-50 dark:divide-slate-800/50">
                  {isAuthLoading || tripsQuery.isLoading ? (
                    <LoadingWorkspace className="min-h-52" title={tr("Persoonlijke ritten laden...")} />
                  ) : tripsQuery.isError && !userTripsData ? (
                    <ErrorState className="m-4" title={tr("Ritten konden niet worden geladen.")} description={tr("Controleer je sessie of probeer opnieuw.")} retry={() => tripsQuery.refetch()} />
                  ) : personalRows.length === 0 ? (
                    <div className="spoor-empty-workspace">
                      <OperationalStatus
                        tone="info"
                        icon={Route}
                        title={isAuthenticated ? tr('Je persoonlijke werkruimte is klaar') : tr('Meld je aan om persoonlijke ritten te zien')}
                        description={isAuthenticated ? tr('Plan een traject en sla het op als rit. Daarna verschijnen hier je recente ritten en inzichten.') : tr('Na aanmelden kan je ritten, favorieten en rapporten bewaren.')}
                        actions={isAuthenticated ? [{ label: tr('Plan een rit'), onClick: () => navigate('/planner') }] : []}
                        className="w-full max-w-xl"
                      />
                    </div>
                  ) : personalRows.slice(0, 12).map((row: UnsafeBackendPayload, i: number) => {
                    const delayMinutes = normalizeDelayFromSource(row);
                    const missingReason = primaryMissingReason(row);
                    const canOpenTrain = Boolean(row.can_open_train_detail && row.vehicle_id);
                    const TripSummary = canOpenTrain ? 'button' : 'div';
                    const routeLabel = row.route_label || tr('Onvolledige rit');
                    const hasObservedDelay = hasRegisteredDelay(row) && (row.status === 'active' || row.status === 'completed');
                    return (
                      <div key={row.trip_id ?? i} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                        <TripSummary
                          type={canOpenTrain ? 'button' : undefined}
                          onClick={canOpenTrain ? () => setSelectedTripId(row.vehicle_id) : undefined}
                          aria-label={canOpenTrain ? `${tr("Open treindetails voor")} ${routeLabel}` : undefined}
                          className={cn("flex min-w-0 flex-1 basis-56 items-center gap-3 rounded-lg text-left", canOpenTrain && "group hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 dark:hover:bg-slate-800/30")}
                        >
                          <span className="min-w-[54px] text-center">
                            <span className="block text-sm font-black text-slate-900 dark:text-white">{row.departure_display || row.departure_time || '—'}</span>
                            <span className="block text-[10px] font-bold text-slate-400 uppercase">{row.trip_date ?? '—'}</span>
                          </span>
                          <span className="min-w-0 break-words">
                            <span className="block text-sm font-bold text-slate-900 dark:text-white group-hover:text-blue-600 transition-colors">{routeLabel}</span>
                            <span className="block text-xs text-slate-500 font-medium">{row.train_label && row.train_label !== 'Geen trein gekoppeld' ? row.train_label : row.train_type || tr('Trein')}{missingReason ? ` · ${missingReason}` : ''}</span>
                          </span>
                        </TripSummary>
                        <div className="ml-auto flex flex-wrap items-center gap-2">
                          <button type="button"
                            title={tr("Markeer traject als favoriet")}
                            onClick={() => markRouteFavorite(row.origin_name || row.from_station || row.from || row.origin, row.dest_name || row.destination_name || row.destination || row.direction)}
                            disabled={!isAuthenticated}
                            className="w-9 h-9 rounded-xl border border-slate-100 dark:border-slate-800 inline-flex items-center justify-center text-slate-400 hover:text-amber-500 hover:bg-amber-50 dark:hover:bg-amber-900/20 disabled:opacity-40 transition-colors"
                          >
                            <BookmarkPlus size={15} />
                          </button>
                          {row.completeness !== 'complete' && (
                            <Badge className="rounded-full bg-amber-50 px-3 py-1 text-[10px] font-black text-amber-700 dark:bg-amber-900/20 dark:text-amber-200">
                              {tripCompletenessLabel(row)}
                            </Badge>
                          )}
                          <Badge className={cn(
                            "font-black text-[10px] px-3 py-1 rounded-full",
                            row.status === 'cancelled' ? 'bg-rose-500' : !hasObservedDelay ? 'bg-slate-600' : delayMinutes > 0 ? 'bg-amber-500' : 'bg-emerald-500'
                          )}>
                            {hasObservedDelay ? (delayMinutes > 0 ? `+${delayMinutes}M` : tr('OP TIJD')) : tr(row.status_label)}
                          </Badge>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </CardContent>
            </Card>
          </div>

          {/* Right Column: Favorites */}
          <div className="min-w-0 space-y-3 lg:col-span-4">
            <Card className="spoor-surface">
              <CardHeader className="px-4 py-3 border-b border-slate-50 dark:border-slate-800/50">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Star size={18} className="text-amber-500" /> 
                  Mijn Lijnen
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2.5 p-3">
                {!isAuthenticated ? (
                  <div className="py-5 text-center">
                    <p className="text-sm text-slate-500">{tr("Favorieten worden actief zodra je bent aangemeld. Gebruik de aanmeldknop bovenaan deze pagina.")}</p>
                  </div>
                ) : favoritesQuery.isLoading ? (
                  <LoadingWorkspace title={tr("Laden...")} />
                ) : favoritesQuery.isError && !favoriteData ? (
                  <ErrorState title={tr("Je favorieten")} description={tr("Controleer je sessie of probeer opnieuw.")} retry={() => favoritesQuery.refetch()} />
                ) : savedFavorites.length === 0 && favouriteRoutes.length === 0 ? (
                  <div className="py-5 text-center">
                    <p className="text-sm text-slate-500">{tr("Nog geen favoriete lijnen. Markeer een traject vanuit je rittenlijst of plan een route.")}</p>
                    <Button variant="outline" size="sm" onClick={() => navigate('/planner')} className="mt-4 rounded-xl">{tr("Lijn toevoegen")}</Button>
                  </div>
                ) : (
                  <>
                    {savedFavorites.map((fav: UnsafeBackendPayload, i: number) => {
                      const from = fav.origin || fav.label;
                      const to = fav.destination || '';
                      return (
                        <div key={`saved-${i}`} className="p-3 rounded-lg bg-amber-50/70 dark:bg-amber-900/10 border border-amber-100 dark:border-amber-900/30 group transition-all">
                          <div className="flex items-center justify-between mb-3">
                            <Badge variant="secondary" className="bg-white dark:bg-slate-800 font-black text-[10px] text-amber-600">{tr("FAVORIET")}</Badge>
                            <button type="button" aria-label={`${tr("Verwijderen")} · ${fav.label || fav.value}`} onClick={() => removeRouteFavorite(fav.value, fav.type || 'route')} className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-slate-500 transition-colors hover:text-rose-500"><Trash2 size={16} /></button>
                          </div>
                          <p className="font-bold text-slate-900 dark:text-white">{from}</p>
                          {to && <><div className="flex items-center gap-2 my-1"><div className="w-1 h-4 bg-amber-500 rounded-full" /><span className="text-[10px] font-bold text-slate-400 uppercase">{tr("Opgeslagen traject")}</span></div><p className="font-bold text-slate-900 dark:text-white">{to}</p></>}
                          <div className="mt-4 flex items-center justify-between">
                            <span className="text-xs text-slate-500 font-medium">{tr("Beschikbaar in planner")}</span>
                            {to && <Button size="sm" variant="ghost" onClick={() => handlePlanRoute(from, to)} className="h-8 text-blue-600 font-bold hover:bg-blue-50">Plan nu</Button>}
                          </div>
                        </div>
                      );
                    })}
                    {favouriteRoutes.map((route, i) => (
                      <div key={`derived-${i}`} className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800/50 border border-slate-100 dark:border-slate-800 group hover:border-blue-200 transition-all">
                        <div className="flex items-center justify-between mb-3">
                          <Badge variant="secondary" className="bg-white dark:bg-slate-700 font-black text-[10px]">{tr("VAAK GEBRUIKT")}</Badge>
                          <button type="button" aria-label={`${tr("Markeer traject als favoriet")} · ${route.from} → ${route.to}`} onClick={() => markRouteFavorite(route.from, route.to)} className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-slate-500 transition-colors hover:text-amber-500"><BookmarkPlus size={16} /></button>
                        </div>
                        <p className="font-bold text-slate-900 dark:text-white">{route.from}</p>
                        <div className="flex items-center gap-2 my-1"><div className="w-1 h-4 bg-blue-500 rounded-full" /><span className="text-[10px] font-bold text-slate-400 uppercase">{tr("Afgeleid uit eigen ritten")}</span></div>
                        <p className="font-bold text-slate-900 dark:text-white">{route.to}</p>
                        <div className="mt-4 flex items-center justify-between">
                          <span className="text-xs text-slate-500 font-medium">{route.count} ritten</span>
                          <Button size="sm" variant="ghost" onClick={() => handlePlanRoute(route.from, route.to)} className="h-8 text-blue-600 font-bold hover:bg-blue-50">Plan nu</Button>
                        </div>
                      </div>
                    ))}
                  </>
                )}
              </CardContent>
            </Card>

            {/* Quick Insights - real data */}
            {isAuthenticated && userTripsData && <InsightCard navigate={navigate} total={stats.totalTrips} observed={stats.observed} average={stats.average} />}
          </div>
        </div>
      </div>

      {selectedTripId && (
        <TrainDetailSheet trainId={selectedTripId} onClose={() => setSelectedTripId(null)} />
      )}
    </div>
  );
};

export default Personal;
