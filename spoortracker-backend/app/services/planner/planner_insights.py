from __future__ import annotations

import time as _time_module
from datetime import datetime
from typing import Optional

from ...config import now_bel
from ...deps import profile_store, store
from ...helpers import _compute_history_summary, _dedup_alerts, _norm_station_name
from ...poller import get_cached_disturbances
from ...repositories import planner_queries
from ...triplogic import enrich_trip
from .planner_core import _get_route_prediction, _weekday_label, build_distribution, score_reliability

_ALERT_COOLDOWN_CACHE: dict[str, float] = {}


def get_route_insights(from_station: str, to_station: str, dt: Optional[str] = None, history_limit: int = 2000) -> dict:
    when_dt = None
    if dt:
        try:
            when_dt = datetime.fromisoformat(dt)
        except Exception:
            when_dt = None
    when_dt = when_dt or now_bel()
    rows = planner_queries.get_route_trip_rows(from_station, to_station, history_limit=history_limit)
    matched = planner_queries.build_matched_route_rows(rows, from_station, to_station)
    for item in matched:
        weekday = item.get("weekday")
        item["weekday_label"] = _weekday_label(weekday) if weekday is not None else "—"
        item["time_label"] = f"{int(item['time_minutes'] // 60):02d}:00" if item.get("time_minutes") is not None else "—"
    summary = _compute_history_summary([
        {
            **item,
            "last_delay_s": int((item["delay_min"] or 0) * 60),
            "max_delay_s": int((item["peak_delay_min"] or 0) * 60),
            "origin_name": item["origin_name"],
            "dest_name": item["dest_name"],
            "train_type": item["train_type"],
            "trip_date": item["trip_date"],
        }
        for item in matched
    ]) if matched else {
        "total": 0,
        "delayed": 0,
        "pct_on_time": 0,
        "avg_arrival_delay_min": 0,
        "avg_peak_delay_min": 0,
        "max_peak_delay_min": 0,
        "top_origins": [],
        "top_destinations": [],
        "types": [],
    }
    avg_delay = round(sum(item["delay_min"] for item in matched) / len(matched), 1) if matched else 0
    avg_peak = round(sum(item["peak_delay_min"] for item in matched) / len(matched), 1) if matched else 0
    weekday_profile = build_distribution(matched, "weekday", value_field="delay_min", label_field="weekday_label", top_n=7)
    weekday_profile.sort(key=lambda item: item["key"])
    hour_profile = build_distribution(matched, "hour", value_field="delay_min", label_field="time_label", top_n=24)
    hour_profile.sort(key=lambda item: (999 if item["key"] in (None, "") else item["key"]))
    top_services = build_distribution(matched, "shortname", value_field="delay_min", label_field="shortname", top_n=8)
    top_types = build_distribution(matched, "train_type", value_field="delay_min", label_field="train_type", top_n=6)
    ranked_windows = [item for item in hour_profile if item.get("count")]
    best_windows = sorted(ranked_windows, key=lambda item: (item["avg_delay_min"], -item["count"], str(item["label"])))[:4]
    worst_windows = sorted(ranked_windows, key=lambda item: (-item["avg_delay_min"], -item["count"], str(item["label"])))[:4]
    reliability = score_reliability(summary, avg_delay, avg_peak)
    prediction = _get_route_prediction(from_station, to_station, when_dt)
    return {
        "from": from_station,
        "to": to_station,
        "sample_size": len(matched),
        "summary": summary,
        "avg_delay_min": avg_delay,
        "avg_peak_delay_min": avg_peak,
        "reliability_score": reliability,
        "weekday_profile": weekday_profile,
        "hour_profile": hour_profile,
        "best_windows": best_windows,
        "worst_windows": worst_windows,
        "top_services": top_services,
        "top_train_types": top_types,
        "recent_samples": matched[:12],
        "prediction": prediction,
    }



def _alert_dedup_key(alert_type: str, subject: str, title: str) -> str:
    return f"{alert_type}|{subject}|{(title or '').strip().lower()}"



