from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from ...config import now_bel
from ...deps import traindb
from ...helpers import (
    _compute_history_summary,
    _norm_station_name,
    _row_time_minutes,
    _row_weekday,
)
from .._shared import (
    TTLCache,
    build_distribution,
    build_route_prediction_payload,
    build_train_insights_payload,
    empty_prediction,
    normalize_service_lookup,
    prediction_cache_key,
    score_reliability,
    weekday_label,
)
from ...repositories import stats_queries

log = logging.getLogger("spoortrack")
_api_cache = TTLCache()


def fmt_month(ym: str) -> str:
    months = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]
    try:
        y, m = ym.split("-")
        return f"{months[int(m)-1]} '{y[2:]}"
    except Exception:
        return ym


def get_train_insights_data(service_id: str, history_limit: int = 180) -> dict:
    collapsed, spaced = normalize_service_lookup(service_id)
    rows = traindb.query_trips(vehicle_id=collapsed, limit=history_limit, offset=0) if traindb else []
    if not rows and spaced and spaced != collapsed:
        rows = traindb.query_trips(vehicle_id=spaced, limit=history_limit, offset=0) if traindb else []
    if not rows and traindb:
        rows = stats_queries.lookup_train_history(collapsed, spaced, history_limit)
    return build_train_insights_payload(rows, spaced or collapsed, collapsed)


def get_route_prediction_data(from_station: str, to_station: str, when_dt: Optional[datetime] = None) -> dict:
    when_dt = when_dt or now_bel()
    cache_key = prediction_cache_key(from_station, to_station, when_dt)
    cached = _api_cache.get(cache_key)
    if cached is not None:
        return cached
    if not traindb:
        return empty_prediction(from_station, to_station, "DB niet beschikbaar.")
    o = (from_station or "").strip().casefold()
    d = (to_station or "").strip().casefold()
    try:
        rows = stats_queries.get_route_prediction_rows(o, d)
    except Exception as e:
        log.warning(f"route_prediction query fout: {e}")
        return empty_prediction(from_station, to_station, "Query mislukt.")
    if not rows:
        result = empty_prediction(from_station, to_station, "Nog onvoldoende historiek voor deze route.")
        _api_cache.set(cache_key, result, ttl_s=300)
        return result
    result = build_route_prediction_payload(from_station, to_station, rows, when_dt)
    _api_cache.set(cache_key, result, ttl_s=600)
    return result


# De routehistoriek (tot 2000 ritten) kost op productie ~9 s SQL en verandert
# traag; de tijdsafhankelijke voorspelling heeft haar eigen cache.
_ROUTE_HISTORY_TTL_S = 600


def get_route_insights_data(from_station: str, to_station: str, when_dt: Optional[datetime] = None, history_limit: int = 2000) -> dict:
    when_dt = when_dt or now_bel()
    cache_key = f"route_hist:{_norm_station_name(from_station)}:{_norm_station_name(to_station)}:{history_limit}"
    history = _api_cache.get(cache_key)
    if history is None:
        history = _build_route_history(from_station, to_station, history_limit)
        _api_cache.set(cache_key, history, ttl_s=_ROUTE_HISTORY_TTL_S)
    # Nieuwe dict per request: aanroepers voegen top-level sleutels toe.
    return {**history, "prediction": get_route_prediction_data(from_station, to_station, when_dt)}


