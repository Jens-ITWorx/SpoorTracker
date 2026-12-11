"use client";

import React, { useEffect, useMemo, useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, AreaChart, Area, PieChart, Pie, Cell, LineChart, Line } from 'recharts';
import { TrendingUp, Users, Clock, Loader2, ShieldCheck, FileText, Printer, Download, Sparkles, Route, Building2, Network, SlidersHorizontal, FileDown, CalendarDays, AlertTriangle, TrainFront, BrainCircuit } from 'lucide-react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api, buildApiUrl } from '@/api/client';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';
import { LIVE_TRAIN_STALE_AFTER_MS, liveFeedDiagnostics, normalizeDelayFromSource, normalizeLiveTrainRuntime, unwrapRows } from '@/lib/normalize';
import { OperationalStatus } from '@/components/ui/OperationalStatus';
import { tr } from "@/lib/phrases";
import { InsightPulseIllustration } from "@/components/visuals/InsightPulseIllustration";

type ReportType = 'netwerk' | 'station' | 'route' | 'persoonlijk' | 'vertraging' | 'materieel';

type ReportCard = { type: ReportType; title: string; description: string; icon: React.ElementType; tone: string };

const reportCards: ReportCard[] = [
  { type: 'netwerk', title: tr('Netwerkrapport'), description: tr('Netwerkgezondheid, actieve treinen, punctualiteit en grootste risicopunten.'), icon: Network, tone: 'text-blue-500 bg-blue-50 dark:bg-blue-900/20' },
  { type: 'station', title: tr('Stationrapport'), description: tr('Betrouwbaarheid, drukte, perrons en vertragingen rond één station.'), icon: Building2, tone: 'text-emerald-500 bg-emerald-50 dark:bg-emerald-900/20' },
  { type: 'route', title: tr('Routerapport'), description: tr('Analyse van een specifiek traject met trend en betrouwbaarheid.'), icon: Route, tone: 'text-amber-500 bg-amber-50 dark:bg-amber-900/20' },
  { type: 'persoonlijk', title: tr('Persoonlijk rapport'), description: tr('Eigen ritten, favoriete routes en verloren tijd door vertraging.'), icon: Users, tone: 'text-purple-500 bg-purple-50 dark:bg-purple-900/20' },
  { type: 'vertraging', title: tr('Vertragingsrapport'), description: tr('Topvertragingen, delay buckets, probleemtypes en evolutie.'), icon: AlertTriangle, tone: 'text-rose-500 bg-rose-50 dark:bg-rose-900/20' },
  { type: 'materieel', title: tr('Trein- & typeanalyse'), description: tr('Analyse per treintype, internationale treinen en bezettingsinformatie.'), icon: TrainFront, tone: 'text-cyan-500 bg-cyan-50 dark:bg-cyan-900/20' },
];

function isoDate(offsetDays = 0) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return d.toISOString().slice(0, 10);
}

function useDebouncedValue<T>(value: T, delayMs = 450): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const handle = window.setTimeout(() => setDebounced(value), delayMs);
    return () => window.clearTimeout(handle);
  }, [value, delayMs]);
  return debounced;
}

function clampUiNumber(value: unknown, min = 1, max = 100, fallback = 15): number {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return fallback;
  return Math.min(max, Math.max(min, Math.floor(numeric)));
}

function firstPresentValue(...values: UnsafeBackendPayload[]): UnsafeBackendPayload {
  for (const value of values) {
    if (value !== undefined && value !== null && value !== '') return value;
  }
  return undefined;
}

function n(value: UnsafeBackendPayload): number {
  if (typeof value === 'object' && value !== null) return Number(value.value ?? value.pct ?? 0) || 0;
  return Number(value ?? 0) || 0;
}

function sanitizeRows(raw: UnsafeBackendPayload): UnsafeBackendPayload[] {
  const rows = unwrapRows(raw);
  if (rows.length) return rows;
  if (raw && typeof raw === 'object') return Object.entries(raw).map(([label, value]) => ({ label, value }));
  return [];
}

function firstRows(...values: UnsafeBackendPayload[]): UnsafeBackendPayload[] {
  for (const value of values) {
    const rows = sanitizeRows(value);
    if (rows.length) return rows;
  }
  return [];
}

const REPORT_DELAY_FIELDS: Array<[string, ('seconds' | 'minutes')?]> = [['avg_delay_min', 'minutes'], ['avg_arrival_delay_min', 'minutes'], ['avg_delay', 'minutes']];

function reportDelayValue(row: UnsafeBackendPayload, fallbackValue?: UnsafeBackendPayload): number {
  const hasExplicitDelay = REPORT_DELAY_FIELDS.some(([key]) => row?.[key] !== undefined && row?.[key] !== null && row?.[key] !== '');
  if (hasExplicitDelay) return normalizeDelayFromSource(row, REPORT_DELAY_FIELDS);
  return n(fallbackValue ?? row?.value);
}

function downloadJson(payload: UnsafeBackendPayload, filename: string) {
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function csvFromRows(rows: UnsafeBackendPayload[]) {
  const keys = Array.from(new Set(rows.flatMap(r => Object.keys(r || {})))).slice(0, 40);
  const esc = (v: UnsafeBackendPayload) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  return `\ufeff${[keys.join(';'), ...rows.map(r => keys.map(k => esc(r[k])).join(';'))].join('\n')}`;
}

function downloadText(text: string, filename: string, type = 'text/plain') {
  const blob = new Blob([text], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}



function escapeHtml(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char] || char));
}

function fetchExplicitReport(params: Record<string, UnsafeBackendPayload>, signal?: AbortSignal) {
  const type = String(params.rapport_type || 'netwerk');
  if (type === 'netwerk') return api.reports.network(params, { signal });
  if (type === 'station') return api.reports.station(params, { signal });
  if (type === 'route') return api.reports.route(params, { signal });
  if (type === 'persoonlijk') return api.reports.personal(params, { signal });
  if (type === 'vertraging') return api.reports.delays(params, { signal });
  if (type === 'materieel') return api.reports.trainTypes(params, { signal });
  return api.reports.typed(params, { signal });
}

