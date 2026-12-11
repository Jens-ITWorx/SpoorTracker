"""Low-level iRail HTTP client functions."""
from __future__ import annotations

import asyncio as _asyncio
import copy
import hashlib
import json
import logging
import time as _time
import weakref
from datetime import datetime
from typing import Optional

import httpx

from ..config import IRAIL_UA
from .irail_parser import _irail_date, _normalize_vehicle_id

log = logging.getLogger("spoortrack.irail")
BASE = "https://api.irail.be/v1"
TIMEOUT = httpx.Timeout(6.0, connect=3.0, read=6.0, write=6.0, pool=3.0)
TRAIN_TIMEOUT = httpx.Timeout(8.0, connect=3.0, read=8.0, write=6.0, pool=3.0)
DEFAULT_HEADERS = {"User-Agent": IRAIL_UA}
_POOL_LIMITS = httpx.Limits(max_connections=16, max_keepalive_connections=8, keepalive_expiry=30.0)

# iRail is an external public API. When it slows down, the app must keep
# serving the last known useful data instead of letting many concurrent
# requests pile up and making the frontend look disconnected.
_IRAIL_SEMAPHORE = _asyncio.Semaphore(4)
_JSON_CACHE: dict[str, tuple[float, float, object]] = {}

# One shared client per event loop so keep-alive connections are reused across
# calls instead of paying a TCP+TLS handshake per request. The client is bound
# to the loop it was created on; tests that spin up fresh loops via asyncio.run
# get a fresh client automatically.
_shared_client: httpx.AsyncClient | None = None
_shared_client_loop: "weakref.ref[_asyncio.AbstractEventLoop] | None" = None


def _get_shared_client() -> httpx.AsyncClient:
    global _shared_client, _shared_client_loop
    loop = _asyncio.get_running_loop()
    if (
        _shared_client is not None
        and not _shared_client.is_closed
        and _shared_client_loop is not None
        and _shared_client_loop() is loop
    ):
        return _shared_client
    _shared_client = httpx.AsyncClient(
        timeout=TIMEOUT,
        follow_redirects=True,
        headers=DEFAULT_HEADERS,
        limits=_POOL_LIMITS,
    )
    _shared_client_loop = weakref.ref(loop)
    return _shared_client


async def aclose_shared_client() -> None:
    """Close the pooled iRail client; called from the app lifespan shutdown."""
    global _shared_client, _shared_client_loop
    client = _shared_client
    _shared_client = None
    _shared_client_loop = None
    if client is not None and not client.is_closed:
        try:
            await client.aclose()
        except Exception:  # pragma: no cover - shutdown must never raise
            pass


