from __future__ import annotations

import asyncio
import json
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from starlette.websockets import WebSocket, WebSocketDisconnect
from zoneinfo import ZoneInfo

from .realtime_runtime.models import normalize_delay_seconds
from .realtime_runtime.snapshots import runtime_snapshot_store

log = logging.getLogger("spoortrack.map")
BEL_TZ = ZoneInfo("Europe/Brussels")

@dataclass
class RouteStop:
    station: str
    lat: Optional[float]
    lon: Optional[float]
    sched_arrival: Optional[str] = None
    sched_departure: Optional[str] = None
    departure_delay_min: int = 0
    arrival_delay_min: int = 0
    platform_sched: str = ""
    platform_actual: str = ""

@dataclass
class RouteCacheEntry:
    train_id: str
    loaded_at: datetime
    origin: str = ""
    destination: str = ""
    line_id: str = ""
    category: str = ""
    stops: list[RouteStop] = field(default_factory=list)

class RouteCache:
    def __init__(self, ttl_minutes: int = 45):
        self.ttl = timedelta(minutes=ttl_minutes)
        self._items: dict[str, RouteCacheEntry] = {}
        self._lock = asyncio.Lock()
    async def get(self, train_id: str) -> Optional[RouteCacheEntry]:
        async with self._lock:
            item = self._items.get(train_id)
            if not item:
                return None
            if datetime.now(BEL_TZ) - item.loaded_at > self.ttl:
                self._items.pop(train_id, None)
                return None
            return item
    async def put(self, item: RouteCacheEntry) -> None:
        async with self._lock:
            self._items[item.train_id] = item
            now = datetime.now(BEL_TZ)
            for key in list(self._items.keys()):
                if now - self._items[key].loaded_at > self.ttl:
                    self._items.pop(key, None)

