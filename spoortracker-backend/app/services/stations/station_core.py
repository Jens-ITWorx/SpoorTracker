from __future__ import annotations

import asyncio
import csv
import concurrent.futures
import json as _json
import logging
import time as _time_module
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

from fastapi import HTTPException

from ...cache import TTLCache
from ...config import now_bel, board_day, BEL_TZ
from ...deps import traindb
from ...helpers import (
    _norm_station_name,
    _compute_history_summary,
    _fmt_db_station_event,
    _merge_station_trains,
    compute_reliability_from_summary,
    _fmt_db_train,
)
from ...irail import (
    fetch_liveboard,
    fetch_all_vehicles,
    fetch_stations_list,
    fetch_station_info,
    fetch_composition,
    fetch_vehicle,
    resolve_station,
    station_search_enriched,
    station_search_scored,
)
from ...live_map_stats import compute_live_map_stats, visible_live_train_rows
from ...map_service import MapFeedService
from ...provenance import build_provenance, merge_provenance
from ...repositories import station_queries
from ...realtime_runtime import runtime_registry, runtime_snapshot_store
from ...realtime_runtime.models import delay_bucket_from_seconds, normalize_delay_seconds
from ...realtime_runtime.registry import normalize_snapshot_limit
from ..stats.delay_policy import effective_delay_minute_values

log = logging.getLogger("spoortrack")
BASE_DIR = Path(__file__).resolve().parents[2]


# Eén begrensde cache-implementatie voor de hele backend (app/cache);
# _TTLCache blijft als naam bestaan voor bestaande aanroepers en tests.
_TTLCache = TTLCache


_api_cache = _TTLCache()
# station_core historically used perf_cache in several hot paths. Keep it as
# an explicit alias to the local TTL cache so websocket/live-map calls never
# crash on an undefined name.
perf_cache = _api_cache
_belgium_border_cache: list | None = None
_stations_geo_cache: Optional[dict] = None
_stations_names_cache: Optional[list] = None
_stations_cache_ts: float = 0.0
_facilities_cache: Optional[dict] = None


def _load_static_stations_payload(error: str | None = None) -> dict:
    csv_path = BASE_DIR / "stations.csv"
    names: list[str] = []
    geo: dict[str, list[float]] = {}
    if csv_path.exists():
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                name = (row.get("name") or "").strip()
                if not name:
                    continue
                names.append(name)
                try:
                    lat = float(row.get("latitude") or 0)
                    lon = float(row.get("longitude") or 0)
                except Exception:
                    lat = lon = 0.0
                if abs(lat) > 0.1 and abs(lon) > 0.1:
                    geo[name] = [round(lat, 5), round(lon, 5)]
    names = sorted(set(names))
    return _with_provenance({
        "stations": names,
        "geo": geo,
        "count": len(names),
        "source": "static_fallback",
        "stale": True,
        "error": error,
        "meta": {"source": "static_fallback", "stale": True, "error": error},
    }, contract="stations_list", source="static_fallback", count=len(names), stale=True, data_status="static_fallback", notes=["Bundled static station index fallback."])



def _with_provenance(payload: dict, *, contract: str, source: str | None = None, count: int | None = None, stale: bool | None = None, data_status: str | None = None, upstream_status: str | None = None, quality: str | None = None, warnings: list | None = None, notes: list[str] | None = None) -> dict:
    """Attach a standard provenance contract to station-related payloads.

    Station endpoints intentionally combine iRail, static CSV references, TrainDB
    and runtime registry context.  This helper keeps the source/freshness/quality
    hints consistent for the frontend without changing the existing top-level
    response shape.
    """
    payload = dict(payload or {})
    meta = dict(payload.get("meta") or {})
    source_value = source or payload.get("source") or meta.get("source") or "station_service"
    stale_value = bool(payload.get("stale") if stale is None else stale)
    if count is None:
        for key in ("count", "station_count"):
            if isinstance(payload.get(key), int):
                count = payload[key]
                break
        if count is None and isinstance(payload.get("results"), list):
            count = len(payload["results"])
        if count is None and isinstance(payload.get("departures"), list):
            count = len(payload["departures"]) + len(payload.get("arrivals") or [])
    warning_items = list(warnings or [])
    if payload.get("error"):
        warning_items.append(payload.get("error"))
    provenance = build_provenance(
        source=source_value,
        count=count,
        upstream_status=upstream_status or meta.get("upstream_status") or ("degraded" if payload.get("error") else "ok"),
        data_status=data_status or meta.get("data_status") or ("stale" if stale_value else "empty" if count == 0 else "live"),
        stale=stale_value,
        quality=quality,
        warnings=warning_items,
        contract=contract,
        notes=notes or [],
    )
    payload["meta"] = merge_provenance(meta, provenance)
    payload.setdefault("source", payload["meta"].get("source"))
    payload.setdefault("stale", payload["meta"].get("stale", stale_value))
    return payload

def _load_station_facilities() -> dict:
    """Load local station facilities once and expose a normalized lookup.

    The CSV ships with the app and gives the station detail pages useful
    static context even when live APIs only return board data.
    """
    global _facilities_cache
    if _facilities_cache is not None:
        return _facilities_cache

    facilities: dict = {}
    csv_path = BASE_DIR / "facilities.csv"
    if not csv_path.exists():
        _facilities_cache = facilities
        return facilities

    def _bool(v) -> bool:
        return str(v or "").strip().lower() in {"1", "true", "yes", "y"}

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = (row.get("name") or "").strip()
            if not name:
                continue
            key = _norm_station_name(name)
            opening_hours = {
                "monday":    [row.get("sales_open_monday") or "",    row.get("sales_close_monday") or ""],
                "tuesday":   [row.get("sales_open_tuesday") or "",   row.get("sales_close_tuesday") or ""],
                "wednesday": [row.get("sales_open_wednesday") or "", row.get("sales_close_wednesday") or ""],
                "thursday":  [row.get("sales_open_thursday") or "",  row.get("sales_close_thursday") or ""],
                "friday":    [row.get("sales_open_friday") or "",    row.get("sales_close_friday") or ""],
                "saturday":  [row.get("sales_open_saturday") or "",  row.get("sales_close_saturday") or ""],
                "sunday":    [row.get("sales_open_sunday") or "",    row.get("sales_close_sunday") or ""],
            }
            services = {
                "ticket_vending_machine": _bool(row.get("ticket_vending_machine")),
                "luggage_lockers": _bool(row.get("luggage_lockers")),
                "free_parking": _bool(row.get("free_parking")),
                "taxi": _bool(row.get("taxi")),
                "bicycle_spots": _bool(row.get("bicycle_spots")),
                "blue_bike": _bool(row.get("blue-bike")),
                "bus": _bool(row.get("bus")),
                "tram": _bool(row.get("tram")),
                "metro": _bool(row.get("metro")),
                "wheelchair_available": _bool(row.get("wheelchair_available")),
                "ramp": _bool(row.get("ramp")),
                "disabled_parking_spots": _bool(row.get("disabled_parking_spots")),
                "elevated_platform": _bool(row.get("elevated_platform")),
                "escalator_up": _bool(row.get("escalator_up")),
                "escalator_down": _bool(row.get("escalator_down")),
                "elevator_platform": _bool(row.get("elevator_platform")),
                "audio_induction_loop": _bool(row.get("audio_induction_loop")),
            }
            facilities[key] = {
                "name": name,
                "address": {
                    "street": (row.get("street") or "").strip(),
                    "zip": (row.get("zip") or "").strip(),
                    "city": (row.get("city") or "").strip(),
                },
                "services": services,
                "available_services": [k for k, v in services.items() if v],
                "opening_hours": opening_hours,
                "uri": row.get("URI") or "",
            }
    _facilities_cache = facilities
    return facilities




def _station_availability(
    *,
    live_data: dict,
    geo: dict,
    facilities: dict,
    summary: dict,
    runtime_context: dict,
    alerts: list | None = None,
) -> tuple[dict, dict, list]:
    departures = live_data.get("departures") or []
    arrivals = live_data.get("arrivals") or []
    services = facilities.get("available_services") or [] if isinstance(facilities, dict) else []
    runtime_count = 0
    if isinstance(runtime_context, dict):
        insights = runtime_context.get("insights") or {}
        runtime_count = int(insights.get("active_count") or runtime_context.get("count") or len(runtime_context.get("trains") or []))
    availability = {
        "identity": True,
        "liveboard": bool(departures or arrivals),
        "departures": bool(departures),
        "arrivals": bool(arrivals),
        "geo": bool(geo.get("lat") and geo.get("lon")),
        "facilities": bool(services),
        "history": bool(summary and int(summary.get("total") or 0) > 0),
        "runtime": runtime_count > 0,
        "alerts": bool(alerts),
    }
    reasons = {}
    if not availability["liveboard"]:
        reasons["liveboard"] = "Geen live vertrek- of aankomstbord beschikbaar voor dit station."
    if not availability["departures"]:
        reasons["departures"] = "Geen actuele vertrekken beschikbaar."
    if not availability["arrivals"]:
        reasons["arrivals"] = "Geen actuele aankomsten beschikbaar."
    if not availability["geo"]:
        reasons["geo"] = "Geen coördinaten beschikbaar in de stationindex."
    if not availability["facilities"]:
        reasons["facilities"] = "Geen faciliteiteninformatie beschikbaar voor dit station."
    if not availability["history"]:
        reasons["history"] = "Onvoldoende historische ritgegevens voor statistieken."
    if not availability["runtime"]:
        reasons["runtime"] = "Geen actieve runtime-treinen rond dit station gevonden."
    if not availability["alerts"]:
        reasons["alerts"] = "Geen gekoppelde meldingen gevonden."
    primary_sections = {"liveboard", "departures", "geo", "facilities", "history", "runtime"}
    messages = [
        {"section": section, "severity": "info", "message": message}
        for section, message in reasons.items()
        if section in primary_sections
    ]
    return availability, reasons, messages

