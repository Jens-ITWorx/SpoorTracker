from __future__ import annotations

from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional
import csv

from .provenance import build_provenance, merge_provenance
from .rail_snap import rail_snap_geometry_available, snap_to_rail
from .realtime_runtime.models import delay_bucket_from_seconds

LIVE_MAX_AGE_S = 900
ENDED_GRACE_S = 180
FUTURE_WINDOW_S = 20 * 60
DWELL_WINDOW_S = 240
MAX_LIVE_SEGMENT_S = 6 * 60 * 60
# trips.trip_date kan tot 2 dagen afwijken van de geplande stoptijden (gemeten
# op productie); de kandidaat-prefilter houdt daarom 3 dagen marge aan.
CANDIDATE_TRIP_DATE_MARGIN_DAYS = 3
_STOPS_PRELOAD_CHUNK = 500
_BEL_TZ = ZoneInfo("Europe/Brussels")


def _station_id_variants(value: Optional[str]) -> set[str]:
    raw = (value or '').strip()
    if not raw:
        return set()

    def add_code(target: set[str], code_value: str) -> None:
        code = str(code_value or '').strip().rstrip('/')
        if not code:
            return
        target.add(code)
        target.add(f'BE.NMBS.{code}')
        target.add(f'http://irail.be/stations/NMBS/{code}')
        if code.isdigit():
            # iRail station CSV uses 9-digit UIC ids such as 008812005, while
            # local DB/liveboard rows may store the same station as 8812005 or
            # BE.NMBS.8812005. Keep both forms so coordinate fallback does not
            # collapse to zero usable map positions.
            padded = code.zfill(9)
            stripped = code.lstrip('0') or code
            for variant in {padded, stripped}:
                target.add(variant)
                target.add(f'BE.NMBS.{variant}')
                target.add(f'http://irail.be/stations/NMBS/{variant}')

    variants = {raw}
    if raw.upper().startswith('BE.NMBS.'):
        add_code(variants, raw[len('BE.NMBS.'):])
    elif '/stations/NMBS/' in raw:
        add_code(variants, raw.rstrip('/').split('/')[-1])
    else:
        add_code(variants, raw)
    return variants

def _valid_belgian_coord(lat: Any, lon: Any) -> bool:
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except Exception:
        return False
    return 48.0 <= lat_f <= 53.7 and -0.8 <= lon_f <= 8.8


def _segment_station_anchor(prev_coords: tuple[float, float], next_coords: tuple[float, float], pct: float) -> tuple[float, float]:
    """Return a real station coordinate for segment estimates.

    The map has no authoritative route geometry for most liveboard-derived
    records.  A straight line between two stations often falls on roads, rivers
    or buildings, especially around curved urban rail corridors.  Until a real
    GTFS/rail shape is available, the geographically honest marker is the
    nearest known stop anchor rather than a synthetic midpoint.
    """
    return next_coords if pct >= 0.5 else prev_coords


def _requires_rail_snap(item: dict[str, Any]) -> bool:
    source = str(item.get('position_source') or '').lower()
    confidence = str(item.get('position_confidence') or '').lower()
    if item.get('rail_snapped') or '+rail_snap' in source:
        return False
    if confidence != 'low':
        return False
    return any(
        token in source
        for token in (
            'anchor',
            'station_dwell',
            'observed_station',
            'origin_station',
            'endpoint',
            'single_stop',
        )
    )


def _snap_item_to_rail(item: dict[str, Any], *, require_for_low_confidence: bool = False) -> Optional[dict[str, Any]]:
    confidence = str(item.get('position_confidence') or '').lower()
    source = str(item.get('position_source') or '').lower()
    if item.get('rail_snapped') or '+rail_snap' in source:
        return item
    if confidence and confidence not in {'low', 'medium'}:
        return item
    snapped = snap_to_rail(item.get('lat'), item.get('lon'))
    if not snapped:
        if require_for_low_confidence and _requires_rail_snap(item) and rail_snap_geometry_available():
            return None
        return item
    original_lat = item.get('lat')
    original_lon = item.get('lon')
    item['lat'] = snapped['lat']
    item['lon'] = snapped['lon']
    item['rail_snapped'] = True
    item['rail_snap_distance_m'] = snapped['distance_m']
    item['rail_ref'] = snapped.get('rail_ref') or ''
    item['position_source'] = f"{item.get('position_source') or 'map_position'}+rail_snap"
    item['position_confidence'] = 'medium' if snapped['distance_m'] <= 80 else 'low'
    item['original_lat'] = original_lat
    item['original_lon'] = original_lon
    return item


@lru_cache(maxsize=1)
def _station_csv_index() -> tuple[dict[str, tuple[float, float]], dict[str, tuple[float, float]]]:
    by_id: dict[str, tuple[float, float]] = {}
    by_name: dict[str, tuple[float, float]] = {}
    csv_path = Path(__file__).resolve().parent / 'stations.csv'
    try:
        with csv_path.open('r', encoding='utf-8') as fh:
            for row in csv.DictReader(fh):
                try:
                    lat = float(row.get('latitude') or 0)
                    lon = float(row.get('longitude') or 0)
                except Exception:
                    continue
                if not _valid_belgian_coord(lat, lon):
                    continue
                coord = (lat, lon)
                for key in _station_id_variants(row.get('URI')):
                    by_id[key] = coord
                for name_key in (row.get('name'), row.get('alternative-nl'), row.get('alternative-fr'), row.get('alternative-de'), row.get('alternative-en')):
                    if name_key:
                        by_name[name_key.strip().casefold()] = coord
    except Exception:
        pass
    return by_id, by_name


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        value = str(ts).replace('Z', '+00:00')
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _freshness(last_seen: Optional[str]) -> tuple[str, Optional[int]]:
    dt = _parse_iso(last_seen)
    if not dt:
        return 'unknown', None
    delta = max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    if delta <= 120:
        return 'live', delta
    if delta <= LIVE_MAX_AGE_S:
        return 'recent', delta
    return 'stale', delta




def _seconds_to_hhmm(ts: Any) -> Optional[str]:
    try:
        value = int(ts or 0)
    except Exception:
        return None
    if value <= 0:
        return None
    return datetime.fromtimestamp(value, timezone.utc).astimezone(ZoneInfo('Europe/Brussels')).strftime('%H:%M')


def _best_delay_seconds(*values: Any) -> int:
    """Return the highest explicitly supplied delay in seconds.

    Map-service callers pass iRail/local DB delay columns that are already in
    seconds.  Older heuristics converted any value below 30 to minutes, which
    turned a real 20-second delay into +20 minutes on the live map.  Unit
    conversion must be field-aware at the call site; this helper intentionally
    does no guessing.
    """
    delays: list[int] = []
    for value in values:
        if value is None or value == '':
            continue
        try:
            v = int(round(float(value)))
        except Exception:
            continue
        delays.append(max(0, v))
    return max(delays or [0])


