"""Business logic for train endpoints extracted from the router."""
from __future__ import annotations

import asyncio
import logging
import re
import threading
import time as _time_module
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from ..config import board_day, now_bel
from ..deps import traindb
from ..helpers import (
    _score_summary,
    _validate_days,
    compute_reliability_score,
)
from ._shared import (
    TTLCache,
    build_train_insights_payload,
    build_route_prediction_payload,
    empty_prediction,
    normalize_service_lookup,
    prediction_cache_key,
    weekday_label,
)
from ..irail import fetch_composition, fetch_vehicle
from ..integrations.irail_parser import vehicle_train_type
from ..provenance import build_provenance, merge_provenance
from ..repositories import planner_queries
from .stats.delay_policy import effective_delay_minute_values

log = logging.getLogger("spoortrack")


log = logging.getLogger("spoortrack")


_api_cache = TTLCache()

def _normalize_vehicle_stop(stop: dict, idx: int, vehicle_info: dict | None = None, vehicle_data: dict | None = None) -> dict:
    if not isinstance(stop, dict):
        stop = {}
    vehicle_info = vehicle_info or {}
    vehicle_data = vehicle_data or {}
    station_info = stop.get("stationinfo") if isinstance(stop.get("stationinfo"), dict) else {}
    lat = stop.get("lat", stop.get("latitude", stop.get("locationY", station_info.get("locationY", station_info.get("latitude")))))
    lon = stop.get("lon", stop.get("longitude", stop.get("locationX", station_info.get("locationX", station_info.get("longitude")))))
    sched_dep = stop.get("sched_dep") or stop.get("sched_departure") or stop.get("scheduledDeparture") or stop.get("departure_time")
    sched_arr = stop.get("sched_arr") or stop.get("sched_arrival") or stop.get("scheduledArrival") or stop.get("arrival_time")
    dep_delay_min = stop.get("dep_delay_min")
    if dep_delay_min is None:
        dep_delay_min = stop.get("departure_delay_min")
    if dep_delay_min is None and stop.get("departure_delay") is not None:
        dep_delay_min = round(float(stop.get("departure_delay") or 0) / 60)
    arr_delay_min = stop.get("arr_delay_min")
    if arr_delay_min is None:
        arr_delay_min = stop.get("arrival_delay_min")
    if arr_delay_min is None and stop.get("arrival_delay") is not None:
        arr_delay_min = round(float(stop.get("arrival_delay") or 0) / 60)
    return {
        **stop,
        "seq": stop.get("seq", idx),
        "station": stop.get("station") or stop.get("stationName") or stop.get("name") or "",
        "lat": float(lat or 0),
        "lon": float(lon or 0),
        "sched_dep": sched_dep,
        "sched_arr": sched_arr,
        "time": sched_dep or stop.get("time") or sched_arr,
        "departure_time": sched_dep or stop.get("departure_time") or stop.get("time"),
        "arrival_time": sched_arr or stop.get("arrival_time"),
        "dep_delay_min": dep_delay_min or 0,
        "arr_delay_min": arr_delay_min or 0,
        "platform_actual": stop.get("platform_actual") or stop.get("platform") or stop.get("platform_current") or stop.get("platform_sched") or "",
        "platform_sched": stop.get("platform_sched") or stop.get("platform") or "",
        "occupancy": _normalize_occupancy(stop.get("occupancy"), vehicle_info.get("type") or vehicle_data.get("train_type") or "IC", stop.get("sched_dep_ts") or stop.get("scheduledDepartureTime"))[0],
        "occupancy_source": _normalize_occupancy(stop.get("occupancy"), vehicle_info.get("type") or vehicle_data.get("train_type") or "IC", stop.get("sched_dep_ts") or stop.get("scheduledDepartureTime"))[1],
        "left": bool(stop.get("left") or stop.get("left_station")),
    }


def _live_summary_from_stops(stops: list[dict]) -> dict:
    last_left = sum(1 for stop in stops if stop.get("left"))
    total_stops = len(stops)
    progress_pct = round(last_left / total_stops * 100) if total_stops else 0
    current_delay = 0
    current_stop = None
    next_stop = None
    if stops:
        current_idx = last_left - 1 if last_left > 0 else 0
        if 0 <= current_idx < len(stops):
            stop = stops[current_idx]
            current_delay = effective_delay_minute_values(stop.get("arrival_delay_min"), stop.get("departure_delay_min"))
            current_stop = stop.get("station")
        if last_left < total_stops:
            next_stop = stops[last_left].get("station")
    return {
        "stops": stops,
        "current_delay": current_delay * 60,
        "current_delay_min": current_delay,
        "delay_seconds": current_delay * 60,
        "delay_minutes": current_delay,
        "left_count": last_left,
        "current_stop": current_stop,
        "next_stop": next_stop,
        "last_left": last_left,
        "total_stops": total_stops,
        "progress_pct": progress_pct,
        "status": "arrived"
        if last_left == total_stops and total_stops > 0
        else "running"
        if last_left > 0
        else "scheduled",
    }