def _station_facilities(station: str) -> dict:
    facilities = _load_station_facilities()
    key = _norm_station_name(station)
    if key in facilities:
        return facilities[key]
    # permissive fallback for aliases like Brussels/Brussel or accented names
    compact = key.replace("-", " ").replace("'", "")
    for k, v in facilities.items():
        if compact == k.replace("-", " ").replace("'", ""):
            return v
    return {
        "name": station,
        "address": {},
        "services": {},
        "available_services": [],
        "opening_hours": {},
        "uri": "",
    }



async def _fetch_belgium_border() -> list:
    global _belgium_border_cache
    if _belgium_border_cache is not None:
        return _belgium_border_cache
    static_file = BASE_DIR / "belgium-border.json"
    if static_file.exists():
        data = _json.loads(static_file.read_text())
        _belgium_border_cache = data.get("coords", [])
        log.info(f"Belgische grens geladen uit bestand: {len(_belgium_border_cache)} punten")
        return _belgium_border_cache
    raise FileNotFoundError("belgium-border.json niet gevonden")


def _station_board_delay_seconds(item: dict) -> int:
    """Return delay seconds for station-board rows.

    Station board presenters expose `delay` as minutes for legacy frontend
    compatibility, while map/runtime rows expose `delay` as seconds.  Prefer
    explicit unit fields and only treat the legacy bare `delay` as minutes in
    this station-board context.
    """
    if not isinstance(item, dict):
        return 0
    if item.get("delay_seconds") not in (None, "") or item.get("delay_sec") not in (None, ""):
        return normalize_delay_seconds(item)
    for key in ("delay_minutes", "delay_min", "current_delay_min"):
        if item.get(key) not in (None, ""):
            try:
                return max(0, int(round(float(item.get(key)) * 60)))
            except Exception:
                return 0
    if item.get("delay") not in (None, ""):
        try:
            return max(0, int(round(float(item.get("delay")) * 60)))
        except Exception:
            return 0
    return 0


