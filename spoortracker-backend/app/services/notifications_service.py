"""In-app meldingen: live vertragingen op favoriete trajecten en treinen.

Voor elk favoriet traject (A → B) bepalen we uit de eigen historiek welke
treinnummers dat traject rijden (stop A gevolgd door stop B, laatste 14 dagen)
en zoeken we die op in het live vertrekbord van A. Een vertrek binnen twee uur
met minstens MIN_DELAY_MIN vertraging of een afschaffing wordt een melding.
Favoriete treinen (vehicle_id/train_number) worden rechtstreeks in de vehicle-
feed van vandaag bekeken.

De `id` van een melding verandert als de vertraging een drempel overschrijdt,
zodat de frontend een "gelezen" melding opnieuw toont wanneer het erger wordt.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime
from typing import Any

from ..cache.cache import TTLCache
from ..config import BEL_TZ, now_bel

log = logging.getLogger("spoortrack.notifications")

MIN_DELAY_MIN = 5
LOOKAHEAD_MIN = 120
GRACE_PAST_MIN = 5
MAX_ROUTES = 8
MAX_TRAINS = 8
_DELAY_STEPS = (5, 10, 15, 30, 60)

_route_trains_cache = TTLCache(default_ttl_s=6 * 3600, max_entries=512)
_result_cache = TTLCache(default_ttl_s=60, max_entries=1024)


# ── Favorieten interpreteren ─────────────────────────────────────────
def favorite_route(fav: dict) -> tuple[str, str] | None:
    origin = (fav.get("origin") or fav.get("origin_name") or "").strip()
    destination = (fav.get("destination") or fav.get("destination_name") or "").strip()
    if not (origin and destination):
        try:
            meta = json.loads(fav.get("metadata_json") or "{}") if isinstance(fav.get("metadata_json"), str) else (fav.get("meta") or {})
        except (TypeError, ValueError):
            meta = {}
        origin = origin or str(meta.get("origin") or "").strip()
        destination = destination or str(meta.get("destination") or "").strip()
    if not (origin and destination):
        label = str(fav.get("label") or "")
        if "→" in label:
            left, right = (part.strip() for part in label.split("→", 1))
            origin, destination = origin or left, destination or right
    return (origin, destination) if origin and destination else None


def favorite_train(fav: dict) -> str | None:
    raw = str(fav.get("vehicle_id") or fav.get("train_number") or "").strip()
    return raw or None


def train_number(value: Any) -> str:
    match = re.search(r"(\d+)\s*$", str(value or ""))
    return match.group(1).lstrip("0") if match else ""


def delay_step(delay_min: int) -> int:
    step = 0
    for threshold in _DELAY_STEPS:
        if delay_min >= threshold:
            step = threshold
    return step


# ── Treinen per traject uit de historiek ─────────────────────────────
def route_train_numbers(traindb, origin: str, destination: str, *, days: int = 14) -> set[str]:
    key = f"{origin.casefold()}>{destination.casefold()}"
    cached = _route_trains_cache.get(key)
    if cached is not None:
        return cached
    since_ts = int(time.time()) - days * 86400
    with traindb._conn() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT t.train_number
            FROM trip_stops a
            JOIN trip_stops b ON b.trip_id = a.trip_id AND b.stop_seq > a.stop_seq
            JOIN trips t ON t.trip_id = a.trip_id
            WHERE a.standard_name = ? AND b.standard_name = ?
              AND a.sched_dep_ts >= ?
            """,
            (origin, destination, since_ts),
        ).fetchall()
    numbers = {train_number(r[0]) for r in rows if train_number(r[0])}
    _route_trains_cache.set(key, numbers)
    return numbers


# ── Live data → meldingen ────────────────────────────────────────────
def route_notifications(origin: str, destination: str, departures: list[dict], numbers: set[str], *, now_ts: int) -> list[dict]:
    items = []
    for dep in departures:
        info = dep.get("vehicleinfo") or {}
        number = train_number(info.get("number") or dep.get("vehicle"))
        if not number or number not in numbers:
            continue
        try:
            sched_ts = int(dep.get("time") or 0)
            delay_min = round(int(dep.get("delay") or 0) / 60)
        except (TypeError, ValueError):
            continue
        if not sched_ts or sched_ts < now_ts - GRACE_PAST_MIN * 60 or sched_ts > now_ts + LOOKAHEAD_MIN * 60:
            continue
        canceled = str(dep.get("canceled") or "0") == "1"
        if not canceled and delay_min < MIN_DELAY_MIN:
            continue
        name = str(info.get("shortname") or dep.get("vehicle") or number).replace("BE.NMBS.", "")
        hhmm = datetime.fromtimestamp(sched_ts, tz=BEL_TZ).strftime("%H:%M")
        state = "canceled" if canceled else f"d{delay_step(delay_min)}"
        items.append({
            "id": f"route:{origin}>{destination}:{number}:{sched_ts}:{state}",
            "kind": "route_delay",
            "level": "critical" if canceled or delay_min >= 15 else "warning",
            "title": f"{name} {'afgeschaft' if canceled else f'vertrekt +{delay_min} min'}",
            "body": f"{origin} → {destination} · gepland {hhmm}" + (f" · spoor {dep['platform']}" if dep.get("platform") else ""),
            "train_id": str(dep.get("vehicle") or name),
            "route": {"from": origin, "to": destination},
            "scheduled_ts": sched_ts,
            "delay_min": delay_min,
            "canceled": canceled,
        })
    return items


