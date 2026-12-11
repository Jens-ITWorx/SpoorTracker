from __future__ import annotations

from datetime import datetime, timezone

from ...deps import profile_store, store
from ...helpers import _dedup_alerts, _norm_station_name
from ...poller import get_cached_disturbances
from ...triplogic import enrich_trip
from .stats_core import get_route_prediction_data

_ALERT_COOLDOWN_CACHE: dict[str, float] = {}


def alert_dedup_key(alert_type: str, subject: str, title: str) -> str:
    import hashlib
    return hashlib.md5(f"{alert_type}|{subject}|{title}".encode()).hexdigest()[:16]


def severity_from_level(level: str) -> int:
    return {"critical": 3, "warning": 2, "info": 1}.get(level, 1)


def suggest_actions(alert: dict, alert_type: str, subject: str) -> list[dict]:
    actions = []
    title = (alert.get("title") or "").lower()
    level = alert.get("level") or "info"
    if "perron" in title or "platform" in title or "spoor" in title:
        if alert.get("platform_actual"):
            actions.append({"label": f"Ga naar spoor {alert['platform_actual']}", "action_type": "platform_change", "action_data": {"platform": alert["platform_actual"]}, "priority": 1})
    if alert_type in ("trip", "favorite_route") and subject:
        parts = subject.split(" → ")
        fr = parts[0].strip() if len(parts) >= 1 else ""
        to = parts[1].strip() if len(parts) >= 2 else ""
        if "vertraagd" in title or "risico" in title or "riskant" in title or level == "critical":
            if fr and to:
                actions.append({"label": "Plan alternatieve verbinding", "action_type": "open_planner", "action_data": {"from": fr, "to": to}, "priority": 1})
            actions.append({"label": "Toon route-intelligence", "action_type": "open_route_intel", "action_data": {"from": fr, "to": to}, "priority": 2})
        if "storing" in title or "hinder" in title:
            actions.append({"label": "Bekijk actieve storingen", "action_type": "open_storingen", "action_data": {}, "priority": 1})
    if alert_type == "network":
        actions.append({"label": "Bekijk storingenkaart", "action_type": "open_storingen", "action_data": {}, "priority": 1})
    if "historisch" in title:
        parts = subject.split(" → ")
        fr = parts[0].strip() if len(parts) >= 1 else ""
        to = parts[1].strip() if len(parts) >= 2 else ""
        if fr and to:
            actions.append({"label": "Bekijk historiek", "action_type": "open_route_intel", "action_data": {"from": fr, "to": to}, "priority": 2})
    actions.append({"label": "Negeer", "action_type": "dismiss", "action_data": {"dedup_key": alert_dedup_key(alert_type, subject, alert.get("title", ""))}, "priority": 99})
    return sorted(actions, key=lambda a: a["priority"])


def enrich_alert(alert: dict, alert_type: str, subject: str) -> dict:
    title = alert.get("title") or alert.get("header") or "Alert"
    level = alert.get("level") or "info"
    return {**alert, "severity": severity_from_level(level), "level": level, "dedup_key": alert_dedup_key(alert_type, subject, title), "cooldown_s": 1800, "actions": suggest_actions(alert, alert_type, subject)}