def _build_route_history(from_station: str, to_station: str, history_limit: int) -> dict:
    rows = traindb.query_trips(origin=from_station, destination=to_station, limit=history_limit, offset=0) if traindb else []
    matched = []
    for row in rows:
        delay_min = round((row.get("last_delay_s") or 0) / 60)
        peak_delay_min = round((row.get("max_delay_s") or 0) / 60)
        wd = _row_weekday(row)
        matched.append({
            "trip_date": row.get("trip_date"),
            "origin_name": row.get("origin_name") or from_station,
            "dest_name": row.get("dest_name") or row.get("direction") or to_station,
            "delay_min": delay_min,
            "peak_delay_min": peak_delay_min,
            "train_type": row.get("train_type") or "IC",
            "shortname": row.get("shortname") or row.get("vehicle_id") or "",
            "weekday": wd,
            "weekday_label": weekday_label(wd) if wd is not None else "—",
            "hour": datetime.fromtimestamp(int(row.get("first_dep_ts") or 0), tz=timezone.utc).astimezone().hour if row.get("first_dep_ts") else None,
            "time_label": f"{int(_row_time_minutes(row)//60):02d}:00" if _row_time_minutes(row) is not None else "—",
        })
    summary = _compute_history_summary([{**r, "last_delay_s": int((r["delay_min"] or 0) * 60), "max_delay_s": int((r["peak_delay_min"] or 0) * 60), "origin_name": r["origin_name"], "dest_name": r["dest_name"], "train_type": r["train_type"], "trip_date": r["trip_date"]} for r in matched]) if matched else {"total": 0, "delayed": 0, "pct_on_time": 0, "avg_arrival_delay_min": 0, "avg_peak_delay_min": 0, "max_peak_delay_min": 0, "top_origins": [], "top_destinations": [], "types": []}
    avg_delay = round(sum(r["delay_min"] for r in matched) / len(matched), 1) if matched else 0
    avg_peak = round(sum(r["peak_delay_min"] for r in matched) / len(matched), 1) if matched else 0
    weekday_profile = build_distribution(matched, "weekday", value_field="delay_min", label_field="weekday_label", top_n=7)
    weekday_profile.sort(key=lambda x: x["key"])
    hour_profile = build_distribution(matched, "hour", value_field="delay_min", label_field="time_label", top_n=24)
    hour_profile.sort(key=lambda x: (999 if x["key"] in (None, "") else x["key"]))
    top_services = build_distribution(matched, "shortname", value_field="delay_min", label_field="shortname", top_n=8)
    top_types = build_distribution(matched, "train_type", value_field="delay_min", label_field="train_type", top_n=6)
    ranked_windows = [h for h in hour_profile if h.get("count")]
    best_windows = sorted(ranked_windows, key=lambda x: (x["avg_delay_min"], -x["count"], str(x["label"])))[:4]
    worst_windows = sorted(ranked_windows, key=lambda x: (-x["avg_delay_min"], -x["count"], str(x["label"])))[:4]
    reliability = score_reliability(summary, avg_delay, avg_peak)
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
    }


def generate_insights(summary: dict, routes, by_type) -> list[str]:
    insights = []
    total = summary.get("total", 0)
    pct = summary.get("pct_on_time", 0)
    if total < 10:
        return ["Onvoldoende data voor automatische inzichten."]
    if pct >= 90:
        insights.append(f"✓ Uitstekend netwerk: {pct}% op tijd over {total} ritten.")
    elif pct >= 75:
        insights.append(f"~ Goed netwerk: {pct}% op tijd, maar ruimte voor verbetering.")
    else:
        insights.append(f"⚠ Netwerk onder druk: slechts {pct}% op tijd.")
    if routes:
        worst = dict(routes[0])
        insights.append(f"Probleemroute: {worst.get('origin','?')} → {worst.get('dest','?')} (gem. +{worst.get('avg_delay_min',0)} min, {worst.get('pct_on_time',0)}% op tijd).")
    if by_type:
        type_rows = [dict(r) for r in by_type]
        worst_type = max(type_rows, key=lambda x: x.get("avg_delay_min") or 0)
        best_type = min(type_rows, key=lambda x: x.get("avg_delay_min") or 0)
        if worst_type["type"] != best_type["type"]:
            insights.append(f"{worst_type['type']} treinen het meest vertraagd (gem. +{worst_type.get('avg_delay_min',0)} min), {best_type['type']} het stipst (gem. +{best_type.get('avg_delay_min',0)} min).")
    return insights