def _has_items(value) -> bool:
    if isinstance(value, dict):
        return any(_has_items(v) for v in value.values())
    if isinstance(value, (list, tuple, set)):
        return len(value) > 0
    return value not in (None, "", False)


def _train_availability(
    *,
    vehicle_data: dict,
    stops: list,
    composition: dict,
    insights: dict,
    propagation: dict | None = None,
    reliability=None,
) -> tuple[dict, dict, list]:
    """Build an explicit availability contract for train detail pages.

    The frontend previously inferred missing sections from empty arrays/objects.
    This contract lets it distinguish "not loaded/available" from "empty but OK"
    without breaking existing payload fields.
    """
    availability = {
        "identity": True,
        "live": bool(vehicle_data),
        "route": len(stops) > 0,
        "stops": len(stops) > 0,
        "composition": bool(composition and (composition.get("units") or composition.get("unit_count") or composition.get("source") not in {None, "", "unavailable"})),
        "insights": bool(insights and _has_items(insights)),
        "reliability": reliability is not None,
        "propagation": bool(propagation and _has_items(propagation)),
    }
    reasons = {}
    if not availability["live"]:
        reasons["live"] = "Geen live voertuigdata beschikbaar voor deze trein of datum."
    if not availability["stops"]:
        reasons["stops"] = "Geen halte- of routegegevens beschikbaar voor deze rit."
        reasons["route"] = reasons["stops"]
    if not availability["composition"]:
        reasons["composition"] = "Samenstelling is niet beschikbaar voor deze rit."
    if not availability["insights"]:
        reasons["insights"] = "Onvoldoende historische gegevens om inzichten te tonen."
    if not availability["reliability"]:
        reasons["reliability"] = "Onvoldoende historische ritten voor een betrouwbare score."
    if not availability["propagation"]:
        reasons["propagation"] = "Geen vertragingsoverdracht beschikbaar voor deze rit."
    messages = [
        {"section": section, "severity": "info", "message": message}
        for section, message in reasons.items()
    ]
    return availability, reasons, messages


def _estimate_stop_occupancy(train_type: str = "IC", ts: int | None = None) -> tuple[str, str]:
    """Fallback when iRail has no occupancy for this vehicle/stop."""
    from zoneinfo import ZoneInfo
    try:
        hour = datetime.fromtimestamp(int(ts or datetime.now(timezone.utc).timestamp()), timezone.utc).astimezone(ZoneInfo("Europe/Brussels")).hour
    except Exception:
        hour = datetime.now(ZoneInfo("Europe/Brussels")).hour
    t = str(train_type or "").upper()
    peak = (6 <= hour <= 9) or (16 <= hour <= 19)
    if peak and t in {"IC", "S", "INT"}:
        return "high", "estimated"
    if peak:
        return "medium", "estimated"
    if 10 <= hour <= 15 or 20 <= hour <= 22:
        return ("medium" if t in {"IC", "INT"} else "low"), "estimated"
    return "low", "estimated"

def _normalize_occupancy(value, train_type: str = "IC", ts: int | None = None) -> tuple[str, str]:
    text = str(value or "").strip().lower()
    if text and text not in {"unknown", "onbekend", "null", "undefined", "-", "—"}:
        return text, "live"
    return _estimate_stop_occupancy(train_type, ts)


def get_train_insights(service_id: str, history_limit: int = 180) -> dict:
    collapsed, spaced = normalize_service_lookup(service_id)
    rows = traindb.query_trips(vehicle_id=collapsed, limit=history_limit, offset=0) if traindb else []
    if not rows and spaced and spaced != collapsed:
        rows = traindb.query_trips(vehicle_id=spaced, limit=history_limit, offset=0) if traindb else []
    if not rows and traindb:
        with traindb._conn() as conn:
            like_values = [collapsed, spaced, collapsed.replace(" ", ""), spaced.replace(" ", "")]
            placeholders = ",".join("?" for _ in like_values)
            query = f"""
                SELECT t.vehicle_id, t.shortname, t.train_type, t.trip_date, t.direction, t.poll_count,
                       fs.standard_name AS origin_name, ls.standard_name AS dest_name,
                       COALESCE(fs.sched_dep_ts, fs.sched_arr_ts) AS first_dep_ts,
                       MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0) AS last_delay_s,
                       COALESCE((SELECT MAX(MAX(COALESCE(arrival_delay,0), COALESCE(departure_delay,0), 0)) FROM trip_stops WHERE trip_id = t.trip_id), 0) AS max_delay_s
                FROM trips t
                LEFT JOIN trip_stops fs ON fs.trip_id = t.trip_id AND fs.stop_seq = (SELECT MIN(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
                LEFT JOIN trip_stops ls ON ls.trip_id = t.trip_id AND ls.stop_seq = (SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
                WHERE REPLACE(UPPER(t.shortname), ' ', '') IN ({placeholders}) OR REPLACE(UPPER(t.vehicle_id), ' ', '') IN ({placeholders})
                ORDER BY t.trip_date DESC
                LIMIT ?
            """
            values = [value.upper() for value in like_values]
            rows = [dict(row) for row in conn.execute(query, values + values + [history_limit]).fetchall()]

    return build_train_insights_payload(rows, spaced or collapsed, collapsed)