class MapSnapshotBuilder:
    def __init__(self, *, fetch_all_vehicles: Callable[[], Any], fetch_vehicle: Callable[[str, Optional[str]], Any], fetch_stations_list: Callable[[], Any], fetch_station_info: Callable[[str, Optional[str]], Any]):
        self.fetch_all_vehicles = fetch_all_vehicles
        self.fetch_vehicle = fetch_vehicle
        self.fetch_stations_list = fetch_stations_list
        self.fetch_station_info = fetch_station_info
        self.route_cache = RouteCache()
        self._stations_cache: dict[str, tuple[float, float]] = {}
        self._stations_id_to_name: dict[str, str] = {}
        self._stations_loaded_at: Optional[datetime] = None
        self._stations_lock = asyncio.Lock()
        self._snapshot_lock = asyncio.Lock()
        self._snapshot_cache: Optional[dict[str, Any]] = None
        self._snapshot_cache_at: Optional[datetime] = None
    async def ensure_station_cache(self) -> None:
        async with self._stations_lock:
            if self._stations_cache and self._stations_loaded_at and datetime.now(BEL_TZ) - self._stations_loaded_at < timedelta(hours=6):
                return
            stations = await self.fetch_stations_list()
            geo = {}
            id_to_name = {}
            for s in stations or []:
                name = (s.get("standard_name") or s.get("name_nl") or "").strip()
                sid = (s.get("station_id") or "").strip()
                lat = _to_float(s.get("lat")); lon = _to_float(s.get("lon"))
                if not name or lat is None or lon is None:
                    continue
                geo[name] = (lat, lon)
                if sid:
                    id_to_name[sid] = name
            self._stations_cache = geo
            self._stations_id_to_name = id_to_name
            self._stations_loaded_at = datetime.now(BEL_TZ)
    async def station_features(self) -> list[dict[str, Any]]:
        await self.ensure_station_cache()
        features = []
        for name, (lat, lon) in self._stations_cache.items():
            features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {"id": f"station::{name}", "station_id": self.station_name_to_id(name), "name": name, "kind": "station"}})
        return features
    def station_name_to_id(self, name: str) -> str:
        for sid, n in self._stations_id_to_name.items():
            if n == name:
                return sid
        return name
    def station_id_to_name(self, station_id_or_name: str) -> str:
        return self._stations_id_to_name.get(station_id_or_name, station_id_or_name)
    async def build_snapshot(self) -> dict[str, Any]:
        # Multiple websocket clients may ask for the same snapshot at almost
        # the same moment. Coalesce these reads so we do not hammer the DB or
        # external fallback layers when browsers reconnect.
        now = datetime.now(BEL_TZ)
        if self._snapshot_cache and self._snapshot_cache_at and (now - self._snapshot_cache_at).total_seconds() < 3:
            return self._snapshot_cache
        async with self._snapshot_lock:
            now = datetime.now(BEL_TZ)
            if self._snapshot_cache and self._snapshot_cache_at and (now - self._snapshot_cache_at).total_seconds() < 3:
                return self._snapshot_cache
            await self.ensure_station_cache()
            raw_payload = await self.fetch_all_vehicles()
            raw = self._unwrap_vehicle_payload(raw_payload)
            features = []
            for train in raw:
                if not isinstance(train, dict):
                    continue
                feature = await self._build_train_feature(train)
                if feature:
                    features.append(feature)
            payload = {"type": "FeatureCollection", "features": features, "generated_at": datetime.now(BEL_TZ).isoformat(), "count": len(features)}
            self._snapshot_cache = payload
            self._snapshot_cache_at = datetime.now(BEL_TZ)
            return payload

    def _unwrap_vehicle_payload(self, payload: Any) -> list[dict[str, Any]]:
        """Accept both plain lists and REST envelopes from /api/map/live.

        Older code iterated over the dict keys when the backend returned
        {timestamp,count,trains}, which resulted in an empty/invalid websocket
        snapshot. The websocket must always work from the same train list as
        the REST live-map endpoint.
        """
        if payload is None:
            return []
        if isinstance(payload, list):
            return [x for x in payload if isinstance(x, dict)]
        if isinstance(payload, dict):
            for key in ("trains", "vehicles", "rows", "data", "items"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [x for x in value if isinstance(x, dict)]
            if payload.get("type") == "FeatureCollection" and isinstance(payload.get("features"), list):
                trains = []
                for feature in payload.get("features") or []:
                    if not isinstance(feature, dict):
                        continue
                    coords = ((feature.get("geometry") or {}).get("coordinates") or [])
                    props = feature.get("properties") or {}
                    if len(coords) >= 2:
                        trains.append({**props, "lon": coords[0], "lat": coords[1]})
                return trains
        return []
    async def _build_train_feature(self, train: dict[str, Any]) -> Optional[dict[str, Any]]:
        train_id = _normalize_train_id(train.get("trainNum") or train.get("id") or "")
        lat = _to_float(train.get("lat")); lon = _to_float(train.get("lon"))
        if not train_id or lat is None or lon is None:
            return None
        route = await self.route_cache.get(train_id)
        previous_station = train.get("previous_stop") or ""; next_station = train.get("next_stop") or ""
        origin = (train.get("origin") or train.get("from") or "").strip()
        destination = (train.get("destination") or train.get("to") or train.get("direction") or "").strip()
        category = (train.get("type") or _detect_category(train_id)).strip() or "?"; line_id = _derive_line_id(train_id, category); bearing = None; status = train.get("status") or "running"
        if route and route.stops:
            origin = origin or route.origin
            destination = destination or route.destination
            category = route.category or category; line_id = route.line_id or line_id
            route_prev, route_next, bearing = _find_segment_context(lat, lon, route.stops)
            previous_station = previous_station or route_prev
            next_station = next_station or route_next
        else:
            next_station = next_station or destination or ""
        delay_sec = normalize_delay_seconds(train)
        delay_min = round(delay_sec / 60)
        if delay_min >= 10: status = "delayed"
        props = {"id": train_id, "train_no": train_id, "category": category, "line_id": line_id, "origin": origin, "destination": destination, "delay_sec": delay_sec, "delay_min": delay_min, "platform": train.get("platform") or "", "status": status, "previous_station": previous_station, "next_station": next_station, "bearing": bearing, "updated_at": datetime.now(BEL_TZ).isoformat(), "is_estimated": train.get("position_confidence") != "high", "kind": "train"}
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props}
    async def get_train_detail(self, train_id: str) -> dict[str, Any]:
        route = await self._ensure_route(train_id)
        vehicles_payload = await self.fetch_all_vehicles()
        vehicles = self._unwrap_vehicle_payload(vehicles_payload)
        current = next((t for t in (vehicles or []) if _normalize_train_id(t.get("trainNum") or t.get("id") or "") == train_id), None)
        delay_sec = normalize_delay_seconds(current or {})
        delay_min = round(delay_sec / 60)
        lat = _to_float((current or {}).get("lat")); lon = _to_float((current or {}).get("lon"))
        previous_station = ""; next_station = ""; bearing = None
        if lat is not None and lon is not None and route.stops:
            previous_station, next_station, bearing = _find_segment_context(lat, lon, route.stops)
        return {"id": train_id, "train_no": train_id, "category": route.category or _detect_category(train_id), "line_id": route.line_id or _derive_line_id(train_id, route.category or _detect_category(train_id)), "origin": route.origin, "destination": route.destination, "delay_sec": delay_sec, "delay_min": delay_min, "platform": (current or {}).get("platform") or "", "status": "delayed" if delay_min >= 10 else "running", "previous_station": previous_station, "next_station": next_station, "bearing": bearing, "updated_at": datetime.now(BEL_TZ).isoformat(), "position": {"lat": lat, "lon": lon} if lat is not None and lon is not None else None, "stops": [{"station": s.station, "lat": s.lat, "lon": s.lon, "sched_arrival": s.sched_arrival, "sched_departure": s.sched_departure, "arrival_delay_min": s.arrival_delay_min, "departure_delay_min": s.departure_delay_min, "platform_sched": s.platform_sched, "platform_actual": s.platform_actual} for s in route.stops]}
    async def get_train_route_geojson(self, train_id: str) -> dict[str, Any]:
        route = await self._ensure_route(train_id)
        coords = [[s.lon, s.lat] for s in route.stops if s.lat is not None and s.lon is not None]
        stop_features = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [s.lon, s.lat]}, "properties": {"station": s.station, "sched_arrival": s.sched_arrival, "sched_departure": s.sched_departure, "arrival_delay_min": s.arrival_delay_min, "departure_delay_min": s.departure_delay_min}} for s in route.stops if s.lat is not None and s.lon is not None]
        return {"train_id": train_id, "origin": route.origin, "destination": route.destination, "feature": {"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords}, "properties": {"train_id": train_id, "category": route.category, "line_id": route.line_id}}, "stops": stop_features}
    async def get_station_departures(self, station_id_or_name: str) -> dict[str, Any]:
        name = self.station_id_to_name(station_id_or_name)
        info = await self.fetch_station_info(name)
        return {"station": name, "station_id": station_id_or_name, "departures": info.get("departures") or [], "meta": info.get("meta") or {}, "facilities": info.get("facilities") or info.get("meta", {}).get("facilities") or {}, "updated_at": datetime.now(BEL_TZ).isoformat()}
    async def _ensure_route(self, train_id: str) -> RouteCacheEntry:
        existing = await self.route_cache.get(train_id)
        if existing: return existing
        await self.ensure_station_cache()
        candidates = [datetime.now(BEL_TZ).strftime("%Y-%m-%d"), (datetime.now(BEL_TZ) - timedelta(days=1)).strftime("%Y-%m-%d")]
        data = {}
        for date_str in candidates:
            try: data = await self.fetch_vehicle(train_id, date_str)
            except Exception as exc:
                log.warning("Route fetch failed for %s on %s: %s", train_id, date_str, exc); data = {}
            if data and data.get("stops"): break
        if not data or not data.get("stops"):
            item = RouteCacheEntry(train_id=train_id, loaded_at=datetime.now(BEL_TZ), origin="", destination="", line_id=_derive_line_id(train_id, _detect_category(train_id)), category=_detect_category(train_id), stops=[])
            await self.route_cache.put(item); return item
        stops = []
        for stop in data.get("stops") or []:
            station_name = (stop.get("station") or "").strip(); coords = self._lookup_station_coords(station_name)
            stops.append(RouteStop(station=station_name, lat=coords[0] if coords else None, lon=coords[1] if coords else None, sched_arrival=stop.get("sched_arrival"), sched_departure=stop.get("sched_departure"), departure_delay_min=int(stop.get("departure_delay_min") or 0), arrival_delay_min=int(stop.get("arrival_delay_min") or 0), platform_sched=stop.get("platform_sched") or "", platform_actual=stop.get("platform_actual") or ""))
        item = RouteCacheEntry(train_id=train_id, loaded_at=datetime.now(BEL_TZ), origin=stops[0].station if stops else "", destination=stops[-1].station if stops else "", line_id=_derive_line_id(train_id, data.get("train_type") or _detect_category(train_id)), category=(data.get("train_type") or _detect_category(train_id)), stops=stops)
        await self.route_cache.put(item); return item
    def _lookup_station_coords(self, station_name: str) -> Optional[tuple[float, float]]:
        if station_name in self._stations_cache: return self._stations_cache[station_name]
        norm = _norm_station(station_name)
        for name, coords in self._stations_cache.items():
            if _norm_station(name) == norm: return coords
        for name, coords in self._stations_cache.items():
            if norm and norm in _norm_station(name): return coords
        return None


class MapSocketHub:
    def __init__(self, builder: MapSnapshotBuilder, interval_seconds: int = 5, heartbeat_seconds: int = 20):
        self.builder = builder
        self.interval_seconds = interval_seconds
        self.heartbeat_seconds = heartbeat_seconds
        self.connections: set[WebSocket] = set()
        self._connections_by_client: dict[str, list[WebSocket]] = {}
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None
        self._last_payload_text: Optional[str] = None
        self._last_payload_at: Optional[datetime] = None
        self._last_snapshot_recorded_at: Optional[datetime] = None

    async def _record_snapshot_if_due(self, snapshot: dict[str, Any]) -> None:
        now = datetime.now(BEL_TZ)
        if self._last_snapshot_recorded_at and (now - self._last_snapshot_recorded_at).total_seconds() < 60:
            return
        try:
            await asyncio.to_thread(runtime_snapshot_store.record, snapshot, source="websocket_hub")
            self._last_snapshot_recorded_at = now
        except Exception as exc:
            log.warning("Realtime snapshot kon niet bewaard worden: %s", exc)

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._broadcast_loop())

    async def connect(self, websocket: WebSocket) -> bool:
        await websocket.accept()
        client_key = getattr(getattr(websocket, "client", None), "host", None) or "unknown"
        to_close: list[WebSocket] = []
        async with self._lock:
            bucket = self._connections_by_client.setdefault(client_key, [])
            bucket.append(websocket)
            # Keep at most two live sockets per browser/client IP. This avoids
            # stale dev/HMR/reconnect sockets accumulating and exhausting the
            # backend while still allowing one dashboard + one map tab.
            while len(bucket) > 2:
                old = bucket.pop(0)
                self.connections.discard(old)
                to_close.append(old)
            self.connections.add(websocket)
        for old in to_close:
            try:
                await old.close(code=1000)
            except Exception:
                pass
        # Reuse last snapshot if available, otherwise build a fresh one. If the
        # external/API layer is temporarily slow, never drop the websocket right
        # after accept: send a heartbeat and let REST polling cover the gap.
        if self._last_payload_text:
            if not await self._send_or_disconnect(websocket, self._last_payload_text):
                return False
            return True
        try:
            snapshot = await asyncio.wait_for(self.builder.build_snapshot(), timeout=8)
            await self._record_snapshot_if_due(snapshot)
            payload = {"type": "snapshot", "data": snapshot, "generated_at": snapshot.get("generated_at")}
            payload_text = json.dumps(payload, ensure_ascii=False)
            self._last_payload_text = payload_text
            self._last_payload_at = datetime.now(BEL_TZ)
            return await self._send_or_disconnect(websocket, payload_text)
        except asyncio.CancelledError:
            await self.disconnect(websocket)
            return False
        except Exception as exc:
            log.warning("Initial map snapshot unavailable; websocket kept alive: %s", exc)
            return await self._send_or_disconnect(
                websocket,
                json.dumps({"type": "heartbeat", "status": "warming", "generated_at": datetime.now(BEL_TZ).isoformat()}, ensure_ascii=False),
            )

    async def _send_or_disconnect(self, websocket: WebSocket, payload_text: str) -> bool:
        try:
            await websocket.send_text(payload_text)
            return True
        except (RuntimeError, WebSocketDisconnect):
            await self.disconnect(websocket)
            return False

    async def disconnect(self, websocket: WebSocket) -> None:
        client_key = getattr(getattr(websocket, "client", None), "host", None) or "unknown"
        async with self._lock:
            self.connections.discard(websocket)
            bucket = self._connections_by_client.get(client_key)
            if bucket:
                self._connections_by_client[client_key] = [ws for ws in bucket if ws is not websocket]
                if not self._connections_by_client[client_key]:
                    self._connections_by_client.pop(client_key, None)

    async def _broadcast_loop(self) -> None:
        while True:
            await asyncio.sleep(self.interval_seconds)
            async with self._lock:
                targets = list(self.connections)
            if not targets:
                continue
            try:
                _snap = await asyncio.wait_for(self.builder.build_snapshot(), timeout=8)
                await self._record_snapshot_if_due(_snap)
                payload = {"type": "snapshot", "data": _snap, "generated_at": _snap.get("generated_at")}
                payload_text = json.dumps(payload, ensure_ascii=False)
            except Exception as exc:
                log.warning("Map snapshot build skipped; keeping last known payload: %s", exc)
                if self._last_payload_text:
                    payload_text = self._last_payload_text
                else:
                    continue

            now = datetime.now(BEL_TZ)
            should_broadcast_snapshot = payload_text != self._last_payload_text
            should_send_heartbeat = (
                not should_broadcast_snapshot
                and self._last_payload_at is not None
                and (now - self._last_payload_at).total_seconds() >= self.heartbeat_seconds
            )

            if not should_broadcast_snapshot and not should_send_heartbeat:
                continue

            if should_broadcast_snapshot:
                outbound_text = payload_text
                self._last_payload_text = payload_text
                self._last_payload_at = now
            else:
                outbound_text = json.dumps(
                    {"type": "heartbeat", "generated_at": now.isoformat()},
                    ensure_ascii=False,
                )
                self._last_payload_at = now

            stale = []
            for ws in targets:
                try:
                    await ws.send_text(outbound_text)
                except Exception:
                    stale.append(ws)
            if stale:
                async with self._lock:
                    for ws in stale:
                        self.connections.discard(ws)
                        for key, bucket in list(self._connections_by_client.items()):
                            self._connections_by_client[key] = [item for item in bucket if item is not ws]
                            if not self._connections_by_client[key]:
                                self._connections_by_client.pop(key, None)

def _normalize_train_id(train_id: str) -> str: return str(train_id or "").replace("BE.NMBS.", "").strip().upper()
def _detect_category(train_id: str) -> str:
    tid = _normalize_train_id(train_id)
    for prefix in ("IC","S","L","P","INT","EC","ICE","TGV"):
        if tid.startswith(prefix): return prefix
    return tid[:2] if tid else "?"
def _derive_line_id(train_id: str, category: str) -> str:
    tid = _normalize_train_id(train_id); digits = "".join(ch for ch in tid if ch.isdigit())[:4]
    return f"{category}-{digits}" if digits else f"{category}-{tid}"
def _to_float(value: Any) -> Optional[float]:
    try:
        result = float(value)
        if math.isfinite(result): return result
    except Exception:
        return None
    return None
def _norm_station(value: str) -> str: return " ".join((value or "").lower().replace("-", " ").split())
def _find_segment_context(lat: float, lon: float, stops: list[RouteStop]) -> tuple[str, str, Optional[float]]:
    valid = [s for s in stops if s.lat is not None and s.lon is not None]
    if len(valid) < 2:
        if valid: return valid[0].station, valid[-1].station, None
        return "", "", None
    best_idx = 0; best_dist = None; point = (lat, lon)
    for idx in range(len(valid)-1):
        a=(valid[idx].lat, valid[idx].lon); b=(valid[idx+1].lat, valid[idx+1].lon); dist=_distance_to_segment(point,a,b)
        if best_dist is None or dist < best_dist: best_dist = dist; best_idx = idx
    prev_stop = valid[best_idx]; next_stop = valid[min(best_idx+1, len(valid)-1)]; bearing = _bearing(prev_stop.lat, prev_stop.lon, next_stop.lat, next_stop.lon)
    return prev_stop.station, next_stop.station, bearing
def _distance_to_segment(p,a,b):
    px,py=p[1],p[0]; ax,ay=a[1],a[0]; bx,by=b[1],b[0]; dx,dy=bx-ax,by-ay
    if dx==0 and dy==0: return math.hypot(px-ax, py-ay)
    t=((px-ax)*dx+(py-ay)*dy)/(dx*dx+dy*dy); t=max(0.0,min(1.0,t)); cx,cy=ax+t*dx,ay+t*dy
    return math.hypot(px-cx, py-cy)
def _bearing(lat1, lon1, lat2, lon2):
    phi1=math.radians(lat1); phi2=math.radians(lat2); dlon=math.radians(lon2-lon1)
    y=math.sin(dlon)*math.cos(phi2); x=math.cos(phi1)*math.sin(phi2)-math.sin(phi1)*math.cos(phi2)*math.cos(dlon)
    return round((math.degrees(math.atan2(y,x))+360)%360, 2)
