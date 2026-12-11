"""iRail facade with compatibility exports.

This module remains the public import surface for the rest of the app,
while the implementation is split across app.integrations.* modules.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Optional

import httpx

from .integrations.irail_client import fetch_composition_payload, fetch_connections_payload, fetch_disturbances_payload, fetch_liveboard_payload, fetch_stations_payload, fetch_trains_payload, fetch_vehicle_payload, fetch_vehicle_payload_candidates
from .integrations.irail_normalizer import STATION_NAME_MAP, build_station_info_response, get_station_meta, resolve_station, station_search_enriched, station_search_scored, station_to_id
from .integrations.irail_parser import _detect_type, _hafas_id, _irail_date, _normalize_vehicle_id, _service_id, _ts_hhmm, parse_all_vehicles_payload, parse_composition_payload, parse_connections_payload, parse_disturbances_payload, parse_station_board_entry, parse_station_board_items, parse_stations_list_payload, parse_vehicle_payload, parse_vehicle_raw_payload

log = logging.getLogger("spoortrack.irail")

# iRail returns 404 for some planned/liveboard vehicles and compositions
# (especially late-evening, international or recently cancelled services).
# Those are expected data misses, not backend failures. Keep a short negative
# cache so the poller does not hammer the same missing vehicle every cycle and
# the logs do not look like the backend connection is broken.
_NEGATIVE_CACHE: dict[str, float] = {}
_NEGATIVE_TTL_SECONDS = 20 * 60
_LAST_UPSTREAM_ERRORS: dict[str, dict] = {}


def remember_upstream_error(kind: str, exc: Exception) -> None:
    _LAST_UPSTREAM_ERRORS[kind] = {"message": f"{exc.__class__.__name__}: {exc}", "ts": time.time()}


def clear_upstream_error(kind: str) -> None:
    _LAST_UPSTREAM_ERRORS.pop(kind, None)


def get_last_upstream_error(kind: str, max_age_s: int = 60) -> dict | None:
    record = _LAST_UPSTREAM_ERRORS.get(kind)
    if not record:
        return None
    if time.time() - float(record.get("ts") or 0) > max_age_s:
        _LAST_UPSTREAM_ERRORS.pop(kind, None)
        return None
    return dict(record)


def _miss_key(kind: str, service_id: str, date_str: Optional[str]) -> str:
    return f"{kind}:{date_str or ''}:{(service_id or '').upper().replace(' ', '')}"


def _is_negative_cached(kind: str, service_id: str, date_str: Optional[str]) -> bool:
    key = _miss_key(kind, service_id, date_str)
    expires = _NEGATIVE_CACHE.get(key)
    if not expires:
        return False
    if expires <= time.time():
        _NEGATIVE_CACHE.pop(key, None)
        return False
    return True


def _remember_negative(kind: str, service_id: str, date_str: Optional[str]) -> None:
    # Opportunistic cleanup to keep the in-memory cache small.
    now = time.time()
    for key, expires in list(_NEGATIVE_CACHE.items()):
        if expires <= now:
            _NEGATIVE_CACHE.pop(key, None)
    _NEGATIVE_CACHE[_miss_key(kind, service_id, date_str)] = now + _NEGATIVE_TTL_SECONDS


def _is_http_404(exc: Exception) -> bool:
    return isinstance(exc, httpx.HTTPStatusError) and getattr(exc.response, 'status_code', None) == 404


async def fetch_int_train_fallback(service_id: str, date_str: Optional[str] = None) -> dict:
    """Fallback voor internationale treinen die iRail niet altijd direct teruggeeft."""
    return await fetch_vehicle_payload_candidates(service_id, date_str)


async def fetch_station_board_raw(station: str, date_str: Optional[str] = None, arrdep: str = "DEP", *, timeout_s: float | None = None) -> list[dict]:
    import asyncio
    deadline = asyncio.get_running_loop().time() + timeout_s if timeout_s is not None else None

    async def _call(date_p: str, time_p: str) -> list[dict]:
        try:
            async with asyncio.timeout_at(deadline):
                payload = await fetch_liveboard_payload(station, date=date_p, time=time_p, arrdep=arrdep)
            return parse_station_board_items(payload, arrdep=arrdep)
        except Exception as e:
            log.error("Station board raw %s %s: %s", arrdep, station, e)
            if deadline is not None:
                raise
            return []

    from zoneinfo import ZoneInfo

    _bel = ZoneInfo("Europe/Brussels")
    now = datetime.now(_bel)
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=_bel) if date_str else now
    deps = await _call(_irail_date(dt), dt.strftime("%H%M"))
    if len(deps) < 3 and arrdep == "DEP":
        tm = (dt + timedelta(days=1)).replace(hour=4, minute=0)
        try:
            deps += await _call(_irail_date(tm), "0400")
        except Exception:
            if not deps:
                raise
    return deps


async def fetch_station_board(station: str, date_str: Optional[str] = None, arrdep: str = "DEP", *, timeout_s: float | None = None) -> list[dict]:
    options = {"timeout_s": timeout_s} if timeout_s is not None else {}
    raw = await fetch_station_board_raw(station, date_str, arrdep=arrdep, **options)
    board_type = "arrival" if arrdep == "ARR" else "departure"
    result = []
    station_norm = station.strip().casefold()
    for d in raw:
        fmt = parse_station_board_entry(d, station, board_type=board_type)
        if arrdep == "DEP":
            dest = (fmt.get("to") or fmt.get("destination") or "").strip().casefold()
            if dest == station_norm:
                continue
            if d.get("left", "0") == "1":
                continue
        result.append(fmt)
    return result


async def fetch_liveboard_raw(station: str, date_str: Optional[str] = None) -> list[dict]:
    return await fetch_station_board_raw(station, date_str, arrdep="DEP")


async def fetch_liveboard(station: str, date_str: Optional[str] = None) -> list[dict]:
    return await fetch_station_board(station, date_str, arrdep="DEP")


async def fetch_arrivals(station: str, date_str: Optional[str] = None) -> list[dict]:
    return await fetch_station_board(station, date_str, arrdep="ARR")


async def is_train_arrived(service_id: str) -> bool:
    try:
        data = await fetch_vehicle(service_id)
        stops = data.get("stops", [])
        if not stops:
            return False
        return stops[-1].get("left", False)
    except Exception:
        return False


async def fetch_vehicle_raw(service_id: str, date_str: Optional[str] = None) -> dict:
    if _is_negative_cached("vehicle_raw", service_id, date_str):
        log.debug("Vehicle raw %s: overgeslagen door tijdelijke 404-cache", service_id)
        return {}
    try:
        data = await fetch_vehicle_payload(service_id, date_str)
    except Exception as e:
        if _is_http_404(e):
            _remember_negative("vehicle_raw", service_id, date_str)
            log.info("Vehicle raw %s niet beschikbaar bij iRail (404); tijdelijk gecachet", service_id)
        else:
            log.warning("Vehicle raw %s: %s", service_id, e)
        return {}
    return parse_vehicle_raw_payload(data, service_id)


async def fetch_vehicle(service_id: str, date_str: Optional[str] = None) -> dict:
    if _is_negative_cached("vehicle", service_id, date_str):
        log.debug("Vehicle %s: overgeslagen door tijdelijke 404-cache", service_id)
        return {}
    try:
        data = await fetch_vehicle_payload(service_id, date_str)
    except Exception as e:
        if _is_http_404(e):
            _remember_negative("vehicle", service_id, date_str)
            log.info("Vehicle %s niet beschikbaar bij iRail (404); tijdelijk gecachet", service_id)
        else:
            log.warning("Vehicle %s: %s", service_id, e)
        return {}
    return parse_vehicle_payload(data, service_id)


async def fetch_connections(
    from_station: str,
    to_station: str,
    time_str: Optional[str] = None,
    date_str: Optional[str] = None,
    time_selection: str = "depart",
) -> list[dict]:
    try:
        conns = await fetch_connections_payload(from_station, to_station, time_str, date_str, time_selection=time_selection)
    except Exception as e:
        remember_upstream_error("connections", e)
        log.error("Connections %s→%s: %s", from_station, to_station, e)
        return []
    clear_upstream_error("connections")
    return parse_connections_payload(conns, from_station, to_station)


async def fetch_composition(service_id: str, date_str: Optional[str] = None) -> dict:
    if _is_negative_cached("composition", service_id, date_str):
        log.debug("Composition %s: overgeslagen door tijdelijke 404-cache", service_id)
        return {}
    try:
        data = await fetch_composition_payload(service_id, date_str)
    except Exception as e:
        if _is_http_404(e):
            _remember_negative("composition", service_id, date_str)
            log.info("Composition %s niet beschikbaar bij iRail (404); tijdelijk gecachet", service_id)
        else:
            log.warning("Composition %s: %s", service_id, e)
        return {}
    return parse_composition_payload(data, service_id)


async def fetch_disturbances() -> list[dict]:
    items = await fetch_disturbances_payload()
    return parse_disturbances_payload(items)


async def fetch_stations_list() -> list[dict]:
    try:
        stations = await fetch_stations_payload()
    except Exception as e:
        log.error("Stations: %s", e)
        return []
    return parse_stations_list_payload(stations)


async def fetch_station_info(station: str, date_str: Optional[str] = None, *, board_timeout_s: float | None = None) -> dict:
    import asyncio as _asyncio

    # Vertrek- en aankomstbord parallel ophalen: sequentieel kostte dit twee
    # volledige iRail-rondreizen na elkaar per stationsweergave.
    options = {"timeout_s": board_timeout_s} if board_timeout_s is not None else {}
    dep_result, arr_result = await _asyncio.gather(
        fetch_station_board(station, date_str, arrdep="DEP", **options),
        fetch_station_board(station, date_str, arrdep="ARR", **options),
        return_exceptions=True,
    )
    if isinstance(dep_result, Exception):
        log.error("station_board DEP %s: %s", station, dep_result)
        departures = []
    else:
        departures = dep_result
    if isinstance(arr_result, Exception):
        log.error("station_board ARR %s: %s", station, arr_result)
        arrivals = []
    else:
        arrivals = arr_result

    try:
        meta = get_station_meta(station)
    except Exception as e:
        log.error("get_station_meta %s: %s", station, e)
        meta = {"uri": "", "display_name": station, "station": {}, "facilities": {}, "embarkment": {}}

    result = build_station_info_response(station, departures, arrivals, meta)
    if board_timeout_s is not None:
        result["meta"]["board_status"] = {
            "departures": "unavailable" if isinstance(dep_result, Exception) else "ok",
            "arrivals": "unavailable" if isinstance(arr_result, Exception) else "ok",
        }
    return result


async def fetch_all_vehicles() -> list[dict]:
    if _is_negative_cached("all_vehicles", "all", None):
        log.debug("All vehicles: overgeslagen door tijdelijke iRail /trains 404-cache")
        return []
    try:
        trains = await fetch_trains_payload()
    except Exception as e:
        remember_upstream_error("all_vehicles", e)
        if _is_http_404(e):
            _remember_negative("all_vehicles", "all", None)
            log.debug("All vehicles niet beschikbaar bij iRail /trains (404); tijdelijke fallback naar lokale runtime")
        else:
            log.warning("All vehicles: %s", e)
        return []
    clear_upstream_error("all_vehicles")
    return parse_all_vehicles_payload(trains)


async def fetch_delay(station: str, service_id: str, departure_date: Optional[str] = None) -> dict:
    vdata = await fetch_vehicle(service_id, departure_date)
    if not vdata or not vdata.get("stops"):
        return {"delay_minutes": None, "irail_status": "no_data"}
    sl = station.lower().replace("-", " ")
    for s in vdata["stops"]:
        if sl in s["station"].lower().replace("-", " "):
            return {
                "delay_minutes": s["departure_delay_min"],
                "delay_reason": vdata["alerts"][0]["header"] if vdata["alerts"] else None,
                "irail_status": "ok",
            }
    return {"delay_minutes": None, "irail_status": "station_not_found"}