def _delay_seconds_if_present(value: Any) -> Optional[int]:
    if value is None or value == '':
        return None
    try:
        return max(0, int(round(float(value))))
    except Exception:
        return None


def _first_delay_seconds(*values: Any) -> Optional[int]:
    for value in values:
        delay = _delay_seconds_if_present(value)
        if delay is not None:
            return delay
    return None


def _stop_delay_seconds(stop: Optional[dict[str, Any]], *fields: str) -> Optional[int]:
    if not stop:
        return None
    return _first_delay_seconds(*(stop.get(field) for field in fields))


def _current_map_delay_seconds(
    *,
    current: Optional[dict[str, Any]] = None,
    previous: Optional[dict[str, Any]] = None,
    upcoming: Optional[dict[str, Any]] = None,
    dwell: Optional[dict[str, Any]] = None,
    fallback: Any = None,
) -> int:
    """Return the delay that describes the train's current map position.

    The live map should not color a train by the highest historical delay seen
    on the trip. Match the train detail page semantics: use the delay of the
    current/last relevant stop first, and only fall forward to the next stop
    when no current context exists.
    """
    delay = _stop_delay_seconds(dwell, 'departure_delay', 'arrival_delay')
    if delay is not None:
        return delay

    delay = _stop_delay_seconds(current, 'departure_delay', 'arrival_delay')
    if delay is not None:
        return delay

    delay = _stop_delay_seconds(previous, 'departure_delay', 'arrival_delay')
    if delay is not None:
        return delay

    delay = _stop_delay_seconds(upcoming, 'arrival_delay', 'departure_delay')
    if delay is not None:
        return delay

    delay = _delay_seconds_if_present(fallback)
    return delay if delay is not None else 0


def _first_present_int(*values: Any, default: int = 0) -> int:
    for value in values:
        if value is None or value == '':
            continue
        try:
            return int(float(value))
        except Exception:
            continue
    return default

def _delay_bucket(delay_s: int) -> str:
    return delay_bucket_from_seconds(delay_s)



def _estimate_occupancy(train_type: Any = None, sched_dep_ts: Any = None, station_name: Any = None) -> str:
    """Return live occupancy when available, otherwise a transparent estimate.

    iRail does not expose occupancy for every train/stop. Showing "unknown"
    everywhere makes the UI look broken, so the backend provides a conservative
    estimate based on peak hours and train type. Frontend can still display that
    this is estimated through occupancy_source.
    """
    try:
        hour = datetime.fromtimestamp(int(sched_dep_ts or datetime.now(timezone.utc).timestamp()), timezone.utc).astimezone(ZoneInfo('Europe/Brussels')).hour
    except Exception:
        hour = datetime.now(ZoneInfo('Europe/Brussels')).hour
    t = str(train_type or '').upper()
    peak = (6 <= hour <= 9) or (16 <= hour <= 19)
    if peak and t in {'IC', 'S', 'INT'}:
        return 'high'
    if peak:
        return 'medium'
    if 10 <= hour <= 15 or 20 <= hour <= 22:
        return 'medium' if t in {'IC', 'INT'} else 'low'
    return 'low'


def _occupancy_value(*values: Any, train_type: Any = None, sched_dep_ts: Any = None) -> tuple[str, str]:
    for value in values:
        text = str(value or '').strip().lower()
        if text and text not in {'unknown', 'onbekend', 'null', 'undefined', '-', '—'}:
            return text, 'live'
    return _estimate_occupancy(train_type, sched_dep_ts), 'estimated'


def _minute_delay_to_seconds(value: Any) -> int:
    try:
        raw = float(value or 0)
    except Exception:
        return 0
    return max(0, int(round(raw * 60)))


def _offset_overlapping_marker(lat: float, lon: float, key: str, radius_m: float = 65.0) -> tuple[float, float]:
    """Keep low-confidence station anchors on their real station coordinate.

    Earlier builds spread overlapping station anchors by tens of metres. That
    made estimated train markers appear beside the track or in nearby streets,
    which is worse than overlap for an operational map. Marker clustering and
    tooltips can handle overlap; coordinates must remain geographically true.
    """
    return lat, lon


def _vehicle_number(shortname: str, vehicle_id: str) -> str:
    import re
    txt = shortname or vehicle_id or ''
    m = re.search(r'(\d+)', txt)
    return m.group(1) if m else ''


def _canonical_vehicle_id(value: Any, shortname: Optional[str] = None, train_number: Optional[str] = None) -> str:
    import re
    raw = str(value or shortname or train_number or '').strip()
    if not raw:
        raw = str(shortname or train_number or '').strip()
    raw = raw.replace('http://irail.be/vehicle/', '').replace('https://irail.be/vehicle/', '')
    raw = raw.replace('BE.NMBS.', '').replace('NMBS/', '')
    raw = raw.replace(' ', '').replace('-', '').replace('_', '')
    m = re.search(r'(\d{3,6})', raw)
    if m:
        return f'BE.NMBS.{m.group(1)}'
    if raw:
        return f'BE.NMBS.{raw.upper()}' if not raw.upper().startswith('BE.NMBS.') else raw.upper()
    return ''


def _clean_station_label(*values: Any) -> Optional[str]:
    for value in values:
        text = str(value or '').strip()
        if not text:
            continue
        if text.lower() in {'unknown', 'onbekend', 'bestemming onbekend', 'vertrek onbekend', 'null', 'undefined', '-', '—'}:
            continue
        return text
    return None


def _normalize_type(train_type: Optional[str], shortname: str) -> str:
    t = (train_type or '').strip().upper()
    if t:
        return t
    s = (shortname or '').strip().upper()
    for prefix in ('EUROSTAR', 'EUR', 'THA', 'THALYS', 'ICE', 'TGV', 'EC', 'ICB', 'INT', 'IC', 'S', 'L', 'P'):
        if s.startswith(prefix) or f' {prefix}' in s:
            return 'INT' if prefix in {'EUROSTAR', 'EUR', 'THA', 'THALYS', 'ICE', 'TGV', 'EC', 'ICB', 'INT'} else prefix
    return 'IC'


_STOP_COLUMNS = '''ts.stop_seq, ts.station_id, ts.standard_name,
               ts.sched_arr_ts, ts.sched_dep_ts, ts.arrival_delay, ts.departure_delay,
               ts.left_station, ts.platform_current, ts.platform_scheduled, ts.updated_at,
               ts.occupancy, ts.occupancy_level,
               st.lat AS station_lat, st.lon AS station_lon'''


class _SharedConnection:
    """Laat `with self._conn() as conn` de gedeelde build-connectie hergebruiken
    zonder ze te sluiten of te committen (de map-feed leest alleen)."""

    def __init__(self, conn):
        self._wrapped = conn

    def __enter__(self):
        return self._wrapped

    def __exit__(self, *exc):
        return False