def train_notification(train_ref: str, payload: dict, *, now_ts: int) -> dict | None:
    stops = ((payload or {}).get("stops") or {}).get("stop") or []
    if not stops:
        return None
    upcoming = [s for s in stops if str(s.get("left") or "0") != "1"]
    current = upcoming[0] if upcoming else stops[-1]
    try:
        delay_min = round(int(current.get("departureDelay") or current.get("delay") or 0) / 60)
        sched_ts = int(current.get("scheduledDepartureTime") or current.get("time") or 0)
    except (TypeError, ValueError):
        return None
    canceled = str(current.get("departureCanceled") or current.get("canceled") or "0") == "1"
    last_ts = int((stops[-1].get("scheduledArrivalTime") or stops[-1].get("time") or 0) or 0)
    if last_ts and last_ts < now_ts - 30 * 60:
        return None  # rit van vandaag is al voorbij
    if not canceled and delay_min < MIN_DELAY_MIN:
        return None
    info = payload.get("vehicleinfo") or {}
    name = str(info.get("shortname") or train_ref).replace("BE.NMBS.", "")
    station = str(current.get("station") or "")
    state = "canceled" if canceled else f"d{delay_step(delay_min)}"
    return {
        "id": f"train:{train_number(train_ref)}:{now_bel().date().isoformat()}:{state}",
        "kind": "train_delay",
        "level": "critical" if canceled or delay_min >= 15 else "warning",
        "title": f"{name} {'afgeschaft' if canceled else f'+{delay_min} min'}",
        "body": f"Favoriete trein{f' · bij {station}' if station else ''}",
        "train_id": str(payload.get("vehicle") or train_ref),
        "scheduled_ts": sched_ts,
        "delay_min": delay_min,
        "canceled": canceled,
    }


async def build_notifications(user_id: str, *, traindb, list_favorites, fetch_liveboard_raw, fetch_vehicle_payload) -> dict:
    cache_key = f"user:{user_id}"
    cached = _result_cache.get(cache_key)
    if cached is not None:
        return cached

    favorites = await asyncio.to_thread(list_favorites, str(user_id))
    routes, trains, seen = [], [], set()
    for fav in favorites:
        route = favorite_route(fav)
        if route and route not in seen and len(routes) < MAX_ROUTES:
            seen.add(route)
            routes.append(route)
        train = favorite_train(fav)
        if train and train not in trains and len(trains) < MAX_TRAINS:
            trains.append(train)

    now_ts = int(time.time())
    items: list[dict] = []
    errors = 0

    async def _route(origin: str, destination: str) -> list[dict]:
        numbers = await asyncio.to_thread(route_train_numbers, traindb, origin, destination)
        if not numbers:
            return []
        departures = await fetch_liveboard_raw(origin)
        return route_notifications(origin, destination, departures or [], numbers, now_ts=now_ts)

    async def _train(ref: str) -> list[dict]:
        payload = await fetch_vehicle_payload(ref)
        item = train_notification(ref, payload, now_ts=now_ts)
        return [item] if item else []

    results = await asyncio.gather(
        *(_route(o, d) for o, d in routes),
        *(_train(t) for t in trains),
        return_exceptions=True,
    )
    for result in results:
        if isinstance(result, BaseException):
            errors += 1
            log.debug("Melding opbouwen mislukt: %s", result)
            continue
        items.extend(result)

    unique = {item["id"]: item for item in items}
    ordered = sorted(unique.values(), key=lambda i: (i["level"] != "critical", i.get("scheduled_ts") or 0))
    payload = {
        "items": ordered[:30],
        "count": len(ordered),
        "watching": {"routes": len(routes), "trains": len(trains)},
        "partial": errors > 0,
        "generated_at": now_bel().isoformat(),
    }
    _result_cache.set(cache_key, payload)
    return payload