def get_route_prediction(from_station: str, to_station: str, when_dt: Optional[datetime] = None) -> dict:
    when_dt = when_dt or now_bel()
    weekday = when_dt.weekday()
    hour = when_dt.hour
    cache_key = prediction_cache_key(from_station, to_station, when_dt)
    cached = _api_cache.get(cache_key)
    if cached is not None:
        return cached

    if not traindb:
        return empty_prediction(from_station, to_station, "DB niet beschikbaar.")

    rows = planner_queries.get_route_prediction_rows(from_station, to_station)
    if not rows:
        result = empty_prediction(from_station, to_station, "Nog onvoldoende historiek voor deze route.")
        _api_cache.set(cache_key, result, ttl_s=300)
        return result

    result = build_route_prediction_payload(from_station, to_station, rows, when_dt)
    _api_cache.set(cache_key, result, ttl_s=600)
    return result


def predict_today(from_station: str, to_station: str, weekday: int | None = None, hour: int | None = None) -> dict:
    if not traindb:
        return {"predicted_delay_min": 0, "confidence": "none", "sample_size": 0}

    now = now_bel()
    wd = weekday if weekday is not None else now.weekday()
    hr = hour if hour is not None else now.hour
    rows = traindb.query_trips(
        origin=from_station,
        destination=to_station,
        weekday=wd,
        time_from=f"{max(hr - 1, 0):02d}:00",
        time_to=f"{min(hr + 2, 23):02d}:59",
        limit=100,
    )

    if len(rows) >= 5:
        delays = [round((row.get("last_delay_s") or 0) / 60, 1) for row in rows]
        avg_delay = round(sum(delays) / len(delays), 1)
        on_time = round(sum(1 for delay in delays if delay <= 0) / len(delays) * 100)
        confidence = "hoog" if len(rows) >= 20 else "gemiddeld"
    else:
        rows2 = traindb.query_trips(origin=from_station, destination=to_station, weekday=wd, limit=200)
        if rows2:
            delays = [round((row.get("last_delay_s") or 0) / 60, 1) for row in rows2]
            avg_delay = round(sum(delays) / len(delays), 1)
            on_time = round(sum(1 for delay in delays if delay <= 0) / len(delays) * 100)
            confidence = "laag"
            rows = rows2
        else:
            return {
                "predicted_delay_min": 0,
                "confidence": "none",
                "sample_size": 0,
                "on_time_pct": 0,
                "weekday": wd,
                "hour": hr,
            }

    penalty = 0.5 if wd in (0, 4) else 0.0
    avg_delay = round(avg_delay + penalty, 1)
    wd_labels = ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"]
    return {
        "predicted_delay_min": avg_delay,
        "on_time_pct": on_time,
        "confidence": confidence,
        "sample_size": len(rows),
        "weekday": wd,
        "weekday_label": wd_labels[wd] if 0 <= wd <= 6 else "?",
        "hour": hr,
    }


def explain_route(
    from_station: str,
    to_station: str,
    transfer_score: dict | None = None,
    reliability_score: int | None = None,
) -> dict:
    lines: list[str] = []
    tips: list[str] = []

    prediction = predict_today(from_station, to_station)
    reliability = reliability_score or 0
    if reliability >= 85:
        lines.append(f"✓ Betrouwbare route — historisch {reliability}% op tijd.")
    elif reliability >= 65:
        lines.append(f"~ Gemiddelde route — {reliability}% op tijd, kleine kans op vertraging.")
    elif reliability > 0:
        lines.append(f"⚠ Risicovolle route — slechts {reliability}% op tijd historisch.")

    predicted_delay = prediction.get("predicted_delay_min", 0)
    confidence = prediction.get("confidence", "none")
    if confidence != "none" and prediction.get("sample_size", 0) >= 3:
        weekday_label = prediction.get("weekday_label", "")
        if predicted_delay > 5:
            lines.append(f"Op {weekday_label} rond dit uur: verwacht +{predicted_delay} min vertraging.")
            tips.append("Reken een ruimere buffer in voor je volgende afspraak.")
        elif predicted_delay > 0:
            lines.append(f"Op {weekday_label}: kleine verwachte vertraging (+{predicted_delay} min).")
        else:
            lines.append(f"Op {weekday_label}: normaal op tijd op dit uur.")

    if transfer_score:
        label = transfer_score.get("label", "")
        buffer_min = transfer_score.get("buffer_min", 0)
        inbound_delay = transfer_score.get("inbound_delay", 0)
        if label == "Likely missed":
            lines.append(f"⛔ Overstap waarschijnlijk gemist — slechts {buffer_min} min buffer.")
            tips.append("Kies een verbinding met meer overstaptijd.")
        elif label == "Risky":
            lines.append(
                f"⚠ Riskante overstap — {buffer_min} min buffer bij +{inbound_delay} min inkomende vertraging."
            )
            tips.append("Houd alternatieve verbinding achter de hand.")
        elif label == "Tight":
            lines.append(f"~ Krappe overstap — {buffer_min} min buffer. Haalbaar maar strak.")
        elif label == "Safe":
            lines.append(f"✓ Ruime overstap — {buffer_min} min buffer.")

    if not lines:
        lines.append("Onvoldoende historische data voor deze route.")

    return {
        "summary": " ".join(lines[:2]),
        "details": lines,
        "tips": tips,
        "prediction": prediction,
    }