def _alert_in_cooldown(key: str, cooldown_s: int = 1800) -> bool:
    ts = _ALERT_COOLDOWN_CACHE.get(key)
    now_ts = _time_module.time()
    if ts and now_ts - ts < cooldown_s:
        return True
    return False



def _mark_alert_shown(key: str):
    _ALERT_COOLDOWN_CACHE[key] = _time_module.time()



def _severity_from_level(level: str) -> int:
    return {"info": 1, "warning": 2, "critical": 3}.get((level or "info").lower(), 1)



def _suggest_actions(alert: dict, alert_type: str, subject: str) -> list[dict]:
    title = (alert.get("title") or "").lower()
    level = (alert.get("level") or "info").lower()
    actions = []
    if "spoor" in title and alert.get("platform_actual"):
        actions.append({
            "label": f"Ga naar spoor {alert['platform_actual']}",
            "action_type": "platform_change",
            "action_data": {"platform": alert["platform_actual"]},
            "priority": 1,
        })
    if alert_type in ("trip", "favorite_route") and subject:
        parts = subject.split(" → ")
        fr = parts[0].strip() if len(parts) >= 1 else ""
        to_station = parts[1].strip() if len(parts) >= 2 else ""
        if "vertraagd" in title or "risico" in title or "riskant" in title or level == "critical":
            if fr and to_station:
                actions.append({
                    "label": "Plan alternatieve verbinding",
                    "action_type": "open_planner",
                    "action_data": {"from": fr, "to": to_station},
                    "priority": 1,
                })
            actions.append({
                "label": "Toon route-intelligence",
                "action_type": "open_route_intel",
                "action_data": {"from": fr, "to": to_station},
                "priority": 2,
            })
        if "storing" in title or "hinder" in title:
            actions.append({
                "label": "Bekijk actieve storingen",
                "action_type": "open_storingen",
                "action_data": {},
                "priority": 1,
            })
    if alert_type == "network":
        actions.append({
            "label": "Bekijk storingenkaart",
            "action_type": "open_storingen",
            "action_data": {},
            "priority": 1,
        })
    if "historisch" in title:
        parts = subject.split(" → ")
        fr = parts[0].strip() if len(parts) >= 1 else ""
        to_station = parts[1].strip() if len(parts) >= 2 else ""
        if fr and to_station:
            actions.append({
                "label": "Bekijk historiek",
                "action_type": "open_route_intel",
                "action_data": {"from": fr, "to": to_station},
                "priority": 2,
            })
    actions.append({
        "label": "Negeer",
        "action_type": "dismiss",
        "action_data": {"dedup_key": _alert_dedup_key(alert_type, subject, alert.get("title", ""))},
        "priority": 99,
    })
    return sorted(actions, key=lambda action: action["priority"])



def _enrich_alert(alert: dict, alert_type: str, subject: str) -> dict:
    title = alert.get("title") or "Alert"
    key = _alert_dedup_key(alert_type, subject, title)
    enriched = dict(alert)
    enriched["dedup_key"] = key
    enriched["subject"] = subject
    enriched["actions"] = _suggest_actions(alert, alert_type, subject)
    enriched["cooldown_active"] = _alert_in_cooldown(key)
    return enriched