async def get_liveboard(station: str = "Brussel-Centraal") -> dict:
    cache_key = f"liveboard:{station.strip().casefold()}"
    cached = perf_cache.get(cache_key)
    if cached is not None:
        return cached
    _now = now_bel()
    now_ts = int(_now.timestamp())
    today_str = board_day(_now)
    hour_now = _now.hour

    try:
        trains = await fetch_liveboard(station)

        def _dep_date(t):
            ts = t.get("sched_dep_ts", 0) or 0
            if not ts:
                return today_str
            return datetime.fromtimestamp(ts, tz=BEL_TZ).strftime("%Y-%m-%d")

        def _elapsed_s(t):
            ts = t.get("sched_dep_ts", 0) or 0
            if not ts:
                return -9999
            actual_ts = ts + _station_board_delay_seconds(t)
            return now_ts - actual_ts

        station_norm = station.strip().casefold()

        def _is_valid_departure(t):
            dest = (t.get("to") or t.get("destination") or "").strip().casefold()
            if dest == station_norm:
                return False
            if t.get("left") is True or t.get("left") == "1":
                if _elapsed_s(t) > 120:
                    return False
            return True

        raw_events = await asyncio.to_thread(
            station_queries.get_station_board_events, traindb, station, today_str, now_ts=now_ts, limit=220
        )
        db_events = [_fmt_db_station_event(r, station) for r in raw_events if r.get("role") != "destination"]

        trains = [t for t in _merge_station_trains(trains, db_events) if _is_valid_departure(t)]
        today_trains = [t for t in trains if _dep_date(t) == today_str]
        next_day_trains = [t for t in trains if _dep_date(t) > today_str]
        today_trains = [
            t for t in today_trains if (t.get("sched_dep_ts") or 0) == 0 or _elapsed_s(t) < 10 * 60
        ]
        today_trains.sort(key=lambda t: t.get("sched_dep_ts") or 0)
        next_day_trains.sort(key=lambda t: t.get("sched_dep_ts") or 0)

        if 0 <= hour_now < 5:
            upcoming = [t for t in today_trains if t.get("sched_dep_ts") and _elapsed_s(t) <= 300]
            if upcoming:
                today_trains = upcoming[:24]

        next_day_preview = next_day_trains[:5]
    except Exception as e:
        log.error(f"Liveboard {station}: {e}")
        raise HTTPException(502, f"iRail niet bereikbaar: {e}")

    payload = {
        "station": station,
        "trains": today_trains,
        "next_day_trains": next_day_preview,
        "count": len(today_trains),
        "show_next_day_header": hour_now >= 22,
        "next_day_label": "Eerste ritten morgen",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    perf_cache.set(cache_key, payload, ttl_s=15)
    return payload


async def get_national_overview() -> dict:
    _now = now_bel()
    now_ts = _now.timestamp()
    hour_now = _now.hour
    today_str = board_day(_now)
    tomorrow_str = (_now + timedelta(days=1)).strftime("%Y-%m-%d")

    all_trains_raw = []
    try:
        running_vehicles = await fetch_all_vehicles()
        for t in running_vehicles:
            if not t.get("trainNum"):
                continue
            all_trains_raw.append({
                "trainNum": t["trainNum"],
                "type": t["type"],
                "from": "",
                "to": t.get("direction", ""),
                "time": t.get("time", ""),
                "sched_dep_ts": t.get("sched_dep_ts", 0),
                "delay": round(normalize_delay_seconds(t) / 60),
                "delay_seconds": normalize_delay_seconds(t),
                "platform": "?",
                "platformChanged": False,
                "left": t.get("left", False),
                "canceled": False,
                "lat": t.get("lat"),
                "lon": t.get("lon"),
                "occupancy": "unknown",
                "line": t.get("direction", ""),
                "via": "",
                "alerts": [],
                "id": t["trainNum"],
                "service_id": t["trainNum"],
            })
    except Exception as e:
        log.warning(f"fetch_all_vehicles mislukt: {e}")

    core_hubs = [
        "Brussel-Centraal", "Brussel-Noord", "Brussel-Zuid",
        "Antwerpen-Centraal", "Gent-Sint-Pieters", "Leuven",
        "Luik-Guillemins", "Brugge", "Namen", "Hasselt", "Kortrijk",
    ]
    hub_results = await asyncio.gather(*[fetch_liveboard(s) for s in core_hubs], return_exceptions=True)

    running_by_num = {t["trainNum"]: t for t in all_trains_raw}
    seen_service, all_trains = set(), []
    for t in all_trains_raw:
        sid = t.get("trainNum", "")
        ts = t.get("sched_dep_ts", 0) or 0
        tkey = f"{sid}::{ts}"
        if not sid or tkey in seen_service:
            continue
        seen_service.add(tkey)
        all_trains.append(t)

    for departures in hub_results:
        if isinstance(departures, Exception):
            continue
        for dep in departures:
            sid = dep.get("trainNum", "") or dep.get("service_id", "")
            ts = dep.get("sched_dep_ts", 0) or 0
            tkey = f"{sid}::{ts}"
            if not sid:
                continue
            if tkey in seen_service:
                existing = running_by_num.get(sid)
                if existing:
                    if dep.get("platform") and dep["platform"] != "?":
                        existing["platform"] = dep["platform"]
                    if dep.get("platformChanged"):
                        existing["platformChanged"] = True
                    if dep.get("from"):
                        existing["from"] = dep["from"]
                    if dep.get("alerts"):
                        existing["alerts"] = dep["alerts"]
                    if dep.get("occupancy") and dep["occupancy"] != "unknown":
                        existing["occupancy"] = dep["occupancy"]
            else:
                seen_service.add(tkey)
                all_trains.append(dep)

    def _dep_date(t):
        ts = t.get("sched_dep_ts", 0) or 0
        if not ts:
            return today_str
        return datetime.fromtimestamp(ts, tz=BEL_TZ).strftime("%Y-%m-%d")

    def _elapsed_s(t):
        ts = t.get("sched_dep_ts", 0) or 0
        if not ts:
            return -9999
        return now_ts - (ts + _station_board_delay_seconds(t))

    today_trains = [t for t in all_trains if _dep_date(t) == today_str]
    next_day_trains = [t for t in all_trains if _dep_date(t) >= tomorrow_str]
    today_trains = [t for t in today_trains if _elapsed_s(t) < 120 * 60]

    maybe = [t for t in today_trains if 45 * 60 <= _elapsed_s(t) < 120 * 60]
    running = [t for t in today_trains if _elapsed_s(t) < 45 * 60]
    for t in maybe:
        if _elapsed_s(t) < 105 * 60 or not t.get("left"):
            running.append(t)
    live_trains = running

    is_night = 0 <= hour_now < 5
    if is_night and len(live_trains) < 5 and next_day_trains:
        cutoff_ts = now_ts + 3 * 3600
        early = [t for t in next_day_trains if (t.get("sched_dep_ts") or 0) <= cutoff_ts]
        if early:
            live_trains.extend(early)
            early_ids = {t.get("trainNum", "") for t in early}
            next_day_trains = [t for t in next_day_trains if t.get("trainNum", "") not in early_ids]

    is_live = len(live_trains) > 2
    log.info(f"[stations] {len(live_trains)} live, {len(next_day_trains)} volgende dag, is_live={is_live}")

    if not is_live:
        db_trains = station_queries.last_poll_trips(traindb)
        if db_trains:
            relevant = []
            for t in db_trains:
                dep_ts = t.get("sched_dep_ts") or 0
                if dep_ts:
                    elapsed = now_ts - dep_ts
                    if -3600 <= elapsed <= 5400:
                        relevant.append(t)
            if relevant:
                live_trains = [_fmt_db_train(t) for t in relevant]
                is_live = True

    live_trains.sort(key=lambda t: t.get("sched_dep_ts") or 0)

    next_day_preview = []
    show_next_day = hour_now >= 22 or len(live_trains) < 10
    if next_day_trains and show_next_day:
        next_day_trains.sort(key=lambda t: t.get("sched_dep_ts") or 0)
        from collections import defaultdict
        by_dest = defaultdict(list)
        for t in next_day_trains:
            dest_key = (t.get("to") or t.get("line") or t.get("direction") or "?")
            dest_key = dest_key.split("/")[0].strip()
            by_dest[dest_key].append(t)

        seen_nd = set()
        for dest_key in sorted(by_dest.keys(), key=lambda k: (by_dest[k][0].get("sched_dep_ts") or 0)):
            for t in by_dest[dest_key][:3]:
                sid = t.get("trainNum", "") or t.get("service_id", "")
                if sid and sid not in seen_nd:
                    seen_nd.add(sid)
                    next_day_preview.append(t)
        next_day_preview.sort(key=lambda t: t.get("sched_dep_ts") or 0)

    return {
        "trains": live_trains,
        "next_day_trains": next_day_preview,
        "count": len(live_trains),
        "is_live": is_live,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def get_stations_list() -> dict:
    global _stations_geo_cache, _stations_names_cache, _stations_cache_ts
    cached = perf_cache.get("stations_list:v1")
    if cached is not None:
        return cached
    if _stations_geo_cache is not None and (_time_module.time() - _stations_cache_ts) < 3600:
        result = _with_provenance({
            "stations": _stations_names_cache,
            "geo": _stations_geo_cache,
            "count": len(_stations_names_cache),
            "source": "cache",
            "stale": False,
            "meta": {"source": "cache", "stale": False},
        }, contract="stations_list", source="cache", count=len(_stations_names_cache), stale=False, data_status="recent", notes=["In-memory station list cache."])
        perf_cache.set("stations_list:v1", result, ttl=300)
        return result
    try:
        stations = await fetch_stations_list()
        if not stations:
            if _stations_geo_cache:
                return _with_provenance({
                    "stations": _stations_names_cache,
                    "geo": _stations_geo_cache,
                    "count": len(_stations_names_cache),
                    "source": "cache",
                    "stale": True,
                    "error": "Geen data van iRail",
                    "meta": {"source": "cache", "stale": True, "error": "Geen data van iRail"},
                }, contract="stations_list", source="cache", count=len(_stations_names_cache), stale=True, data_status="stale", upstream_status="degraded", notes=["iRail station list empty; serving last successful cache."])
            return _load_static_stations_payload("Geen data van iRail")

        geo: dict = {}
        names_set: set = set()
        for s in stations:
            name = s.get("standard_name") or s.get("name_nl") or ""
            if not name:
                continue
            names_set.add(name)
            lat, lon = s.get("lat", 0.0), s.get("lon", 0.0)
            if lat and lon and abs(lat) > 0.1 and abs(lon) > 0.1:
                geo[name] = [round(lat, 5), round(lon, 5)]

        names = sorted(names_set)
        _stations_geo_cache = geo
        _stations_names_cache = names
        _stations_cache_ts = _time_module.time()
        result = _with_provenance({
            "stations": names,
            "geo": geo,
            "count": len(names),
            "source": "irail",
            "stale": False,
            "meta": {"source": "irail", "stale": False},
        }, contract="stations_list", source="irail", count=len(names), stale=False, data_status="live", upstream_status="ok", notes=["Station reference fetched from iRail stations API."])
        perf_cache.set("stations_list:v1", result, ttl=300)
        return result
    except Exception as e:
        log.error(f"stations-list: {e}")
        if _stations_geo_cache:
            return _with_provenance({
                "stations": _stations_names_cache,
                "geo": _stations_geo_cache,
                "count": len(_stations_names_cache),
                "source": "cache",
                "stale": True,
                "error": str(e),
                "meta": {"source": "cache", "stale": True, "error": str(e)},
            }, contract="stations_list", source="cache", count=len(_stations_names_cache), stale=True, data_status="stale", upstream_status="degraded", notes=["iRail station list failed; serving last successful cache."])
        return _load_static_stations_payload(str(e))


async def get_station_info(station: str) -> dict:
    station = station.strip()
    if not station:
        raise HTTPException(422, "station is verplicht")
    try:
        info = await fetch_station_info(station)
    except Exception as e:
        log.error(f"station-info fetch fout voor {station}: {e}")
        info = {"departures": [], "arrivals": [], "meta": {}}

    rows = []
    try:
        rows = station_queries.query_trips(traindb, station_name=station, limit=5000)
    except Exception as e:
        log.error(f"station-info history fout: {e}")

    try:
        summary = station_queries.summary_full_filtered(traindb, station_name=station)
    except Exception:
        summary = _compute_history_summary(rows) if rows else {
            'total': 0, 'delayed': 0, 'on_time': 0, 'pct_on_time': 0,
            'avg_arrival_delay_min': 0, 'avg_peak_delay_min': 0, 'max_peak_delay_min': 0,
            'recovered_count': 0, 'top_origins': [], 'top_destinations': [], 'types': [],
        }

    lat = lon = None
    station_id = None
    try:
        global _stations_geo_cache
        if _stations_geo_cache and station in _stations_geo_cache:
            coords = _stations_geo_cache[station]
            lat, lon = coords[0], coords[1]
        else:
            stations = await fetch_stations_list()
            norm_q = _norm_station_name(station)
            for s in stations:
                if _norm_station_name(s.get('standard_name')) == norm_q:
                    lat, lon = s.get('lat'), s.get('lon')
                    station_id = s.get('station_id')
                    break
    except Exception as e:
        log.warning(f"station-info geo lookup fout: {e}")

    try:
        platform_changes = station_queries.get_platform_changes(traindb, station_name=station, limit=20)
    except Exception as e:
        log.warning(f"platform_changes fout: {e}")
        platform_changes = []
    try:
        occ = station_queries.get_occupancy(traindb, station_name=station, limit=20)
    except Exception as e:
        log.warning(f"occupancy fout: {e}")
        occ = []
    try:
        intelligence = station_queries.get_station_intelligence(traindb, station)
    except Exception as e:
        log.warning(f"station_intelligence fout: {e}")
        intelligence = {}

    departures = info.get('departures', [])
    arrivals = info.get('arrivals', [])
    first_services = [d.get('trainNum') or d.get('service_id') for d in departures[:3] if d.get('trainNum') or d.get('service_id')]
    compositions = []
    for service in first_services[:2]:
        try:
            comp = await fetch_composition(service)
            if comp:
                compositions.append(comp)
        except Exception:
            pass

    try:
        history_snapshot = station_queries.query_trips(traindb, station_name=station, limit=40)
    except Exception as e:
        log.warning(f"history_snapshot fout: {e}")
        history_snapshot = []

    alerts_for_station = []
    try:
        all_alerts = station_queries.get_service_alerts(traindb, limit=20)
        sn = station.lower()
        for a in all_alerts:
            desc = ((a.get('description') or '') + ' ' + (a.get('title') or '')).lower()
            if sn[:5] in desc or any(sn[:5] in (s or '').lower() for s in [a.get('affected_line', ''), a.get('affected_station', '')]):
                alerts_for_station.append(a)
    except Exception:
        pass

    meta = info.get('meta', {})
    runtime_context = runtime_registry.station_context(station, limit=25)
    runtime_warnings = _build_station_runtime_warnings(runtime_context)
    facilities = _station_facilities(station)
    availability, missing_reasons, messages = _station_availability(
        live_data=info,
        geo={"lat": lat, "lon": lon, "station_id": station_id},
        facilities=facilities,
        summary=summary,
        runtime_context=runtime_context,
        alerts=alerts_for_station,
    )
    payload = {
        'station': station,
        'station_id': station_id,
        'lat': lat,
        'lon': lon,
        'departures': departures[:25],
        'arrivals': arrivals[:25],
        'summary': summary,
        'platform_changes': platform_changes[:10],
        'occupancy_samples': occ[:10],
        'compositions': compositions,
        'meta': meta,
        'facilities': facilities,
        'availability': availability,
        'missing_reasons': missing_reasons,
        'messages': messages,
        'runtime_context': runtime_context,
        'runtime_warnings': runtime_warnings,
        'intelligence': intelligence,
        'history_snapshot': history_snapshot,
        'alerts': alerts_for_station[:5],
        'timestamp': datetime.now(timezone.utc).isoformat(),
    }

    live_count = len(departures) + len(arrivals)
    history_total = int((summary or {}).get("total") or 0)
    warnings = [message.get("message") for message in messages if isinstance(message, dict)]
    return _with_provenance(
        payload,
        contract="station_info",
        source="irail_station_info+traindb+runtime",
        count=live_count,
        stale=False,
        data_status="live" if live_count else ("recent" if history_total or runtime_context.get("count") else "empty"),
        upstream_status=(meta or {}).get("upstream_status") or "ok",
        quality="partial" if missing_reasons else None,
        warnings=warnings,
        notes=["Station detail combines iRail liveboard, TrainDB history, static facilities and runtime context."],
    )


async def _station_drawer_page(station: str, tab: str, days: int) -> dict:
    reference = resolve_station(station) or {}
    if reference.get("confidence") != "exact":
        reference = {}
    name = reference.get("name") or station
    payload = {
        "station": station,
        "station_id": reference.get("station_id"),
        "lat": float(reference["latitude"]) if reference.get("latitude") else None,
        "lon": float(reference["longitude"]) if reference.get("longitude") else None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if tab == "board":
        live = await fetch_station_info(name, board_timeout_s=6)
        departures = live["departures"][:30]
        arrivals = live["arrivals"][:30]
        statuses = live["meta"].get("board_status", {})
        unavailable = [section for section, status in statuses.items() if status == "unavailable"]
        missing_reasons = {
            section: "De vertrekgegevens zijn tijdelijk niet beschikbaar." if section == "departures"
            else "De aankomstgegevens zijn tijdelijk niet beschikbaar."
            for section in unavailable
        }
        count = len(departures) + len(arrivals)
        payload.update(
            meta={**live["meta"], "history_status": "deferred"},
            departures=departures, arrivals=arrivals,
            availability={"departures": bool(departures), "arrivals": bool(arrivals), "liveboard": bool(count)},
            missing_reasons=missing_reasons,
            messages=[{"section": section, "severity": "warning", "message": reason} for section, reason in missing_reasons.items()],
        )
        return _with_provenance(
            payload, contract="station_page", source="irail_station_info", count=count,
            data_status="live" if count else ("unavailable" if unavailable else "empty"),
            upstream_status="degraded" if unavailable else "ok",
            warnings=list(missing_reasons.values()), quality="partial" if unavailable else None,
            notes=["tab=board"],
        )

    # The information tab can render the bundled station reference immediately.
    # A warm overview may enrich it without starting all-time trip aggregates.
    overview = perf_cache.get(f"station_page:{station}:overview:{min(days, 180)}")
    facilities = _station_facilities(name)
    payload.update(
        facilities=facilities,
        meta={"name": reference.get("display_name") or station, "history_status": "cached" if overview else "deferred"},
        availability={"facilities": bool(facilities.get("available_services")), "geo": bool(reference.get("latitude"))},
    )
    if overview:
        for key in ("summary", "reliability", "intelligence", "busy_hours", "trending_routes", "platform_changes"):
            payload[key] = overview.get(key)
    elif payload["station_id"]:
        try:
            async with asyncio.timeout(1.5):
                payload["platform_changes"] = await asyncio.to_thread(
                    station_queries.get_platform_changes, traindb, station_name=name, limit=10,
                    station_id=payload["station_id"],
                )
        except (TimeoutError, OSError):
            payload["meta"]["platform_changes_status"] = "unavailable"
        except Exception as exc:
            log.warning("Station platform changes unavailable for %s: %s", name, exc)
            payload["meta"]["platform_changes_status"] = "unavailable"
    else:
        payload["meta"]["platform_changes_status"] = "unavailable"
    return _with_provenance(
        payload, contract="station_page", source="static_station_reference+traindb",
        data_status="static", notes=["tab=info"],
    )


async def get_station_page(station: str, tab: str = "overview", days: int = 60) -> dict:
    station = (station or "").strip()
    if not station:
        raise HTTPException(422, "station is verplicht")

    # Korte responscache: het volledige stationspaneel combineert livebord,
    # historiekstatistieken en composities; heropenen binnen 45s is dan gratis.
    page_cache_key = f"station_page:{station}:{tab}:{min(days, 180)}"
    cached_page = perf_cache.get(page_cache_key)
    if cached_page is not None:
        return cached_page
    if tab in {"board", "info"}:
        page = await _station_drawer_page(station, tab, days)
        # Retry a missing live source on the next poll.
        ttl = 5 if page["meta"]["provenance"]["upstream_status"] == "degraded" else 15
        perf_cache.set(page_cache_key, page, ttl_s=ttl)
        return page

    async def _get_live():
        try:
            return await fetch_station_info(station)
        except Exception as e:
            log.warning(f"station-page live fout {station}: {e}")
            return {"departures": [], "arrivals": [], "meta": {}}

    async def _get_geo():
        try:
            global _stations_geo_cache
            if _stations_geo_cache and station in _stations_geo_cache:
                c = _stations_geo_cache[station]
                return {"lat": c[0], "lon": c[1], "station_id": None}
            stations = await fetch_stations_list()
            norm = _norm_station_name(station)
            for s in stations:
                if _norm_station_name(s.get("standard_name")) == norm:
                    return {"lat": s.get("lat"), "lon": s.get("lon"), "station_id": s.get("station_id")}
            return {}
        except Exception:
            return {}

    def _load_db_context() -> dict:
        # De drie zware aggregaties lezen onafhankelijk van elkaar. Op grote
        # productiedatabases duurden ze koud samen 12-16 seconden wanneer ze
        # serieel liepen. Parallelle read-only workers houden de event loop vrij
        # en begrenzen de stationsheet door de traagste query in plaats van de
        # som van alle queries.
        ctx: dict = {}

        def _load_intel():
            intel_key = f"station_intel:{station}:{min(days, 180)}"
            intel = _api_cache.get(intel_key)
            if intel is None:
                intel = station_queries.get_station_intelligence(traindb, station, days=min(days, 180))
                _api_cache.set(intel_key, intel, ttl_s=900)
            return intel

        def _load_platform_intel():
            plat_key = f"station_plat_intel:{station}:{min(days, 180)}"
            plat_intel = _api_cache.get(plat_key)
            if plat_intel is None:
                plat_intel = station_queries.get_platform_intelligence(traindb, station, days=min(days, 180))
                _api_cache.set(plat_key, plat_intel, ttl_s=600)
            return plat_intel

        def _load_summary():
            sum_key = f"station_summary:{station}"
            summary = _api_cache.get(sum_key)
            if summary is None:
                summary = station_queries.summary_full_filtered(traindb, station_name=station, exact=True)
                _api_cache.set(sum_key, summary, ttl_s=300)
            return summary

        loaders = {
            "intel": (_load_intel, "station_intelligence"),
            "plat_intel": (_load_platform_intel, "platform_intelligence"),
            "summary": (_load_summary, "summary_full_filtered"),
        }
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(loaders)) as executor:
            pending = {
                key: (executor.submit(loader), label)
                for key, (loader, label) in loaders.items()
            }
            for key, (future, label) in pending.items():
                try:
                    ctx[key] = future.result()
                except Exception as e:
                    ctx[key] = {}
                    log.warning(f"{label} fout: {e}")
        try:
            ctx["platform_changes"] = station_queries.get_platform_changes(traindb, station_name=station, limit=15)
        except Exception:
            ctx["platform_changes"] = []
        try:
            ctx["occ"] = station_queries.get_occupancy(traindb, station_name=station, limit=10)
        except Exception:
            ctx["occ"] = []
        try:
            all_alerts = station_queries.get_service_alerts(traindb, limit=20)
            sn = station.lower()[:6]
            ctx["alerts"] = [
                a for a in all_alerts if sn in ((a.get("description") or "") + " " + (a.get("title") or "")).lower()[:200]
            ][:5]
        except Exception:
            ctx["alerts"] = []
        try:
            since = (now_bel() - timedelta(days=30)).strftime("%Y-%m-%d")
            ctx["trending_routes"] = station_queries.get_trending_routes(traindb, station, since, limit=10)
        except Exception as e:
            log.debug(f"trending_routes fout: {e}")
            ctx["trending_routes"] = []
        return ctx

    live_data, geo, db_ctx = await asyncio.gather(_get_live(), _get_geo(), asyncio.to_thread(_load_db_context))
    intel = db_ctx["intel"]
    plat_intel = db_ctx["plat_intel"]
    summary = db_ctx["summary"]
    platform_changes = db_ctx["platform_changes"]
    occ = db_ctx["occ"]
    alerts_for_station = db_ctx["alerts"]
    trending_routes = db_ctx["trending_routes"]

    # Composition data is loaded by the train-detail endpoint when the user asks
    # for it. Waiting for two extra iRail calls here made the station sheet feel
    # frozen for 12-30 seconds even though its visible data was already ready.
    # Keep the response field for backwards compatibility without gating the
    # station experience on optional enrichment.
    compositions: list[dict] = []

    reliability = compute_reliability_from_summary(summary) if summary.get("total", 0) >= 5 else None

    punct_by_hour = intel.get("punctuality_by_hour", [])
    punct_by_day = intel.get("punctuality_by_weekday", [])
    busy_hours = intel.get("busy_hours", [])
    meta = live_data.get("meta", {})
    runtime_context = runtime_registry.station_context(station, limit=30)
    runtime_warnings = _build_station_runtime_warnings(runtime_context)
    facilities = _station_facilities(station)
    availability, missing_reasons, messages = _station_availability(
        live_data=live_data,
        geo=geo,
        facilities=facilities,
        summary=summary,
        runtime_context=runtime_context,
        alerts=alerts_for_station,
    )

    payload = {
        "station": station,
        "station_id": geo.get("station_id"),
        "lat": geo.get("lat"),
        "lon": geo.get("lon"),
        "meta": meta,
        "facilities": facilities,
        "availability": availability,
        "missing_reasons": missing_reasons,
        "messages": messages,
        "runtime_context": runtime_context,
        "runtime_warnings": runtime_warnings,
        "departures": (live_data.get("departures") or [])[:30],
        "arrivals": (live_data.get("arrivals") or [])[:30],
        "summary": summary,
        "reliability": reliability,
        "intelligence": intel,
        "platform_intel": plat_intel,
        "platform_changes": platform_changes[:10],
        "trending_routes": trending_routes,
        "punctuality_by_hour": punct_by_hour,
        "punctuality_by_weekday": punct_by_day,
        "busy_hours": busy_hours,
        "occupancy_samples": occ[:8],
        "compositions": compositions,
        "alerts": alerts_for_station,
        "days": days,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    live_count = len(live_data.get("departures") or []) + len(live_data.get("arrivals") or [])
    history_total = int((summary or {}).get("total") or 0)
    warnings = [message.get("message") for message in messages if isinstance(message, dict)]
    result = _with_provenance(
        payload,
        contract="station_page",
        source="irail_station_info+traindb+runtime",
        count=live_count,
        stale=False,
        data_status="live" if live_count else ("recent" if history_total or runtime_context.get("count") else "empty"),
        upstream_status=(meta or {}).get("upstream_status") or "ok",
        quality="partial" if missing_reasons else None,
        warnings=warnings,
        notes=[f"tab={tab}", f"days={days}", "Station page combines liveboard, historical aggregates, facilities and runtime context."],
    )
    perf_cache.set(page_cache_key, result, ttl_s=45)
    return result


async def get_station_search(q: str) -> dict:
    q = (q or "").strip()
    if len(q) < 2:
        return _with_provenance({"results": [], "count": 0, "source": "static_station_index", "meta": {"source": "static_station_index", "query": q, "count": 0}}, contract="station_search", source="static_station_index", count=0, data_status="empty", notes=["Search query shorter than 2 characters."])
    cache_key = f"station_search:{q.casefold()}"
    cached = perf_cache.get(cache_key)
    if cached is not None:
        return cached
    confidence_score = {"exact": 100, "prefix": 90, "fuzzy": 85, "substring": 70, "approximate": 60}
    results = []
    for item in station_search_scored(q):
        enriched = dict(item)
        score = confidence_score.get(str(enriched.get("confidence") or "").lower(), 50)
        names = " ".join(
            str(value)
            for value in [
                enriched.get("name"),
                enriched.get("display_name"),
                *(enriched.get("alternative_names") or []),
            ]
            if value
        ).casefold()
        if q.casefold().startswith("bru") and any(token in names for token in ("brussel", "bruxelles", "brussels")):
            score += 20
        enriched["score"] = score
        enriched["meta"] = {"score": score, "confidence": enriched.get("confidence")}
        results.append(enriched)
    results.sort(key=lambda item: (-int(item.get("score") or 0), item.get("display_name") or item.get("name") or ""))
    result = _with_provenance({
        "results": results,
        "count": len(results),
        "source": "static_station_index",
        "meta": {"source": "static_station_index", "query": q, "count": len(results)},
    }, contract="station_search", source="static_station_index", count=len(results), data_status="static", upstream_status="ok", notes=[f"query={q}"])
    perf_cache.set(cache_key, result, ttl=60)
    return result


def _build_station_runtime_warnings(runtime_context: dict) -> list[dict]:
    insights = runtime_context.get("insights") if isinstance(runtime_context, dict) else {}
    if not isinstance(insights, dict):
        return []
    warnings = []
    delay_density = float(insights.get("delay_density") or 0)
    delayed_count = int(insights.get("delayed_count") or 0)
    if delayed_count > 0 and delay_density >= 0.5:
        warnings.append(
            {
                "type": "station_delay_density",
                "severity": "warning",
                "message": f"{delayed_count} actieve trein(en) met vertraging rond dit station",
                "delay_density": delay_density,
                "delayed_count": delayed_count,
            }
        )
    stale_count = int(insights.get("stale_count") or 0)
    if stale_count > 0:
        warnings.append(
            {
                "type": "station_stale_runtime",
                "severity": "info",
                "message": f"{stale_count} trein(en) hebben verouderde runtime data",
                "stale_count": stale_count,
            }
        )
    return warnings


async def get_vehicle(service_id: str, date: Optional[str] = None) -> dict:
    try:
        return await fetch_vehicle(service_id, date)
    except Exception as e:
        log.error(f"Vehicle {service_id}: {e}")
        raise HTTPException(502, f"iRail niet bereikbaar: {e}")


async def get_belgium_border() -> dict:
    try:
        coords = await _fetch_belgium_border()
        return {"coords": coords, "count": len(coords)}
    except Exception as e:
        log.error(f"Border fetch mislukt: {e}")
        raise HTTPException(502, f"Grens ophalen mislukt: {e}")



def _normalize_live_train_for_map(train: dict) -> Optional[dict]:
    """Normalize iRail /trains items to the canonical /api/map/live contract.

    This is the structural source for the live map: iRail /trains is the feed
    that actually contains current vehicle coordinates. The local DB feed is
    useful for enrichment/history, but it must not be the only source for map
    markers because DB rows can legitimately lag behind the realtime feed.
    """
    if not isinstance(train, dict):
        return None

    raw_id = train.get("id") or train.get("trainNum") or train.get("vehicle_id") or train.get("service_id") or train.get("shortname") or ""
    raw_id = str(raw_id).strip()
    if not raw_id:
        return None

    vehicle_id = raw_id if raw_id.startswith("BE.NMBS.") else f"BE.NMBS.{raw_id.replace(' ', '.')}"

    try:
        lat = float(train.get("lat") if train.get("lat") is not None else train.get("latitude"))
        lon = float(train.get("lon") if train.get("lon") is not None else train.get("longitude"))
    except Exception:
        return None

    # Belgium plus border stations. Reject 0/0 and obviously invalid values.
    if not (49.0 <= lat <= 52.3 and 2.0 <= lon <= 6.8):
        return None

    # Runtime/map payloads are inconsistent across upstreams: `delay` is often seconds,
    # while `delay_minutes`/`delay_min` are minutes. Always normalize through the
    # shared realtime helper so map/list/detail classifications stay consistent.
    delay_s = normalize_delay_seconds(train)
    delay_min = int(round(delay_s / 60))

    train_type = str(train.get("type") or train.get("train_type") or "").upper().strip()
    if not train_type:
        train_type = "INT" if any(x in vehicle_id.upper() for x in ("THA", "EUR", "ICE", "TGV", "EC")) else "IC"

    now_iso = datetime.now(timezone.utc).isoformat()
    direction = train.get("direction") or train.get("destination") or train.get("to") or ""

    return {
        "id": vehicle_id,
        "shortname": train.get("shortname") or train.get("trainNum") or raw_id.replace("BE.NMBS.", "").replace(".", " "),
        "train_number": str(train.get("train_number") or train.get("trainNum") or raw_id).replace("BE.NMBS.", "").replace(".", " "),
        "type": train_type,
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "status": "moving",
        "active": True,
        "delay": delay_s,
        "delay_minutes": delay_min,
        "delay_bucket": _delay_bucket_from_seconds(delay_s),
        "origin": train.get("origin") or train.get("from") or None,
        "destination": direction or None,
        "origin_id": train.get("origin_id"),
        "destination_id": train.get("destination_id"),
        "previous_stop": train.get("previous_stop"),
        "next_stop": train.get("next_stop") or direction or None,
        "platform": train.get("platform") or "",
        "first_seen": train.get("first_seen") or now_iso,
        "last_seen": train.get("last_seen") or now_iso,
        "freshness": "live",
        "freshness_s": 0,
        "poll_count": train.get("poll_count") or 1,
        "position_source": "irail_trains",
        "segment_pct": train.get("segment_pct"),
        "trip_id": train.get("trip_id"),
        "stop_count": train.get("stop_count"),
    }


def _valid_live_map_coordinate(lat_value: object, lon_value: object) -> bool:
    try:
        lat = float(lat_value)
        lon = float(lon_value)
    except Exception:
        return False
    if lat == 0 and lon == 0:
        return False
    return 49.0 <= lat <= 52.3 and 2.0 <= lon <= 6.8


def _has_drawable_live_position(train: dict) -> bool:
    if not isinstance(train, dict):
        return False
    return _valid_live_map_coordinate(
        train.get("lat") if train.get("lat") is not None else train.get("latitude"),
        train.get("lon") if train.get("lon") is not None else train.get("longitude"),
    )


def _position_confidence_for_source(source: object) -> str:
    text = str(source or "").lower()
    if "irail_trains" in text or "train_endpoint" in text:
        return "medium"
    if any(marker in text for marker in ("anchor", "station", "origin", "endpoint", "dwell")):
        return "low"
    if "interpolated" in text or "segment" in text:
        return "medium"
    return "medium"


def _trains_from_snapshot(snapshot: dict, limit: int, train_type: str = "") -> list[dict]:
    if not isinstance(snapshot, dict):
        return []
    rows = snapshot.get("trains")
    geojson = not isinstance(rows, list)
    if geojson:
        rows = snapshot.get("features")
    if not isinstance(rows, list):
        return []
    trains: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if geojson:
            geometry = row.get("geometry") or {}
            coords = geometry.get("coordinates") or []
            if geometry.get("type") != "Point" or len(coords) < 2:
                continue
            row = {**(row.get("properties") or {}), "lon": coords[0], "lat": coords[1]}
        if train_type and str(row.get("type") or "").upper() != train_type:
            continue
        if not _has_drawable_live_position(row):
            continue
        trains.append(dict(row))
        if len(trains) >= limit:
            break
    return trains


def _stamp_live_map_stats(
    payload: dict,
    *,
    source: str | None = None,
    raw_source_count: int | None = None,
    registry_metrics: dict | None = None,
    snapshot_count: int = 0,
    station_call_count: int = 0,
) -> dict:
    if not isinstance(payload, dict):
        return payload
    stats = payload.setdefault("stats", {})
    rows = payload.get("trains") if isinstance(payload.get("trains"), list) else []
    generated_at = payload.get("timestamp") or stats.get("generated_at")
    stats_source = source or stats.get("source") or "map_live"
    computed = compute_live_map_stats(
        rows,
        source=str(stats_source),
        generated_at=generated_at,
        registry_metrics=registry_metrics or stats.get("registry"),
        snapshot_count=snapshot_count,
        station_call_count=station_call_count,
    )
    stats.update(computed)
    payload["trains"] = visible_live_train_rows(rows, generated_at=generated_at)
    if raw_source_count is not None:
        stats["raw_source_count"] = max(int(raw_source_count), computed["raw_source_count"])
    stats["accepted"] = stats["visible_train_count"]
    stats["visible_count"] = stats["visible_train_count"]
    stats["unique_vehicle_count"] = stats["active_train_count"]
    if stats["visible_train_count"] == 0 and stats["active_train_count"] == 0 and not stats.get("stale"):
        stats["data_status"] = "empty"
    payload["count"] = stats["visible_train_count"]
    return payload



async def _irail_live_positions_fallback(limit: int, train_type: Optional[str] = None, *, reason: str = "local_mapfeed_empty") -> dict | None:
    """Direct live-position fallback from iRail /trains.

    The local TrainDB/mapfeed is preferred because it enriches route context,
    but it can legitimately be empty after a fresh deploy, database reset or
    poller warm-up. In that state the platform must not show "0 live trains"
    while the upstream live vehicle feed is available. This fallback is clearly
    marked as lower-context live data and keeps the dashboard/map usable until
    the poller has filled TrainDB.
    """
    try:
        vehicles = await fetch_all_vehicles()
    except Exception as exc:
        log.warning("iRail live-position fallback failed: %s", exc)
        return None
    filter_type = (train_type or "").upper().strip()
    trains: list[dict] = []
    for vehicle in vehicles or []:
        normalized = _normalize_live_train_for_map(vehicle)
        if not normalized:
            continue
        if filter_type and str(normalized.get("type") or "").upper() != filter_type:
            continue
        normalized["position_source"] = normalized.get("position_source") or "irail_trains_endpoint"
        normalized["position_confidence"] = normalized.get("position_confidence") or "medium"
        normalized["fallback_reason"] = reason
        trains.append(normalized)
        if len(trains) >= limit:
            break
    if not trains:
        return None
    stats = {
        "source": "irail_trains_direct",
        "upstream_status": "ok",
        "data_status": "live",
        "stale": False,
        "accepted": len(trains),
        "visible_count": len(trains),
        "unique_vehicle_count": len(trains),
        "position_strategy": "direct_irail_vehicle_coordinates",
        "fallback_reason": reason,
        "irail_trains_endpoint_used": True,
        "context_quality": "position_only",
    }
    provenance = build_provenance(
        source="irail_trains_direct",
        stale=False,
        last_updated=None,
        upstream_status="ok",
        data_status="live",
        count=len(trains),
        contract="map_live",
        notes=[
            "Direct iRail /trains fallback is used because local TrainDB/mapfeed has no drawable live positions yet.",
            "Positions are live, but route/stop context may be less complete until the poller warms up.",
        ],
    )
    stats["provenance"] = provenance
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "count": len(trains),
        "trains": trains,
        "stats": stats,
        "meta": merge_provenance({"source": "irail_trains_direct", "stale": False, "data_status": "live"}, provenance),
    }
    return _stamp_live_map_stats(payload, source="irail_trains_direct", raw_source_count=len(vehicles or []))


def _canonical_map_train_id(value: object) -> str:
    text = str(value or "").strip().upper()
    if not text:
        return ""
    text = text.replace("HTTP://IRAIL.BE/VEHICLE/", "").replace("HTTPS://IRAIL.BE/VEHICLE/", "")
    text = text.replace("BE.NMBS.", "").replace("NMBS/", "")
    text = text.replace(" ", "").replace("-", "").replace("_", "")
    return f"BE.NMBS.{text}" if text else ""


def _has_delay_context(payload: dict) -> bool:
    return any(
        payload.get(key) not in (None, "")
        for key in (
            "delay_seconds",
            "delay_sec",
            "delay",
            "delay_minutes",
            "delay_min",
            "current_delay_min",
            "departure_delay",
            "arrival_delay",
        )
    )


def _delay_bucket_from_seconds(delay_seconds: int) -> str:
    return delay_bucket_from_seconds(delay_seconds)


_MAP_VEHICLE_CONTEXT_CONCURRENCY = 12
# In-flight vehicle-context tasks, keyed by cache key. Each entry remembers the
# owning event loop so a task from a closed loop (test scenarios, restarts) is
# never awaited from a different loop.
_map_vehicle_context_inflight: dict[str, tuple[object, asyncio.Task]] = {}
# In-flight full map builds, same loop-aware pattern: bursts of concurrent
# /api/map/live requests share one build instead of dogpiling the upstream.
_live_map_inflight: dict[str, tuple[object, asyncio.Task]] = {}
# Laatst gelukte kaartpayload per cache key. Een verse build kan op trage
# hardware seconden duren; requests serveren dan direct deze warme payload
# terwijl de verversing op de achtergrond doorloopt (stale-while-revalidate).
_last_map_payload: dict[str, tuple[float, dict]] = {}
_MAP_FRESH_TTL_S = 5
_MAP_WARM_MAX_AGE_S = 120
# Max aantal niet-gecachete /vehicle-verificaties per build. Zonder budget
# verifieerde één build tot 160 treinen door een semafoor van 4 (20-40s);
# met budget en langere context-TTL warmt de dekking in enkele cycli op.
_MAP_VEHICLE_FETCH_BUDGET = 24
_MAP_VEHICLE_CONTEXT_TTL_S = 90


def _vehicle_current_context(vehicle_data: dict) -> dict:
    """Return train-detail-compatible current context from iRail /vehicle data.

    The train detail page uses the current/last-left stop, not the highest
    delay seen on the route. The live map uses this as a safety check for
    rows that local stationboard context would otherwise mark delayed.
    """
    if not isinstance(vehicle_data, dict) or not vehicle_data:
        return {"has_context": False, "delay_minutes": 0, "has_stops": False}
    stops = vehicle_data.get("stops") or []
    if not isinstance(stops, list) or not stops:
        return {"has_context": True, "delay_minutes": 0, "has_stops": False}
    last_left = sum(1 for stop in stops if isinstance(stop, dict) and stop.get("left"))
    current_idx = last_left - 1 if last_left > 0 else 0
    if current_idx < 0 or current_idx >= len(stops):
        return {"has_context": True, "delay_minutes": 0, "has_stops": True}
    stop = stops[current_idx] if isinstance(stops[current_idx], dict) else {}
    delay = effective_delay_minute_values(
        stop.get("arrival_delay_min"),
        stop.get("departure_delay_min"),
    )
    next_stop = None
    if 0 <= last_left < len(stops) and isinstance(stops[last_left], dict):
        next_stop = stops[last_left].get("station")
    origin = stops[0].get("station") if isinstance(stops[0], dict) else None
    destination = stops[-1].get("station") if isinstance(stops[-1], dict) else None
    try:
        delay_minutes = max(0, int(round(float(delay or 0))))
    except Exception:
        delay_minutes = 0
    return {
        "has_context": True,
        "delay_minutes": delay_minutes,
        "has_stops": True,
        "current_stop": stop.get("station"),
        "next_stop": next_stop,
        "origin": origin,
        "destination": destination,
    }


def _vehicle_current_delay_minutes(vehicle_data: dict) -> tuple[bool, int]:
    context = _vehicle_current_context(vehicle_data)
    return bool(context.get("has_context")), int(context.get("delay_minutes") or 0)


def _set_map_delay_fields(item: dict, delay_seconds: int, *, source: str) -> None:
    delay_seconds = max(0, int(delay_seconds or 0))
    delay_minutes = int(round(delay_seconds / 60))
    item["delay"] = delay_seconds
    item["delay_seconds"] = delay_seconds
    item["delay_sec"] = delay_seconds
    item["delay_minutes"] = delay_minutes
    item["delay_min"] = delay_minutes
    item["current_delay_min"] = delay_minutes
    item["delay_bucket"] = _delay_bucket_from_seconds(delay_seconds)
    item["delay_source"] = source


async def _reconcile_map_delays_with_vehicle_context(payload: dict, *, limit: int = 24) -> dict:
    if not isinstance(payload, dict):
        return payload
    rows = payload.get("trains")
    if not isinstance(rows, list):
        return payload
    eligible = [
        row for row in rows
        if isinstance(row, dict)
        and _canonical_map_train_id(row.get("id") or row.get("vehicle_id") or row.get("trainNum") or row.get("shortname") or row.get("train_number"))
    ]
    delayed_rows = [row for row in eligible if normalize_delay_seconds(row) > 0]
    other_rows = [row for row in eligible if normalize_delay_seconds(row) <= 0]
    candidates = (delayed_rows + other_rows)[: max(0, int(limit or 0))]
    if not candidates:
        return payload

    semaphore = asyncio.Semaphore(_MAP_VEHICLE_CONTEXT_CONCURRENCY)
    fetch_budget = {"left": _MAP_VEHICLE_FETCH_BUDGET}

    async def verify(row: dict) -> tuple[dict, dict | None]:
        train_id = _canonical_map_train_id(
            row.get("id")
            or row.get("vehicle_id")
            or row.get("trainNum")
            or row.get("shortname")
            or row.get("train_number")
        )
        if not train_id:
            return row, None
        trip_date = board_day()
        cache_key = f"map_delay_vehicle_context:{train_id}:{trip_date}"
        cached = perf_cache.get(cache_key)
        if isinstance(cached, dict):
            return row, cached

        async def fetch_context() -> dict | None:
            async with semaphore:
                try:
                    vehicle_data = await fetch_vehicle(train_id, trip_date)
                except Exception as exc:
                    log.debug("Map delay vehicle reconciliation failed for %s: %s", train_id, exc)
                    return None
            context = _vehicle_current_context(vehicle_data)
            if not context.get("has_context"):
                row_delay_seconds = normalize_delay_seconds(row)
                row_type = str(row.get("type") or row.get("train_type") or "").upper()
                if not (isinstance(vehicle_data, dict) and not vehicle_data and (row_type in {"INT", "EUR"} or row_delay_seconds >= 15 * 60)):
                    return None
                result = {
                    "delay_minutes": 0,
                    "source": "vehicle_context_unavailable",
                    "has_stops": False,
                }
                perf_cache.set(cache_key, result, ttl_s=_MAP_VEHICLE_CONTEXT_TTL_S)
                return result
            result = {
                "delay_minutes": int(context.get("delay_minutes") or 0),
                "source": "vehicle_current_stop",
                "has_stops": bool(context.get("has_stops")),
                "current_stop": context.get("current_stop"),
                "next_stop": context.get("next_stop"),
                "origin": context.get("origin"),
                "destination": context.get("destination"),
            }
            perf_cache.set(cache_key, result, ttl_s=_MAP_VEHICLE_CONTEXT_TTL_S)
            return result

        loop = asyncio.get_running_loop()
        entry = _map_vehicle_context_inflight.get(cache_key)
        task: asyncio.Task | None = None
        if entry is not None:
            entry_loop, entry_task = entry
            if entry_loop is loop and not entry_task.done():
                task = entry_task
        if task is None:
            # Budget geldt alleen voor nieuwe fetches; cache-hits en meeliften
            # op een lopende fetch blijven gratis. Vertraagde treinen staan
            # vooraan in candidates en krijgen het budget dus eerst.
            if fetch_budget["left"] <= 0:
                return row, None
            fetch_budget["left"] -= 1
            task = asyncio.create_task(fetch_context())
            _map_vehicle_context_inflight[cache_key] = (loop, task)
        try:
            return row, await task
        finally:
            current = _map_vehicle_context_inflight.get(cache_key)
            if task.done() and current is not None and current[1] is task:
                _map_vehicle_context_inflight.pop(cache_key, None)

    for row, info in await asyncio.gather(*(verify(row) for row in candidates)):
        if not info:
            continue
        _set_map_delay_fields(
            row,
            int(info.get("delay_minutes") or 0) * 60,
            source=str(info.get("source") or ("vehicle_current_stop" if info.get("has_stops") else "vehicle_no_current_stops")),
        )
        if info.get("current_stop"):
            row["current_stop"] = info.get("current_stop")
            row["previous_stop"] = info.get("current_stop")
        if info.get("next_stop"):
            row["next_stop"] = info.get("next_stop")
        if info.get("origin") and row.get("origin") in (None, "", [], {}):
            row["origin"] = info.get("origin")
        if info.get("destination") and row.get("destination") in (None, "", [], {}):
            row["destination"] = info.get("destination")
    stats = payload.setdefault("stats", {})
    stats["delay_reconciled_with_vehicle_context"] = len(candidates)
    stats["vehicle_context_concurrency"] = min(_MAP_VEHICLE_CONTEXT_CONCURRENCY, len(candidates))
    return payload


def _merge_direct_positions_with_local_context(direct_payload: dict, local_payload: dict | None, *, limit: int) -> dict:
    """Keep iRail /trains coordinates as source of truth, enrich from local DB.

    Local TrainDB is excellent for route/stop/platform context, but after a
    deploy it may temporarily have no drawable positions.  The direct iRail
    train-position feed is the authoritative source for *where trains are now*.
    This merge prevents local warm-up or registry state from hiding live trains
    while still preserving local context when available.
    """
    direct_source_trains = [t for t in (direct_payload or {}).get("trains") or [] if isinstance(t, dict)]
    direct_trains = [
        dict(t)
        for t in direct_source_trains
        if _has_drawable_live_position(t)
    ]
    local_trains = [dict(t) for t in (local_payload or {}).get("trains") or [] if isinstance(t, dict)]
    local_by_id: dict[str, dict] = {}
    for item in local_trains:
        key = _canonical_map_train_id(item.get("id") or item.get("trainNum") or item.get("shortname") or item.get("train_number"))
        if key:
            local_by_id.setdefault(key, item)

    merged: list[dict] = []
    for direct in direct_trains:
        key = _canonical_map_train_id(direct.get("id") or direct.get("trainNum") or direct.get("shortname") or direct.get("train_number"))
        local = local_by_id.get(key) or {}
        item = dict(direct)
        # Never replace live coordinates/freshness from direct iRail; only fill
        # route context from the local feed. Delay is the exception: /vehicle
        # stop context is the punctuality source used by detail pages, so it
        # must win over the position-only /trains feed when both match.
        for field in (
            "origin", "destination", "direction", "origin_id", "destination_id",
            "previous_stop", "next_stop", "platform", "trip_id", "stop_count",
            "occupancy", "occupancy_source", "segment_pct", "position_confidence",
        ):
            if item.get(field) in (None, "", [], {}):
                value = local.get(field)
                if value not in (None, "", [], {}):
                    item[field] = value
        if local and _has_delay_context(local):
            local_delay_seconds = normalize_delay_seconds(local)
            local_delay_minutes = int(round(local_delay_seconds / 60))
            item["direct_delay_seconds"] = normalize_delay_seconds(direct)
            item["delay"] = local_delay_seconds
            item["delay_seconds"] = local_delay_seconds
            item["delay_sec"] = local_delay_seconds
            item["delay_minutes"] = local_delay_minutes
            item["delay_min"] = local_delay_minutes
            item["current_delay_min"] = local_delay_minutes
            item["delay_bucket"] = _delay_bucket_from_seconds(local_delay_seconds)
            item["delay_source"] = "local_route_context"
        else:
            item.setdefault("delay_source", "direct_position_feed")
        item.setdefault("position_source", "irail_trains_endpoint")
        if item.get("position_confidence") in (None, "", [], {}):
            item["position_confidence"] = _position_confidence_for_source(item.get("position_source"))
        item["context_source"] = "local_traindb" if local else "direct_irail_only"
        merged.append(item)
        if len(merged) >= limit:
            break

    stats = dict((direct_payload or {}).get("stats") or {})
    local_stats = dict((local_payload or {}).get("stats") or {}) if isinstance(local_payload, dict) else {}
    stats.update({
        "source": "irail_trains_direct_primary",
        "upstream_status": "ok",
        "data_status": "live",
        "stale": False,
        "accepted": len(merged),
        "visible_count": len(merged),
        "unique_vehicle_count": len(merged),
        "irail_trains_endpoint_used": True,
        "position_strategy": "direct_irail_vehicle_coordinates_primary",
        "context_quality": "enriched" if any(t.get("context_source") == "local_traindb" for t in merged) else "position_only",
        "local_context_source": local_stats.get("source"),
        "local_context_count": int((local_payload or {}).get("count") or len(local_trains)) if isinstance(local_payload, dict) else 0,
    })
    provenance = build_provenance(
        source="irail_trains_direct_primary",
        stale=False,
        last_updated=None,
        upstream_status="ok",
        data_status="live",
        count=len(merged),
        contract="map_live",
        notes=[
            "Direct iRail /trains positions are the primary live map source; local TrainDB is used only for enrichment.",
            "This prevents poller warm-up, empty local DB state or registry snapshots from hiding live train markers.",
        ],
    )
    stats["provenance"] = provenance
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "count": len(merged),
        "trains": merged,
        "stats": stats,
        "meta": merge_provenance({"source": "irail_trains_direct_primary", "stale": False, "data_status": "live"}, provenance),
    }
    direct_raw = int((direct_payload or {}).get("stats", {}).get("raw_source_count") or len(direct_source_trains))
    return _stamp_live_map_stats(payload, source="irail_trains_direct_primary", raw_source_count=direct_raw)

def _snapshot_stale_fallback(limit: int, *, train_type: str, error: str | None = None) -> dict | None:
    record = runtime_snapshot_store.latest() or runtime_snapshot_store.latest_persisted()
    if not record:
        return None
    snapshot = record.get("snapshot") or {}
    trains = _trains_from_snapshot(snapshot, limit, train_type)
    if not trains:
        return None
    last_updated = record.get("generated_at") or record.get("recorded_at") or snapshot.get("generated_at")
    stats = {
        "source": "snapshot_stale",
        "stale": True,
        "upstream_status": "degraded",
        "data_status": "snapshot_stale",
        "last_updated": last_updated,
        **({"error": error} if error else {}),
    }
    provenance = build_provenance(
        source="snapshot_stale",
        stale=True,
        last_updated=last_updated,
        upstream_status="degraded",
        data_status="snapshot_stale",
        count=len(trains),
        warnings=[error] if error else [],
        contract="map_live",
        notes=["Fallback from the latest runtime snapshot because live map data was unavailable."],
    )
    stats["provenance"] = provenance
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "last_updated": last_updated,
        "count": len(trains),
        "trains": trains,
        "stats": stats,
        "meta": merge_provenance({
            "source": "snapshot_stale",
            "stale": True,
            "upstream_status": "degraded",
            "data_status": "snapshot_stale",
            "last_updated": last_updated,
            **({"error": error} if error else {}),
        }, provenance),
    }
    return _stamp_live_map_stats(payload, source="snapshot_stale", snapshot_count=1)