async def get_train_page(service_id: str, trip_date: Optional[str] = None) -> dict:
    if not service_id:
        raise HTTPException(422, "service_id is verplicht")

    resolved_date = trip_date or board_day()

    async def _get_insights_async():
        return get_train_insights(service_id)

    results = await asyncio.gather(
        fetch_vehicle(service_id, resolved_date),
        fetch_composition(service_id),
        _get_insights_async(),
        return_exceptions=True,
    )
    vehicle_data = results[0] if not isinstance(results[0], Exception) else {}
    composition = results[1] if not isinstance(results[1], Exception) else {}
    insights = results[2] if not isinstance(results[2], Exception) else {}

    raw_stops = vehicle_data.get("stops", [])
    alerts = vehicle_data.get("alerts", [])
    vehicle_info = vehicle_data.get("vehicleinfo", {})

    stops = [_normalize_vehicle_stop(stop, idx, vehicle_info, vehicle_data) for idx, stop in enumerate(raw_stops)]
    live_summary = _live_summary_from_stops(stops)

    propagation = {}
    try:
        propagation = traindb.get_delay_propagation(service_id, resolved_date, limit_trips=8) if traindb else {}
    except Exception:
        pass

    summary = insights.get("summary", {})
    reliability = _score_summary(summary) if summary.get("total", 0) >= 5 else None
    availability, missing_reasons, messages = _train_availability(
        vehicle_data=vehicle_data,
        stops=stops,
        composition=composition,
        insights=insights,
        propagation=propagation,
        reliability=reliability,
    )

    provenance = build_provenance(
        source="irail_vehicle+traindb",
        count=len(stops),
        upstream_status="ok" if vehicle_data else "unknown",
        data_status="live" if vehicle_data and stops else ("recent" if insights else "empty"),
        quality="partial" if missing_reasons else None,
        warnings=[message.get("message") for message in messages if isinstance(message, dict)],
        contract="train_page",
        notes=["Train detail combines iRail vehicle/composition with TrainDB historical insights."],
    )
    meta = merge_provenance({
        "source": "irail_vehicle+traindb",
        "contract": "train_page",
        "service_id": service_id,
        "trip_date": resolved_date,
    }, provenance)

    return {
        "service_id": service_id,
        "trip_date": resolved_date,
        "train_type": vehicle_info.get("type") or vehicle_data.get("train_type") or vehicle_train_type(vehicle_info, service_id),
        "origin": stops[0].get("station") if stops else "",
        "destination": stops[-1].get("station") if stops else (vehicle_data.get("direction") or ""),
        "direction": vehicle_data.get("direction") or (stops[-1].get("station") if stops else ""),
        "stops": stops,
        "live": {
            **live_summary,
            "alerts": alerts,
        },
        "composition": composition,
        "insights": insights,
        "reliability": reliability,
        "propagation": propagation,
        "availability": availability,
        "missing_reasons": missing_reasons,
        "messages": messages,
        "meta": meta,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def get_train_route(service_id: str, trip_date: Optional[str] = None) -> dict:
    """Lightweight route payload for map focus mode.

    The map needs stop coordinates and live progress, not composition or
    historical intelligence. Keeping this endpoint lean makes "Toon op kaart"
    responsive even when deeper train analysis is slow.
    """
    if not service_id:
        raise HTTPException(422, "service_id is verplicht")

    resolved_date = trip_date or board_day()
    vehicle_data = await fetch_vehicle(service_id, resolved_date)
    if not isinstance(vehicle_data, dict):
        vehicle_data = {}

    vehicle_info = vehicle_data.get("vehicleinfo", {})
    raw_stops = vehicle_data.get("stops", [])
    stops = [_normalize_vehicle_stop(stop, idx, vehicle_info, vehicle_data) for idx, stop in enumerate(raw_stops)]
    source = "irail_vehicle"
    local_trip = None

    # Some liveboard identifiers omit the train-type letter that iRail and our
    # persisted trips do contain (for example 11995 versus S11995). When iRail
    # cannot resolve that alias, recover the exact route from the stored trip.
    if not stops:
        numeric_match = re.search(r"(\d+)$", service_id)
        numeric_suffix = numeric_match.group(1) if numeric_match else ""
        if numeric_suffix:
            with traindb._conn() as conn:
                local_trip = conn.execute(
                    """
                    SELECT trip_id, vehicle_id, shortname, train_type, direction, trip_date
                    FROM trips
                    WHERE trip_date IN (?, date(?, '-1 day'), date(?, '+1 day'))
                      AND (vehicle_id = ? OR vehicle_id LIKE ?)
                    ORDER BY
                      CASE WHEN vehicle_id = ? THEN 0 ELSE 1 END,
                      CASE WHEN trip_date = ? THEN 0 ELSE 1 END,
                      trip_id DESC
                    LIMIT 1
                    """,
                    (
                        resolved_date,
                        resolved_date,
                        resolved_date,
                        service_id,
                        f"%{numeric_suffix}",
                        service_id,
                        resolved_date,
                    ),
                ).fetchone()

            if local_trip:
                persisted_stops = traindb.get_trip_stops(local_trip["trip_id"])
                stops = []
                for idx, persisted_stop in enumerate(persisted_stops):
                    local_stop = dict(persisted_stop)
                    local_stop["station"] = local_stop.get("standard_name") or local_stop.get("station_id") or ""
                    stops.append(_normalize_vehicle_stop(local_stop, idx, {}, {}))
                source = "traindb_route_fallback"

    return {
        "service_id": service_id,
        "trip_date": resolved_date,
        "train_type": vehicle_info.get("type") or vehicle_data.get("train_type") or (local_trip["train_type"] if local_trip else None) or vehicle_train_type(vehicle_info, service_id),
        "origin": stops[0].get("station") if stops else "",
        "destination": stops[-1].get("station") if stops else (vehicle_data.get("direction") or ""),
        "direction": vehicle_data.get("direction") or (local_trip["direction"] if local_trip and local_trip["direction"] else (stops[-1].get("station") if stops else "")),
        "stops": stops,
        "live": _live_summary_from_stops(stops),
        "availability": {
            "identity": True,
            "live": bool(vehicle_data),
            "route": len(stops) > 0,
            "stops": len(stops) > 0,
            "composition": False,
            "insights": False,
            "reliability": False,
            "propagation": False,
        },
        "meta": {
            "source": source,
            "contract": "train_route",
            "service_id": service_id,
            "trip_date": resolved_date,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }



async def get_train_detail_enriched(service_id: str, trip_date: Optional[str] = None) -> dict:
    """
    Unified trein-detail endpoint: alles wat de frontend nodig heeft om
    een aanklikbare trein volledig te renderen — in één API-call.

    Combineert:
    - Live rit-status (positie, huidige/volgende stop, vertraging)
    - Alle haltes met GPS-coördinaten, tijden en per-stop vertragingen
    - Wagonssamenstelling met faciliteiten per wagon
    - Historische inzichten (punctualiteitspatroon, probleemstops)
    - Actieve storingen en alerts
    - Bezettingsdata indien beschikbaar
    - Betrouwbaarheidsscore
    """
    if not service_id:
        raise HTTPException(422, "service_id is verplicht")

    resolved_date = trip_date or board_day()

    # Parallelle fetches voor alles wat van iRail komt
    results = await asyncio.gather(
        fetch_vehicle(service_id, resolved_date),
        fetch_composition(service_id),
        return_exceptions=True,
    )
    vehicle_data  = results[0] if not isinstance(results[0], Exception) else {}
    composition   = results[1] if not isinstance(results[1], Exception) else {}

    raw_stops   = vehicle_data.get("stops", [])
    alerts      = vehicle_data.get("alerts", [])
    vehicle_info = vehicle_data.get("vehicleinfo", {})

    # ── Stop-enrichment: lat/lon + vertraging per halte ──────────────────────
    enriched_stops = []
    for i, stop in enumerate(raw_stops):
        si = stop.get("stationinfo", {}) if isinstance(stop, dict) else {}
        arr_s   = int(stop.get("arrivalDelay",   0) or 0)
        dep_s   = int(stop.get("departureDelay", 0) or 0)
        sched_a = stop.get("scheduledArrivalTime")
        sched_d = stop.get("scheduledDepartureTime")

        enriched_stops.append({
            # Identificatie
            "seq":              i,
            "station":          stop.get("station", ""),
            "station_id":       si.get("id", "") if si else "",
            "lat":              float(si.get("locationY", 0) or 0) if si else 0,
            "lon":              float(si.get("locationX", 0) or 0) if si else 0,
            # Tijden
            "sched_arr":        stop.get("scheduledArrival")  or stop.get("sched_arrival"),
            "sched_dep":        stop.get("scheduledDeparture") or stop.get("sched_departure"),
            "sched_arr_ts":     int(sched_a or 0),
            "sched_dep_ts":     int(sched_d or 0),
            "actual_arr_ts":    int(sched_a or 0) + arr_s if sched_a else None,
            "actual_dep_ts":    int(sched_d or 0) + dep_s if sched_d else None,
            # Vertragingen
            "arr_delay_s":      arr_s,
            "dep_delay_s":      dep_s,
            "arr_delay_min":    round(arr_s / 60, 1),
            "dep_delay_min":    round(dep_s / 60, 1),
            "delay_change_min": round((dep_s - arr_s) / 60, 1),
            # Status
            "left":             bool(stop.get("left")),
            "dep_canceled":     bool(stop.get("departureCanceled") or stop.get("dep_canceled")),
            "arr_canceled":     bool(stop.get("arrivalCanceled")   or stop.get("arr_canceled")),
            "is_extra":         bool(stop.get("isExtraStop") or stop.get("is_extra_stop")),
            # Platform
            "platform_sched":   (stop.get("platforminfo", {}) or {}).get("normal", "") or stop.get("platform", ""),
            "platform_actual":  (stop.get("platforminfo", {}) or {}).get("name", "")   or stop.get("platform", ""),
            "platform_changed": (
                bool((stop.get("platforminfo", {}) or {}).get("normal"))
                and bool((stop.get("platforminfo", {}) or {}).get("name"))
                and (stop.get("platforminfo", {}) or {}).get("normal") != (stop.get("platforminfo", {}) or {}).get("name")
            ),
            # Bezetting
            "occupancy": _normalize_occupancy(
                ((stop.get("occupancy") or {}).get("name", "unknown") if isinstance(stop.get("occupancy"), dict) else stop.get("occupancy")),
                (vehicle_info.get("type") or vehicle_data.get("train_type") or "IC"),
                int(sched_d or sched_a or 0) or None,
            )[0],
            "occupancy_source": _normalize_occupancy(
                ((stop.get("occupancy") or {}).get("name", "unknown") if isinstance(stop.get("occupancy"), dict) else stop.get("occupancy")),
                (vehicle_info.get("type") or vehicle_data.get("train_type") or "IC"),
                int(sched_d or sched_a or 0) or None,
            )[1],
        })

    # ── Live positie en voortgang ────────────────────────────────────────────
    left_count  = sum(1 for s in enriched_stops if s["left"])
    total_count = len(enriched_stops)
    progress    = round(left_count / total_count * 100) if total_count else 0

    current_stop_obj = None
    next_stop_obj    = None
    current_delay    = 0

    if enriched_stops:
        # Laatste stop die al verlaten is = current
        if left_count > 0:
            current_stop_obj = enriched_stops[left_count - 1]
            current_delay    = current_stop_obj["dep_delay_min"]
        # Eerste stop die nog niet verlaten is = next
        if left_count < total_count:
            next_stop_obj = enriched_stops[left_count]

    status = (
        "arrived"   if left_count == total_count and total_count > 0 else
        "running"   if left_count > 0 else
        "scheduled"
    )

    # ── Historische inzichten uit DB ─────────────────────────────────────────
    db_insights   = {}
    db_stops_hist = []
    reliability   = None
    composition_cached = None
    occupancy_stops = {}

    if traindb:
        try:
            db_insights = traindb.get_train_intelligence_deep(service_id, days=60)
        except Exception:
            pass

        # Haal DB-stops op voor huidige rit (met delay_change en dwell)
        try:
            with traindb._conn() as conn:
                trip_row = conn.execute(
                    "SELECT trip_id FROM trips WHERE vehicle_id LIKE ? AND trip_date = ? LIMIT 1",
                    (f"%{service_id.replace(' ', '')}%", resolved_date)
                ).fetchone()
                if not trip_row:
                    trip_row = conn.execute(
                        "SELECT trip_id FROM trips WHERE shortname LIKE ? AND trip_date = ? LIMIT 1",
                        (f"%{service_id}%", resolved_date)
                    ).fetchone()
                if trip_row:
                    db_stops_hist = traindb.get_trip_stops(trip_row["trip_id"])
                    # Merge delay_change en dwell op de enriched stops via station_id match
                    db_map = {s.get("station_id", ""): s for s in db_stops_hist}
                    for es in enriched_stops:
                        db_s = db_map.get(es["station_id"])
                        if db_s:
                            es["delay_change_min"] = db_s.get("delay_change_min", es["delay_change_min"])
                            es["dwell_time_min"]   = db_s.get("dwell_time_min")
        except Exception:
            pass

        # Historische samenstelling indien live niet beschikbaar
        try:
            if not composition or not composition.get("units"):
                composition_cached = traindb.get_composition_for_trip(service_id, resolved_date)
        except Exception:
            pass

        # Bezetting per halte uit occupancy_log
        try:
            with traindb._conn() as conn:
                occ_rows = conn.execute("""
                    SELECT station_id, station_name, occupancy
                    FROM occupancy_log
                    WHERE vehicle_id LIKE ? AND trip_date = ?
                """, (f"%{service_id.replace(' ', '')}%", resolved_date)).fetchall()
                occupancy_stops = {r["station_id"]: r["occupancy"] for r in occ_rows}
        except Exception:
            pass

        # Merge occupancy in enriched stops
        for es in enriched_stops:
            sid = es.get("station_id", "")
            if sid and sid in occupancy_stops:
                es["occupancy"] = occupancy_stops[sid]
                es["occupancy_source"] = "db"

        # Betrouwbaarheidsscore
        try:
            summary = db_insights.get("summary") or {}
            if summary.get("total", 0) >= 5:
                reliability = _score_summary(summary)
        except Exception:
            pass

    # ── Samenstelling samenvoegen (live > cached) ────────────────────────────
    final_composition = composition if (composition and composition.get("units")) else (composition_cached or {})

    # ── Totale reistijd berekenen ────────────────────────────────────────────
    travel_times = {}
    if enriched_stops:
        first_ts = enriched_stops[0].get("sched_dep_ts") or enriched_stops[0].get("sched_arr_ts")
        last_ts  = enriched_stops[-1].get("sched_arr_ts") or enriched_stops[-1].get("sched_dep_ts")
        if first_ts and last_ts and last_ts > first_ts:
            planned_s = last_ts - first_ts
            first_delay = enriched_stops[0].get("dep_delay_s", 0)
            last_delay  = enriched_stops[-1].get("arr_delay_s", 0)
            actual_s    = planned_s + last_delay - first_delay
            travel_times = {
                "planned_min":      round(planned_s  / 60),
                "actual_min":       round(actual_s   / 60),
                "difference_min":   round((actual_s - planned_s) / 60, 1),
            }

    # ── Finale response ──────────────────────────────────────────────────────
    return {
        "service_id":   service_id,
        "trip_date":    resolved_date,
        "train_type":   vehicle_info.get("type") or vehicle_data.get("train_type") or vehicle_train_type(vehicle_info, service_id),
        "shortname":    vehicle_info.get("shortname") or service_id,
        "direction":    vehicle_data.get("direction") or (enriched_stops[-1]["station"] if enriched_stops else ""),
        "origin":       enriched_stops[0]["station"]  if enriched_stops else "",
        "destination":  enriched_stops[-1]["station"] if enriched_stops else "",

        # Live status
        "live": {
            "status":        status,
            "progress_pct":  progress,
            "current_stop":  current_stop_obj["station"] if current_stop_obj else None,
            "next_stop":     next_stop_obj["station"]    if next_stop_obj    else None,
            "current_delay": current_delay * 60,
            "current_delay_min": current_delay,
            "delay_seconds": current_delay * 60,
            "delay_minutes": current_delay,
            "left_count":    left_count,
            "total_stops":   total_count,
        },

        # Alle haltes verrijkt
        "stops": enriched_stops,

        # Wagonssamenstelling
        "composition": {
            **final_composition,
            "source": "live" if (composition and composition.get("units")) else "cache" if composition_cached else "unavailable",
        },

        # Faciliteiten samengevat op trein-niveau
        "facilities": {
            "has_bike":       bool(final_composition.get("has_bike")),
            "has_toilet":     bool(final_composition.get("has_toilet")),
            "has_ac":         bool(final_composition.get("has_ac")),
            "has_bar":        bool(final_composition.get("has_bar")),
            "has_prm":        bool(final_composition.get("has_prm")),
            "has_quiet_zone": bool(final_composition.get("has_quiet_zone")),
            "total_capacity": final_composition.get("total_capacity", 0),
            "seats_1":        final_composition.get("total_seats_1", 0),
            "seats_2":        final_composition.get("total_seats_2", 0),
            "wagons":         final_composition.get("unit_count", 0),
            "units":          final_composition.get("units", []),
            "material":       final_composition.get("material_summary", ""),
            "traction":       final_composition.get("traction_type", ""),
        },

        # Actieve alerts en storingen
        "alerts": alerts,

        # Reistijden
        "travel_times": travel_times,

        # Historische inzichten
        "insights": {
            "sample_size":    db_insights.get("sample_size", 0),
            "problem_stops":  db_insights.get("problem_stops", []),
            "recovery_stops": db_insights.get("recovery_stops", []),
            "by_weekday":     db_insights.get("by_weekday", []),
            "by_hour":        db_insights.get("by_hour", []),
            "stop_profiles":  db_insights.get("stops", []),
        },

        # Betrouwbaarheidsscore
        "reliability": reliability,

        "timestamp": datetime.now(timezone.utc).isoformat(),
    }



def get_train_detail_payload(payload: dict) -> dict:
    """Normalize a train page payload for stable frontend rendering.

    Keeps the original nested data, while adding the flat aliases used by
    dashboard/detail components so missing optional fields never crash pages.
    """
    live = payload.get("live") or {}
    composition = payload.get("composition") or {}
    insights = payload.get("insights") or {}
    stops = payload.get("stops") or live.get("stops") or []
    availability = payload.get("availability") or {}
    missing_reasons = payload.get("missing_reasons") or {}
    messages = payload.get("messages") or []
    if not availability:
        availability, missing_reasons, messages = _train_availability(
            vehicle_data=payload.get("live") or {},
            stops=stops if isinstance(stops, list) else [],
            composition=composition,
            insights=insights,
            propagation=payload.get("propagation") or {},
            reliability=payload.get("reliability"),
        )
    explicit_delay_min = live.get("current_delay_min") if live.get("current_delay_min") is not None else live.get("delay_minutes")
    raw_current_delay = live.get("current_delay")
    if explicit_delay_min is None and raw_current_delay is not None and live.get("delay_seconds") is None:
        # Legacy train detail payloads used `current_delay` as minutes. Newer payloads
        # expose explicit delay_seconds/current_delay_min. Preserve the legacy shape so
        # a +4m train cannot become +0m/+4s in the detail sheet.
        explicit_delay_min = raw_current_delay
    current_delay_min = explicit_delay_min if explicit_delay_min is not None else 0
    try:
        current_delay_min = round(float(current_delay_min or 0))
    except Exception:
        current_delay_min = 0
    current_delay_seconds = live.get("delay_seconds") if live.get("delay_seconds") is not None else None
    if current_delay_seconds is None:
        current_delay_seconds = current_delay_min * 60
    try:
        current_delay_seconds = round(float(current_delay_seconds or 0))
    except Exception:
        current_delay_seconds = current_delay_min * 60
    if current_delay_seconds < current_delay_min * 60:
        current_delay_seconds = current_delay_min * 60

    return {
        **payload,
        "id": payload.get("service_id") or payload.get("id"),
        "service_id": payload.get("service_id") or payload.get("id"),
        "status": live.get("status") or payload.get("status") or "unknown",
        "current_delay": current_delay_seconds,
        "current_delay_min": current_delay_min,
        "delay_seconds": current_delay_seconds,
        "delay_minutes": current_delay_min,
        "delay_min": current_delay_min,
        "current_stop": live.get("current_stop"),
        "next_stop": live.get("next_stop"),
        "progress_pct": live.get("progress_pct", 0),
        "stops": stops,
        "composition": composition,
        "history": {
            "insights": insights,
            "reliability_score": payload.get("reliability"),
            "propagation": payload.get("propagation") or {},
        },
        "availability": availability,
        "missing_reasons": missing_reasons,
        "messages": messages,
    }


async def get_train_detail(service_id: str, trip_date: Optional[str] = None) -> dict:
    page = await get_train_page(service_id, trip_date=trip_date)
    return get_train_detail_payload(page)

def get_delay_propagation(vehicle_id: str, trip_date: Optional[str] = None, limit: int = 10) -> dict:
    if not traindb:
        raise HTTPException(503, "DB niet beschikbaar")
    return traindb.get_delay_propagation(vehicle_id, trip_date, limit_trips=min(limit, 20))


def get_occupancy_stats(days: int = 30) -> dict:
    if not traindb:
        raise HTTPException(503, "DB niet beschikbaar")
    return traindb.get_occupancy_stats(days=min(days, 90))


def get_platform_intelligence(station: str, days: int = 60) -> dict:
    if not traindb:
        raise HTTPException(503, "DB niet beschikbaar")
    return traindb.get_platform_intelligence(station, days=min(days, 180))


def get_train_intelligence_deep(service_id: str, days: int = 60) -> dict:
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    validated_days = _validate_days(days, max_val=180)
    cache_key = ("train_intelligence_deep", normalize_service_lookup(service_id)[0], validated_days)
    cached = _api_cache.get(cache_key)
    if cached is not None:
        return cached
    result = traindb.get_train_intelligence_deep(service_id, days=validated_days)
    total_trips = result.get("sample_size", 0)
    if total_trips >= 5 and result.get("by_weekday"):
        avg_pct = sum(item.get("pct_on_time", 0) for item in result["by_weekday"]) / len(result["by_weekday"])
        result["reliability"] = compute_reliability_score(
            total=total_trips,
            on_time=round(avg_pct * total_trips / 100),
            avg_delay_min=0,
            max_delay_min=0,
        )
    _api_cache.set(cache_key, result, ttl_s=300)
    return result
