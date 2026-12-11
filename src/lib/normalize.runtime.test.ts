import { describe, it } from 'vitest';
import {
  normalizeConnection,
  normalizeDelayFromSource,
  normalizeEffectiveDelayFromSource,
  findDelayFromSource,
  normalizeFavorite,
  normalizeLiveTrainRuntime,
  liveFeedDiagnostics,
  normalizeStationName,
  normalizeUserTrip,
  unwrapLiveTrainPayload,
  unwrapRows,
} from './normalize';

function assertEqual(actual: UnsafeBackendPayload, expected: UnsafeBackendPayload, message: string) {
  if (actual !== expected) {
    throw new Error(`${message}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

function assertArrayLength(actual: UnsafeBackendPayload[], expected: number, message: string) {
  assertEqual(actual.length, expected, message);
}

export function runNormalizeRuntimeTests() {
  assertArrayLength(unwrapLiveTrainPayload([{ id: 'a' }]), 1, 'unwraps arrays');
  assertArrayLength(unwrapLiveTrainPayload({ trains: [{ id: 'a' }, { id: 'b' }] }), 2, 'unwraps trains');
  assertArrayLength(unwrapLiveTrainPayload({ vehicles: [{ id: 'a' }] }), 1, 'unwraps vehicles');
  assertArrayLength(unwrapLiveTrainPayload({ rows: [{ id: 'a' }] }), 1, 'unwraps rows');
  assertArrayLength(unwrapLiveTrainPayload({ data: [{ id: 'a' }] }), 1, 'unwraps data arrays');
  assertArrayLength(unwrapLiveTrainPayload({ data: { rows: [{ id: 'a' }] } }), 1, 'unwraps nested data payloads');

  const geoRows = unwrapLiveTrainPayload({
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        properties: { service_id: 'BE.NMBS.IC123', destination: 'Gent' },
        geometry: { type: 'Point', coordinates: [4.35, 50.85] },
      },
      {
        type: 'Feature',
        properties: { service_id: 'ignored' },
        geometry: { type: 'LineString', coordinates: [[4.35, 50.85], [4.36, 50.86]] },
      },
    ],
  });
  assertArrayLength(geoRows, 1, 'keeps only Point features');
  assertEqual(geoRows[0].lat, 50.85, 'copies GeoJSON latitude');
  assertEqual(geoRows[0].lon, 4.35, 'copies GeoJSON longitude');

  const normalized = normalizeLiveTrainRuntime({
    trains: [
      { service_id: 'BE.NMBS.IC1', origin: 'Brussel', destination: 'Gent', lat: 50.85, lon: 4.35, delay_minutes: 0 },
      { service_id: 'BE.NMBS.IC2', origin: 'Brussel', destination: 'Luik', lat: 50.86, lon: 4.36, delay_minutes: 4 },
      { service_id: 'BE.NMBS.IC3', origin: 'Brussel', destination: 'Oostende', lat: 50.87, lon: 4.37, delay_minutes: 15 },
      { service_id: 'BE.NMBS.IC4', origin: 'Brussel', destination: 'Antwerpen', lat: 50.88, lon: 4.38, status: 'cancelled' },
      { service_id: 'BE.NMBS.IC5', origin: 'Brussel', destination: 'Kortrijk', lat: 50.89, lon: 4.39, freshness: 'stale' },
    ],
  });

  assertEqual(normalized[0].statusTone, 'ok', 'marks zero delay as ok');
  assertEqual(normalized[1].statusTone, 'delayed', 'marks positive delay as delayed');
  assertEqual(normalized[2].statusTone, 'severe', 'marks 15 minutes as severe');
  assertEqual(normalized[3].statusTone, 'cancelled', 'cancelled wins over delay');
  assertEqual(normalized[4].statusTone, 'stale', 'marks stale freshness');
  assertEqual(normalized[2].markerColor, '#ef4444', 'severe marker color follows backend threshold');
  assertEqual(normalized[0].displayRoute, 'Brussel -> Gent', 'builds a stable route label');

  const connection = normalizeConnection({
    id: 'route-a',
    delay_min: 0,
    runtime_context: { matched_segments: 1, max_delay_minutes: 12, has_conflict: true },
    realtime_warnings: [{ message: 'IC 100 heeft +12 min vertraging' }],
    segments: [
      {
        train_id: 'IC 100',
        from: 'Brussel-Centraal',
        to: 'Mechelen',
        departure_platform: '4',
        arrival_platform: '12',
        runtime_train: { id: 'BE.NMBS.IC.100', delay_minutes: 12, destination: 'Antwerpen' },
      },
    ],
  });
  assertEqual(connection.delay, 12, 'connection delay uses runtime max delay');
  assertEqual(connection.status, 'Vertraagd', 'connection status follows runtime delay');
  assertEqual(connection.realtime_warnings.length, 1, 'connection preserves realtime warnings');
  assertEqual(connection.legs[0].delay, 12, 'leg delay uses runtime train delay');
  assertEqual(connection.legs[0].departurePlatform, '4', 'leg preserves departure platform');
  assertEqual(connection.legs[0].arrivalPlatform, '12', 'leg preserves arrival platform');
  assertEqual(connection.legs[0].runtime_train.id, 'BE.NMBS.IC.100', 'leg keeps runtime train context');
  assertEqual(connection.badges.includes('Realtime risico'), true, 'connection gets realtime risk badge');

  assertEqual(normalizeDelayFromSource({ delay_seconds: 180 }), 3, 'normalizes seconds to minutes');
  assertEqual(normalizeDelayFromSource({ delay: 20 }), 0, 'generic delay is ignored without caller-provided units');
  assertEqual(findDelayFromSource({ delay_min: 0 }), 0, 'explicit zero delay remains distinguishable from missing delay');
  assertEqual(findDelayFromSource({ delay: 20 }), null, 'missing recognized delay returns null');
  assertEqual(normalizeLiveTrainRuntime({ trains: [{ service_id: 'BE.NMBS.IC6', lat: 50.85, lon: 4.35, delay: 20 }] })[0].delay, 0, '20 seconds generic live delay does not become 20 minutes');
  assertEqual(normalizeLiveTrainRuntime({ trains: [{ service_id: 'BE.NMBS.IC7', lat: 50.85, lon: 4.35, delay: 300 }] })[0].delay, 5, 'generic live train delay is treated as seconds by live normalizer');
  assertArrayLength(normalizeLiveTrainRuntime({
    trains: [
      { service_id: 'BE.NMBS.IC8', lat: 50.85, lon: 4.35 },
      { service_id: 'BE.NMBS.IC9', lat: 0, lon: 0 },
      { service_id: 'BE.NMBS.ICE319', lat: 50.107282, lon: 8.665295 },
      { service_id: 'BE.NMBS.IC10' },
    ],
  }), 1, 'keeps only drawable Belgian live positions');
  assertEqual(normalizeDelayFromSource({ delay_min: 4, delay_seconds: 600 }), 4, 'explicit minutes win over seconds');
  assertEqual(normalizeEffectiveDelayFromSource({ arrival_delay: 300, departure_delay: 0 }), 5, 'effective delay keeps arrival delay when departure is explicit zero');
  assertEqual(normalizeEffectiveDelayFromSource({ arrival_delay: 0, departure_delay: 420 }), 7, 'effective delay keeps departure delay when arrival is explicit zero');
  assertArrayLength(unwrapRows({ data: { items: [{ id: 'row-a' }] } }), 1, 'unwraps nested generic row payloads');
  assertEqual(normalizeStationName({ display_name: 'Gent-Sint-Pieters' }), 'Gent-Sint-Pieters', 'normalizes station display labels');

  const favorite = normalizeFavorite({ value: 'Gent__Brussel', meta: { type: 'route' } });
  assertEqual(favorite.origin, 'Gent', 'favorite derives origin from route value');
  assertEqual(favorite.destination, 'Brussel', 'favorite derives destination from route value');



  const diagnostics = liveFeedDiagnostics({
    count: 0,
    stats: {
      source: 'runtime_registry',
      registry: { total_count: 6074 },
      upstream_stats: { accepted: 0, candidates: 0, rejected_no_position: 0 },
    },
  }, 0);
  assertEqual(diagnostics.totalCount, 0, 'does not present positionless registry total as drawable map total');
  assertEqual(diagnostics.registryTotal, 6074, 'keeps registry total for diagnostics');
  assertEqual(diagnostics.positionBacklogCount, 6074, 'backlog count is diagnostic when only registry total is present');
  assertEqual(diagnostics.positionBacklogLabel, 'diagnostische registry entries', 'registry-only backlog is labelled as diagnostic');
  assertEqual(diagnostics.diagnosticLabels.registryTotal, 'diagnostische registry entries', 'registry total gets a diagnostic label');

  const visibleDiagnostics = liveFeedDiagnostics({
    count: 3,
    stats: {
      source: 'runtime_registry',
      raw_source_count: 6000,
      visible_train_count: 3,
      active_train_count: 12,
      registry_total_count: 9000,
      snapshot_count: 4,
    },
  }, 3);
  assertEqual(visibleDiagnostics.totalCount, 3, 'dashboard count uses visible trains instead of raw source count');
  assertEqual(visibleDiagnostics.activeTrainCount, 12, 'active live records stay separate from visible count');
  assertEqual(visibleDiagnostics.rawSourceCount, 6000, 'raw source count remains diagnostic');
  assertEqual(visibleDiagnostics.registryTotal, 9000, 'registry total remains diagnostic');
  assertEqual(visibleDiagnostics.positionBacklogCount, 12, 'active train count is preferred for backlog diagnostics');
  assertEqual(visibleDiagnostics.positionBacklogLabel, 'actieve live records', 'active train backlog is labelled as active records');

  const candidateDiagnostics = liveFeedDiagnostics({
    count: 0,
    stats: {
      source: 'runtime_registry',
      candidates: 12000,
      upstream_stats: { accepted: 0, candidates: 12000, rejected_no_position: 0 },
    },
  }, 0);
  assertEqual(candidateDiagnostics.positionBacklogCount, 12000, 'candidate backlog remains diagnostic');
  assertEqual(candidateDiagnostics.positionBacklogLabel, 'bronrecords zonder livepositie', 'candidate backlog uses non-technical user-safe wording');

  const correctedVisibleDiagnostics = liveFeedDiagnostics({
    count: 240,
    stats: {
      source: 'runtime_registry',
      visible_count: 268,
      active_train_count: 240,
      raw_source_count: 12000,
    },
  }, 235);
  assertEqual(correctedVisibleDiagnostics.totalCount, 235, 'caller-visible count wins over stale backend visible_count');
  assertEqual(correctedVisibleDiagnostics.rawSourceCount, 12000, 'raw source remains diagnostic when frontend corrects visible count');

  const trip = normalizeUserTrip({ from_station: 'Gent', direction: 'Brussel', delay_seconds: 120 });
  assertEqual(trip.origin_name, 'Gent', 'trip normalizes origin');
  assertEqual(trip.destination_name, 'Brussel', 'trip normalizes destination');
  assertEqual(trip.delayMinutes, 2, 'trip normalizes delay seconds');
}

describe('normalize runtime helpers', () => {
  it('normalizes live train and connection runtime payloads', () => {
    runNormalizeRuntimeTests();
  });
});