async def get_live_train_map(limit: int = 500, train_type: Optional[str] = None, active_only: bool = True) -> dict:
    """Canonical live train marker feed for the frontend map.

    This must not call a non-existing iRail /trains endpoint. The app already
    ingests liveboard data into the local train DB through the poller, and
    MapFeedService turns those live trips/stops into map positions using real
    station coordinates. Segment estimates stay on station anchors until real
    route geometry is available.

    Contract stays stable for the frontend/WebSocket:
    {timestamp,count,trains,stats}.
    """
    limit = normalize_snapshot_limit(limit)
    filter_type = (train_type or "").upper().strip()
    cache_key = f"live_train_map:v5:{limit}:{filter_type}:{active_only}"
    cached = perf_cache.get(cache_key)
    if cached is not None:
        return cached

    # Coalesce concurrent identical requests: building the map feed involves
    # upstream calls and vehicle reconciliation, so a burst of clients hitting
    # an expired cache must share one build instead of each rebuilding it.
    loop = asyncio.get_running_loop()
    entry = _live_map_inflight.get(cache_key)
    task: asyncio.Task | None = None
    if entry is not None:
        entry_loop, entry_task = entry
        if entry_loop is loop and not entry_task.done():
            task = entry_task
    if task is None:
        task = asyncio.create_task(_build_and_store_live_train_map(limit, filter_type, active_only, cache_key))
        _live_map_inflight[cache_key] = (loop, task)

        def _cleanup(t: asyncio.Task, key: str = cache_key) -> None:
            current = _live_map_inflight.get(key)
            if current is not None and current[1] is t:
                _live_map_inflight.pop(key, None)

        task.add_done_callback(_cleanup)

    # Stale-while-revalidate: is er een recente warme payload, serveer die
    # meteen en laat de build op de achtergrond doorlopen. Alleen zonder
    # bruikbare warme payload wacht het request op de verse build.
    warm = _last_map_payload.get(cache_key)
    if warm is not None and _time_module.time() - warm[0] <= _MAP_WARM_MAX_AGE_S:
        return warm[1]
    return await asyncio.shield(task)


