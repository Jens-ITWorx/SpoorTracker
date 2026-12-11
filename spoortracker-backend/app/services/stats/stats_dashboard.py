from __future__ import annotations

from datetime import timedelta

from fastapi import Request

from ...config import board_day, now_bel
from ...deps import profile_store, store, traindb
from ...helpers import _norm_station_name
from ...poller import get_cached_disturbances
from ...cache import cache as perf_cache
from .stats_core import get_route_prediction_data


def get_personal_dashboard(request: Request, client_id: str) -> dict:
    if not getattr(request, "query_params", {}).get("refresh"):
        cache_key = f"personal_dashboard:{client_id}"
        cached = perf_cache.get(cache_key)
        if cached is not None:
            return cached
        try:
            cached = traindb.get_dashboard_cached(max_age_s=300)
            if cached:
                return cached
        except Exception:
            pass
    profile = profile_store.load(client_id)
    routines = profile.get("routines", []) or []
    favorites = profile.get("favorites", []) or []
    now = now_bel()
    today_wd = now.weekday()
    now_min = now.hour * 60 + now.minute
    routines_today = []
    for r in routines:
        if not r.get("enabled", True):
            continue
        if today_wd not in (r.get("days") or list(range(5))):
            continue
        try:
            h, m = map(int, (r.get("departure_time") or "00:00").split(":"))
        except Exception:
            continue
        routines_today.append({**r, "_dep_min": h * 60 + m})
    routines_today.sort(key=lambda x: x["_dep_min"])
    upcoming_today = [r for r in routines_today if r["_dep_min"] >= now_min]
    next_routine = upcoming_today[0] if upcoming_today else (routines_today[-1] if routines_today else None)
    routine_risks = []
    for r in routines_today[:5]:
        fr, to = r.get("from_station") or "", r.get("to_station") or ""
        if not fr or not to:
            continue
        dep_h = r.get("_dep_min", 0) // 60
        pred_dt = now.replace(hour=dep_h, minute=r.get("_dep_min", 0) % 60, second=0, microsecond=0)
        pred = get_route_prediction_data(fr, to, pred_dt)
        routine_risks.append({"routine_id": r.get("id") or "", "from": fr, "to": to, "departure_time": r.get("departure_time"), "train_id": r.get("train_id") or "", "risk_level": "hoog" if pred.get("risky") else "matig" if (pred.get("predicted_delay_min") or 0) >= 3 else "laag", "predicted_delay_min": pred.get("predicted_delay_min", 0), "on_time_pct": pred.get("on_time_probability_pct", 100), "confidence": pred.get("confidence", "laag"), "sample_size": pred.get("sample_size", 0)})
    my_stations = {_norm_station_name(r.get("from_station") or "") for r in routines} | {_norm_station_name(r.get("to_station") or "") for r in routines} | {_norm_station_name(f.get("from") or "") for f in favorites} | {_norm_station_name(f.get("to") or "") for f in favorites}
    my_stations.discard("")
    relevant_disturbances = []
    try:
        for d in (get_cached_disturbances() or [])[:30]:
            hay = " ".join([d.get("title", ""), d.get("description", ""), d.get("station", "")]).lower()
            if any(s and s in hay for s in my_stations):
                relevant_disturbances.append({"title": d.get("title") or "Storing", "description": (d.get("description") or "")[:200], "type": d.get("type") or "disturbance", "url": d.get("url") or ""})
                if len(relevant_disturbances) >= 5:
                    break
    except Exception:
        pass
    anomalies = [{"type": "delay_risk", "route": f"{rr['from']} → {rr['to']}", "message": f"Verwacht +{rr['predicted_delay_min']} min vandaag ({rr['departure_time']})", "severity": "warning" if rr["predicted_delay_min"] < 15 else "critical"} for rr in routine_risks if rr["predicted_delay_min"] >= 8]
    if relevant_disturbances:
        anomalies.append({"type": "network_issue", "route": "Netwerk", "message": f"{len(relevant_disturbances)} storing(en) op jouw trajecten", "severity": "warning"})
    fav_status = []
    for f in favorites[:6]:
        fr, to = f.get("from") or "", f.get("to") or ""
        if not fr or not to:
            continue
        pred = get_route_prediction_data(fr, to)
        fav_status.append({"route": f.get("route") or f"{fr} → {to}", "from": fr, "to": to, "predicted_delay_min": pred.get("predicted_delay_min", 0), "on_time_pct": pred.get("on_time_probability_pct", 0), "confidence": pred.get("confidence", "laag"), "sample_size": pred.get("sample_size", 0), "risky": pred.get("risky", False)})
    week_from = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    personal_week = store.get_trips(limit=500, from_date=week_from, to_date=board_day(now))
    total = len(personal_week)
    delayed = sum(1 for t in personal_week if (t.get("delay_minutes") or 0) > 0)
    week_summary = {"trips": total, "on_time_pct": round((total - delayed) / total * 100) if total else 0, "total_delay_min": sum((t.get("delay_minutes") or 0) for t in personal_week)}
    return {"generated_at": now.isoformat(), "weekday": today_wd, "next_routine": next_routine, "routines_today": routines_today, "routine_risks": routine_risks, "relevant_disturbances": relevant_disturbances, "anomalies": anomalies, "favorite_status": fav_status, "week_summary": week_summary, "has_routines": len(routines) > 0, "has_favorites": len(favorites) > 0}
