"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { loadLeaflet } from '@/lib/load-leaflet';
import { useNetworkMap, useStations, useDisturbances, useVehicleRoute } from '@/api/hooks';
import { useRealtimeTrains } from '@/hooks/useRealtime';
import { useTranslation } from '@/context/LanguageContext';
import { Loader2, ZoomIn, ZoomOut, AlertTriangle, Crosshair, Layers } from 'lucide-react';
import TrainDetailSheet from './TrainDetailSheet';
import StationDetailSheet from './StationDetailSheet';
import { cn } from '@/lib/utils';
import { LIVE_TRAIN_STALE_AFTER_MS, liveFeedDiagnostics, normalizeLiveTrainRuntime, unwrapLiveTrainPayload } from '@/lib/normalize';
import { railDelayMinutes, railStatusView } from '@/lib/rail-status';
import { buildLiveMapCountLabel, liveTrainHeadline, shouldShowLiveTrainLabel } from '@/lib/live-map-labels';
import { useSelectionStore } from '@/stores/selectionStore';
import { OperationalStatus } from '@/components/ui/OperationalStatus';
import { tr } from "@/lib/phrases";
import { useIsMobile } from '@/hooks/use-mobile';
import { resolveMapConfig } from '@/lib/map-config';
import { clearMarkers, liveMapSnapshotIntervalMs, syncMarkers, type MarkerCache, type MarkerSpec } from './liveMapMarkers';
import { selectTrainsInView, type InViewSort, type InViewTrain, type ViewBounds } from './trainsInView';

const MAP_CONFIG = resolveMapConfig(import.meta.env);
const MAP_TILE_URL = MAP_CONFIG.tileUrl;
const MAP_ATTRIBUTION_TEXT = escapeMapHtml(MAP_CONFIG.attributionText);
const MAP_ATTRIBUTION_URL = escapeMapHtml(MAP_CONFIG.attributionUrl);
const MAP_TILE_OPTIONS = {
  maxZoom: 19,
  attribution: `&copy; <a href="${MAP_ATTRIBUTION_URL}" target="_blank" rel="noopener noreferrer">${MAP_ATTRIBUTION_TEXT}</a>`,
};

interface LiveMapProps {
  fullPage?: boolean;
  showDisruptions?: boolean;
  selectedDisruptionId?: string | null;
  showTrains?: boolean;
  onDisruptionSelect?: (id: string) => void;
  snapshotDataOverride?: UnsafeBackendPayload;
  disableRealtime?: boolean;
  replayLabel?: string;
}

type TrainMarkerItem =
  | { kind: 'train'; train: UnsafeBackendPayload }
  | { kind: 'cluster'; id: string; lat: number; lon: number; count: number; delayed: number; severe: number; trains: UnsafeBackendPayload[] };

function num(v: unknown): number | null {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v.trim() !== '' && !isNaN(Number(v))) return Number(v);
  return null;
}
function isBelgianMapCoordinate(lat: number | null, lon: number | null): lat is number {
  return lat !== null && lon !== null && lat >= 49.0 && lat <= 52.3 && lon >= 2.0 && lon <= 6.8;
}

function normalizeBelgianCoordinatePair(value: unknown): [number, number] | null {
  if (!Array.isArray(value) || value.length < 2) return null;
  const first = num(value[0]);
  const second = num(value[1]);
  if (first === null || second === null) return null;

  // Station feeds are not always consistent: some expose [lat, lon],
  // others expose GeoJSON-like [lon, lat]. Prefer the pair that falls
  // inside Belgium so map fitting never jumps to France/Scandinavia.
  if (isBelgianMapCoordinate(first, second)) return [first, second];
  if (isBelgianMapCoordinate(second, first)) return [second, first];
  return null;
}

function normalizeExplicitCoordinate(latValue: unknown, lonValue: unknown): [number, number] | null {
  const lat = num(latValue);
  const lon = num(lonValue);
  if (lat === null || lon === null) return null;
  if (isBelgianMapCoordinate(lat, lon)) return [lat, lon];
  if (isBelgianMapCoordinate(lon, lat)) return [lon, lat];
  return null;
}


function labelValue(...values: unknown[]): string {
  for (const value of values) {
    const text = String(value ?? '').trim();
    if (!text) continue;
    if (/^(bestemming|vertrek|station|onbekend|unknown|—|-|null|undefined|bestemming onbekend|vertrek onbekend)$/i.test(text)) continue;
    return text;
  }
  return '';
}

/** Halo rond een marker: de tokenkleur met `percent`% dekking. */
function mapRing(token: string, percent: number): string {
  return `color-mix(in srgb, var(${token}) ${percent}%, transparent)`;
}

function escapeMapHtml(value: unknown): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function trainDisplayLabel(train: UnsafeBackendPayload): { title: string; destination: string; origin: string } {
  const title = labelValue(train.shortname, train.trainNum, train.train_number, train.id) || tr('Trein');
  const destination = labelValue(
    train.destination,
    train.to,
    train.direction,
    train.next_stop,
    train.nextStop,
    Array.isArray(train.stops) ? train.stops[train.stops.length - 1]?.stationName || train.stops[train.stops.length - 1]?.name : ''
  );
  const origin = labelValue(train.origin, train.from, train.previous_stop, train.previousStop);
  return { title: String(title).replace('BE.NMBS.', ''), destination, origin };
}

function trainDelayMinutes(train: UnsafeBackendPayload): number {
  return railDelayMinutes(train);
}

function trainIsDelayed(train: UnsafeBackendPayload): boolean {
  const status = railStatusView(train);
  return status.delayed && !status.canceled;
}

function trainIsSevere(train: UnsafeBackendPayload): boolean {
  const status = railStatusView(train);
  return status.severe || Boolean(train.isSevere);
}

function liveMapRuntimeInput(raw: UnsafeBackendPayload): UnsafeBackendPayload {
  if (!raw || typeof raw !== 'object') return raw;
  return {
    ...raw,
    id: raw.id ?? raw.train_no,
    trainNum: raw.trainNum ?? raw.train_no ?? raw.id,
    type: raw.type ?? raw.category,
    from: raw.from ?? raw.origin,
    to: raw.to ?? raw.destination,
    direction: raw.direction ?? raw.destination,
    delay_seconds: raw.delay_seconds ?? raw.delay_sec ?? (raw.delay == null && raw.delay_min != null ? Number(raw.delay_min) * 60 : undefined),
    active: raw.active ?? true,
  };
}