async def _build_and_store_live_train_map(limit: int, filter_type: str, active_only: bool, cache_key: str) -> dict:
    result = await _build_live_train_map(limit, filter_type, active_only, cache_key)
    try:
        status = str((result.get("stats") or {}).get("data_status") or "") if isinstance(result, dict) else "error"
        if isinstance(result, dict) and status != "error":
            _last_map_payload[cache_key] = (_time_module.time(), result)
    except Exception:  # pragma: no cover - opslag mag serveren nooit breken
        pass
    return result


async def _build_live_train_map(limit: int, filter_type: str, active_only: bool, cache_key: str) -> dict:
    # Optional direct live-source rule: when iRail exposes drawable vehicle
    # coordinates, use them as the position authority and enrich with local
    # TrainDB/runtime context. If the upstream feed is unavailable, the local
    # DB/runtime path below remains the canonical source for visible counts.
    direct_primary = await _irail_live_positions_fallback(
        limit,
        filter_type or None,
        reason="primary_live_positions",
    )

    try:
        # build_map_feed doet zwaar synchroon SQLite-werk; direct aanroepen
        # blokkeert de event loop seconden lang op grote databases, waardoor
        # zelfs lichte endpoints time-outen en nginx de upstream als down
        # markeert (bursts van 503's). Altijd via een worker thread draaien.
        result = await asyncio.to_thread(
            MapFeedService(traindb).build_map_feed,
            limit=limit,
            train_type=filter_type or None,
            active_only=active_only,
            include_route=False,
            use_cache=False,
        )
        if direct_primary and int(direct_primary.get("count") or len(direct_primary.get("trains") or [])) > 0:
            merged = _merge_direct_positions_with_local_context(direct_primary, result, limit=limit)
            merged = await _reconcile_map_delays_with_vehicle_context(merged, limit=min(160, limit))
            try:
                runtime_registry.ingest_many(merged.get("trains") or [], source="irail_trains_direct_primary")
                runtime_registry.cleanup_stale()
            except Exception as exc:
                merged.setdefault("stats", {})["registry_error"] = str(exc)
            perf_cache.set(cache_key, merged, ttl_s=_MAP_FRESH_TTL_S)
            return merged
    except Exception as exc:
        log.error("Live train map DB feed failed: %s", exc, exc_info=True)
        if direct_primary and int(direct_primary.get("count") or len(direct_primary.get("trains") or [])) > 0:
            direct_primary.setdefault("stats", {})["local_context_error"] = str(exc)
            direct_primary["stats"]["source"] = "irail_trains_direct_primary"
            direct_primary["stats"]["position_strategy"] = "direct_irail_vehicle_coordinates_primary"
            perf_cache.set(cache_key, direct_primary, ttl_s=_MAP_FRESH_TTL_S)
            return direct_primary
        fallback = await asyncio.to_thread(_snapshot_stale_fallback, limit, train_type=filter_type, error=str(exc))
        if fallback:
            perf_cache.set(cache_key, fallback, ttl_s=_MAP_FRESH_TTL_S)
            return fallback
        result = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "count": 0,
            "trains": [],
            "stats": {
                "source": "db_map_feed",
                "upstream_status": "unavailable",
                "data_status": "error",
                "error": str(exc),
                "accepted": 0,
            },
        }

    stats = result.setdefault("stats", {}) if isinstance(result, dict) else {}
    upstream_source = stats.get("source") or "db_map_feed"
    is_stale_result = bool(stats.get("stale")) or upstream_source in {"db_stale", "snapshot_stale"}
    stats["source"] = upstream_source
    stats.setdefault("upstream_status", "degraded" if is_stale_result else "ok")
    stats.setdefault("data_status", "stale" if is_stale_result else "live")
    stats["position_strategy"] = "liveboard_db_station_anchor"
    stats["irail_trains_endpoint_used"] = False

    # Normalize legacy MapFeedService output to the exact frontend contract.
    trains = result.get("trains", []) if isinstance(result, dict) else []
    if not trains:
        direct_fallback = await _irail_live_positions_fallback(
            limit,
            filter_type or None,
            reason="local_mapfeed_empty",
        )
        if direct_fallback:
            perf_cache.set(cache_key, direct_fallback, ttl_s=_MAP_FRESH_TTL_S)
            return direct_fallback
        fallback = await asyncio.to_thread(_snapshot_stale_fallback, limit, train_type=filter_type)
        if fallback:
            perf_cache.set(cache_key, fallback, ttl_s=_MAP_FRESH_TTL_S)
            return fallback

    normalized_trains = []
    for train in trains:
        if not isinstance(train, dict):
            continue
        normalized = dict(train)
        lat = train.get("lat")
        lon = train.get("lon")
        if lat in (None, "") or lon in (None, ""):
            continue
        try:
            normalized["lat"] = round(float(lat), 6)
            normalized["lon"] = round(float(lon), 6)
        except Exception:
            continue
        normalized.setdefault("active", True)
        normalized.setdefault("freshness", "live")
        normalized.setdefault("position_source", "db_map_feed")
        if normalized.get("position_confidence") in (None, "", [], {}):
            normalized["position_confidence"] = _position_confidence_for_source(normalized.get("position_source"))
        delay = normalize_delay_seconds(normalized)
        delay_minutes = round(delay / 60)
        normalized["delay"] = delay
        normalized["delay_seconds"] = delay
        normalized["delay_sec"] = delay
        normalized["delay_minutes"] = delay_minutes
        normalized["delay_min"] = delay_minutes
        normalized["current_delay_min"] = delay_minutes
        normalized.setdefault("delay_bucket", _delay_bucket_from_seconds(delay))
        if not normalized.get("destination"):
            normalized["destination"] = normalized.get("direction") or normalized.get("next_stop") or ""
        if not normalized.get("direction"):
            normalized["direction"] = normalized.get("destination") or ""
        if not normalized.get("origin"):
            normalized["origin"] = normalized.get("previous_stop") or ""
        normalized_trains.append(normalized)

    result["timestamp"] = result.get("timestamp") or datetime.now(timezone.utc).isoformat()

    if is_stale_result:
        result["trains"] = normalized_trains[:limit]
        result["count"] = len(result["trains"])
        result["last_updated"] = result.get("last_updated") or stats.get("last_updated")
        result["meta"] = {
            "source": upstream_source,
            "stale": True,
            "upstream_status": stats.get("upstream_status", "degraded"),
            "data_status": stats.get("data_status", "stale"),
            "last_updated": result.get("last_updated"),
        }
        _stamp_live_map_stats(result, source=upstream_source)
        perf_cache.set(cache_key, result, ttl_s=_MAP_FRESH_TTL_S)
        return result

    try:
        runtime_registry.ingest_many(normalized_trains, source="db_map_feed")
        runtime_registry.cleanup_stale()
        registry_result = runtime_registry.map_snapshot(
            limit=limit,
            train_type=filter_type or None,
            active_only=active_only,
        )

        db_stats = dict(stats)
        registry_stats = dict(registry_result.get("stats") or {})
        registry_stats.update(
            {
                key: value
                for key, value in db_stats.items()
                if key not in {"source", "registry"}
            }
        )
        registry_stats["source"] = "runtime_registry"
        registry_stats["upstream_status"] = db_stats.get("upstream_status", "ok")
        if bool(db_stats.get("stale")) or str(db_stats.get("source", "")).endswith("stale"):
            registry_stats["data_status"] = db_stats.get("data_status", "stale")
        else:
            registry_stats["data_status"] = "live" if registry_result.get("count", 0) else "empty"
        registry_stats["upstream_source"] = "db_map_feed"
        registry_stats["upstream_stats"] = db_stats
        registry_result["stats"] = registry_stats
        result = registry_result
    except Exception as exc:
        log.error("Runtime registry ingest failed: %s", exc, exc_info=True)
        result["trains"] = normalized_trains[:limit]
        result["count"] = len(result["trains"])
        result.setdefault("stats", {})["registry_error"] = str(exc)

    final_stats = result.setdefault("stats", {}) if isinstance(result, dict) else {}
    final_count = int(result.get("count") or len(result.get("trains") or [])) if isinstance(result, dict) else 0
    if final_count == 0 and final_stats.get("source") == "runtime_registry" and normalized_trains:
        # The in-memory registry can be polluted by older no-position ingests.
        # For the live map, a freshly built DB/liveboard feed with coordinates
        # is safer than a registry snapshot with zero drawable markers.
        result = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "count": len(normalized_trains[:limit]),
            "trains": normalized_trains[:limit],
            "stats": {
                **final_stats,
                "source": "db_map_feed_direct",
                "data_status": "live",
                "registry_positionless_total": (final_stats.get("registry") or {}).get("total_count"),
                "direct_fallback_reason": "registry_snapshot_without_positions",
            },
        }
        final_stats = result["stats"]
        final_count = result["count"]
    elif final_count == 0 and final_stats.get("source") == "runtime_registry":
        direct_fallback = await _irail_live_positions_fallback(
            limit,
            filter_type or None,
            reason="registry_snapshot_without_positions",
        )
        if direct_fallback:
            result = direct_fallback
            final_stats = result.setdefault("stats", {})
            final_count = int(result.get("count") or len(result.get("trains") or []))
    result = await _reconcile_map_delays_with_vehicle_context(result, limit=min(160, limit))
    _stamp_live_map_stats(result, source=str(final_stats.get("source") or "runtime_registry"), registry_metrics=final_stats.get("registry"))
    final_stats = result.setdefault("stats", {}) if isinstance(result, dict) else {}
    final_count = int(result.get("count") or 0) if isinstance(result, dict) else 0
    provenance = build_provenance(
        source=str(final_stats.get("source") or "runtime_registry"),
        stale=bool(final_stats.get("stale")),
        last_updated=result.get("last_updated") if isinstance(result, dict) else final_stats.get("last_updated"),
        upstream_status=str(final_stats.get("upstream_status") or "unknown"),
        data_status=str(final_stats.get("data_status") or ("live" if final_count else "empty")),
        count=final_count,
        warnings=[final_stats.get("error"), final_stats.get("registry_error")],
        contract="map_live",
        notes=["Map live data is generated from the runtime registry, TrainDB station anchors and stale snapshot fallback."],
    )
    final_stats["provenance"] = provenance
    result["meta"] = merge_provenance(result.get("meta"), provenance)
    perf_cache.set(cache_key, result, ttl_s=_MAP_FRESH_TTL_S)
    return result

async def get_all_vehicles(limit: int = 500) -> dict:
    return await get_live_train_map(limit=limit)


async def get_map_live(limit: int = 500, train_type: Optional[str] = None, active_only: bool = True) -> dict:
    return await get_live_train_map(limit=limit, train_type=train_type, active_only=active_only)


def get_map_train(vehicle_id: str) -> dict:
    cache_key = f"map_train:{vehicle_id}"
    cached = perf_cache.get(cache_key)
    if cached is not None:
        return cached
    row = MapFeedService(traindb).get_train_detail(vehicle_id)
    if not row:
        raise HTTPException(404, f"Geen actieve rit gevonden voor {vehicle_id}")
    perf_cache.set(cache_key, row, ttl=3)
    return row


async def get_composition(train_id: str, date: Optional[str] = None) -> dict:
    data = await fetch_composition(train_id, date)
    if not data:
        raise HTTPException(404, f"Geen compositie gevonden voor {train_id}")
    return data