class MapFeedService:
    # Klasse-default zodat subklassen/fakes zonder super().__init__ werken.
    _shared_conn = None

    def __init__(self, db):
        self.db = db

    def _memo(self, name: str) -> dict[Any, Any]:
        """Per-instantie (= per request) cache. Een build vraagt dezelfde
        stations en eindpunten honderden keren op; voorheen opende elke lookup
        een nieuwe SQLite-connectie met zes PRAGMA's."""
        cache = self.__dict__.get(name)
        if cache is None:
            cache = self.__dict__[name] = {}
        return cache

    def _conn(self):
        """Gedeelde connectie binnen een build-scope, anders een nieuwe."""
        if self._shared_conn is not None:
            return _SharedConnection(self._shared_conn)
        return self.db._conn()

    @contextmanager
    def _build_scope(self):
        if self._shared_conn is not None or getattr(self, "db", None) is None:
            yield
            return
        with ExitStack() as stack:
            opened = self.db._conn()
            if hasattr(opened, "execute"):
                conn = opened
                stack.callback(conn.close)
            else:  # _conn() levert een contextmanager (o.a. in tests)
                conn = stack.enter_context(opened)
            self._shared_conn = conn
            try:
                yield
            finally:
                self._shared_conn = None

    def _preload_stops(self, trip_ids: list[Any]) -> None:
        """Laad de stops van alle kandidaat-ritten in enkele batch-queries."""
        if getattr(self, "db", None) is None:
            return
        wanted = [tid for tid in dict.fromkeys(trip_ids) if tid is not None and tid not in self._memo('_stops_raw')]
        for start in range(0, len(wanted), _STOPS_PRELOAD_CHUNK):
            chunk = wanted[start:start + _STOPS_PRELOAD_CHUNK]
            placeholders = ','.join(['?'] * len(chunk))
            q = (
                f"SELECT ts.trip_id, {_STOP_COLUMNS} "
                "FROM trip_stops ts "
                "LEFT JOIN stations st ON st.station_id = ts.station_id "
                f"WHERE ts.trip_id IN ({placeholders}) "
                "ORDER BY ts.trip_id ASC, ts.stop_seq ASC, ts.updated_at DESC"
            )
            with self._conn() as conn:
                rows = conn.execute(q, chunk).fetchall()
            for tid in chunk:
                self._memo('_stops_raw')[tid] = []
            for r in rows:
                self._memo('_stops_raw').setdefault(r['trip_id'], []).append(r)

    def build_map_feed(self, *args, **kwargs) -> dict[str, Any]:
        with self._build_scope():
            return self._build_map_feed(*args, **kwargs)

    def _build_map_feed(self, limit: int = 250, train_type: Optional[str] = None, active_only: bool = True, include_route: bool = False, use_cache: bool = True, bbox: Optional[tuple] = None) -> dict[str, Any]:
        now_ts = int(datetime.now(timezone.utc).timestamp())
        # The live map only needs trips that can plausibly be visible now.
        # Scanning thousands of ended/future trips and loading stops one by one
        # made cold map requests block at quiet hours.
        candidate_limit = min(max(800, int(limit or 250) * 3), 3000)
        rows = self._candidate_trips(limit=candidate_limit, active_window=active_only, now_ts=now_ts)
        filter_type = (train_type or '').upper().strip()
        trains = []
        stale_trains = []
        stats = {
            'candidates': len(rows),
            'accepted': 0,
            'rejected_no_stops': 0,
            'rejected_finished': 0,
            'rejected_stale': 0,
            'rejected_no_position': 0,
            'accepted_single_stop': 0,
            'accepted_multi_stop': 0,
        }
        self._preload_stops([trip['trip_id'] for trip in rows])
        for trip in rows:
            stops = self._load_stops(trip['trip_id'])
            if len(stops) < 1:
                item = self._position_without_stops(trip, now_ts)
                if not item:
                    stats['rejected_no_stops'] += 1
                    continue
            else:
                item = self._position_for_trip(trip, stops, now_ts)
            if not item:
                stats['rejected_no_position'] += 1
                continue
            if filter_type and item.get('type') != filter_type:
                continue
            if bbox:
                try:
                    min_lon, min_lat, max_lon, max_lat = bbox
                    if not (float(min_lat) <= float(item.get('lat')) <= float(max_lat) and float(min_lon) <= float(item.get('lon')) <= float(max_lon)):
                        continue
                except Exception:
                    pass
            if item['freshness'] == 'stale':
                stats['rejected_stale'] += 1
                stale_trains.append(item)
                continue
            if active_only and not item['active']:
                stats['rejected_finished'] += 1
                continue
            snapped_item = _snap_item_to_rail(item, require_for_low_confidence=True)
            if not snapped_item:
                stats['rejected_no_position'] += 1
                continue
            trains.append(snapped_item)
            if item.get('stop_count', 0) <= 1:
                stats['accepted_single_stop'] += 1
            else:
                stats['accepted_multi_stop'] += 1
            if len(trains) >= limit:
                break
        # Always merge recent liveboard/poller observations. The dashboard,
        # national board and map must count the same visible active trains.
        # Until real route geometry is available, segment estimates stay on
        # station anchors instead of synthetic straight-line midpoint markers.
        supplemental = self._liveboard_position_feed(limit=limit, train_type=train_type, active_only=active_only)
        by_id = {_canonical_vehicle_id(t.get('id'), t.get('shortname'), t.get('train_number')): t for t in trains if _canonical_vehicle_id(t.get('id'), t.get('shortname'), t.get('train_number'))}
        for item in supplemental:
            tid = _canonical_vehicle_id(item.get('id'), item.get('shortname'), item.get('train_number'))
            if not tid:
                continue
            # Prefer interpolated route positions over station anchors.
            by_id.setdefault(tid, item)
        trains = list(by_id.values())[:limit]
        source = 'db_interpolation_plus_liveboard'
        stale = False
        last_updated = None
        if not trains and stale_trains:
            trains = stale_trains[:limit]
            source = 'db_stale'
            stale = True
            last_updated = max((str(t.get('last_seen') or '') for t in trains), default='') or None
            for train in trains:
                train['active'] = False
        stats['supplemental_liveboard'] = len(supplemental)
        stats['estimated_before_merge'] = stats.get('accepted_multi_stop', 0) + stats.get('accepted_single_stop', 0)
        stats['interpolated_before_merge'] = stats.get('accepted_multi_stop', 0) + stats.get('accepted_single_stop', 0)

        stats['accepted'] = len(trains)
        stats['visible_count'] = len(trains)
        stats['unique_vehicle_count'] = len(trains)
        stats['source'] = source
        stats['position_strategy'] = 'liveboard_db_station_anchor'
        stats['stale'] = stale
        stats.setdefault('upstream_status', 'degraded' if stale else 'ok')
        stats.setdefault('data_status', 'stale' if stale else ('live' if trains else 'empty'))
        if last_updated:
            stats['last_updated'] = last_updated
        provenance = build_provenance(
            source=source,
            stale=stale,
            last_updated=last_updated,
            upstream_status=stats.get('upstream_status'),
            data_status=stats.get('data_status'),
            count=len(trains),
            contract='map_feed',
            notes=[
                'Mapfeed combines liveboard observations, local TrainDB station anchors and stale DB fallback when needed.'
            ],
        )
        stats['provenance'] = provenance
        return {
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'last_updated': last_updated,
            'count': len(trains),
            'trains': trains,
            'stats': stats,
            'meta': merge_provenance({'source': source, 'stale': stale}, provenance),
        }

    def _coords_by_station_id_or_name(self, station_id: Optional[str], station_name: Optional[str]) -> Optional[tuple[float, float]]:
        """Resolve station coordinates robustly across mixed iRail/local ids.

        This is intentionally defensive: existing databases may contain older
        zero-coordinate station rows created by the liveboard ingester. Zeroes
        are treated as missing, and the bundled stations.csv is used as a hard
        fallback so live train markers can still be rendered after the poller
        has collected liveboard rows.
        """
        cache_key = (station_id, station_name)
        if cache_key in self._memo('_coords_cache'):
            return self._memo('_coords_cache')[cache_key]
        result = self._resolve_coords(station_id, station_name)
        self._memo('_coords_cache')[cache_key] = result
        return result

    def _resolve_coords(self, station_id: Optional[str], station_name: Optional[str]) -> Optional[tuple[float, float]]:
        id_variants = sorted(_station_id_variants(station_id))
        clauses = []
        params: list[Any] = []
        if id_variants:
            placeholders = ','.join(['?'] * len(id_variants))
            clauses.append(f"station_id IN ({placeholders})")
            params.extend(id_variants)
            clauses.append(f"uic IN ({placeholders})")
            params.extend([v.rstrip('/').split('/')[-1].replace('BE.NMBS.', '') for v in id_variants])
        if station_name:
            clauses.append("LOWER(standard_name) = LOWER(?)")
            params.append(station_name)
            clauses.append("LOWER(name_fr) = LOWER(?)")
            params.append(station_name)
        if clauses:
            q = f"""
            SELECT lat, lon
            FROM stations
            WHERE ({' OR '.join(clauses)})
              AND lat IS NOT NULL AND lon IS NOT NULL
              AND lat != 0 AND lon != 0
            LIMIT 1
            """
            try:
                with self._conn() as conn:
                    row = conn.execute(q, params).fetchone()
                if row and _valid_belgian_coord(row['lat'], row['lon']):
                    return float(row['lat']), float(row['lon'])
            except Exception:
                pass

        csv_by_id, csv_by_name = _station_csv_index()
        for key in id_variants:
            if key in csv_by_id:
                return csv_by_id[key]
        if station_name:
            return csv_by_name.get(station_name.strip().casefold())
        return None

    def _liveboard_position_feed(self, limit: int, train_type: Optional[str] = None, active_only: bool = True) -> list[dict[str, Any]]:
        """Build train markers directly from recent local liveboard/poller data.

        This is the canonical local supplement for trains where the full route
        interpolation cannot be built yet. Rows are grouped per vehicle and the
        stop closest to the current clock position is selected. That prevents
        the old behaviour where the first stop of a route could be used as the
        marker anchor, making trains appear stuck at their origin station.
        """
        now_ts = int(datetime.now(timezone.utc).timestamp())
        cutoff_iso = datetime.fromtimestamp(now_ts - LIVE_MAX_AGE_S, timezone.utc).isoformat()
        q = """
        SELECT
            t.trip_id, t.vehicle_id, t.shortname, t.train_number, t.train_type,
            t.origin_id, t.dest_id, t.first_seen, t.last_seen, t.poll_count,
            t.direction,
            ts.stop_seq, ts.station_id, ts.standard_name,
            ts.sched_arr_ts, ts.sched_dep_ts, ts.arrival_delay, ts.departure_delay,
            ts.left_station, ts.platform_current, ts.platform_scheduled, ts.updated_at,
            ts.occupancy, ts.occupancy_level,
            st.lat AS station_lat, st.lon AS station_lon,
            ds.lat AS dest_lat, ds.lon AS dest_lon, ds.standard_name AS dest_name,
            os.standard_name AS origin_name
        FROM trips t
        JOIN trip_stops ts ON ts.trip_id = t.trip_id
        LEFT JOIN stations st ON st.station_id = ts.station_id OR LOWER(st.standard_name) = LOWER(ts.standard_name)
        LEFT JOIN stations ds ON ds.station_id = t.dest_id
        LEFT JOIN stations os ON os.station_id = t.origin_id
        -- trips.last_seen is NOT NULL, dus gelijk aan de vroegere
        -- COALESCE(t.last_seen, ts.updated_at), maar bruikbaar voor de index.
        WHERE t.last_seen >= ?
        ORDER BY t.last_seen DESC, t.trip_id DESC, ts.stop_seq ASC
        LIMIT ?
        """
        try:
            with self._conn() as conn:
                rows = [dict(r) for r in conn.execute(q, (cutoff_iso, max(limit * 24, 3000))).fetchall()]
        except Exception:
            return []

        by_vehicle: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            vid = _canonical_vehicle_id(row.get('vehicle_id'), row.get('shortname'), row.get('train_number'))
            if not vid:
                continue
            by_vehicle.setdefault(vid, []).append(row)

        def event_times(row: dict[str, Any]) -> tuple[Optional[int], Optional[int]]:
            arr = int(row.get('sched_arr_ts') or 0) + int(row.get('arrival_delay') or 0) if row.get('sched_arr_ts') else None
            dep = int(row.get('sched_dep_ts') or 0) + int(row.get('departure_delay') or 0) if row.get('sched_dep_ts') else None
            return arr, dep

        def context_is_live(
            current: dict[str, Any],
            previous: Optional[dict[str, Any]],
            upcoming: Optional[dict[str, Any]],
        ) -> bool:
            events: list[int] = []
            for row in (current, previous, upcoming):
                if not row:
                    continue
                arr, dep = event_times(row)
                events.extend(ts for ts in (arr, dep) if ts)
            if not events:
                return False
            if max(events) < now_ts - ENDED_GRACE_S:
                return False
            if min(events) > now_ts + FUTURE_WINDOW_S:
                return False
            if previous and upcoming:
                _, start_dep = event_times(previous)
                end_arr, _ = event_times(upcoming)
                start_ts = start_dep or event_times(previous)[0]
                end_ts = end_arr or event_times(upcoming)[1]
                if start_ts and end_ts and end_ts - start_ts > MAX_LIVE_SEGMENT_S:
                    return False
                if start_ts and end_ts and start_ts <= now_ts <= end_ts + ENDED_GRACE_S:
                    return True
                return False
            marker_arr, marker_dep = event_times(current)
            marker_ts = marker_dep or marker_arr
            return bool(marker_ts and now_ts - ENDED_GRACE_S <= marker_ts <= now_ts + FUTURE_WINDOW_S)

        def choose_context(stop_rows: list[dict[str, Any]]) -> tuple[dict[str, Any], Optional[dict[str, Any]], Optional[dict[str, Any]]]:
            ordered = sorted(stop_rows, key=lambda r: int(r.get('stop_seq') or 0))
            previous = None
            upcoming = None
            dwell = None
            for row in ordered:
                arr, dep = event_times(row)
                if arr and dep and arr <= now_ts <= dep + 90:
                    dwell = row
                    break
                marker_ts = dep or arr
                if marker_ts and marker_ts <= now_ts:
                    previous = row
                elif marker_ts and marker_ts > now_ts and upcoming is None:
                    upcoming = row
            if dwell:
                idx = ordered.index(dwell)
                return dwell, ordered[idx - 1] if idx > 0 else None, ordered[idx + 1] if idx + 1 < len(ordered) else None
            if previous:
                idx = ordered.index(previous)
                return previous, previous, upcoming or (ordered[idx + 1] if idx + 1 < len(ordered) else None)
            return ordered[0], None, ordered[1] if len(ordered) > 1 else None

        def coords_for(row: Optional[dict[str, Any]]) -> Optional[tuple[float, float]]:
            if not row:
                return None
            lat = row.get('station_lat')
            lon = row.get('station_lon')
            if not _valid_belgian_coord(lat, lon):
                resolved = self._coords_by_station_id_or_name(row.get('station_id'), row.get('standard_name'))
                if resolved:
                    return resolved
                return None
            return float(lat), float(lon)

        trains: list[dict[str, Any]] = []
        filter_type = (train_type or '').upper().strip()
        for vehicle_id, stop_rows in by_vehicle.items():
            if len(trains) >= limit:
                break
            current, previous, upcoming = choose_context(stop_rows)
            ttype = _normalize_type(current.get('train_type'), current.get('shortname') or str(vehicle_id))
            if filter_type and ttype != filter_type:
                continue
            if len(stop_rows) == 1:
                continue
            if not context_is_live(current, previous, upcoming):
                continue

            current_coords = coords_for(current)
            prev_coords = coords_for(previous) or current_coords
            next_coords = coords_for(upcoming)
            if not current_coords:
                continue

            lat_f, lon_f = current_coords
            status = 'at_station'
            source = 'liveboard_station_anchor'
            segment_pct = 0
            platform = current.get('platform_current') or current.get('platform_scheduled') or ''

            if previous and upcoming and prev_coords and next_coords:
                _, start_dep = event_times(previous)
                end_arr, _ = event_times(upcoming)
                start_ts = start_dep or event_times(previous)[0]
                end_ts = end_arr or event_times(upcoming)[1]
                if start_ts and end_ts and end_ts > start_ts:
                    pct = max(0.0, min(1.0, (now_ts - start_ts) / (end_ts - start_ts)))
                    lat_f, lon_f = _segment_station_anchor(prev_coords, next_coords, pct)
                    status = 'estimated'
                    source = 'segment_station_anchor'
                    segment_pct = int(round(pct * 100))
                    platform = upcoming.get('platform_current') or upcoming.get('platform_scheduled') or platform
            elif upcoming and next_coords:
                # Without a previous stop and a bounded next arrival we cannot
                # know the train's location on the rail corridor. Keep the
                # marker on the observed station instead of nudging it along a
                # straight line that may fall beside the actual railway.
                source = 'liveboard_station_anchor'
                status = 'at_station'
                segment_pct = 0

            delay = _current_map_delay_seconds(
                current=current,
                previous=previous,
                upcoming=upcoming,
            )
            origin_name = _clean_station_label(current.get('origin_name'), self._station_name_for_trip_endpoint(current.get('trip_id'), 'first'))
            destination_name = _clean_station_label(
                self._station_name_for_trip_endpoint(current.get('trip_id'), 'last'),
                current.get('dest_name'),
                current.get('direction'),
                (stop_rows[-1].get('standard_name') if stop_rows else None),
            )
            if destination_name and current.get('standard_name') and str(destination_name).casefold() == str(current.get('standard_name')).casefold():
                destination_name = _clean_station_label(current.get('direction'), self._station_name_for_trip_endpoint(current.get('trip_id'), 'last'))
            if origin_name and destination_name and str(origin_name).casefold() == str(destination_name).casefold():
                origin_name = _clean_station_label((previous or {}).get('standard_name'), self._station_name_for_trip_endpoint(current.get('trip_id'), 'first'))
                if origin_name and destination_name and str(origin_name).casefold() == str(destination_name).casefold():
                    origin_name = None

            occupancy, occupancy_source = _occupancy_value(
                current.get('occupancy'), current.get('occupancy_level'),
                (upcoming or {}).get('occupancy'), (upcoming or {}).get('occupancy_level'),
                train_type=ttype,
                sched_dep_ts=(upcoming or current).get('sched_dep_ts'),
            )

            item = {
                'id': vehicle_id,
                'shortname': current.get('shortname') or current.get('train_number') or vehicle_id,
                'train_number': current.get('train_number') or _vehicle_number(current.get('shortname') or '', str(vehicle_id)),
                'type': ttype,
                'lat': round(lat_f, 6),
                'lon': round(lon_f, 6),
                'status': status,
                'active': True,
                'delay': delay,
                'delay_bucket': _delay_bucket(delay),
                'origin': origin_name,
                'destination': destination_name,
                'direction': destination_name,
                'sched_dep_ts': (upcoming or current).get('sched_dep_ts'),
                'sched_arr_ts': (upcoming or current).get('sched_arr_ts'),
                'time': _seconds_to_hhmm((upcoming or current).get('sched_dep_ts')),
                'departure_time': _seconds_to_hhmm((upcoming or current).get('sched_dep_ts')),
                'origin_id': current.get('origin_id'),
                'destination_id': current.get('dest_id'),
                'previous_stop': (previous or current).get('standard_name'),
                'next_stop': (upcoming or {}).get('standard_name') or destination_name,
                'platform': platform,
                'first_seen': current.get('first_seen'),
                'last_seen': current.get('last_seen') or current.get('updated_at'),
                'freshness': 'live',
                'freshness_s': 0,
                'poll_count': int(current.get('poll_count') or 0),
                'position_source': source,
                'segment_pct': segment_pct,
                'trip_id': current.get('trip_id'),
                'stop_count': len(stop_rows),
                'occupancy': occupancy,
                'occupancy_source': occupancy_source,
                'position_confidence': 'low' if 'anchor' in source else 'medium',
            }
            snapped_item = _snap_item_to_rail(item, require_for_low_confidence=True)
            if snapped_item:
                trains.append(snapped_item)
        return trains


    def _position_without_stops(self, trip: dict[str, Any], now_ts: int) -> Optional[dict[str, Any]]:
        """Last-resort active marker for trips that have not yet received stops.

        This keeps map count and visible markers consistent. It is explicitly
        tagged as low confidence and is replaced automatically as soon as the
        poller enriches the vehicle with real stops.
        """
        freshness, freshness_s = _freshness(trip.get('last_seen'))
        if freshness == 'stale':
            return None
        lat = lon = None
        source = 'trip_coords_low_confidence'
        if _valid_belgian_coord(trip.get('lat'), trip.get('lon')):
            lat = float(trip.get('lat'))
            lon = float(trip.get('lon'))
        else:
            meta = self._station_lookup(trip.get('origin_id')) or self._station_lookup(trip.get('dest_id'))
            if meta and _valid_belgian_coord(meta.get('lat'), meta.get('lon')):
                lat = float(meta.get('lat'))
                lon = float(meta.get('lon'))
                source = 'endpoint_anchor_low_confidence'
        if lat is None or lon is None:
            return None
        ttype = _normalize_type(trip.get('train_type'), trip.get('shortname') or '')
        occupancy, occupancy_source = _occupancy_value(train_type=ttype, sched_dep_ts=trip.get('min_ts'))
        item = {
            'id': trip.get('vehicle_id'),
            'shortname': trip.get('shortname'),
            'train_number': trip.get('train_number') or _vehicle_number(trip.get('shortname') or '', trip.get('vehicle_id') or ''),
            'type': ttype,
            'lat': round(float(lat), 6),
            'lon': round(float(lon), 6),
            'status': 'estimated',
            'active': True,
            'delay': _best_delay_seconds(trip.get('peak_delay')),
            'delay_bucket': _delay_bucket(_best_delay_seconds(trip.get('peak_delay'))),
            'origin': _clean_station_label((self._station_lookup(trip.get('origin_id')) or {}).get('standard_name')),
            'destination': _clean_station_label((self._station_lookup(trip.get('dest_id')) or {}).get('standard_name'), trip.get('direction')),
            'direction': _clean_station_label((self._station_lookup(trip.get('dest_id')) or {}).get('standard_name'), trip.get('direction')),
            'sched_dep_ts': trip.get('min_ts'),
            'sched_arr_ts': trip.get('max_ts'),
            'time': _seconds_to_hhmm(trip.get('min_ts')),
            'departure_time': _seconds_to_hhmm(trip.get('min_ts')),
            'origin_id': trip.get('origin_id'),
            'destination_id': trip.get('dest_id'),
            'previous_stop': None,
            'next_stop': _clean_station_label((self._station_lookup(trip.get('dest_id')) or {}).get('standard_name'), trip.get('direction')),
            'platform': '',
            'first_seen': trip.get('first_seen'),
            'last_seen': trip.get('last_seen'),
            'freshness': freshness,
            'freshness_s': freshness_s,
            'poll_count': int(trip.get('poll_count') or 0),
            'position_source': source,
            'position_confidence': 'low',
            'segment_pct': None,
            'trip_id': trip.get('trip_id'),
            'stop_count': 0,
            'occupancy': occupancy,
            'occupancy_source': occupancy_source,
        }
        return _snap_item_to_rail(item, require_for_low_confidence=True)

    def get_train_detail(self, vehicle_id: str) -> Optional[dict[str, Any]]:
        with self._build_scope():
            return self._get_train_detail(vehicle_id)

    def _get_train_detail(self, vehicle_id: str) -> Optional[dict[str, Any]]:
        rows = self._candidate_trips(limit=1000, vehicle_id=vehicle_id)
        now_ts = int(datetime.now(timezone.utc).timestamp())
        for trip in rows:
            stops = self._load_stops(trip['trip_id'])
            if len(stops) < 1:
                continue
            item = self._position_for_trip(trip, stops, now_ts, include_stops=True)
            if item:
                return item
        return None

    def _candidate_trips(
        self,
        limit: int = 1000,
        vehicle_id: Optional[str] = None,
        *,
        active_window: bool = False,
        now_ts: Optional[int] = None,
    ):
        params = []
        where = ''
        having = ''
        if vehicle_id:
            where = 'WHERE t.vehicle_id = ?'
            params.append(vehicle_id)
        elif active_window:
            now_value = int(now_ts or datetime.now(timezone.utc).timestamp())
            cutoff_iso = datetime.fromtimestamp(now_value - LIVE_MAX_AGE_S, timezone.utc).isoformat()
            # Include currently plausible trips and recently-polled rows with
            # incomplete stop timing. Finished trips and next-day schedule rows
            # are excluded before the per-trip stop lookups begin.
            having = '''
        HAVING (
            (
                MAX(COALESCE(ts.sched_arr_ts, ts.sched_dep_ts)) IS NOT NULL
                AND MAX(COALESCE(ts.sched_arr_ts, ts.sched_dep_ts)) >= ?
                AND MIN(COALESCE(ts.sched_dep_ts, ts.sched_arr_ts)) <= ?
            )
            OR COALESCE(t.last_seen, '') >= ?
        )
        '''
            params.extend([now_value - ENDED_GRACE_S, now_value + FUTURE_WINDOW_S, cutoff_iso])
            # Prefilter voor de JOIN/GROUP BY: zonder deze grens aggregeerde de
            # query de volledige rittenhistoriek (8-17 s op productie). Elke rit
            # die de HAVING-voorwaarde haalt, valt binnen deze superset.
            min_trip_date = (
                datetime.fromtimestamp(now_value, _BEL_TZ) - timedelta(days=CANDIDATE_TRIP_DATE_MARGIN_DAYS)
            ).date().isoformat()
            where = 'WHERE (t.trip_date >= ? OR t.last_seen >= ?)'
            params[:0] = [min_trip_date, cutoff_iso]
        q = f'''
        SELECT t.trip_id, t.vehicle_id, t.shortname, t.train_number, t.train_type,
               t.origin_id, t.dest_id, t.first_seen, t.last_seen, t.poll_count,
               t.lat, t.lon, t.direction,
               MIN(COALESCE(ts.sched_dep_ts, ts.sched_arr_ts)) AS min_ts,
               MAX(COALESCE(ts.sched_arr_ts, ts.sched_dep_ts)) AS max_ts,
               COUNT(DISTINCT ts.stop_seq) AS stop_count,
               MAX(MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0)) AS peak_delay
        FROM trips t
        LEFT JOIN trip_stops ts ON ts.trip_id = t.trip_id
        {where}
        GROUP BY t.trip_id
        {having}
        ORDER BY t.last_seen DESC, max_ts DESC
        LIMIT ?
        '''
        params.append(int(limit))
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(q, params).fetchall()]

    def _station_lookup(self, station_id: Optional[str]):
        if not station_id:
            return None
        if station_id in self._memo('_station_cache'):
            cached = self._memo('_station_cache')[station_id]
            return dict(cached) if cached is not None else None
        result = self._resolve_station(station_id)
        self._memo('_station_cache')[station_id] = result
        return dict(result) if result is not None else None

    def _resolve_station(self, station_id: str):
        variants = sorted(_station_id_variants(station_id))
        if not variants:
            variants = [station_id]
        placeholders = ','.join(['?'] * len(variants))
        uics = [v.rstrip('/').split('/')[-1].replace('BE.NMBS.', '') for v in variants]
        try:
            with self._conn() as conn:
                row = conn.execute(
                    f'''
                    SELECT station_id, standard_name, lat, lon
                    FROM stations
                    WHERE station_id IN ({placeholders})
                       OR uic IN ({placeholders})
                    ORDER BY CASE WHEN lat IS NOT NULL AND lon IS NOT NULL AND lat != 0 AND lon != 0 THEN 0 ELSE 1 END
                    LIMIT 1
                    ''',
                    (*variants, *uics),
                ).fetchone()
            if row:
                return dict(row)
        except Exception:
            pass

        # Hard fallback: bundled iRail stations.csv. This mostly guarantees
        # coordinates even when the runtime DB still contains older mixed ids.
        csv_by_id, _ = _station_csv_index()
        for key in variants:
            coords = csv_by_id.get(key)
            if coords:
                return {
                    'station_id': station_id,
                    'standard_name': None,
                    'lat': coords[0],
                    'lon': coords[1],
                }
        return None

    def _station_name_for_trip_endpoint(self, trip_id: Any, prefer: str = 'last') -> Optional[str]:
        """Return a usable route endpoint name from trip stops.

        The map hover label should never depend solely on trips.dest_id joins:
        older DB rows can store iRail ids in different notations. The ordered
        stops table is the most reliable route-label source.
        """
        if trip_id in (None, ''):
            return None
        cache_key = (trip_id, prefer)
        if cache_key in self._memo('_endpoint_cache'):
            return self._memo('_endpoint_cache')[cache_key]
        result = self._resolve_endpoint_name(trip_id, prefer)
        self._memo('_endpoint_cache')[cache_key] = result
        return result

    def _resolve_endpoint_name(self, trip_id: Any, prefer: str) -> Optional[str]:
        raw = self._memo('_stops_raw').get(trip_id)
        if raw is not None:
            named = [r for r in raw if r['standard_name'] is not None and str(r['standard_name']).strip() != '']
            if not named:
                return None
            if prefer == 'last':
                max_seq = max(r['stop_seq'] for r in named)
                row = next(r for r in named if r['stop_seq'] == max_seq)
            else:
                row = named[0]
            return str(row['standard_name'])
        order = 'DESC' if prefer == 'last' else 'ASC'
        try:
            with self._conn() as conn:
                row = conn.execute(
                    f'''
                    SELECT standard_name
                    FROM trip_stops
                    WHERE trip_id = ? AND standard_name IS NOT NULL AND TRIM(standard_name) != ''
                    ORDER BY stop_seq {order}
                    LIMIT 1
                    ''',
                    (trip_id,),
                ).fetchone()
            if row and row['standard_name']:
                return str(row['standard_name'])
        except Exception:
            pass
        return None

    def _load_stops(self, trip_id: int):
        raw = self._memo('_stops_raw').get(trip_id)
        if raw is None:
            q = (
                f"SELECT {_STOP_COLUMNS} "
                "FROM trip_stops ts "
                "LEFT JOIN stations st ON st.station_id = ts.station_id "
                "WHERE ts.trip_id = ? "
                "ORDER BY ts.stop_seq ASC, ts.updated_at DESC"
            )
            with self._conn() as conn:
                raw = conn.execute(q, (trip_id,)).fetchall()
        dedup = {}
        for r in raw:
            seq = int(r['stop_seq'] or 0)
            if seq in dedup:
                continue
            item = dict(r)
            item.pop('trip_id', None)
            if not _valid_belgian_coord(item.get('station_lat'), item.get('station_lon')):
                coords = self._coords_by_station_id_or_name(item.get('station_id'), item.get('standard_name'))
                if coords:
                    item['station_lat'], item['station_lon'] = coords
            dedup[seq] = item
        return [dedup[k] for k in sorted(dedup.keys())]

    def _position_for_trip(self, trip: dict[str, Any], stops: list[dict[str, Any]], now_ts: int, include_stops: bool = False):
        freshness, freshness_s = _freshness(trip.get('last_seen'))
        min_ts = int(trip.get('min_ts') or 0)
        max_ts = int(trip.get('max_ts') or 0)
        if freshness == 'stale':
            return None
        if max_ts and max_ts < now_ts - ENDED_GRACE_S:
            return None
        if min_ts and min_ts > now_ts + FUTURE_WINDOW_S:
            return None

        origin_meta = self._station_lookup(trip.get('origin_id'))
        dest_meta = self._station_lookup(trip.get('dest_id'))

        prev_stop = None
        next_stop = None
        dwell_stop = None
        for s in stops:
            arr = int(s.get('sched_arr_ts') or 0) + int(s.get('arrival_delay') or 0) if s.get('sched_arr_ts') else None
            dep = int(s.get('sched_dep_ts') or 0) + int(s.get('departure_delay') or 0) if s.get('sched_dep_ts') else None
            if arr and dep and arr <= now_ts <= dep + 120:
                dwell_stop = s
                break
            event_ts = dep or arr or int(s.get('sched_dep_ts') or 0) or int(s.get('sched_arr_ts') or 0)
            if not event_ts:
                continue
            if event_ts <= now_ts or int(s.get('left_station') or 0) == 1:
                prev_stop = s
            else:
                next_stop = s
                break

        lat = lon = None
        source = None
        segment_pct = None
        status = 'unknown'
        platform = None
        delay = _current_map_delay_seconds(
            previous=prev_stop,
            upcoming=next_stop,
            dwell=dwell_stop,
            fallback=(trip.get('peak_delay') if not stops else None),
        )

        if len(stops) < 2 and trip.get('lat') not in (None, '') and trip.get('lon') not in (None, ''):
            try:
                lat = float(trip['lat'])
                lon = float(trip['lon'])
                source = 'trip_coords'
                status = 'live'
            except Exception:
                lat = lon = None

        if dwell_stop and lat is None and dwell_stop.get('station_lat') not in (None, '') and dwell_stop.get('station_lon') not in (None, '') and freshness_s is not None and freshness_s <= DWELL_WINDOW_S:
            lat = float(dwell_stop['station_lat'])
            lon = float(dwell_stop['station_lon'])
            source = 'station_dwell'
            segment_pct = 100
            status = 'at_station'
            platform = dwell_stop.get('platform_current') or dwell_stop.get('platform_scheduled')

        if lat is None and prev_stop and next_stop and prev_stop.get('station_lat') not in (None, '') and prev_stop.get('station_lon') not in (None, '') and next_stop.get('station_lat') not in (None, '') and next_stop.get('station_lon') not in (None, ''):
            start_ts = _first_present_int(prev_stop.get('sched_dep_ts'), prev_stop.get('sched_arr_ts')) + _first_present_int(prev_stop.get('departure_delay'), prev_stop.get('arrival_delay'))
            end_ts = _first_present_int(next_stop.get('sched_arr_ts'), next_stop.get('sched_dep_ts')) + _first_present_int(next_stop.get('arrival_delay'), next_stop.get('departure_delay'))
            if start_ts and end_ts and end_ts > start_ts:
                pct = max(0.0, min(1.0, (now_ts - start_ts) / (end_ts - start_ts)))
                prev_coords = (float(prev_stop['station_lat']), float(prev_stop['station_lon']))
                next_coords = (float(next_stop['station_lat']), float(next_stop['station_lon']))
                lat, lon = _segment_station_anchor(prev_coords, next_coords, pct)
                source = 'segment_station_anchor'
                status = 'estimated'
                segment_pct = int(round(pct * 100))
                platform = next_stop.get('platform_current') or next_stop.get('platform_scheduled')

        if lat is None and len(stops) == 1:
            only = stops[0]
            if only.get('station_lat') not in (None, '') and only.get('station_lon') not in (None, ''):
                lat = float(only['station_lat'])
                lon = float(only['station_lon'])
                source = 'observed_station'
                platform = only.get('platform_current') or only.get('platform_scheduled')
                delay = _current_map_delay_seconds(current=only, fallback=trip.get('peak_delay'))
                left = int(only.get('left_station') or 0) == 1
                status = 'moving' if left else 'at_station'
                segment_pct = 0 if left else 100
                if left and dest_meta and dest_meta.get('lat') not in (None, '') and dest_meta.get('lon') not in (None, ''):
                    lat = (lat + float(dest_meta['lat'])) / 2.0
                    lon = (lon + float(dest_meta['lon'])) / 2.0
                    source = 'single_stop_midpoint'
                    segment_pct = 35

        if len(stops) == 1 and source in {'station_dwell', 'observed_station', 'single_stop_midpoint'}:
            # A single liveboard stop is a station-call observation, not a
            # drawable live train position. Keep it out of visible train counts
            # unless the trip itself supplied actual vehicle coordinates.
            return None

        if lat is None and freshness_s is not None and freshness_s <= DWELL_WINDOW_S and origin_meta and origin_meta.get('lat') not in (None, '') and origin_meta.get('lon') not in (None, ''):
            lat = float(origin_meta['lat'])
            lon = float(origin_meta['lon'])
            source = 'origin_station'
            status = 'scheduled'
            segment_pct = 0

        if lat is None or lon is None:
            return None

        active = True
        if freshness_s is None or freshness_s > LIVE_MAX_AGE_S:
            active = False
        if max_ts and max_ts < now_ts - ENDED_GRACE_S:
            active = False
        if len(stops) >= 2 and next_stop is None and source not in {'trip_coords', 'station_dwell'}:
            active = False

        origin_label = _clean_station_label((origin_meta or {}).get('standard_name'), self._station_name_for_trip_endpoint(trip.get('trip_id'), 'first'), (stops[0].get('standard_name') if stops else None))
        destination_label = _clean_station_label(self._station_name_for_trip_endpoint(trip.get('trip_id'), 'last'), (dest_meta or {}).get('standard_name'), trip.get('direction'), (stops[-1].get('standard_name') if stops else None))
        if origin_label and destination_label and str(origin_label).casefold() == str(destination_label).casefold():
            origin_label = _clean_station_label((prev_stop or {}).get('standard_name'), (stops[0].get('standard_name') if stops else None))
            if origin_label and destination_label and str(origin_label).casefold() == str(destination_label).casefold():
                origin_label = None

        occ_candidates = []
        for stop in (next_stop, prev_stop, dwell_stop, stops[0] if stops else None):
            if stop:
                occ_candidates.extend([stop.get('occupancy'), stop.get('occupancy_level')])
        occupancy, occupancy_source = _occupancy_value(*occ_candidates, train_type=_normalize_type(trip.get('train_type'), trip.get('shortname') or ''), sched_dep_ts=((next_stop or prev_stop or (stops[0] if stops else {})).get('sched_dep_ts') if stops else None))

        item = {
            'id': trip.get('vehicle_id'),
            'shortname': trip.get('shortname'),
            'train_number': trip.get('train_number') or _vehicle_number(trip.get('shortname') or '', trip.get('vehicle_id') or ''),
            'type': _normalize_type(trip.get('train_type'), trip.get('shortname') or ''),
            'lat': round(float(lat), 6),
            'lon': round(float(lon), 6),
            'status': status,
            'active': active,
            'delay': delay,
            'delay_bucket': _delay_bucket(delay),
            'origin': origin_label,
            'destination': destination_label,
            'direction': destination_label,
            'sched_dep_ts': (next_stop or prev_stop or (stops[0] if stops else {})).get('sched_dep_ts') if stops else None,
            'sched_arr_ts': (next_stop or prev_stop or (stops[-1] if stops else {})).get('sched_arr_ts') if stops else None,
            'time': _seconds_to_hhmm(((next_stop or prev_stop or (stops[0] if stops else {})).get('sched_dep_ts') if stops else None)),
            'departure_time': _seconds_to_hhmm(((next_stop or prev_stop or (stops[0] if stops else {})).get('sched_dep_ts') if stops else None)),
            'origin_id': trip.get('origin_id'),
            'destination_id': trip.get('dest_id'),
            'previous_stop': prev_stop.get('standard_name') if prev_stop else (stops[0].get('standard_name') if len(stops) == 1 else None),
            'next_stop': next_stop.get('standard_name') if next_stop else ((dest_meta or {}).get('standard_name') if len(stops) == 1 and source in {'single_stop_midpoint'} else None),
            'platform': platform,
            'first_seen': trip.get('first_seen'),
            'last_seen': trip.get('last_seen'),
            'freshness': freshness,
            'freshness_s': freshness_s,
            'poll_count': int(trip.get('poll_count') or 0),
            'position_source': source,
            'segment_pct': segment_pct,
            'trip_id': trip.get('trip_id'),
            'stop_count': len(stops),
            'occupancy': occupancy,
            'occupancy_source': occupancy_source,
            'position_confidence': 'medium' if source == 'trip_coords' else 'low',
        }
        item = _snap_item_to_rail(item, require_for_low_confidence=True)
        if item is None:
            return None
        if include_stops:
            item['stops'] = stops
        return item