def build_smart_alerts(client_id: str) -> dict:
    try:
        disturbances = get_cached_disturbances() or []
    except Exception:
        disturbances = []
    profile = profile_store.load(client_id)
    favorites = profile.get("favorites", []) or []
    routines = profile.get("routines", []) or []
    try:
        trips = store.list_trips() or []
    except Exception:
        trips = []
    upcoming = [enrich_trip(trip) for trip in trips if enrich_trip(trip).get("status") in {"upcoming", "boarding", "active"}]

    def matches_station(text: str, station: str) -> bool:
        return bool(_norm_station_name(station) and _norm_station_name(station) in _norm_station_name(text))

    seen_titles: set = set()
    smart = []
    for trip in upcoming[:20]:
        base_alerts = [{"level": a.get("level") or "info", "title": a.get("message") or a.get("title") or "Alert", "description": a.get("message") or ""} for a in (trip.get("alerts") or [])]
        rp = get_route_prediction_data(trip.get("from_station") or "", trip.get("to_station") or "")
        if rp.get("sample_size", 0) >= 3 and (rp.get("risky") or (rp.get("predicted_delay_min") or 0) >= 8):
            base_alerts.append({"level": "warning" if (rp.get("predicted_delay_min") or 0) < 15 else "critical", "title": "Historisch risicovolle route", "description": f"Gemiddeld verwacht: +{rp.get('predicted_delay_min', 0)} min · kans op tijd {rp.get('on_time_probability_pct', 0)}%", "reliability_score": rp.get("on_time_probability_pct")})
        relevant_dist = []
        for d in disturbances[:30]:
            hay = " ".join([str(d.get("title") or ""), str(d.get("description") or ""), str(d.get("station") or "")])
            if matches_station(hay, trip.get("from_station") or "") or matches_station(hay, trip.get("to_station") or ""):
                relevant_dist.append(d)
        for d in relevant_dist[:3]:
            base_alerts.append({"level": "warning", "title": d.get("title") or "Storing op je traject", "description": d.get("description") or d.get("short") or ""})
        deduped = _dedup_alerts(base_alerts, seen_titles)
        if deduped:
            smart.append({"type": "trip", "trip_id": trip.get("id"), "train_id": trip.get("train_id"), "from_station": trip.get("from_station"), "to_station": trip.get("to_station"), "departure_date": trip.get("departure_date"), "departure_time": trip.get("departure_time"), "status": trip.get("status"), "alerts": deduped[:4]})
    for fav in favorites[:12]:
        fr = fav.get("from") or ""
        to = fav.get("to") or ""
        if not fr or not to:
            continue
        insight = get_route_prediction_data(fr, to)
        pred_min = insight.get("predicted_delay_min") or 0
        on_time = insight.get("on_time_probability_pct") or 0
        if insight.get("sample_size", 0) >= 3 and (pred_min >= 10 or insight.get("risky")):
            fav_alerts = _dedup_alerts([{"level": "warning" if pred_min < 15 else "critical", "title": "Favoriet traject oogt zwak", "description": f"Verwacht +{pred_min} min · kans op tijd {on_time}%", "reliability_score": on_time}], seen_titles)
            if fav_alerts:
                smart.append({"type": "favorite_route", "route": fav.get("route") or f"{fr} → {to}", "from_station": fr, "to_station": to, "alerts": fav_alerts})
    network, dist_titles = [], set()
    for d in disturbances[:12]:
        title = (d.get("title") or "Netwerkverstoring").strip()[:80]
        if title not in dist_titles:
            dist_titles.add(title)
            network.append({"type": "network", "title": title, "description": d.get("description") or d.get("short") or "", "level": "warning"})
    smart.sort(key=lambda a: -max((severity_from_level(x.get("level", "info")) for x in a.get("alerts", [])), default=0))
    for item in smart:
        subject = item.get("route") or f"{item.get('from_station', '')} → {item.get('to_station', '')}"
        item["alerts"] = [enrich_alert(a, item.get("type", "trip"), subject) for a in item.get("alerts", [])]
    return {"alerts": smart[:24], "network_alerts": network[:8], "counts": {"smart": len(smart[:24]), "network": len(network[:8]), "favorites": len(favorites), "routines": len(routines), "upcoming_trips": len(upcoming)}}


def build_disturbances_payload(live: bool, fetch_disturbances) -> dict:
    disturbances = fetch_disturbances if live else get_cached_disturbances()
    return {"disturbances": disturbances, "count": len(disturbances), "timestamp": datetime.now(timezone.utc).isoformat()}