const COLORS = ['#3b82f6', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#06b6d4'];

function chartHasSignal(rows: UnsafeBackendPayload[], keys: string[]) {
  return rows.some((row) => keys.some((key) => Math.abs(Number(row?.[key] ?? 0)) > 0));
}


function stableRowKey(row: UnsafeBackendPayload, index: number, prefix = 'row'): string {
  const value = row?.id ?? row?.key ?? row?.label ?? row?.name ?? row?.route ?? row?.station ?? row?.title ?? row?.message;
  const normalized = String(value ?? '').trim().replace(/\s+/g, '-').toLowerCase();
  return `${prefix}-${normalized || index}`;
}

function EmptyChart({ title, description }: { title: string; description: string }) {
  return (
    <div className="spoor-empty-chart flex h-full min-h-[210px] items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-4 text-center dark:border-slate-800 dark:bg-slate-900/60">
      <div className="max-w-sm">
        <InsightPulseIllustration />
        <p className="text-sm font-black text-slate-700 dark:text-slate-200">{title}</p>
        <p className="mt-1 text-xs leading-relaxed text-slate-500 dark:text-slate-400">{description}</p>
        <p className="mt-2 text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Pas periode of filters aan voor meer meetpunten.")}</p>
      </div>
    </div>
  );
}