def _build_smart_alerts(client_id: str) -> dict:
    disturbances = []
    try:
        disturbances = get_cached_disturbances() or []
    except Exception:
        disturbances = []
    profile = profile_store.load(client_id)
    favorites = profile.get("favorites", []) or []
    routines = profile.get("routines", []) or []
    trips = []
    try:
        trips = store.list_trips() or []
    except Exception:
        trips = []
    upcoming = []
    for trip in trips:
        enriched = enrich_trip(trip)
        if enriched.get("status") in {"upcoming", "boarding", "active"}:
            upcoming.append(enriched)

    def matches_station(text: str, station: str) -> bool:
        return bool(_norm_station_name(station) and _norm_station_name(station) in _norm_station_name(text))

    seen_titles: set = set()
    smart = []
    for trip in upcoming[:20]:
        base_alerts = []
        for alert in trip.get("alerts") or []:
            alert_title = alert.get("message") or alert.get("title") or "Alert"
            base_alerts.append({
                "level": alert.get("level") or "info",
                "title": alert_title,
                "description": alert.get("message") or "",
            })
        prediction = _get_route_prediction(trip.get("from_station") or "", trip.get("to_station") or "")
        if prediction.get("sample_size", 0) >= 3 and (prediction.get("risky") or (prediction.get("predicted_delay_min") or 0) >= 8):
            base_alerts.append({
                "level": "warning" if (prediction.get("predicted_delay_min") or 0) < 15 else "critical",
                "title": "Historisch risicovolle route",
                "description": f"Gemiddeld verwacht: +{prediction.get('predicted_delay_min', 0)} min · kans op tijd {prediction.get('on_time_probability_pct', 0)}%",
                "reliability_score": prediction.get("on_time_probability_pct"),
            })
        relevant_disturbances = []
        for disturbance in disturbances[:30]:
            haystack = " ".join([str(disturbance.get("title") or ""), str(disturbance.get("description") or ""), str(disturbance.get("station") or "")])
            if matches_station(haystack, trip.get("from_station") or "") or matches_station(haystack, trip.get("to_station") or ""):
                relevant_disturbances.append(disturbance)
        for disturbance in relevant_disturbances[:3]:
            base_alerts.append({
                "level": "warning",
                "title": disturbance.get("title") or "Storing op je traject",
                "description": disturbance.get("description") or disturbance.get("short") or "",
            })
        deduped = _dedup_alerts(base_alerts, seen_titles)
        if deduped:
            smart.append({
                "type": "trip",
                "trip_id": trip.get("id"),
                "train_id": trip.get("train_id"),
                "from_station": trip.get("from_station"),
                "to_station": trip.get("to_station"),
                "departure_date": trip.get("departure_date"),
                "departure_time": trip.get("departure_time"),
                "status": trip.get("status"),
                "alerts": deduped[:4],
            })
    for favorite in favorites[:12]:
        fr = favorite.get("from") or ""
        to_station = favorite.get("to") or ""
        if not fr or not to_station:
            continue
        insight = _get_route_prediction(fr, to_station)
        predicted_delay_min = insight.get("predicted_delay_min") or 0
        on_time = insight.get("on_time_probability_pct") or 0
        if insight.get("sample_size", 0) >= 3 and (predicted_delay_min >= 10 or insight.get("risky")):
            fav_alerts = [{
                "level": "warning" if predicted_delay_min < 15 else "critical",
                "title": "Favoriet traject oogt zwak",
                "description": f"Verwacht +{predicted_delay_min} min · kans op tijd {on_time}%",
                "reliability_score": on_time,
            }]
            fav_alerts = _dedup_alerts(fav_alerts, seen_titles)
            if fav_alerts:
                smart.append({
                    "type": "favorite_route",
                    "route": favorite.get("route") or f"{fr} → {to_station}",
                    "from_station": fr,
                    "to_station": to_station,
                    "alerts": fav_alerts,
                })
    network = []
    disturbance_titles: set = set()
    for disturbance in disturbances[:12]:
        title = (disturbance.get("title") or "Netwerkverstoring").strip()[:80]
        if title not in disturbance_titles:
            disturbance_titles.add(title)
            network.append({
                "type": "network",
                "title": title,
                "description": disturbance.get("description") or disturbance.get("short") or "",
                "level": "warning",
            })
    smart.sort(key=lambda item: -max((_severity_from_level(alert.get("level", "info")) for alert in item.get("alerts", [])), default=0))
    for item in smart:
        subject = item.get("route") or f"{item.get('from_station', '')} → {item.get('to_station', '')}"
        item["alerts"] = [_enrich_alert(alert, item.get("type", "trip"), subject) for alert in item.get("alerts", [])]
    return {
        "alerts": smart[:24],
        "network_alerts": network[:8],
        "counts": {
            "smart": len(smart[:24]),
            "network": len(network[:8]),
            "favorites": len(favorites),
            "routines": len(routines),
            "upcoming_trips": len(upcoming),
        },
    }