const LiveMap: React.FC<LiveMapProps> = ({
  fullPage = false,
  showDisruptions = false,
  selectedDisruptionId = null,
  showTrains = true,
  onDisruptionSelect,
  snapshotDataOverride,
  disableRealtime = false,
  replayLabel,
}) => {
  const { t } = useTranslation();
  const isMobile = useIsMobile();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  
  // LiveMap pollt /api/map/live zelf (canonieke markerbron), dus de REST-
  // fallback van de realtime-hook zou hetzelfde endpoint dubbel ophalen.
  const { trains: realtimeTrains, status: wsStatus, lastUpdate: realtimeUpdatedAt } = useRealtimeTrains({
    enabled: !disableRealtime,
    pollFallback: false,
  });
  const {
    data: snapshotData,
    dataUpdatedAt: snapshotUpdatedAt,
    isError: mapError,
    isFetching: mapFetching,
  } = useNetworkMap(1000, {
    enabled: !snapshotDataOverride,
    intervalMs: liveMapSnapshotIntervalMs({ fullPage, websocketOpen: wsStatus === 'open' }),
  });
  const { data: stationsData } = useStations();
  const { data: distData } = useDisturbances();
  
  const initialMode = searchParams.get('mode');
  const routeRequested = searchParams.get('route') === '1';
  const [selectedTrain, setSelectedTrain] = useState<string | null>(() => initialMode === 'focus' ? null : searchParams.get('train'));
  const [focusedTrain, setFocusedTrain] = useState<string | null>(() => searchParams.get('train'));
  const [selectedStation, setSelectedStation] = useState<string | null>(() => searchParams.get('station'));
  const { selectEntity } = useSelectionStore();
  const [mapLoaded, setMapLoaded] = useState(false);
  const [mapInitializationError, setMapInitializationError] = useState(false);
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [delayOnly, setDelayOnly] = useState(false);
  const [followSelected, setFollowSelected] = useState(true);
  const [showIncidentLayer, setShowIncidentLayer] = useState(showDisruptions);
  const [layersOpen, setLayersOpen] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(9);
  const [viewBounds, setViewBounds] = useState<ViewBounds | null>(null);
  const [inViewSort, setInViewSort] = useState<InViewSort>('delay');
  
  const mapNodeRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<UnsafeBackendPayload>(null);
  const trainLayerRef = useRef<UnsafeBackendPayload>(null);
  const stationLayerRef = useRef<UnsafeBackendPayload>(null);
  const disruptionLayerRef = useRef<UnsafeBackendPayload>(null);
  const routeLayerRef = useRef<UnsafeBackendPayload>(null);
  const tileLayerRef = useRef<UnsafeBackendPayload>(null);
  const autoFitDoneRef = useRef(false);
  const focusAppliedRef = useRef<string | null>(null);
  const routeFitAppliedRef = useRef<string | null>(null);
  const lastFocusKeyRef = useRef<string>('');
  const markerCacheRef = useRef<MarkerCache>(new Map());

  const openTrainFromMap = useCallback((trainId: string) => {
    if (!trainId) return;
    setFollowSelected(true);
    setFocusedTrain(trainId);
    setSelectedTrain(trainId);
    const next = new URLSearchParams(searchParams);
    next.set('train', trainId);
    next.delete('mode');
    setSearchParams(next, { replace: true });
  }, [searchParams, setSearchParams]);

  // Markers blijven bestaan over renders heen; hun click-handler leest daarom
  // altijd de actuele callback via deze ref.
  const openTrainRef = useRef(openTrainFromMap);
  useEffect(() => {
    openTrainRef.current = openTrainFromMap;
  }, [openTrainFromMap]);

  const closeTrainFromMap = useCallback(() => {
    setSelectedTrain(null);
    setFocusedTrain(null);
    setFollowSelected(false);
    const next = new URLSearchParams(searchParams);
    next.delete('train');
    next.delete('mode');
    next.delete('route');
    setSearchParams(next, { replace: true });
  }, [searchParams, setSearchParams]);

  const resetMapFilters = useCallback(() => {
    setTypeFilter('all');
    setDelayOnly(false);
    setLayersOpen(false);
  }, []);

  const sourceSnapshotData = snapshotDataOverride ?? snapshotData;
  const sourceRealtimeTrains = useMemo(
    () => disableRealtime ? [] : realtimeTrains,
    [disableRealtime, realtimeTrains],
  );
  const routeTrainId = selectedTrain || focusedTrain || '';
  const shouldLoadRoute = Boolean(routeTrainId) && !disableRealtime;
  const { data: trainDetails } = useVehicleRoute(shouldLoadRoute ? routeTrainId : '');
  const feedReferenceMs = Number.isFinite(snapshotUpdatedAt)
    ? snapshotUpdatedAt
    : Number.isFinite(realtimeUpdatedAt)
      ? realtimeUpdatedAt
      : Date.now();
  const staleTrainThresholdMs = LIVE_TRAIN_STALE_AFTER_MS;
  const feedAgeSecondsThreshold = Math.max(1, Math.round(staleTrainThresholdMs / 1000));

  const trains = useMemo(() => {
    const canonicalKey = (t: UnsafeBackendPayload) => {
      const raw = String(t?.id || t?.trainNum || t?.train_number || '').replace('http://irail.be/vehicle/', '').replace('BE.NMBS.', '');
      const match = raw.match(/(\d{3,6})/);
      return match ? `BE.NMBS.${match[1]}` : raw.toUpperCase();
    };

    // One canonical marker source: /api/map/live. WebSocket data may update
    // existing markers, but must not double the map count with another feed.
    const map = new Map<string, UnsafeBackendPayload>();
    const trackedTrainIds = new Set([selectedTrain, focusedTrain].filter(Boolean) as string[]);
    normalizeLiveTrainRuntime(
      unwrapLiveTrainPayload(sourceSnapshotData).map(liveMapRuntimeInput),
      {
        maxAgeMs: staleTrainThresholdMs,
        referenceNow: Date.now(),
        fallbackTimestampMs: feedReferenceMs,
      },
    ).forEach((n: UnsafeBackendPayload) => {
      const key = canonicalKey(n);
      if (key && n.active !== false && n.lat > 48.0 && n.lat < 53.7 && n.lon > -0.8 && n.lon < 8.8) {
        map.set(key, { ...n, id: key });
      }
    });
    const reportedSnapshotCount = Number((sourceSnapshotData as UnsafeBackendPayload)?.count ?? (sourceSnapshotData as UnsafeBackendPayload)?.stats?.visible_count ?? map.size);
    const allowRealtimeInsert = map.size === 0 || reportedSnapshotCount === 0;
    normalizeLiveTrainRuntime(
      unwrapLiveTrainPayload(sourceRealtimeTrains).map(liveMapRuntimeInput),
      {
        maxAgeMs: staleTrainThresholdMs,
        referenceNow: Date.now(),
        fallbackTimestampMs: feedReferenceMs,
      },
    ).forEach((n: UnsafeBackendPayload) => {
      const key = canonicalKey(n);
      const existing = map.get(key);
      if (!key || n.lat <= 48.0 || n.lat >= 53.7 || n.lon <= -0.8 || n.lon >= 8.8) return;
      const isTrackedTrain = trackedTrainIds.has(key);
      if (isTrackedTrain || existing || allowRealtimeInsert) {
        const shouldApplyForTracked = !isTrackedTrain || !n.isStaleByAge || !existing || existing.isStaleByAge;
        if (shouldApplyForTracked) {
          map.set(key, { ...(existing || {}), ...n, id: key });
        }
      }
    });

    const allTrains = Array.from(map.values());
    const hasFresh = allTrains.some((train: UnsafeBackendPayload) => !train.isStaleByAge);
    const withFreshness = hasFresh
      ? allTrains.filter((train: UnsafeBackendPayload) => !train.isStaleByAge)
      : allTrains;

    return withFreshness.filter((train: UnsafeBackendPayload) => {
      if (typeFilter !== 'all' && String(train.type || '').toUpperCase() !== typeFilter) return false;
      if (delayOnly && !train.canceled && trainDelayMinutes(train) <= 0) return false;
      return true;
    });
  }, [sourceSnapshotData, sourceRealtimeTrains, typeFilter, delayOnly, feedReferenceMs, staleTrainThresholdMs, selectedTrain, focusedTrain]);



  useEffect(() => {
    const trainParam = searchParams.get('train');
    const stationParam = searchParams.get('station');
    const routeParam = searchParams.get('route') === '1';
    const focusKey = `${trainParam || ''}:${routeParam ? 'route' : 'plain'}`;
    if (focusKey !== lastFocusKeyRef.current) {
      focusAppliedRef.current = null;
      routeFitAppliedRef.current = null;
      lastFocusKeyRef.current = focusKey;
    }
    if (trainParam) {
      const focusOnly = searchParams.get('mode') === 'focus';
      setFocusedTrain(trainParam);
      setSelectedTrain(focusOnly ? null : trainParam);
      selectEntity('train', trainParam);
      if (!focusAppliedRef.current) setFollowSelected(true);
    } else {
      setFocusedTrain(null);
      focusAppliedRef.current = null;
      routeFitAppliedRef.current = null;
    }
    if (stationParam) {
      setSelectedStation(stationParam);
      selectEntity('station', stationParam);
    } else {
      setSelectedStation(null);
    }
  }, [searchParams, selectEntity]);

  const feedDiagnostics = useMemo(() => liveFeedDiagnostics(sourceSnapshotData, trains.length), [sourceSnapshotData, trains.length]);
  const feedMeta = ((sourceSnapshotData as UnsafeBackendPayload)?.meta || {}) as UnsafeBackendPayload;
  const feedStats = ((sourceSnapshotData as UnsafeBackendPayload)?.stats || {}) as UnsafeBackendPayload;
  const feedSource = String(feedMeta.source || feedStats.source || 'runtime_registry');
  const feedUpstreamStatus = String(feedMeta.upstream_status || feedStats.upstream_status || 'ok');
  const feedDataStatus = String(feedMeta.data_status || feedStats.data_status || (trains.length ? 'live' : 'empty'));
  const feedIsStale = Boolean(feedMeta.stale || feedStats.stale || feedSource.includes('stale') || feedDataStatus.includes('stale'));
  const feedIsUpstreamUnavailable = ['unavailable', 'error', 'degraded'].includes(feedUpstreamStatus);
  const activeRecordsWithoutMapPositions = showTrains && trains.length === 0 && feedDiagnostics.activeTrainCount > 0;
  const waitingForSnapshot = !sourceSnapshotData && !mapError && trains.length === 0;
  const quietLiveWindow = !waitingForSnapshot && !feedIsStale && showTrains && trains.length === 0 && feedDiagnostics.activeTrainCount === 0 && !feedIsUpstreamUnavailable && !mapError;
  const mapCountLabel = buildLiveMapCountLabel({
    showTrains,
    visibleTrainCount: trains.length,
    activeTrainCount: feedDiagnostics.activeTrainCount,
    positionBacklogCount: feedDiagnostics.positionBacklogCount,
    positionBacklogLabel: feedDiagnostics.positionBacklogLabel,
  });

  const freshness = useMemo(() => {
    if (disableRealtime) {
      return { label: replayLabel || 'replay', stale: false };
    }
    // Meest recente bron: zonder WebSocket bevriest realtimeUpdatedAt, terwijl
    // de REST-snapshot gewoon ververst.
    const updatedAt = Math.max(realtimeUpdatedAt || 0, snapshotUpdatedAt || 0) || null;
    const ageSeconds = updatedAt ? Math.max(0, Math.round((Date.now() - updatedAt) / 1000)) : null;
    const stale = !feedDiagnostics.hasPositionBacklog && (feedIsStale || ageSeconds == null || ageSeconds > feedAgeSecondsThreshold || mapError);
    const label = mapError
      ? 'offline'
      : feedIsUpstreamUnavailable
        ? 'bronprobleem'
        : feedIsStale
          ? 'snapshot'
        : activeRecordsWithoutMapPositions
        ? tr('geen positie')
      : quietLiveWindow
        ? 'rustig'
      : wsStatus === 'open'
        ? 'live'
        : mapFetching
          ? 'sync'
          : stale
            ? 'stale'
            : `${ageSeconds}s`;

    return { label, stale };
  }, [activeRecordsWithoutMapPositions, disableRealtime, feedAgeSecondsThreshold, feedDiagnostics.hasPositionBacklog, feedIsStale, feedIsUpstreamUnavailable, mapError, mapFetching, quietLiveWindow, realtimeUpdatedAt, replayLabel, snapshotUpdatedAt, wsStatus]);

  const statusPill = useMemo(() => {
    if (disableRealtime) return { label: replayLabel || 'Replay', indicator: 'bg-primary' };
    if (waitingForSnapshot) return { label: tr('Laden...'), indicator: 'bg-diagnostic' };
    if (mapError) return { label: 'Offline', indicator: 'bg-danger' };
    if (feedIsUpstreamUnavailable) return { label: 'Bronprobleem', indicator: 'bg-warning' };
    if (activeRecordsWithoutMapPositions) return { label: tr('Geen positie'), indicator: 'bg-warning' };
    if (quietLiveWindow) return { label: tr('Rustig'), indicator: 'bg-diagnostic' };
    if (feedIsStale || freshness.stale) return { label: 'Snapshot', indicator: 'bg-stale' };
    if (wsStatus === 'open') return { label: 'Live', indicator: 'bg-success motion-safe:animate-pulse' };
    return { label: 'Polling', indicator: 'bg-diagnostic' };
  }, [activeRecordsWithoutMapPositions, disableRealtime, feedIsStale, feedIsUpstreamUnavailable, freshness.stale, mapError, quietLiveWindow, replayLabel, waitingForSnapshot, wsStatus]);

  const mapStats = useMemo(() => {
    const delayed = trains.filter(trainIsDelayed).length;
    const severe = trains.filter(trainIsSevere).length;
    const types = trains.reduce((acc: Record<string, number>, t: UnsafeBackendPayload) => {
      const key = String(t.type || 'UNK').toUpperCase();
      acc[key] = (acc[key] || 0) + 1;
      return acc;
    }, {});
    const dominantType = Object.entries(types).sort((a, b) => Number(b[1]) - Number(a[1]))[0]?.[0] || '—';
    return { delayed, severe, dominantType };
  }, [trains]);

  const activeMapFilterCount = [typeFilter !== 'all', delayOnly].filter(Boolean).length;

  const selectedTrainContext = useMemo(() => {
    if (!selectedTrain) return null;
    return trains.find((train: UnsafeBackendPayload) => String(train.id || train.trainNum || train.shortname || '') === selectedTrain)
      || trains.find((train: UnsafeBackendPayload) => String(train.id || '').includes(selectedTrain) || selectedTrain.includes(String(train.id || '')))
      || null;
  }, [selectedTrain, trains]);

  const markerItems = useMemo<TrainMarkerItem[]>(() => {
    if (zoomLevel >= 10 || trains.length < 80) {
      return trains.map((train: UnsafeBackendPayload) => ({ kind: 'train', train }));
    }

    const cellSize = zoomLevel <= 7 ? 0.58 : zoomLevel <= 8 ? 0.34 : 0.2;
    const selected: TrainMarkerItem[] = [];
    const grouped = new Map<string, UnsafeBackendPayload[]>();

    trains.forEach((train: UnsafeBackendPayload) => {
      if (selectedTrain === train.id) {
        selected.push({ kind: 'train', train });
        return;
      }
      const key = `${Math.floor(Number(train.lat) / cellSize)}:${Math.floor(Number(train.lon) / cellSize)}`;
      const bucket = grouped.get(key) || [];
      bucket.push(train);
      grouped.set(key, bucket);
    });

    const clustered = Array.from(grouped.entries()).flatMap(([id, bucket]): TrainMarkerItem[] => {
      if (bucket.length < 3) return bucket.map((train: UnsafeBackendPayload) => ({ kind: 'train', train }));

      const delayed = bucket.filter(trainIsDelayed).length;
      const severe = bucket.filter(trainIsSevere).length;
      const lat = bucket.reduce((sum: number, t: UnsafeBackendPayload) => sum + Number(t.lat), 0) / bucket.length;
      const lon = bucket.reduce((sum: number, t: UnsafeBackendPayload) => sum + Number(t.lon), 0) / bucket.length;

      return [{
        kind: 'cluster',
        id,
        lat,
        lon,
        count: bucket.length,
        delayed,
        severe,
        trains: bucket,
      }];
    });

    return [...selected, ...clustered];
  }, [trains, selectedTrain, zoomLevel]);

  const showFilterRail = showTrains && (layersOpen || (fullPage && !isMobile));

  // "Treinen in beeld": toegankelijk, sorteerbaar alternatief voor de markers.
  const trainsInView = useMemo(() => {
    if (!showFilterRail) return { items: [] as InViewTrain[], total: 0 };
    const rows: InViewTrain[] = trains.map((train: UnsafeBackendPayload) => {
      const label = trainDisplayLabel(train);
      const status = railStatusView(train);
      return {
        id: String(train.id),
        label: liveTrainHeadline(train.type || 'TREIN', label.title),
        destination: label.destination,
        delayMinutes: status.delayMinutes,
        severe: Boolean(status.canceled || status.severe),
        lat: Number(train.lat),
        lon: Number(train.lon),
      };
    });
    return selectTrainsInView(rows, viewBounds, inViewSort);
  }, [showFilterRail, trains, viewBounds, inViewSort]);

  const stationGeo = useMemo(() => {
    const data = stationsData as UnsafeBackendPayload;
    return data?.geo || data?.stations_geo || {};
  }, [stationsData]);

  const disruptionMarkers = useMemo(() => {
    const raw = (distData as UnsafeBackendPayload)?.disturbances || (distData as UnsafeBackendPayload)?.alerts || [];
    if (!Array.isArray(raw)) return [];
    return raw.map((d: UnsafeBackendPayload) => {
      const title = d.title || d.header || d.type || tr('Storing');
      const text = `${title} ${d.description || d.body || ''}`;
      const normalizedText = text.toLowerCase();
      const explicitSeverity = String(d.severity || d.impact || '').toLowerCase();
      const severity = explicitSeverity.includes('high') || explicitSeverity.includes('major') || explicitSeverity.includes('ernstig')
        || normalizedText.includes('afgeschaft') || normalizedText.includes('onderbroken') || normalizedText.includes('interruption')
        ? 'high'
        : explicitSeverity.includes('medium') || normalizedText.includes('vertraging') || normalizedText.includes('delay') || normalizedText.includes('beperkt')
          ? 'medium'
          : 'low';
      const explicitCoords = normalizeExplicitCoordinate(d.lat ?? d.latitude, d.lon ?? d.longitude);
      let lat = explicitCoords?.[0] ?? null;
      let lon = explicitCoords?.[1] ?? null;
      let matchedStation = d.station || d.affected_station || d.station_name || '';
      if ((lat === null || lon === null) && stationGeo) {
        const names = Object.keys(stationGeo);
        const match = names.find(name => text.toLowerCase().includes(name.toLowerCase()));
        const coords = match ? normalizeBelgianCoordinatePair(stationGeo[match]) : null;
        if (match && coords) {
          matchedStation = match;
          lat = coords[0];
          lon = coords[1];
        }
      }
      return { ...d, title, severity, lat, lon, matchedStation };
    }).filter((d: UnsafeBackendPayload) => isBelgianMapCoordinate(d.lat, d.lon));
  }, [distData, stationGeo]);

  useEffect(() => {
    let cancelled = false;
    let mapInstance: UnsafeBackendPayload = null;
    let syncZoomHandler: (() => void) | null = null;
    let syncBoundsHandler: (() => void) | null = null;
    const markerCache = markerCacheRef.current;
    const initMap = async () => {
      if (!mapNodeRef.current || mapRef.current) return;
      try {
        const L = await loadLeaflet();
        if (cancelled) return;

        const map = L.map(mapNodeRef.current, {
          zoomControl: false,
          attributionControl: true,
        }).setView([50.8503, 4.3517], 9);

        tileLayerRef.current = L.tileLayer(MAP_TILE_URL, MAP_TILE_OPTIONS).addTo(map);

        const syncZoom = () => setZoomLevel(map.getZoom());
        mapInstance = map;
        syncZoomHandler = syncZoom;
        syncZoom();
        map.on('zoomend', syncZoom);
        const syncBounds = () => {
          const b = map.getBounds();
          setViewBounds({ south: b.getSouth(), west: b.getWest(), north: b.getNorth(), east: b.getEast() });
        };
        syncBoundsHandler = syncBounds;
        syncBounds();
        map.on('moveend', syncBounds);

        stationLayerRef.current = L.layerGroup().addTo(map);
        disruptionLayerRef.current = L.layerGroup().addTo(map);
        routeLayerRef.current = L.layerGroup().addTo(map);
        trainLayerRef.current = L.layerGroup().addTo(map);
        
        mapRef.current = { map, L };
        setMapLoaded(true);
        window.setTimeout(() => map.invalidateSize(false), 80);
      } catch (error) {
        if (!cancelled) {
          console.error('Leaflet map initialization failed', error);
          setMapInitializationError(true);
        }
      }
    };
    initMap();
    return () => {
      cancelled = true;
      if (mapInstance && syncZoomHandler) mapInstance.off('zoomend', syncZoomHandler);
      if (mapInstance && syncBoundsHandler) mapInstance.off('moveend', syncBoundsHandler);
      if (mapInstance) mapInstance.remove();
      mapRef.current = null;
      markerCache.clear();
      trainLayerRef.current = null;
      stationLayerRef.current = null;
      disruptionLayerRef.current = null;
      routeLayerRef.current = null;
      tileLayerRef.current = null;
    };
  }, []);

  // Draw Disruptions
  useEffect(() => {
    const ctx = mapRef.current;
    if (!ctx || !disruptionLayerRef.current) return;
    const { L } = ctx;
    disruptionLayerRef.current.clearLayers();
    if (!showIncidentLayer) return;

    disruptionMarkers.forEach((d: UnsafeBackendPayload) => {
      const isSelected = selectedDisruptionId === d.id;
      const severity = String(d.severity || 'low').toLowerCase();
      const severe = severity === 'high';
      const moderate = severity === 'medium';
      const markerToken = severe ? '--map-severe' : moderate ? '--map-delayed' : '--map-info';
      const markerColor = `var(${markerToken})`;
      const hitSize = isSelected ? 38 : 32;
      const visualSize = isSelected ? 18 : severe ? 16 : moderate ? 14 : 12;
      const icon = L.divIcon({
        className: '',
        html: `<div style="width:${hitSize}px;height:${hitSize}px;border-radius:999px;display:flex;align-items:center;justify-content:center;cursor:pointer;">
          <div style="width:${visualSize}px;height:${visualSize}px;border-radius:${severe ? '4px' : '999px'};transform:${severe ? 'rotate(45deg)' : 'none'};background:${markerColor};box-shadow:0 6px 18px rgba(15,23,42,.20),0 0 0 ${isSelected ? 7 : 4}px ${mapRing(markerToken, isSelected ? 20 : 10)};animation:spoorMarkerPulse 2.4s ease-in-out infinite;"></div>
        </div>`,
        iconSize: [hitSize, hitSize],
        iconAnchor: [hitSize / 2, hitSize / 2],
      });
      const marker = L.marker([d.lat, d.lon], { icon }).bindTooltip(`${d.title}${d.matchedStation ? ` • ${d.matchedStation}` : ''}`, { permanent: isSelected });
      marker.on('click', (e: UnsafeBackendPayload) => {
        L.DomEvent.stopPropagation(e);
        onDisruptionSelect?.(String(d.id));
      });
      marker.addTo(disruptionLayerRef.current);
    });

    if (selectedDisruptionId) {
      const selected = disruptionMarkers.find((d: UnsafeBackendPayload) => d.id === selectedDisruptionId);
      if (selected) ctx.map.setView([selected.lat, selected.lon], Math.max(ctx.map.getZoom(), 11), { animate: true });
    }
  }, [disruptionMarkers, showIncidentLayer, selectedDisruptionId, onDisruptionSelect]);


  useEffect(() => {
    const ctx = mapRef.current;
    if (!ctx || !selectedStation || !stationGeo) return;
    const coords = stationGeo[selectedStation] || Object.entries(stationGeo).find(([name]) => name.toLowerCase() === selectedStation.toLowerCase())?.[1];
    const normalized = normalizeBelgianCoordinatePair(coords);
    if (normalized) {
      ctx.map.setView(normalized, Math.max(ctx.map.getZoom(), 12), { animate: true });
    }
  }, [selectedStation, stationGeo, mapLoaded]);

  // Draw Route Polyline
  useEffect(() => {
    const ctx = mapRef.current;
    if (!ctx || !routeLayerRef.current) return;
    const { L } = ctx;
    routeLayerRef.current.clearLayers();
    const targetTrain = focusedTrain || selectedTrain;
    const shouldShowRoute = Boolean(selectedTrain || focusedTrain);
    if (!shouldShowRoute) return;

    const routePayload = trainDetails as UnsafeBackendPayload;
    const td = routePayload?.data || routePayload?.result || routePayload;
    // Unified response: stops at top level; legacy: route.stops
    const stopsForRoute = td?.stops || td?.route?.stops || td?.live?.stops || [];
    if (stopsForRoute.length > 0) {
      const stops = stopsForRoute;
      const routeGeometry = (td?.route?.geometry || td?.route_geometry || td?.geometry) as UnsafeBackendPayload;
      const shapePoints = Array.isArray(routeGeometry?.coordinates)
        ? routeGeometry.coordinates
            .map((point: unknown) => normalizeBelgianCoordinatePair(point))
            .filter(Boolean) as [number, number][]
        : [];
      const points = stops
        .map((s: UnsafeBackendPayload) => {
          const stationInfo = s.stationinfo || s.station_info || {};
          return normalizeExplicitCoordinate(
            s.lat ?? s.latitude ?? s.locationY ?? stationInfo.locationY ?? stationInfo.latitude,
            s.lon ?? s.longitude ?? s.locationX ?? stationInfo.locationX ?? stationInfo.longitude,
          );
        })
        .filter(Boolean) as [number, number][];
      const completedStops = Math.max(0, Math.min(
        points.length,
        Number(td?.live?.left_count ?? stops.filter((stop: UnsafeBackendPayload) => stop.left || stop.left_station).length) || 0,
      ));

      if (points.length > 1) {
        if (shapePoints.length > 1) {
          L.polyline(shapePoints, {
            color: '#0f172a',
            weight: 9,
            opacity: 0.18,
            lineJoin: 'round'
          }).addTo(routeLayerRef.current);
          L.polyline(shapePoints, {
            color: '#2563eb',
            weight: 5,
            opacity: 0.92,
            lineJoin: 'round'
          }).addTo(routeLayerRef.current);
        } else {
          L.polyline(points, {
            color: '#0f172a',
            weight: 8,
            opacity: 0.16,
            lineJoin: 'round',
          }).addTo(routeLayerRef.current);
          L.polyline(points, {
            color: '#2563eb',
            weight: 4,
            opacity: 0.9,
            lineJoin: 'round',
          }).addTo(routeLayerRef.current);
        }
        if (completedStops > 1) {
          L.polyline(points.slice(0, completedStops), {
            color: '#10b981',
            weight: 5,
            opacity: 0.96,
            lineJoin: 'round',
          }).addTo(routeLayerRef.current);
        }
        points.forEach((point, index) => {
          const endpoint = index === 0 || index === points.length - 1;
          const completed = index < completedStops;
          const stop = stops[index] || {};
          const marker = L.circleMarker(point, {
            radius: endpoint ? 5.5 : 3.4,
            color: completed ? '#047857' : endpoint ? '#1d4ed8' : '#2563eb',
            weight: endpoint ? 2 : 1,
            fillColor: completed ? '#10b981' : endpoint ? '#ffffff' : '#2563eb',
            fillOpacity: endpoint ? 1 : 0.78,
            opacity: 0.9,
          }).addTo(routeLayerRef.current);
          const stopLabel = labelValue(stop.station, stop.station_name, stop.name, stop.standard_name);
          if (stopLabel) marker.bindTooltip(`${index + 1}. ${stopLabel}`);
        });
        const fitKey = `${targetTrain || 'route'}:${points.length}:detail`;
        if (targetTrain && routeFitAppliedRef.current !== fitKey) {
          ctx.map.fitBounds(points, {
            paddingTopLeft: [56, 96],
            paddingBottomRight: selectedTrain ? [420, 120] : [72, 120],
            maxZoom: 12,
            animate: true,
          });
          routeFitAppliedRef.current = fitKey;
          focusAppliedRef.current = targetTrain;
        }
      }
    }
  }, [trainDetails, selectedTrain, focusedTrain, mapLoaded]);

  // Update Markers: diffen i.p.v. clearLayers() + alles herbouwen (zie liveMapMarkers.ts).
  useEffect(() => {
    const ctx = mapRef.current;
    if (!ctx || !trainLayerRef.current) return;
    const { L } = ctx;
    if (!showTrains) {
      clearMarkers(trainLayerRef.current, markerCacheRef.current);
      return;
    }

    const specs: MarkerSpec[] = markerItems.map((item): MarkerSpec => {
      if (item.kind === 'cluster') {
        const token = item.severe > 0 ? '--map-severe' : item.delayed > 0 ? '--map-delayed' : '--map-info';
        const color = `var(${token})`;
        const ring = mapRing(token, 16);
        const size = Math.max(42, Math.min(64, 34 + item.count * 0.42));
        return {
          key: `cluster:${item.id}`,
          kind: 'cluster',
          id: item.id,
          lat: item.lat,
          lon: item.lon,
          iconHtml: `<div class="spoor-map-cluster" style="--cluster-color:${color};--cluster-ring:${ring};"><span>${item.count}</span></div>`,
          iconSize: size,
          ariaLabel: `${item.count} ${tr('treinen')}, ${tr('inzoomen')}`,
          tooltip: `${item.count} ${tr('treinen')}${item.delayed ? `, ${item.delayed} ${tr('vertraagd')}` : ''}${item.severe ? `, ${item.severe} ${tr('ernstig')}` : ''}`,
        };
      }

      const train = item.train;
      const isSelected = selectedTrain === train.id;
      const isFocused = focusedTrain === train.id && !isSelected;
      const status = railStatusView(train);
      const delay = status.delayMinutes;
      const token = status.canceled || status.severe ? '--map-severe' : status.delayed ? '--map-delayed' : status.stale ? '--map-stale' : '--map-on-time';
      const color = `var(${token})`;
      const ring = mapRing(token, status.canceled || status.severe ? 18 : status.delayed ? 15 : status.stale ? 14 : 13);
      const confidence = String(train.position_confidence || train.raw?.position_confidence || 'medium');
      const opacity = confidence === 'low' ? 0.72 : 0.95;
      const visualSize = isSelected ? 18 : isFocused ? 16 : delay >= 15 ? 14 : delay > 0 ? 12 : zoomLevel <= 8 ? 8 : 10;
      const hitSize = isSelected || isFocused ? 44 : delay > 0 ? 36 : 30;
      const priorityClass = isSelected || isFocused ? 'is-selected' : delay <= 0 && zoomLevel <= 8 ? 'is-background' : '';
      const label = trainDisplayLabel(train);
      const markerLabel = liveTrainHeadline(train.type || 'TREIN', label.title);
      const showMarkerLabel = shouldShowLiveTrainLabel({ isSelected, isFocused });
      const routeSuffix = label.destination ? ` -> ${label.destination}` : label.origin ? ` vanaf ${label.origin}` : '';
      const segment = train.raw?.segment_pct ?? train.segment_pct;
      const positionSource = String(train.raw?.position_source || train.position_source || '');
      const movementSuffix = segment != null ? ` - ${segment}%` : '';
      const sourceSuffix = positionSource.includes('interpolated') ? ' - rijdend' : positionSource.includes('anchor') ? ' - geschat' : confidence === 'low' ? ' - geschat' : '';
      return {
        key: `train:${train.id}`,
        kind: 'train',
        id: String(train.id),
        lat: Number(train.lat),
        lon: Number(train.lon),
        iconHtml: `<div class="spoor-map-marker ${priorityClass} ${showMarkerLabel ? 'has-label' : ''}" style="--marker-color:${color};--marker-ring:${ring};--marker-size:${visualSize}px;opacity:${opacity};">${showMarkerLabel ? `<span class="spoor-map-marker__label">${escapeMapHtml(markerLabel)}</span>` : ''}</div>`,
        iconSize: hitSize,
        ariaLabel: `${markerLabel}${routeSuffix}${delay > 0 ? `, +${delay} min` : ''}`,
        tooltip: `${markerLabel}${routeSuffix}${delay > 0 ? ` (+${delay}m)` : ''}${sourceSuffix}${movementSuffix}`,
      };
    });

    syncMarkers(L, trainLayerRef.current, markerCacheRef.current, specs, (spec) => {
      if (spec.kind === 'cluster') {
        ctx.map.setView([spec.lat, spec.lon], Math.min(ctx.map.getZoom() + 2, 12), { animate: true });
      } else {
        openTrainRef.current(spec.id);
      }
    });

    const targetTrain = focusedTrain || selectedTrain;
    if (targetTrain && followSelected && focusAppliedRef.current !== targetTrain) {
      const selected = trains.find((t: UnsafeBackendPayload) => t.id === targetTrain);
      if (selected) {
        ctx.map.setView([selected.lat, selected.lon], Math.max(ctx.map.getZoom(), 11), { animate: true });
        focusAppliedRef.current = targetTrain;
      }
    }
  }, [markerItems, trains, selectedTrain, focusedTrain, followSelected, showTrains, zoomLevel]);

  useEffect(() => {
    const ctx = mapRef.current;
    if (!ctx || autoFitDoneRef.current || !showTrains || !trains.length) return;
    const bounds = trains
      .slice(0, 120)
      .map((t: UnsafeBackendPayload) => normalizeExplicitCoordinate(t.lat, t.lon))
      .filter(Boolean) as [number, number][];
    if (bounds.length > 1) {
      ctx.map.fitBounds(bounds, { padding: [40, 40], maxZoom: 10 });
      autoFitDoneRef.current = true;
    }
  }, [trains, mapLoaded, showTrains]);

  useEffect(() => {
    const ctx = mapRef.current;
    if (!ctx) return;
    const resize = () => ctx.map.invalidateSize(false);
    resize();
    const timer = window.setTimeout(resize, 160);
    let observer: ResizeObserver | null = null;
    if (mapNodeRef.current && typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => resize());
      observer.observe(mapNodeRef.current);
    }
    return () => {
      window.clearTimeout(timer);
      observer?.disconnect();
    };
  }, [mapLoaded, fullPage, showTrains, showDisruptions]);

  useEffect(() => {
    const ctx = mapRef.current;
    if (!ctx || showTrains || !showDisruptions || selectedDisruptionId) return;
    const workspaceWidth = mapNodeRef.current?.clientWidth || window.innerWidth;
    const belgiumZoom = workspaceWidth >= 2100 ? 10 : 8;
    ctx.map.setView([50.8503, 4.3517], belgiumZoom, { animate: false });
  }, [mapLoaded, showTrains, showDisruptions, selectedDisruptionId]);

  return (
    <div className={cn("spoor-map-shell relative min-w-0 overflow-hidden rounded-xl border border-border", fullPage ? "is-fullpage" : "is-dashboard")}>
      <style>{`@keyframes spoorMarkerPulse { 0%, 100% { transform: scale(1); } 50% { transform: scale(1.18); } }`}</style>
      {!mapLoaded && !mapInitializationError && (
        <div className="absolute inset-0 z-20 flex items-center justify-center bg-foreground/5 backdrop-blur-[2px]" role="status">
          <div className="inline-flex items-center gap-2 rounded-full border border-border bg-surface/90 px-3 py-1.5 text-[10px] font-black uppercase tracking-[0.08em] text-muted-foreground shadow-sm">
            <Loader2 className="text-primary motion-safe:animate-spin" size={14} aria-hidden="true" />{tr("Kaart laden")}</div>
        </div>
      )}

      {mapInitializationError && (
        <div className="absolute inset-0 z-20 flex items-center justify-center bg-map-surface px-6 text-center" role="alert">
          <div className="max-w-md">
            <span className="mx-auto flex h-11 w-11 items-center justify-center rounded-lg bg-danger/15 text-[color:hsl(var(--danger-text))]">
              <AlertTriangle size={20} />
            </span>
            <h2 className="mt-4 text-lg font-black text-foreground">Kaartmodule kon niet starten</h2>
            <p className="mt-2 text-sm leading-6 text-muted-foreground">De livegegevens blijven beschikbaar. Herlaad de pagina om de kaartmodule opnieuw te initialiseren.</p>
            <button type="button" onClick={() => window.location.reload()} className="mt-5 h-10 rounded-lg bg-primary px-4 text-xs font-black uppercase tracking-wider text-primary-foreground transition hover:bg-primary-hover">
              Opnieuw laden
            </button>
          </div>
        </div>
      )}

      <div ref={mapNodeRef} className="absolute inset-0 z-0" aria-label={tr("Interactieve spoorwegkaart")} />

      {showTrains && mapLoaded && !waitingForSnapshot && trains.length === 0 && (
        <div className="absolute inset-x-3 top-12 z-10 pointer-events-none sm:inset-x-auto sm:left-3 sm:max-w-sm">
          <OperationalStatus
            compact
            className="spoor-map-empty-panel pointer-events-auto"
            tone={mapError ? 'critical' : activeRecordsWithoutMapPositions || feedIsUpstreamUnavailable ? 'warning' : 'info'}
            title={mapError
              ? tr('Kaartfeed niet bereikbaar')
              : feedIsUpstreamUnavailable
                ? tr('Livekaart tijdelijk niet beschikbaar')
                : activeRecordsWithoutMapPositions
                  ? tr('Geen betrouwbare kaartposities')
                  : tr('Geen live posities')}
            description={mapError
              ? tr('De kaartlaag is niet bereikbaar. Probeer te verversen of controleer de datahub.')
              : feedIsUpstreamUnavailable
                ? tr('De livebron levert tijdelijk geen actuele kaartposities. Vertrekbord en storingen blijven bruikbaar.')
                : activeRecordsWithoutMapPositions
                  ? tr('Er zijn actuele live records, maar geen trein met een betrouwbare kaartpositie. We tonen ze pas zodra de positie bruikbaar is.')
                  : tr('De kaartbron bevat momenteel geen bruikbare treinposities.')}
            actions={[
              { label: tr('Vertrekbord'), onClick: () => navigate('/board') },
              { label: tr('Storingen'), onClick: () => navigate('/disruptions'), variant: 'outline' },
            ]}
          />
        </div>
      )}
      
      <div className="absolute inset-x-2 top-2 z-10 grid grid-cols-[minmax(0,1fr)_auto] items-start gap-1.5 pointer-events-none">
        <div className="pointer-events-auto inline-flex h-7 min-w-0 max-w-full justify-self-start items-center gap-1.5 rounded-full border border-border bg-surface/90 px-2.5 text-[9px] font-black uppercase tracking-[0.08em] text-muted-foreground shadow-sm backdrop-blur-xl">
          <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", statusPill.indicator)} aria-hidden="true" />
          <span className="shrink-0 text-foreground">{statusPill.label}</span>
          <span className="h-3 w-px bg-border" aria-hidden="true" />
          <span className="truncate">{waitingForSnapshot && showTrains ? tr('Live netwerk ophalen') : mapCountLabel}</span>
        </div>

        <div className="pointer-events-auto flex min-h-11 items-center gap-0.5 rounded-full border border-border bg-surface/90 px-1 shadow-sm backdrop-blur-xl lg:min-h-8 lg:gap-0.5">
          {showTrains && (
            <button type="button"
              title={tr("Lagen en filters")}
              aria-label={tr("Lagen en filters")}
              aria-expanded={showFilterRail}
              className={cn(
                "spoor-map-layers-trigger h-11 w-11 inline-flex items-center justify-center rounded-full transition-colors lg:h-7 lg:w-7",
                layersOpen ? "bg-primary text-primary-foreground" : "hover:bg-surface-muted"
              )}
              onClick={() => setLayersOpen((value) => !value)}
            >
              <Layers size={13} />
            </button>
          )}
          <button type="button" title="Zoom in" aria-label="Zoom in" className="h-11 w-11 inline-flex items-center justify-center rounded-full hover:bg-surface-muted transition-colors lg:h-7 lg:w-7" onClick={() => { setFollowSelected(false); mapRef.current?.map.zoomIn(); }}><ZoomIn size={14} /></button>
          <button type="button" title="Zoom uit" aria-label="Zoom uit" className="h-11 w-11 inline-flex items-center justify-center rounded-full hover:bg-surface-muted transition-colors lg:h-7 lg:w-7" onClick={() => { setFollowSelected(false); mapRef.current?.map.zoomOut(); }}><ZoomOut size={14} /></button>
          <button type="button" title="Centreer Belgie" aria-label="Centreer Belgie" className="h-11 w-11 inline-flex items-center justify-center rounded-full hover:bg-surface-muted transition-colors lg:h-7 lg:w-7" onClick={() => { const workspaceWidth = mapNodeRef.current?.clientWidth || window.innerWidth; setFollowSelected(false); autoFitDoneRef.current = false; mapRef.current?.map.setView([50.8503, 4.3517], workspaceWidth >= 2100 ? 10 : 8); mapRef.current?.map.invalidateSize(false); }}><Crosshair size={14} /></button>
        </div>

        {showFilterRail && (
          <div className={cn("spoor-map-filter-rail col-span-2 justify-self-end pointer-events-auto w-[calc(100vw-1rem)] max-w-72 max-h-[min(70svh,30rem)] overflow-y-auto rounded-xl border border-border bg-surface/95 p-2 shadow-sm backdrop-blur-xl", fullPage && !isMobile && "is-persistent")}>
            <div className="spoor-map-filter-rail__header flex items-center justify-between gap-2 px-1">
              <span className="inline-flex items-center gap-1.5 text-[9px] font-black uppercase tracking-widest text-muted-foreground">
                <Layers size={12} />{tr("Lagen & filters")}</span>
              <div className="flex items-center gap-1.5">
                {activeMapFilterCount > 0 && <span className="rounded-full bg-primary px-1.5 py-0.5 text-[9px] font-black text-primary-foreground">{activeMapFilterCount}</span>}
                <span className="text-[9px] font-bold text-muted-foreground">z{zoomLevel}</span>
                <button type="button" onClick={() => setLayersOpen(false)} className="spoor-map-filter-rail__close inline-flex h-7 w-7 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-surface-muted hover:text-foreground" aria-label="Lagen sluiten">×</button>
              </div>
            </div>
            <div className="spoor-map-filter-rail__stats grid grid-cols-3 gap-1.5 text-center">
              <div className="rounded-lg bg-surface-muted px-2 py-1 border border-border">
                <p className="text-[8px] font-black text-muted-foreground uppercase">{tr("Vertraagd")}</p>
                <p className="text-xs font-black text-[color:hsl(var(--warning-text))]">{mapStats.delayed}</p>
              </div>
              <div className="rounded-lg bg-surface-muted px-2 py-1 border border-border">
                <p className="text-[8px] font-black text-muted-foreground uppercase">{tr("Ernstig")}</p>
                <p className="text-xs font-black text-[color:hsl(var(--danger-text))]">{mapStats.severe}</p>
              </div>
              <div className="rounded-lg bg-surface-muted px-2 py-1 border border-border">
                <p className="text-[8px] font-black text-muted-foreground uppercase">Type</p>
                <p className="text-xs font-black text-foreground">{mapStats.dominantType}</p>
              </div>
            </div>
            <div className="spoor-map-filter-rail__types flex flex-wrap gap-1.5" aria-label={tr("Treintypes filteren")}>
              {['all', 'IC', 'L', 'S', 'P', 'INT'].map(type => (
                <button type="button" key={type} aria-pressed={typeFilter === type} onClick={() => setTypeFilter(type)} className={cn('spoor-touch-action px-2 py-1 rounded-md text-[9px] font-black transition-colors', typeFilter === type ? 'bg-primary text-primary-foreground shadow-sm' : 'bg-surface-muted text-muted-foreground hover:text-foreground')}>
                  {type === 'all' ? 'Alle' : type}
                </button>
              ))}
            </div>
            <div className="spoor-map-filter-rail__toggles flex gap-1.5">
              <button type="button" aria-pressed={delayOnly} onClick={() => setDelayOnly(v => !v)} className={cn('spoor-touch-action flex-1 px-2 py-1.5 rounded-md text-[9px] font-black transition-colors border', delayOnly ? 'bg-warning/15 text-foreground border-warning' : 'bg-surface-muted border-border text-muted-foreground')}>{tr("Alleen vertraagd")}</button>
              {(selectedTrain || focusedTrain) ? (
                <button type="button" aria-pressed={followSelected} onClick={() => setFollowSelected(v => !v)} className={cn('spoor-touch-action flex-1 px-2 py-1.5 rounded-md text-[9px] font-black transition-colors border', followSelected ? 'bg-success/15 text-foreground border-success' : 'bg-surface-muted border-border text-muted-foreground')}>Volg selectie</button>
              ) : (
                <button type="button" disabled className="spoor-touch-action flex-1 px-2 py-1.5 rounded-md text-[9px] font-black bg-surface-muted border border-border text-muted-foreground opacity-60 cursor-not-allowed">Volg selectie</button>
              )}
            </div>
            {activeMapFilterCount > 0 && (
              <button type="button" onClick={resetMapFilters} className="spoor-touch-action w-full rounded-md border border-border bg-surface-muted px-2 py-1.5 text-[9px] font-black uppercase text-muted-foreground transition hover:text-foreground">{tr("Filters resetten")}</button>
            )}
            <section className="spoor-map-in-view" aria-labelledby="spoor-map-in-view-title">
              <div className="flex items-center justify-between gap-2 px-1">
                <h3 id="spoor-map-in-view-title" className="text-[9px] font-black uppercase tracking-widest text-muted-foreground">
                  {tr("Treinen in beeld")} <span className="text-muted-foreground">({trainsInView.total})</span>
                </h3>
                <div className="flex gap-1" role="group" aria-label={tr("Sorteer treinen in beeld")}>
                  {([['delay', tr('Vertraging')], ['name', tr('Naam')]] as const).map(([value, label]) => (
                    <button key={value} type="button" aria-pressed={inViewSort === value} onClick={() => setInViewSort(value)}
                      className={cn('spoor-touch-action rounded-md px-1.5 py-0.5 text-[9px] font-black', inViewSort === value ? 'bg-primary text-primary-foreground' : 'bg-surface-muted text-muted-foreground hover:text-foreground')}>
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              {trainsInView.items.length ? (
                <ul className="mt-1 max-h-56 space-y-0.5 overflow-y-auto">
                  {trainsInView.items.map((item) => (
                    <li key={item.id}>
                      <button type="button" onClick={() => openTrainFromMap(item.id)}
                        className="flex min-h-9 w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-[11px] transition hover:bg-surface-muted focus-visible:bg-surface-muted">
                        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: `var(${item.severe ? '--map-severe' : item.delayMinutes > 0 ? '--map-delayed' : '--map-on-time'})` }} aria-hidden="true" />
                        <span className="min-w-0 flex-1 truncate">
                          <strong className="font-black text-foreground">{item.label}</strong>
                          {item.destination && <span className="text-muted-foreground"> → {item.destination}</span>}
                        </span>
                        <span className={cn('shrink-0 font-black tabular-nums', item.delayMinutes > 0 ? 'text-[color:hsl(var(--warning-text))]' : 'text-[color:hsl(var(--success-text))]')}>
                          {item.delayMinutes > 0 ? `+${item.delayMinutes}′` : tr('op tijd')}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="px-1 py-2 text-[11px] text-muted-foreground">{tr("Geen treinen in dit kaartbeeld. Zoom uit of verschuif de kaart.")}</p>
              )}
              {trainsInView.total > trainsInView.items.length && (
                <p className="px-1 pt-1 text-[10px] text-muted-foreground">{tr("Zoom in om alle treinen te zien.")}</p>
              )}
            </section>
            {!showDisruptions && (
              <button type="button"
                title={tr("Storingenlaag tonen of verbergen")}
                onClick={() => setShowIncidentLayer(v => !v)}
                className={cn(
                  'w-full px-2 py-1.5 rounded-md text-[9px] font-black uppercase inline-flex items-center justify-center gap-1.5 border transition-colors',
                  showIncidentLayer
                    ? 'text-[color:hsl(var(--danger-text))] bg-danger/10 border-danger/30'
                    : 'text-muted-foreground bg-surface-muted border-border hover:text-[color:hsl(var(--danger-text))]'
                )}
              >
                <AlertTriangle size={12} /> Storingen {showIncidentLayer ? 'aan' : 'uit'}
              </button>
            )}
          </div>
        )}

        {!showDisruptions && !showTrains && (
          <button type="button" title={tr("Storingenlaag tonen of verbergen")} onClick={() => setShowIncidentLayer(v => !v)} className={cn('col-span-2 justify-self-end pointer-events-auto px-2.5 py-1.5 rounded-full text-[9px] font-black uppercase inline-flex items-center gap-1.5 border shadow-sm backdrop-blur-xl transition-colors', showIncidentLayer ? 'text-[color:hsl(var(--danger-text))] bg-danger/10 border-danger/30' : 'text-muted-foreground bg-surface/90 border-border hover:text-[color:hsl(var(--danger-text))]')}>
            <Layers size={13} /><AlertTriangle size={13} /> Storingen {showIncidentLayer ? 'aan' : 'uit'}
          </button>
        )}
      </div>

      {focusedTrain && !selectedTrain && (
        <div className="absolute left-2 top-12 z-10 max-w-[calc(100%-1rem)] rounded-full border border-border bg-surface/90 px-2.5 py-1.5 shadow-sm backdrop-blur-xl">
          <div className="flex items-center gap-2 text-[10px] font-black text-foreground">
            <span className="max-w-[10rem] truncate">{tr("Trein gevolgd")}</span>
            <button type="button" onClick={() => openTrainFromMap(focusedTrain)} className="rounded-full bg-primary px-2 py-1 text-[9px] uppercase tracking-wide text-primary-foreground">{tr("Details")}</button>
            <button type="button" onClick={closeTrainFromMap} className="rounded-full px-1.5 py-1 text-muted-foreground hover:text-foreground" aria-label={tr("Treinselectie sluiten")}>×</button>
          </div>
        </div>
      )}

      <div className="absolute bottom-2 left-2 z-10 max-w-[calc(100%-1rem)] overflow-hidden rounded-full border border-border bg-surface/85 px-2 py-1 shadow-sm backdrop-blur-xl">
        <div className="spoor-no-scrollbar flex min-w-0 items-center gap-x-2 overflow-x-auto whitespace-nowrap text-[8px] font-black uppercase tracking-[0.06em] text-muted-foreground">
          {showTrains && <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-[var(--map-on-time)]" />{tr("Op tijd")}</span>}
          {showTrains && <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-[var(--map-delayed)]" />{tr("Vertraging")}</span>}
          {showTrains && <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-[var(--map-severe)]" /> {tr("Ernstig")}</span>}
          {showIncidentLayer && <span className="inline-flex items-center gap-1"><AlertTriangle size={11} className="text-[color:hsl(var(--warning-text))]" />{tr("Storing")}</span>}
        </div>
      </div>

      <TrainDetailSheet trainId={selectedTrain || ''} train={selectedTrainContext || undefined} onClose={closeTrainFromMap} />
      <StationDetailSheet stationName={selectedStation || ''} onClose={() => setSelectedStation(null)} />
    </div>
  );
};

export default LiveMap;