const Reports = () => {
  const { t } = useTranslation();
  const [reportType, setReportType] = useState<ReportType>('netwerk');
  const [fromDate, setFromDate] = useState(isoDate(-90));
  const [toDate, setToDate] = useState(isoDate(0));
  const [station, setStation] = useState('Brussel-Centraal');
  const [origin, setOrigin] = useState('Brussel-Centraal');
  const [destination, setDestination] = useState('Antwerpen-Centraal');
  const [trainType, setTrainType] = useState('all');
  const [topN, setTopN] = useState('15');
  const [minDelay, setMinDelay] = useState('0');
  const [includeInternational, setIncludeInternational] = useState('yes');
  const [aiPrompt, setAiPrompt] = useState(tr('Vat dit rapport samen, benoem de belangrijkste risico’s en geef concrete aanbevelingen voor planning of opvolging.'));
  const [aiOutput, setAiOutput] = useState('');
  const [aiError, setAiError] = useState('');
  const [pdfBusy, setPdfBusy] = useState(false);
  const [pdfError, setPdfError] = useState('');

  const dateRangeValid = !fromDate || !toDate || fromDate <= toDate;
  const reportSelectionValid = dateRangeValid && (reportType !== 'station' || Boolean(station.trim())) && (reportType !== 'route' || (Boolean(origin.trim()) && Boolean(destination.trim())));
  const supportsMinDelay = reportType === 'vertraging';
  const supportsInternationalFilter = reportType === 'vertraging' || reportType === 'materieel';

  const safeTopN = clampUiNumber(topN, 1, 100, 15);
  const safeMinDelay = Math.max(0, clampUiNumber(minDelay, 0, 240, 0));
  const typedParams = useMemo(() => ({
    rapport_type: reportType,
    from_date: fromDate || undefined,
    to_date: toDate || undefined,
    station: reportType === 'station' ? station.trim() : undefined,
    origin: reportType === 'route' ? origin.trim() : undefined,
    destination: reportType === 'route' ? destination.trim() : undefined,
    train_type: trainType !== 'all' ? trainType : undefined,
    top_n: safeTopN,
    min_delay: supportsMinDelay ? safeMinDelay : undefined,
    include_international: supportsInternationalFilter ? includeInternational : undefined,
  }), [reportType, fromDate, toDate, station, origin, destination, trainType, safeTopN, safeMinDelay, includeInternational, supportsMinDelay, supportsInternationalFilter]);
  const debouncedTypedParams = useDebouncedValue(typedParams, 450);

  const capabilitiesQuery = useQuery({ queryKey: ['reports', 'capabilities'], queryFn: ({ signal }) => api.reports.capabilities({ signal }), staleTime: 300_000 });
  const typedQuery = useQuery({ queryKey: ['reports', 'explicit', debouncedTypedParams], queryFn: ({ signal }) => fetchExplicitReport(debouncedTypedParams, signal), enabled: reportSelectionValid, staleTime: 60_000 });
  const fallbackReportsEnabled = dateRangeValid && reportSelectionValid && typedQuery.isError;
  const analyticsQuery = useQuery({ queryKey: ['reports', 'analytics', fromDate, toDate], queryFn: ({ signal }) => api.reports.analytics({ from_date: fromDate, to_date: toDate }, { signal }), enabled: fallbackReportsEnabled, staleTime: 60_000 });
  const rapportQuery = useQuery({ queryKey: ['reports', 'rapport', fromDate, toDate], queryFn: ({ signal }) => api.reports.rapport({ from_date: fromDate, to_date: toDate }, { signal }), enabled: fallbackReportsEnabled, staleTime: 60_000 });
  const needsLiveMapContext = reportType === 'netwerk' || reportType === 'materieel';
  const mapQuery = useQuery({
    queryKey: ['reports', 'map-live', trainType],
    queryFn: ({ signal }) => api.network.live(500, { signal }),
    enabled: needsLiveMapContext && Boolean(typedQuery.data || fallbackReportsEnabled),
    staleTime: 30_000,
    refetchInterval: 60_000,
    refetchIntervalInBackground: false,
  });

  const typed = (typedQuery.data as UnsafeBackendPayload) || {};
  const liveTrains = normalizeLiveTrainRuntime(
    unwrapRows(mapQuery.data, ['trains', 'vehicles', 'rows', 'data', 'items']),
    {
      maxAgeMs: LIVE_TRAIN_STALE_AFTER_MS,
      referenceNow: Date.now(),
      fallbackTimestampMs: mapQuery.dataUpdatedAt,
    },
  );
  const liveFeed = liveFeedDiagnostics(mapQuery.data, liveTrains.length);
  const hasReportData = Boolean(typedQuery.data || rapportQuery.data || analyticsQuery.data || liveTrains.length);
  const initialReportLoading = reportSelectionValid && !hasReportData && typedQuery.isLoading;
  const base = typed?.summary || (rapportQuery.data as UnsafeBackendPayload)?.summary || (analyticsQuery.data as UnsafeBackendPayload)?.summary || (analyticsQuery.data as UnsafeBackendPayload) || {};
  const monthly = firstRows(typed?.charts?.trend, typed?.charts?.monthly, (rapportQuery.data as UnsafeBackendPayload)?.monthly).slice(-12).map((m: UnsafeBackendPayload) => ({ label: String(m.label || m.month || m.date || '—'), punctuality: n(firstPresentValue(m.pct_on_time, m.punctuality)), delay: reportDelayValue(m, m.value), trips: n(firstPresentValue(m.trips, m.total, m.count)) }));
  const weekdays = firstRows(typed?.charts?.by_weekday, typed?.charts?.by_hour, (rapportQuery.data as UnsafeBackendPayload)?.weekdays).map((w: UnsafeBackendPayload) => ({ label: String(w.label || w.day || w.weekday || w.hour || '—'), delay: reportDelayValue(w, w.value), punctuality: n(firstPresentValue(w.pct_on_time, w.punctuality)), trips: n(firstPresentValue(w.trips, w.total, w.count, w.value)) }));
  const typedRows = firstRows(typed?.table, typed?.rows, typed?.charts?.top_delays, typed?.charts?.top_routes, typed?.charts?.routes, typed?.charts?.by_type, typed?.charts?.by_hour, typed?.charts?.by_weekday);
  const chartRoutes = typedRows.slice(0, safeTopN).map((r: UnsafeBackendPayload) => ({
    label: String(r.route || r.type || r.train_type || r.label || r.station || r.hour || r.weekday || `${r.origin || r.from || '—'} → ${r.dest || r.destination || r.to || '—'}`),
    delay: reportDelayValue(r, r.value),
    punctuality: n(firstPresentValue(r.pct_on_time, r.punctuality)),
    trips: n(firstPresentValue(r.trips, r.total, r.count)),
  }));
  const hasMonthlySignal = chartHasSignal(monthly, ['punctuality', 'delay', 'trips']);
  const hasWeekdaySignal = chartHasSignal(weekdays, ['delay', 'punctuality', 'trips']);
  const byTypeRows = firstRows(typed?.charts?.by_type);
  const byType = (byTypeRows.length ? byTypeRows : Object.entries(liveTrains.reduce((acc: Record<string, number>, t: UnsafeBackendPayload) => { const key = String(t.type || t.train_type || 'UNK').toUpperCase(); acc[key] = (acc[key] || 0) + 1; return acc; }, {})).map(([name, value]) => ({ name, value })))
    .map((row: UnsafeBackendPayload) => ({ name: String(row.name || row.type || row.train_type || row.label || 'UNK'), value: n(firstPresentValue(row.value, row.count, row.trips, row.total)) }));
  const hasByTypeSignal = chartHasSignal(byType, ['value']);
  const delayedLive = liveTrains.filter((t: UnsafeBackendPayload) => normalizeDelayFromSource(t) > 0).length;
  const internationalLive = liveTrains.filter((t: UnsafeBackendPayload) => /INT|ICE|TGV|EUR|EUROSTAR|THA|EC/i.test(String(t.type || t.shortname || t.id))).length;

  const summary = {
    punctuality: n(firstPresentValue(base.pct_on_time, base.punctuality)),
    avgDelay: normalizeDelayFromSource(base, [['avg_delay', 'minutes'], ['avg_delay_min', 'minutes'], ['avg_arrival_delay_min', 'minutes']]),
    totalTrips: n(firstPresentValue(base.total_trips, base.total, base.count)),
    canceledCount: n(base.canceled_count),
    activeTrains: liveTrains.length,
    delayedLive,
    internationalLive,
  };

  const typedWarnings = Array.isArray(typed?.meta?.warnings) ? typed.meta.warnings : [];
  const typedNotes = Array.isArray(typed?.meta?.notes) ? typed.meta.notes : [];
  const sourceStats = (typed?.source_stats && typeof typed.source_stats === 'object') ? typed.source_stats : {};
  const reportSourceLabel = typedQuery.data ? tr('Typed rapport') : rapportQuery.data ? 'Legacy fallback' : analyticsQuery.data ? 'Analytics fallback' : liveTrains.length ? 'Live context' : tr('Geen bron');
  const fallbackInUse = !typedQuery.data && Boolean(rapportQuery.data || analyticsQuery.data || liveTrains.length);
  const dataStatus = {
    typed: typedQuery.isError ? 'fout' : typedQuery.data ? 'ok' : typedQuery.isLoading ? 'laden' : tr('niet geladen'),
    legacy: rapportQuery.isError ? 'fout' : rapportQuery.data ? 'ok' : rapportQuery.isLoading ? 'laden' : tr('niet geladen'),
    analytics: analyticsQuery.isError ? 'fout' : analyticsQuery.data ? 'ok' : analyticsQuery.isLoading ? 'laden' : tr('niet geladen'),
    live: mapQuery.isError ? 'fout' : liveTrains.length ? 'ok' : mapQuery.isLoading ? 'laden' : needsLiveMapContext && !hasReportData ? tr('wacht op rapport') : needsLiveMapContext ? 'leeg' : 'niet nodig',
    source: reportSourceLabel,
    fallbackInUse,
  };
  const trendMetric = monthly.some((m) => Number(m.punctuality || 0) > 0) ? 'punctuality' : 'delay';
  const trendMetricLabel = trendMetric === 'punctuality' ? tr('Punctualiteit (%)') : tr('Gem. vertraging (min)');

  const kpis = Array.isArray(typed.kpis) ? typed.kpis : [];
  const insights = Array.isArray(typed.insights) ? typed.insights : [];
  const calculations = (typed?.calculations && typeof typed.calculations === 'object') ? typed.calculations : {};
  const recommendations = Array.isArray(typed?.recommendations) ? typed.recommendations : [];
  const coverageScore = (typed?.meta?.coverage_score && typeof typed.meta.coverage_score === 'object') ? typed.meta.coverage_score : null;
  const delayBuckets = (calculations?.delay_buckets && typeof calculations.delay_buckets === 'object') ? calculations.delay_buckets : null;
  const title = typed.title || reportCards.find(c => c.type === reportType)?.title || tr('Rapport');
  const subtitle = typed.subtitle || `${fromDate} t/m ${toDate}`;
  const reportTone = {
    netwerk: { primary: 'Netwerkgezondheid', secondary: tr('Routebetrouwbaarheid'), table: 'Belangrijkste routes' },
    station: { primary: tr('Stationtrend'), secondary: tr('Uur/dagprofiel'), table: tr('Stationdetails') },
    route: { primary: 'Route-evolutie', secondary: tr('Voorspelling'), table: tr('Trajectdetails') },
    persoonlijk: { primary: tr('Eigen ritten'), secondary: tr('Favoriete trajecten'), table: 'Persoonlijke routes' },
    vertraging: { primary: tr('Vertragingsimpact'), secondary: 'Probleemroutes', table: tr('Topvertragingen') },
    materieel: { primary: tr('Treintypes'), secondary: 'Typeverdeling', table: tr('Materieel/typeprestaties') },
  }[reportType];

  const tableRows = chartRoutes.length ? chartRoutes : liveTrains.slice(0, safeTopN).map((t: UnsafeBackendPayload) => {
    const delay = normalizeDelayFromSource(t);
    return { label: `${t.shortname || t.train_number || t.id} → ${t.destination || t.direction || 'onbekend'}`, delay, punctuality: delay > 0 ? 0 : 100, trips: 1 };
  });

  const reportPayload = {
    filename: `spoortracker-${reportType}-${fromDate || 'start'}-${toDate || 'einde'}.pdf`,
    title, subtitle, reportType, fromDate, toDate, station, origin, destination, trainType, topN,
    minDelay: supportsMinDelay ? minDelay : undefined,
    includeInternational: supportsInternationalFilter ? includeInternational : undefined,
    filters: typedParams, summary, typed, kpis, insights, recommendations, monthly, weekdays, tableRows,
    dataStatus, warnings: typedWarnings, notes: typedNotes, sourceStats,
    live: { count: liveTrains.length, delayedLive, internationalLive, feed: liveFeed },
  };

  const reportReadiness = !reportSelectionValid
    ? { tone: 'warning' as const, title: tr('Rapportparameters nakijken'), description: dateRangeValid ? tr('Vul de verplichte velden in voor dit rapporttype.') : 'De begindatum ligt na de einddatum.' }
    : initialReportLoading
      ? { tone: 'loading' as const, title: 'Data verzamelen', description: tr('Het typed rapport wordt opgehaald. Exports worden actief zodra er bruikbare rapportdata is.') }
      : hasReportData
        ? { tone: fallbackInUse ? 'warning' as const : 'ok' as const, title: fallbackInUse ? tr('Rapport met fallbackcontext') : tr('Rapport klaar'), description: fallbackInUse ? tr('De pagina gebruikt contextdata omdat het typed rapport niet beschikbaar is. Exports markeren dit expliciet.') : tr('De geselecteerde rapportdata is beschikbaar voor analyse en export.') }
        : { tone: 'info' as const, title: tr('Geen rapportdata voor deze selectie'), description: tr('Pas periode, station, traject of treintype aan om meer meetpunten te vinden.') };

  const exportBlockReason = !reportSelectionValid
    ? tr('Controleer de rapportparameters.')
    : !hasReportData
      ? tr('Wacht tot er rapportdata beschikbaar is.')
      : '';

  const csvBlockReason = !reportSelectionValid
    ? tr('Controleer de rapportparameters.')
    : !tableRows.length
      ? tr('Er zijn nog geen tabelregels om als CSV te exporteren.')
      : '';

  const applyPreset = (preset: 'today' | 'week' | 'problem' | 'types' | 'disruptions') => {
    if (preset === 'today') {
      setFromDate(isoDate(0));
      setToDate(isoDate(0));
      setReportType('netwerk');
      return;
    }
    if (preset === 'week') {
      setFromDate(isoDate(-7));
      setToDate(isoDate(0));
      setReportType('netwerk');
      return;
    }
    if (preset === 'problem') {
      setFromDate(isoDate(-30));
      setToDate(isoDate(0));
      setReportType('vertraging');
      setMinDelay('5');
      return;
    }
    if (preset === 'types') {
      setFromDate(isoDate(-30));
      setToDate(isoDate(0));
      setReportType('materieel');
      return;
    }
    setFromDate(isoDate(-14));
    setToDate(isoDate(0));
    setReportType('netwerk');
  };

  const aiMutation = useMutation({
    mutationFn: async () => {
      setAiError('');
      const response = await fetch(buildApiUrl('/api/reports/ai-draft'), {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({ prompt: aiPrompt, report: reportPayload }),
      });
      const text = await response.text();
      let payload: UnsafeBackendPayload = {};
      try { payload = text ? JSON.parse(text) : {}; } catch { payload = { detail: text }; }
      if (!response.ok) throw new Error(payload?.detail || payload?.message || `AI-generatie mislukt (${response.status})`);
      return payload;
    },
    onSuccess: (payload: UnsafeBackendPayload) => {
      setAiOutput(String(payload?.text || ''));
    },
    onError: (error: Error) => {
      setAiError(error.message || tr('AI-generatie mislukt.'));
    },
  });

  const downloadReportPdf = async () => {
    setPdfBusy(true);
    setPdfError('');
    try {
      const response = await fetch(buildApiUrl('/api/reports/pdf'), {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', Accept: 'application/pdf' },
        body: JSON.stringify(reportPayload),
      });
      if (!response.ok) {
        const text = await response.text();
        let message = text;
        try { message = JSON.parse(text)?.detail || text; } catch {
          message = text;
        }
        throw new Error(message || `PDF-export mislukt (${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = reportPayload.filename;
      a.style.display = 'none';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      const message = error instanceof Error ? error.message : tr('PDF-export mislukt.');
      setPdfError(message);
    } finally {
      setPdfBusy(false);
    }
  };

  const printReport = () => {
    const html = `<!doctype html><html><head><title>${escapeHtml(title)}</title><style>body{font-family:Arial,sans-serif;color:#0f172a;margin:32px}h1{font-size:28px;margin:0 0 4px}.muted{color:#64748b}.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:24px 0}.card{border:1px solid #e2e8f0;border-radius:14px;padding:14px}.k{font-size:11px;text-transform:uppercase;color:#64748b;font-weight:700}.v{font-size:24px;font-weight:900;margin-top:6px}table{width:100%;border-collapse:collapse;margin-top:20px}th,td{padding:9px;border-bottom:1px solid #e2e8f0;text-align:left;font-size:12px}th{text-transform:uppercase;color:#64748b;font-size:10px}.insight{background:#eff6ff;border:1px solid #bfdbfe;border-radius:14px;padding:14px;margin-top:18px}@media print{button{display:none}}</style></head><body><h1>${escapeHtml(title)}</h1><p class="muted">${escapeHtml(subtitle)}</p><div class="grid"><div class="card"><div class="k">{tr("Punctualiteit")}</div><div class="v">${escapeHtml(summary.punctuality)}%</div></div><div class="card"><div class="k">{tr("Gem. vertraging")}</div><div class="v">${escapeHtml(summary.avgDelay)}m</div></div><div class="card"><div class="k">{tr("Actieve treinen")}</div><div class="v">${escapeHtml(summary.activeTrains)}</div></div><div class="card"><div class="k">{tr("Live vertraagd")}</div><div class="v">${escapeHtml(summary.delayedLive)}</div></div></div><div class="insight"><strong>{tr("Inzichten")}</strong><ol>${(insights.length ? insights : [tr('Geen backend-inzichten beschikbaar.')]).map((i: string) => `<li>${escapeHtml(i)}</li>`).join('')}</ol></div><table><thead><tr><th>Item</th><th>{tr("Ritten")}</th><th>{tr("Punctualiteit")}</th><th>{tr("Vertraging")}</th></tr></thead><tbody>${tableRows.map((r: UnsafeBackendPayload) => `<tr><td>${escapeHtml(r.label || r.name || '—')}</td><td>${escapeHtml(r.trips ?? '—')}</td><td>${escapeHtml(r.punctuality ?? '—')}%</td><td>${escapeHtml(r.delay ?? '—')} min</td></tr>`).join('')}</tbody></table></body></html>`;
    const win = window.open('', '_blank', 'width=1000,height=800');
    if (!win) return;
    try { win.opener = null; } catch {
      // Some browsers expose opener as readonly for print windows.
    }
    win.document.write(html);
    win.document.close();
    win.focus();
    setTimeout(() => win.print(), 250);
  };

  return (
    <div className="spoor-page spoor-reports-page">
      <div className="spoor-page-inner spoor-page-stack">
        <div className="flex flex-col justify-between gap-3 xl:flex-row xl:items-end">
          <div className="space-y-1"><div className="spoor-eyebrow"><ShieldCheck size={14} />{tr("Rapportagehub")}</div><h1 className="spoor-page-title">{t.nav.reports}</h1><p className="spoor-page-copy max-w-3xl">{tr("Een centrale rapporthub met echte backend-data, presets, parameters, grafieken, echte PDF-export en echte AI-rapportgeneratie.")}</p></div>
          <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap"><Button title={exportBlockReason || 'Download PDF'} variant="outline" className="h-9 w-full rounded-xl gap-2 text-xs sm:h-8 sm:w-auto" onClick={() => void downloadReportPdf()} disabled={pdfBusy || !reportSelectionValid || !hasReportData}><FileDown size={14} /> {pdfBusy ? 'PDF...' : 'PDF'}</Button><Button title={exportBlockReason || tr('Print rapport')} variant="outline" className="h-9 w-full rounded-xl gap-2 text-xs sm:h-8 sm:w-auto" onClick={printReport} disabled={!reportSelectionValid || !hasReportData}><Printer size={14} /> Print</Button><Button title={exportBlockReason || 'Download JSON'} className="h-9 w-full rounded-xl gap-2 text-xs sm:h-8 sm:w-auto" onClick={() => downloadJson(reportPayload, `spoortracker-${reportType}-rapport.json`)} disabled={!reportSelectionValid || !hasReportData}><Download size={14} /> JSON</Button><Button title={csvBlockReason || 'Download CSV'} variant="outline" className="h-9 w-full rounded-xl gap-2 text-xs sm:h-8 sm:w-auto" onClick={() => downloadText(csvFromRows(tableRows), `spoortracker-${reportType}-rapport.csv`, 'text/csv')} disabled={!reportSelectionValid || !tableRows.length}><Download size={14} /> CSV</Button></div>
        </div>

        <OperationalStatus
          tone={reportReadiness.tone}
          title={reportReadiness.title}
          description={reportReadiness.description}
          actions={[
            { label: tr('Vandaag'), onClick: () => applyPreset('today'), variant: 'outline' },
            { label: tr('Laatste 7 dagen'), onClick: () => applyPreset('week'), variant: 'outline' },
            { label: 'Probleemroutes', onClick: () => applyPreset('problem'), variant: 'outline' },
            { label: tr('Treintypes'), onClick: () => applyPreset('types'), variant: 'outline' },
          ]}
        />

        {!dateRangeValid && <div className="rounded-2xl border border-rose-200 bg-rose-50 p-3 text-sm font-bold text-rose-700 dark:border-rose-900/40 dark:bg-rose-950/20 dark:text-rose-300">{tr("De gekozen periode is ongeldig: de begindatum ligt na de einddatum.")}</div>}
        {pdfError && <div className="rounded-2xl border border-rose-200 bg-rose-50 p-3 text-sm font-bold text-rose-700 dark:border-rose-900/40 dark:bg-rose-950/20 dark:text-rose-300">PDF-export mislukt: {pdfError}</div>}
        {initialReportLoading && <div className="rounded-2xl border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800 dark:border-blue-900/40 dark:bg-blue-950/20 dark:text-blue-300"><div className="flex items-start gap-2"><Loader2 className="mt-0.5 animate-spin" size={16} /><div><p className="font-black">{tr("Rapportgegevens worden geladen.")}</p><p className="mt-0.5 text-xs font-semibold opacity-80">{tr("De rapporthub blijft bruikbaar; acties en exports worden actief zodra de gegevens beschikbaar zijn.")}</p></div></div></div>}
        {typedQuery.isError && <div className="rounded-2xl border border-amber-200 bg-amber-50 p-3 text-sm font-bold text-amber-800 dark:border-amber-900/40 dark:bg-amber-950/20 dark:text-amber-300">{tr("De specifieke rapportgegevens konden niet worden geladen. Controleer de gekozen filters of probeer het opnieuw.")}</div>}
        {fallbackInUse && <div className="rounded-2xl border border-blue-200 bg-blue-50 p-3 text-sm font-bold text-blue-800 dark:border-blue-900/40 dark:bg-blue-950/20 dark:text-blue-300">{tr("Dit scherm gebruikt tijdelijk algemene contextgegevens. Exports vermelden dit automatisch.")}</div>}
        {typedWarnings.length > 0 && <div className="rounded-2xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 dark:border-amber-900/40 dark:bg-amber-950/20 dark:text-amber-300"><p className="font-black">{tr("Backend-waarschuwingen")}</p><ul className="mt-1 list-disc pl-5">{typedWarnings.slice(0, 4).map((warning: string, idx: number) => <li key={`report-warning-${idx}`}>{warning}</li>)}</ul></div>}

        <div className="spoor-report-workspace">
          <aside className="spoor-report-rail space-y-3" aria-label={tr('Rapportconfiguratie')}>
            <div className="spoor-report-types grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-1">{reportCards.map((card) => { const Icon = card.icon; return <button type="button" key={card.type} onClick={() => setReportType(card.type)} className={cn('text-left rounded-xl p-2.5 border transition-colors', reportType === card.type ? 'bg-white dark:bg-slate-900 border-blue-300 dark:border-blue-800 shadow-sm' : 'bg-white/70 dark:bg-slate-900/70 border-slate-100 dark:border-slate-800 shadow-sm')}><div className={cn('mb-2 flex h-7 w-7 items-center justify-center rounded-lg', card.tone)}><Icon size={15} /></div><h3 className="truncate text-sm font-black text-slate-900 dark:text-white">{card.title}</h3><p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-slate-500">{card.description}</p></button>; })}</div>

        <Card className="spoor-surface">
          <CardHeader className="px-4 py-3 border-b border-slate-100 dark:border-slate-800">
            <CardTitle className="text-base font-bold flex items-center gap-2"><SlidersHorizontal className="text-blue-500" size={18} />{tr("Rapportparameters")}</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 xl:grid-cols-1">
            <div><label htmlFor="report-start-date" className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{tr("Begindatum")}</label><Input id="report-start-date" type="date" value={fromDate} onChange={(e) => setFromDate(e.target.value)} /></div>
            <div><label htmlFor="report-end-date" className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{tr("Einddatum")}</label><Input id="report-end-date" type="date" value={toDate} onChange={(e) => setToDate(e.target.value)} /></div>
            {reportType === 'station' && <div className="sm:col-span-2 xl:col-span-1"><label htmlFor="report-station" className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{tr("Station")}</label><Input id="report-station" value={station} onChange={(e) => setStation(e.target.value)} /></div>}
            {reportType === 'route' && <>
              <div><label htmlFor="report-origin" className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{tr("Vertrekstation")}</label><Input id="report-origin" value={origin} onChange={(e) => setOrigin(e.target.value)} /></div>
              <div><label htmlFor="report-destination" className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{tr("Aankomststation")}</label><Input id="report-destination" value={destination} onChange={(e) => setDestination(e.target.value)} /></div>
            </>}
            <div><label htmlFor="report-train-type" className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{tr("Treintype")}</label><Select value={trainType} onValueChange={setTrainType}><SelectTrigger id="report-train-type"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="all">Alle types</SelectItem><SelectItem value="IC">IC</SelectItem><SelectItem value="S">S</SelectItem><SelectItem value="L">L</SelectItem><SelectItem value="P">P</SelectItem><SelectItem value="INT">{tr("Internationaal")}</SelectItem></SelectContent></Select></div>
            <div><label htmlFor="report-top-n" className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{tr("Aantal resultaten")}</label><Input id="report-top-n" type="number" min="3" max="100" value={topN} onChange={(e) => setTopN(e.target.value)} /></div>
            {supportsMinDelay && <div><label htmlFor="report-min-delay" className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{tr("Min. vertraging")}</label><Input id="report-min-delay" type="number" min="0" value={minDelay} onChange={(e) => setMinDelay(e.target.value)} /></div>}
            {supportsInternationalFilter && <div><label htmlFor="report-international" className="mb-1 block text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{tr("Internationaal")}</label><Select value={includeInternational} onValueChange={setIncludeInternational}><SelectTrigger id="report-international"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="yes">{tr("Meenemen")}</SelectItem><SelectItem value="only">{tr("Alleen INT")}</SelectItem><SelectItem value="no">Uitsluiten</SelectItem></SelectContent></Select></div>}
          </CardContent>
        </Card>
          </aside>

          <section className="spoor-report-preview min-w-0 space-y-4" aria-label={tr('Rapportvoorbeeld')}>
        <details className="spoor-surface spoor-technical-details">
          <summary>
            <span>{tr('Technische broninformatie')}</span>
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-300">{tr('Voor diagnose en datadekking')}</span>
          </summary>
          <div className="grid grid-cols-2 gap-2 border-t border-slate-100 p-3 dark:border-slate-800 md:grid-cols-6">
            {[
              [tr('Bron'), dataStatus.source],
              ['Typed', dataStatus.typed],
              ['Legacy', dataStatus.legacy],
              ['Analytics', dataStatus.analytics],
              ['Live', dataStatus.live],
              ['Contract', capabilitiesQuery.isError ? 'fout' : capabilitiesQuery.data ? 'ok' : 'laden'],
            ].map(([label, value]) => (
              <div key={label} className="rounded-xl border border-slate-100 bg-white p-2.5 dark:border-slate-800 dark:bg-slate-900">
                <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{label}</p>
                <p className="mt-1 truncate text-sm font-black text-slate-800 dark:text-slate-100">{value}</p>
              </div>
            ))}
          </div>
        </details>

        <div id="report-print-area" className="space-y-4">
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">{[
            { label: tr('Punctualiteit'), value: `${summary.punctuality ?? '—'}%`, icon: TrendingUp, color: 'text-emerald-500' },
            { label: tr('Gem. vertraging'), value: `${summary.avgDelay ?? '—'}m`, icon: Clock, color: 'text-amber-500' },
            { label: tr('Historische ritten'), value: summary.totalTrips.toLocaleString('nl-BE'), icon: CalendarDays, color: 'text-blue-500' },
            { label: tr('Geannuleerd'), value: String(summary.canceledCount), icon: AlertTriangle, color: 'text-rose-500' },
          ].map(item => <Card key={item.label} className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900"><CardContent className="p-2.5"><div className="mb-1 flex items-center gap-2"><item.icon className={item.color} size={15} /><p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{item.label}</p></div><p className="truncate text-lg font-black text-slate-900 dark:text-white">{item.value}</p></CardContent></Card>)}</div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5"><Card className="lg:col-span-8 spoor-surface"><CardHeader className="px-4 py-3 border-b border-slate-100 dark:border-slate-800"><CardTitle className="text-base font-bold flex items-center gap-2"><FileText className="text-blue-500" size={18} /> {title}</CardTitle><p className="text-xs text-slate-400">{subtitle}</p></CardHeader><CardContent className="p-4 space-y-4">{kpis.length > 0 && <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 md:grid-cols-4">{kpis.slice(0, 8).map((k: UnsafeBackendPayload, idx: number) => <div key={stableRowKey(k, idx, 'kpi')} className="rounded-xl bg-slate-50 dark:bg-slate-800 p-3"><p className="text-[10px] uppercase tracking-widest font-bold text-slate-400">{k.label || k.name}</p><p className="text-lg font-black mt-1">{k.value ?? k.val ?? '—'}</p></div>)}</div>}
            {(coverageScore || delayBuckets) && <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
              {coverageScore && <div className="rounded-xl border border-slate-100 bg-white p-3 dark:border-slate-800 dark:bg-slate-900"><p className="text-[10px] font-black uppercase tracking-widest text-slate-400">Dekking</p><p className="mt-1 text-lg font-black text-slate-900 dark:text-white">{coverageScore.score ?? '—'}%</p><p className="text-xs text-slate-500">{coverageScore.label || 'kwaliteit onbekend'}</p></div>}
              {delayBuckets && <div className="rounded-xl border border-slate-100 bg-white p-3 dark:border-slate-800 dark:bg-slate-900"><p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Op tijd")}</p><p className="mt-1 text-lg font-black text-emerald-600">{delayBuckets.on_time ?? 0}</p><p className="text-xs text-slate-500">{delayBuckets.total ?? 0} records in buckets</p></div>}
              {delayBuckets && <div className="rounded-xl border border-slate-100 bg-white p-3 dark:border-slate-800 dark:bg-slate-900"><p className="text-[10px] font-black uppercase tracking-widest text-slate-400">15+ min</p><p className="mt-1 text-lg font-black text-rose-600">{delayBuckets.major ?? 0}</p><p className="text-xs text-slate-500">{tr("zware vertragingen")}</p></div>}
            </div>}
            <div className="rounded-xl bg-blue-50/60 dark:bg-blue-900/10 border border-blue-100 dark:border-blue-900/30 p-4"><p className="text-[10px] font-bold uppercase tracking-widest text-blue-600 dark:text-blue-400 mb-2">{reportTone.primary} · inzichten</p><ul className="space-y-1.5 text-sm text-slate-700 dark:text-slate-300">{insights.length ? insights.map((i: string, idx: number) => <li key={`insight-${String(i).slice(0, 32)}-${idx}`} className="flex gap-2"><span className="font-black text-blue-500">{idx + 1}.</span><span>{i}</span></li>) : <li>{tr("Geen aanvullende inzichten beschikbaar voor deze selectie.")}</li>}</ul></div>
            {recommendations.length > 0 && <div className="rounded-xl border border-amber-100 bg-amber-50/70 p-4 dark:border-amber-900/40 dark:bg-amber-900/10"><p className="mb-2 flex items-center gap-2 text-[10px] font-bold uppercase tracking-widest text-amber-700 dark:text-amber-300"><Sparkles size={13} /> Backend-aanbevelingen</p><ul className="space-y-2 text-sm text-slate-700 dark:text-slate-300">{recommendations.slice(0, 3).map((r: UnsafeBackendPayload, idx: number) => <li key={stableRowKey(r, idx, 'recommendation')}><span className="font-black">{r.title || `Aanbeveling ${idx + 1}`}</span><span className="block text-xs text-slate-500 dark:text-slate-400">{r.message || r.description || ''}</span></li>)}</ul></div>}
            <div><div className="mb-2"><p className="text-[10px] font-black uppercase tracking-widest text-slate-400">Evolutie · {trendMetricLabel}</p></div><div className="h-[260px] w-full">{hasMonthlySignal ? <ResponsiveContainer width="100%" height="100%"><AreaChart data={monthly}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#f1f5f9" /><XAxis dataKey="label" tick={{ fontSize: 11, fill: '#94a3b8' }} /><YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} /><Tooltip contentStyle={{ borderRadius: '14px', border: 'none' }} /><Area type="monotone" dataKey={trendMetric} stroke="#3b82f6" fill="#3b82f6" fillOpacity={0.15} /></AreaChart></ResponsiveContainer> : <EmptyChart title={tr("Nog geen trendgrafiek")} description={tr("Er is wel rapportdata, maar deze selectie bevat nog onvoldoende trendpunten om een betrouwbare grafiek te tekenen.")} />}</div></div></CardContent></Card><div className="lg:col-span-4 space-y-5"><Card className="spoor-surface"><CardHeader className="px-4 py-3 border-b border-slate-100 dark:border-slate-800"><CardTitle className="text-base font-bold flex items-center gap-2"><Clock className="text-amber-500" size={18} /> {reportTone.secondary}</CardTitle></CardHeader><CardContent className="p-4"><div className="h-[220px]">{hasWeekdaySignal ? <ResponsiveContainer width="100%" height="100%"><BarChart data={weekdays} layout="vertical"><CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#f1f5f9" /><XAxis type="number" hide /><YAxis dataKey="label" type="category" tick={{ fontSize: 12, fill: '#64748b', fontWeight: 700 }} width={78} /><Tooltip contentStyle={{ borderRadius: '12px', border: 'none' }} /><Bar dataKey="delay" fill="#f59e0b" radius={[0, 4, 4, 0]} barSize={18} /></BarChart></ResponsiveContainer> : <EmptyChart title={tr("Geen verdeling beschikbaar")} description={tr("De geselecteerde periode bevat geen bruikbare vertraging per dag of uur.")} />}</div></CardContent></Card><Card className="spoor-surface"><CardHeader className="px-4 py-3 border-b border-slate-100 dark:border-slate-800"><CardTitle className="text-base font-bold flex items-center gap-2"><TrainFront className="text-cyan-500" size={18} /> {reportType === 'materieel' ? 'Typeverdeling' : reportType === 'vertraging' ? tr('Live vertragingen') : tr('Live treintypes')}</CardTitle></CardHeader><CardContent className="p-4"><div className="h-[200px]">{hasByTypeSignal ? <ResponsiveContainer width="100%" height="100%"><PieChart><Pie data={byType} dataKey="value" nameKey="name" innerRadius={48} outerRadius={78} paddingAngle={4}>{byType.map((row, idx) => <Cell key={stableRowKey(row, idx, 'type-cell')} fill={COLORS[idx % COLORS.length]} />)}</Pie><Tooltip /></PieChart></ResponsiveContainer> : <EmptyChart title={tr("Geen typeverdeling")} description={tr("Er zijn nog geen live treintypes of typed rapportregels voor deze selectie.")} />}</div></CardContent></Card></div></div>

          <Card className="spoor-surface"><CardHeader className="px-4 py-3 border-b border-slate-100 dark:border-slate-800"><div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between"><CardTitle className="text-base font-bold flex items-center gap-2"><Route className="text-blue-500" size={18} /> {reportTone.table}</CardTitle><p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tableRows.length} items · top {safeTopN}</p></div></CardHeader><CardContent className="p-0"><div className="space-y-2 p-3 md:hidden">{tableRows.slice(0, safeTopN).map((r: UnsafeBackendPayload, idx: number) => <div key={stableRowKey(r, idx, 'table-card')} className="rounded-xl border border-slate-100 bg-white p-3 shadow-sm dark:border-slate-800 dark:bg-slate-900"><p className="text-sm font-black text-slate-900 dark:text-white">{r.label || r.name || '—'}</p><div className="mt-3 grid grid-cols-1 gap-2 text-xs sm:grid-cols-3"><div className="rounded-lg bg-slate-50 px-2 py-1.5 dark:bg-slate-800"><p className="font-black uppercase text-slate-400">{tr("Ritten")}</p><p className="font-bold">{r.trips ?? '—'}</p></div><div className="rounded-lg bg-slate-50 px-2 py-1.5 dark:bg-slate-800"><p className="font-black uppercase text-slate-400">{tr("Op tijd")}</p><p className="font-bold">{r.punctuality ?? '—'}%</p></div><div className="rounded-lg bg-slate-50 px-2 py-1.5 dark:bg-slate-800"><p className="font-black uppercase text-slate-400">{tr("Vertraging")}</p><p className="font-bold">{r.delay ?? '—'} min</p></div></div></div>)}</div><div className="hidden overflow-x-auto md:block"><table className="w-full text-sm"><thead className="bg-slate-50 dark:bg-slate-800/60"><tr>{['Item',tr('Ritten'),tr('Punctualiteit'),tr('Vertraging')].map(h => <th key={h} className="px-4 py-2.5 text-left text-[10px] font-black uppercase tracking-widest text-slate-400">{h}</th>)}</tr></thead><tbody>{tableRows.slice(0, safeTopN).map((r: UnsafeBackendPayload, idx: number) => <tr key={stableRowKey(r, idx, 'table-row')} className="border-b border-slate-100 dark:border-slate-800"><td className="px-4 py-2.5 font-bold">{r.label || r.name || '—'}</td><td className="px-4 py-2.5">{r.trips ?? '—'}</td><td className="px-4 py-2.5">{r.punctuality ?? '—'}%</td><td className="px-4 py-2.5">{r.delay ?? '—'} min</td></tr>)}</tbody></table></div></CardContent></Card>
        </div>

        <Card className="spoor-surface"><CardHeader className="px-4 py-3 border-b border-slate-100 dark:border-slate-800 flex flex-row items-center justify-between"><CardTitle className="text-base font-bold flex items-center gap-2"><BrainCircuit className="text-purple-500" size={18} />{tr("AI-rapportconcept")}</CardTitle><Button variant="default" className="h-9 rounded-xl" onClick={() => aiMutation.mutate()} disabled={aiMutation.isPending || !reportSelectionValid || !hasReportData}>{aiMutation.isPending ? 'Ollama genereert...' : 'Genereer met Ollama'}</Button></CardHeader><CardContent className="p-4 grid grid-cols-1 lg:grid-cols-2 gap-4"><div><p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">AI-prompt</p><Textarea value={aiPrompt} onChange={(e) => setAiPrompt(e.target.value)} className="min-h-[140px] rounded-xl" placeholder={tr("Beschrijf welk rapport of welke analyse je wil...")} /><p className="mt-2 text-xs text-slate-500">Het rapportconcept wordt privé op de gekoppelde Ollama-server gegenereerd. Een mislukte providerverbinding wordt expliciet gemeld; er wordt nooit een nepconcept getoond.</p>{aiError && <p className="mt-2 rounded-xl border border-rose-200 bg-rose-50 p-2 text-xs font-bold text-rose-700 dark:border-rose-900/40 dark:bg-rose-950/20 dark:text-rose-300">{aiError}</p>}</div><div><p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">AI-output</p><pre className="min-h-[140px] whitespace-pre-wrap rounded-xl bg-slate-50 dark:bg-slate-800 p-3 text-xs text-slate-600 dark:text-slate-300 overflow-auto">{aiOutput || tr('Nog geen AI-rapport gegenereerd. Klik op “Genereer met AI” om een echt AI-concept te maken op basis van deze geselecteerde rapportdata.')}</pre></div></CardContent></Card>
          </section>
        </div>
      </div>
    </div>
  );
};

export default Reports;
