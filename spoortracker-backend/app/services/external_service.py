from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import HTTPException

from ..config import now_bel
from ..deps import store
from ..integrations.anthropic_client import analyze_text
from ..irail import fetch_connections, fetch_delay, fetch_disturbances, fetch_vehicle
from ..triplogic import build_trip_alerts, compute_connection_risk, enrich_trip
from .stats.delay_policy import first_present

log = logging.getLogger("spoortrack")


async def get_vehicle_live(train_id: str, target_date: Optional[str] = None):
    try:
        vehicle_data = await fetch_vehicle(train_id, target_date)
        if not vehicle_data:
            raise HTTPException(404, f"Trein {train_id} niet gevonden")
        return vehicle_data
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, str(exc)) from exc


async def analyze_prompt(prompt: str, system_prompt: str = "") -> dict:
    if not prompt:
        raise HTTPException(400, "Geen prompt meegegeven")
    return await analyze_text(prompt=prompt, system_prompt=system_prompt)


async def enrich_mail_trip_delay(trip: dict, *, today_iso: Optional[str] = None) -> dict:
    trip = dict(trip)
    today = today_iso or date.today().isoformat()
    dep = trip.get("departure_date", "")
    if dep and dep <= today:
        try:
            trip.update(await fetch_delay(trip.get("from_station", ""), trip.get("train_id", ""), dep))
            trip["status"] = "past"
        except Exception as exc:
            log.warning(f"iRail: {exc}")
    else:
        trip["status"] = "upcoming"
    return trip


async def refresh_trip_delay(trip: dict) -> tuple[dict, bool]:
    dep = trip.get("departure_date", "")
    if dep > date.today().isoformat():
        return trip, False
    try:
        live = await fetch_delay(trip.get("from_station", ""), trip.get("train_id", ""), dep)
        trip = dict(trip)
        trip.update(live)
        trip["delay_departure_minutes"] = first_present(live.get("delay_departure_minutes"), live.get("delay_minutes"), trip.get("delay_departure_minutes"), default=0)
        trip["delay_arrival_minutes"] = first_present(live.get("delay_arrival_minutes"), live.get("delay_minutes"), trip.get("delay_arrival_minutes"), default=0)
        trip["platform_actual"] = live.get("platform") or trip.get("platform_actual")
        trip["missed_connection_risk"] = compute_connection_risk(trip)
        trip["alerts"] = build_trip_alerts(trip)
        trip = enrich_trip(trip)
        return trip, True
    except Exception as exc:
        log.warning(f"Refresh {trip.get('train_id')}: {exc}")
        return trip, False


async def get_trip_alternatives(trip_id: str, limit: int = 5) -> dict:
    trip = store.get_trip(trip_id)
    if not trip:
        raise HTTPException(404, "Niet gevonden")
    try:
        connections = await fetch_connections(
            trip.get("from_station", ""),
            trip.get("to_station", ""),
            trip.get("departure_time"),
            trip.get("departure_date"),
        )
    except Exception as exc:
        raise HTTPException(502, f"Alternatieven ophalen mislukt: {exc}") from exc

    alternatives = []
    for conn in connections[:limit]:
        dep = conn.get("departure_time") or conn.get("time") or ""
        alternatives.append({
            "departure_time": dep,
            "arrival_time": conn.get("arrival_time"),
            "duration_minutes": conn.get("duration_minutes") or conn.get("duration"),
            "train_id": conn.get("train_id") or conn.get("vehicle") or conn.get("id"),
            "platform": conn.get("platform"),
            "delay_minutes": conn.get("delay_minutes") or 0,
            "changes": conn.get("changes") or conn.get("transfers") or 0,
        })
    return {"trip_id": trip_id, "alternatives": alternatives, "count": len(alternatives)}


async def get_disturbance_payload(live: bool = True) -> dict:
    from ..poller import get_disturbance_snapshot
    from ..provenance import build_provenance

    now = datetime.now(timezone.utc).isoformat()
    items, snapshot_at = get_disturbance_snapshot()
    source = "poller_cache"
    freshness = "snapshot" if snapshot_at else "unavailable"
    upstream = "unknown"
    updated = datetime.fromtimestamp(snapshot_at, timezone.utc).isoformat() if snapshot_at else None
    if live:
        try:
            items = await fetch_disturbances()
        except Exception as exc:
            log.warning("Storingenbron niet bereikbaar: %s", type(exc).__name__)
            upstream = "unavailable"
            freshness = "stale" if snapshot_at else "unavailable"
        else:
            source, freshness, upstream, updated = "irail_disturbances", "recent", "ok", now
    provenance = build_provenance(
        contract="disturbances", source=source, freshness=freshness, last_updated=updated,
        upstream_status=upstream, generated_at=now, stale=freshness == "stale",
        count=len(items), quality="unavailable" if freshness == "unavailable" else None,
    )
    return {"disturbances": items, "count": len(items), "timestamp": now, "meta": {"provenance": provenance}}