def _cache_key(url: str, params: dict) -> str:
    raw = json.dumps({"url": url, "params": params}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _get_cached_json(key: str, *, allow_stale: bool = False, copy_on_read: bool = True):
    item = _JSON_CACHE.get(key)
    if not item:
        return None
    fresh_until, stale_until, data = item
    now = _time.time()
    if fresh_until > now or (allow_stale and stale_until > now):
        # copy_on_read=False is reserved for hot feeds whose parsers are
        # strictly read-only (e.g. /trains); it avoids deep-copying a large
        # payload on every cache hit.
        return copy.deepcopy(data) if copy_on_read else data
    if stale_until <= now:
        _JSON_CACHE.pop(key, None)
    return None


def _put_cached_json(key: str, data: object, ttl_seconds: int, stale_seconds: int) -> None:
    now = _time.time()
    _JSON_CACHE[key] = (now + ttl_seconds, now + stale_seconds, copy.deepcopy(data))
    if len(_JSON_CACHE) > 512:
        for cache_key, (_, stale_until, _) in list(_JSON_CACHE.items()):
            if stale_until <= now:
                _JSON_CACHE.pop(cache_key, None)
        if len(_JSON_CACHE) > 512:
            for cache_key in list(_JSON_CACHE.keys())[:128]:
                _JSON_CACHE.pop(cache_key, None)


# Een request mag nooit langer dan dit op een Retry-After wachten: de stale
# cache is dan een beter antwoord dan een hangend endpoint.
RETRY_AFTER_CAP_S = 10.0


def _retry_after_seconds(value: str | None, fallback: float) -> float:
    """Retry-After in seconden (getal of HTTP-datum), begrensd op RETRY_AFTER_CAP_S."""
    if not value:
        return min(fallback, RETRY_AFTER_CAP_S)
    try:
        seconds = float(value)
    except ValueError:
        try:
            from email.utils import parsedate_to_datetime

            seconds = parsedate_to_datetime(value).timestamp() - _time.time()
        except (TypeError, ValueError, IndexError, OverflowError):
            seconds = fallback
    return max(0.0, min(seconds, RETRY_AFTER_CAP_S))


async def _irail_get(client: httpx.AsyncClient, url: str, params: dict, max_retries: int = 2, timeout: httpx.Timeout | None = None) -> httpx.Response:
    """GET met retry en exponential backoff bij 429/503 en transportfouten."""
    delay = 2.0
    for attempt in range(max_retries):
        last_attempt = attempt >= max_retries - 1
        try:
            async with _IRAIL_SEMAPHORE:
                r = await client.get(url, params=params, timeout=timeout or TIMEOUT)
        except httpx.TransportError as exc:  # timeouts, connect- en protocolfouten
            if last_attempt:
                raise
            log.warning("iRail %s — wacht %.0fs (poging %s/%s)", type(exc).__name__, delay, attempt + 1, max_retries)
            await _asyncio.sleep(delay)
            delay *= 1.5
            continue
        if r.status_code in (429, 503) and not last_attempt:
            wait = _retry_after_seconds(r.headers.get("Retry-After"), delay)
            log.warning("iRail %s — wacht %.0fs (poging %s/%s)", r.status_code, wait, attempt + 1, max_retries)
            await _asyncio.sleep(wait)
            delay *= 2
            continue
        r.raise_for_status()
        return r
    raise httpx.HTTPStatusError(f"iRail {url} mislukt na {max_retries} pogingen", request=None, response=None)


# Lopende upstream-fetches per cachekey. Gelijktijdige cache-misses (meerdere
# gebruikers op hetzelfde bord, live-map + poller op /trains) delen één
# iRail-call i.p.v. elk de semafoor en het rate-limit te belasten.
_INFLIGHT: dict[str, _asyncio.Task] = {}


async def _fetch_and_cache(client, key, url, params, max_retries, timeout, ttl_seconds, stale_seconds):
    try:
        r = await _irail_get(client, url, params, max_retries=max_retries, timeout=timeout)
        data = r.json()
        _put_cached_json(key, data, ttl_seconds=ttl_seconds, stale_seconds=stale_seconds)
        return data
    finally:
        if _INFLIGHT.get(key) is _asyncio.current_task():
            _INFLIGHT.pop(key, None)


async def _json_get_cached(client: httpx.AsyncClient, url: str, params: dict, *, ttl_seconds: int = 20, stale_seconds: int = 600, max_retries: int = 2, timeout: httpx.Timeout | None = None, copy_on_read: bool = True) -> dict | list:
    key = _cache_key(url, params)
    fresh = _get_cached_json(key, copy_on_read=copy_on_read)
    if fresh is not None:
        return fresh
    try:
        loop = _asyncio.get_running_loop()
        task = _INFLIGHT.get(key)
        if task is None or task.done() or task.get_loop() is not loop:
            task = loop.create_task(
                _fetch_and_cache(client, key, url, params, max_retries, timeout, ttl_seconds, stale_seconds)
            )
            # Exceptie altijd ophalen, ook als alle aanvragers al geannuleerd zijn.
            task.add_done_callback(lambda t: t.cancelled() or t.exception())
            _INFLIGHT[key] = task
        # shield: een geannuleerde aanvrager mag de gedeelde fetch niet afbreken.
        data = await _asyncio.shield(task)
        return copy.deepcopy(data) if copy_on_read else data
    except Exception:
        stale = _get_cached_json(key, allow_stale=True, copy_on_read=copy_on_read)
        if stale is not None:
            log.warning("iRail tijdelijk niet bereikbaar voor %s; stale cache gebruikt", url.rsplit("/", 1)[-1])
            return stale
        raise


async def fetch_liveboard_payload(station: str, *, date: str, time: str, arrdep: str = "DEP") -> dict:
    return await _json_get_cached(_get_shared_client(), f"{BASE}/liveboard", {
        "station": station,
        "lang": "nl",
        "format": "json",
        "arrdep": arrdep,
        "alerts": "true",
        "date": date,
        "time": time,
    }, ttl_seconds=20, stale_seconds=900, max_retries=1)


async def fetch_vehicle_payload(service_id: str, date_str: Optional[str] = None) -> dict:
    from zoneinfo import ZoneInfo

    normalized = _normalize_vehicle_id(service_id)
    dt = datetime.strptime(date_str, "%Y-%m-%d") if date_str else datetime.now(ZoneInfo("Europe/Brussels"))
    params = {"id": normalized, "date": _irail_date(dt), "lang": "nl", "format": "json", "alerts": "true"}
    return await _json_get_cached(_get_shared_client(), f"{BASE}/vehicle", params, ttl_seconds=45, stale_seconds=1800, max_retries=1, timeout=TRAIN_TIMEOUT)


async def fetch_vehicle_payload_candidates(service_id: str, date_str: Optional[str] = None) -> dict:
    from zoneinfo import ZoneInfo

    dt = datetime.strptime(date_str, "%Y-%m-%d") if date_str else datetime.now(ZoneInfo("Europe/Brussels"))
    base = (service_id or "").replace(" ", "").upper()
    normalized = _normalize_vehicle_id(base)
    bare = normalized.replace("BE.NMBS.", "", 1)
    candidates = [
        normalized,
        _normalize_vehicle_id(bare.lstrip('0')) if bare else normalized,
        f"eurostar.{bare}",
        f"thalys.{bare}",
        bare,
    ]
    seen = set()
    candidates = [c for c in candidates if c and not (c in seen or seen.add(c))]

    params_base = {"date": _irail_date(dt), "lang": "nl", "format": "json"}
    client = _get_shared_client()
    for candidate in candidates:
        try:
            data = await _json_get_cached(client, f"{BASE}/vehicle", {**params_base, "id": candidate}, ttl_seconds=45, stale_seconds=1800, max_retries=1)
            if isinstance(data, dict) and (data.get("stops") or data.get("vehicleinfo")):
                log.info("INT fallback OK: %s → %s", service_id, candidate)
                return data
        except Exception:
            continue
    log.warning("INT fallback mislukt voor %s — alle varianten geprobeerd", service_id)
    return {}


async def fetch_connections_payload(
    from_station: str,
    to_station: str,
    time_str: Optional[str] = None,
    date_str: Optional[str] = None,
    time_selection: str = "depart",
) -> list[dict]:
    params = {"from": from_station, "to": to_station, "lang": "nl", "format": "json", "typeOfTransport": "trains"}
    if time_selection == "arrive":
        # iRail/HAFAS supports arrival-oriented searches through timeSel.
        # Keeping this optional preserves existing departure-first behavior.
        params["timeSel"] = "arrival"
    if time_str:
        params["time"] = time_str.replace(":", "")
    if date_str:
        try:
            params["date"] = _irail_date(datetime.strptime(date_str, "%Y-%m-%d"))
        except ValueError:
            pass
    payload = await _json_get_cached(_get_shared_client(), f"{BASE}/connections", params, ttl_seconds=20, stale_seconds=300, max_retries=2)
    data = payload.get("connection", [])
    return [data] if isinstance(data, dict) else data


async def fetch_composition_payload(service_id: str, date_str: Optional[str] = None) -> dict:
    from app.config import now_bel

    normalized = _normalize_vehicle_id(service_id)
    dt = datetime.strptime(date_str, "%Y-%m-%d") if date_str else now_bel()
    params = {"id": normalized, "date": _irail_date(dt), "lang": "nl", "format": "json"}
    return await _json_get_cached(_get_shared_client(), f"{BASE}/composition", params, ttl_seconds=300, stale_seconds=3600, max_retries=2)


async def fetch_disturbances_payload() -> list[dict]:
    payload = await _json_get_cached(_get_shared_client(), f"{BASE}/disturbances", {"format": "json", "lang": "nl", "lineBreakCharacter": " "}, ttl_seconds=120, stale_seconds=120, max_retries=2)
    data = payload.get("disturbance", [])
    return [data] if isinstance(data, dict) else data


async def fetch_stations_payload() -> list[dict]:
    payload = await _json_get_cached(_get_shared_client(), f"{BASE}/stations", {"format": "json", "lang": "nl"}, ttl_seconds=21600, stale_seconds=604800, max_retries=2)
    data = payload.get("station", [])
    return [data] if isinstance(data, dict) else data


async def fetch_trains_payload() -> list[dict]:
    # copy_on_read=False: parse_all_vehicles_payload is strictly read-only and
    # this payload (hundreds of trains) is fetched on every live-map refresh.
    payload = await _json_get_cached(_get_shared_client(), f"{BASE}/trains", {"format": "json", "lang": "nl"}, ttl_seconds=10, stale_seconds=180, max_retries=1, timeout=TRAIN_TIMEOUT, copy_on_read=False)
    data = payload.get("train", [])
    return [data] if isinstance(data, dict) else data
