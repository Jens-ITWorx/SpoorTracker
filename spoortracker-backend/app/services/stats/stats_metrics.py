from __future__ import annotations

import concurrent.futures
import logging
from datetime import datetime, timedelta
from typing import Optional

from fastapi import BackgroundTasks, HTTPException

from ...config import now_bel
from ...deps import store, traindb
from ...helpers import (
    _validate_days,
    compute_reliability_from_summary,
    compute_reliability_score,
    reliability_badge_dict,
)
from ...repositories import stats_queries
from ...cache import cache as perf_cache
from .stats_core import generate_insights, get_route_insights_data, get_route_prediction_data, get_train_insights_data
from .report_engine import enrich_report_payload, normalize_report_type
from .report_calculations import enrich_calculations

log = logging.getLogger("spoortrack")


def _validate_report_dates(from_d: str, to_d: str) -> None:
    try:
        start = datetime.strptime(from_d, "%Y-%m-%d").date()
        end = datetime.strptime(to_d, "%Y-%m-%d").date()
    except Exception as exc:
        raise HTTPException(422, "from_date en to_date moeten YYYY-MM-DD zijn") from exc
    if start > end:
        raise HTTPException(422, "from_date mag niet na to_date liggen")
    if (end - start).days > 3660:
        raise HTTPException(422, "Rapportperiode is te breed; kies maximaal 10 jaar")


def _clamp_top_n(value: int) -> int:
    try:
        return max(1, min(100, int(value)))
    except Exception:
        return 10


def _delay_value(row: dict) -> float:
    for key in ("avg_delay_min", "avg_arrival_delay_min", "avg_delay", "delay", "value"):
        try:
            return float(row.get(key) or 0)
        except Exception:
            continue
    return 0.0


def _international_value(row: dict) -> bool:
    text = " ".join(str(row.get(key) or "") for key in ("type", "train_type", "name", "label", "route"))
    return any(token in text.upper() for token in ("INT", "ICE", "TGV", "EUR", "EUROSTAR", "THA", "EC"))


def _row_dict(row: dict) -> dict:
    return dict(row or {})


def _summary_count(summary: dict, *keys: str) -> int:
    for key in keys:
        value = summary.get(key)
        if value is None or value == "":
            continue
        try:
            return int(value)
        except Exception:
            continue
    return 0


def _run_report_queries(**queries):
    """Run independent read-only report queries concurrently.

    Every callable keeps its own database connection through the repository layer;
    result construction remains deterministic and happens on the request thread.
    """
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(queries)) as executor:
        futures = {name: executor.submit(query) for name, query in queries.items()}
        return {name: future.result() for name, future in futures.items()}



def get_network_stats(days: int) -> dict:
    cache_key = f"network_stats:{int(days)}"
    cached = perf_cache.get(cache_key)
    if cached is not None:
        return cached
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    since = (now_bel() - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = stats_queries.get_network_stats_rows(since)
    result = {"days": days, "since": since, "summary": dict(rows["total_row"]) if rows["total_row"] else {}, "daily_trend": [dict(r) for r in rows["daily"]], "by_type": [dict(r) for r in rows["by_type"]], "worst_stations": [dict(r) for r in rows["worst"]]}
    perf_cache.set(cache_key, result, ttl=10)
    return result


def get_daily_aggregates(from_date: str, to_date: str, station: Optional[str], train_type: Optional[str]) -> dict:
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    rows = traindb.get_daily_aggregates(from_date, to_date, station, train_type)
    return {"aggregates": rows, "count": len(rows)}


def rebuild_daily_aggregates(days: int, background_tasks: Optional[BackgroundTasks]) -> dict:
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    def _rebuild():
        total = 0
        for i in range(days):
            d = (now_bel() - timedelta(days=i)).strftime("%Y-%m-%d")
            total += traindb.aggregate_day(d)
    if background_tasks:
        background_tasks.add_task(_rebuild)
        return {"status": "started", "days": days}
    _rebuild()
    return {"status": "done", "days": days}


def get_reliability(kind: str, name: str, from_station: str, to_station: str, days: int) -> dict:
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    since = (now_bel() - timedelta(days=days)).strftime("%Y-%m-%d")
    if kind == "station":
        if not name:
            raise HTTPException(422, "name is verplicht voor kind=station")
        row = stats_queries.get_station_reliability_row(name, since)
        d = dict(row) if row else {}
        result = compute_reliability_score(int(d.get("total") or 0), int(d.get("on_time") or 0), round(float(d.get("avg_min") or 0), 1), int(d.get("max_min") or 0))
        return {"kind": "station", "name": name, "days": days, "since": since, "reliability": result}
    if kind == "train":
        if not name:
            raise HTTPException(422, "name is verplicht voor kind=train")
        ins = get_train_insights_data(name, history_limit=500)
        s = ins.get("summary") or {}
        total = s.get("total") or 0
        on_time_cnt = round(total * (s.get("pct_on_time") or 0) / 100)
        result = compute_reliability_score(total, on_time_cnt, float(s.get("avg_arrival_delay_min") or 0), float(s.get("max_peak_delay_min") or 0))
        return {"kind": "train", "name": name, "days": days, "since": since, "reliability": result, "best_hour": ins.get("best_hour"), "worst_hour": ins.get("worst_hour"), "weekday_profile": ins.get("weekday_profile")}
    if kind == "route":
        if not from_station or not to_station:
            raise HTTPException(422, "from_station + to_station zijn verplicht")
        pred = get_route_prediction_data(from_station, to_station)
        total = pred.get("sample_size") or 0
        on_time_pct = pred.get("on_time_probability_pct") or 0
        on_time_cnt = round(total * on_time_pct / 100)
        result = compute_reliability_score(total, on_time_cnt, float(pred.get("predicted_delay_min") or 0), float(pred.get("predicted_peak_delay_min") or 0))
        return {"kind": "route", "from": from_station, "to": to_station, "days": days, "since": since, "reliability": result, "prediction": pred}
    raise HTTPException(422, f"Onbekend kind: {kind}")


def get_route_insights(from_station: str, to_station: str, dt: Optional[str], days: int) -> dict:
    when_dt = None
    if dt:
        try:
            when_dt = datetime.fromisoformat(dt)
        except Exception:
            when_dt = None
    result = get_route_insights_data(from_station, to_station, when_dt)
    rel = compute_reliability_from_summary(result.get("summary", {}))
    result["reliability_badge"] = reliability_badge_dict(rel)
    if traindb and result.get("sample_size", 0) < 20:
        try:
            since = (now_bel() - timedelta(days=min(days, 365))).strftime("%Y-%m-%d")
            db_summary = stats_queries.get_route_db_summary(from_station, to_station, since)
            if db_summary and dict(db_summary).get("total", 0) > result.get("sample_size", 0):
                db_s = dict(db_summary)
                rel_db = compute_reliability_score(total=db_s.get("total", 0), on_time=db_s.get("on_time", 0), avg_delay_min=float(db_s.get("avg_delay_min") or 0), max_delay_min=float(db_s.get("max_delay_min") or 0))
                if rel_db:
                    result["reliability_badge"] = reliability_badge_dict(rel_db)
                    result["db_sample_size"] = db_s.get("total", 0)
        except Exception as e:
            log.debug(f"route-insights db aanvulling fout: {e}")
    top_services = result.get("top_services", [])
    if top_services:
        result["problem_services"] = sorted([s for s in top_services if s.get("count", 0) >= 3], key=lambda s: -(s.get("avg_delay_min") or 0))[:3]
        result["best_services"] = sorted([s for s in top_services if s.get("count", 0) >= 3], key=lambda s: s.get("avg_delay_min") or 0)[:3]
    return result


def get_daily_stats(from_date: Optional[str], to_date: Optional[str], train_type: Optional[str]) -> dict:
    cache_key = f"daily_stats:{from_date or ''}:{to_date or ''}:{train_type or ''}"
    cached = perf_cache.get(cache_key)
    if cached is not None:
        return cached
    rows = traindb.get_daily_stats(from_date, to_date, train_type)
    result = {"daily_stats": rows, "count": len(rows)}
    perf_cache.set(cache_key, result, ttl=10)
    return result


def get_route_stats(month: Optional[str], top_n: int) -> dict:
    month = month or now_bel().strftime("%Y-%m")
    rows = traindb.get_route_stats(month, top_n)
    return {"route_stats": rows, "count": len(rows), "month": month}


def get_platform_changes(from_date: Optional[str], to_date: Optional[str], station: Optional[str]) -> dict:
    cache_key = f"platform_changes:{from_date or ''}:{to_date or ''}:{station or ''}"
    cached = perf_cache.get(cache_key)
    if cached is not None:
        return cached
    rows = stats_queries.get_platform_changes_rows(from_date, to_date, station)
    result = {"platform_changes": [dict(r) for r in rows]}
    perf_cache.set(cache_key, result, ttl=10)
    return result


def get_service_alerts(from_date: Optional[str], limit: int) -> dict:
    rows = stats_queries.get_service_alerts_rows(from_date, limit)
    return {"alerts": [dict(r) for r in rows], "count": len(rows)}


def get_occupancy_stats(from_date: Optional[str], station: Optional[str]) -> dict:
    cache_key = f"occupancy:{from_date or ''}:{station or ''}"
    cached = perf_cache.get(cache_key)
    if cached is not None:
        return cached
    rows = stats_queries.get_occupancy_rows(from_date, station)
    result = {"occupancy": [dict(r) for r in rows]}
    perf_cache.set(cache_key, result, ttl=10)
    return result


def get_analytics(view: str, from_date: Optional[str], to_date: Optional[str], train_type: Optional[str], station: Optional[str], days: int) -> dict:
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    since = (now_bel() - timedelta(days=min(days, 365))).strftime("%Y-%m-%d")
    from_d = from_date or since
    to_d = to_date or now_bel().strftime("%Y-%m-%d")
    if view == "station_trend" and not station:
        raise HTTPException(422, "station is verplicht voor station_trend")
    rows = stats_queries.get_analytics_rows(view, from_d, to_d, train_type, station)
    if view == "delay_by_weekday":
        day_labels = ["Ma", "Di", "Wo", "Do", "Vr", "Za", "Zo"]
        data = [{"weekday": r["weekday"], "label": day_labels[r["weekday"] % 7], "trips": r["trips"], "avg_delay_min": r["avg_delay_min"], "pct_on_time": r["pct_on_time"]} for r in rows]
        return {"view": view, "data": data, "labels": {"x": "Weekdag", "y": "Gem. vertraging (min)"}}
    if view == "route_reliability":
        return {"view": view, "data": [dict(r) | {"route": f"{r['origin']} → {r['dest']}"} for r in rows], "labels": {"x": "Route", "y": "Gem. vertraging (min)"}}
    labels = {
        "delay_by_date": {"x": "Datum", "y": "Gem. vertraging (min)"},
        "delay_by_hour": {"x": "Uur", "y": "Gem. vertraging (min)"},
        "delay_by_type": {"x": "Treinsoort", "y": "Gem. vertraging (min)"},
        "station_trend": {"x": "Week", "y": "Stiptheid %"},
        "platform_trend": {"x": "Datum", "y": "Spoorwijzigingen"},
        "occupancy_by_hour": {"x": "Uur", "y": "Bezetting"},
        "network_heatmap": {"x": "Weekdag", "y": "Station", "z": "Gem. vertraging"},
    }
    payload = {"view": view, "data": [dict(r) for r in rows], "labels": labels.get(view, {})}
    if view == "station_trend":
        payload["station"] = station
    return payload


def trigger_compute_stats(date: Optional[str]) -> dict:
    target = date or (now_bel() - timedelta(days=1)).strftime("%Y-%m-%d")
    n = traindb.compute_daily_stats(target)
    m = traindb.compute_route_stats(target[:7])
    return {"computed_date": target, "trips": n, "routes": m}


def get_network_delay_heatmap(days: int = 30) -> dict:
    """
    Netwerk-brede delay heatmap: per station of het vertraging genereert of absorbeert.
    Gebaseerd op delay_change_s (departure_delay - arrival_delay) per halte.
    """
    cache_key = f"delay_heatmap:{int(days)}"
    cached = perf_cache.get(cache_key)
    if cached is not None:
        return cached
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    stations = traindb.get_network_delay_heatmap(days=days)
    result = {
        "days": days,
        "count": len(stations),
        "stations": stations,
        "meta": {
            "generator_count":  sum(1 for s in stations if s["role"] == "generator"),
            "absorber_count":   sum(1 for s in stations if s["role"] == "absorber"),
            "neutral_count":    sum(1 for s in stations if s["role"] == "neutral"),
        }
    }
    perf_cache.set(cache_key, result, ttl=1800)  # 30 min cache
    return result


def get_couplings(days: int) -> dict:
    if not traindb:
        raise HTTPException(503, "DB niet beschikbaar")
    hotspots = traindb.get_coupling_hotspots(days=days)
    return {"hotspots": hotspots, "count": len(hotspots)}


def _kpis_from_summary(summary: dict) -> list[dict]:
    return [
        {"id": "total", "label": "Ritten", "value": summary.get("total", 0), "color": "blue", "format": "number"},
        {"id": "pct_on_time", "label": "Op tijd", "value": f"{summary.get('pct_on_time',0)}%", "color": "green", "format": "percent"},
        {"id": "avg_delay", "label": "Gem. vertraging", "value": f"+{summary.get('avg_arrival_delay_min',0)} min", "color": "yellow", "format": "duration"},
        {"id": "max_delay", "label": "Max. piekvertr.", "value": f"{summary.get('max_peak_delay_min',0)} min", "color": "red", "format": "duration"},
    ]


def get_typed_report(rapport_type: str, from_date: Optional[str], to_date: Optional[str], station: Optional[str], origin: Optional[str], destination: Optional[str], train_type: Optional[str], days: int, top_n: int, min_delay: Optional[int] = None, include_international: Optional[str] = None) -> dict:
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    requested_type = normalize_report_type(rapport_type)
    now = now_bel()
    top_n = _clamp_top_n(top_n)
    from_d = from_date or (now - timedelta(days=_validate_days(days))).strftime("%Y-%m-%d")
    to_d = to_date or now.strftime("%Y-%m-%d")
    _validate_report_dates(from_d, to_d)
    try:
        min_delay_value = max(0, int(min_delay or 0))
    except Exception as exc:
        raise HTTPException(422, "min_delay moet een positief getal zijn") from exc
    international_mode = (include_international or "yes").strip().lower()
    filters = {
        "station": station,
        "origin": origin,
        "destination": destination,
        "train_type": train_type,
        "days": days,
        "top_n": top_n,
        "min_delay": min_delay_value if min_delay_value else None,
        "include_international": international_mode if international_mode in {"yes", "only", "no"} else None,
    }
    cache_key = "typed_report:" + ":".join(str(value or "") for value in (
        id(traindb), id(stats_queries.get_network_report_rows), id(stats_queries.get_analytics_rows),
        requested_type, from_d, to_d, station, origin, destination, train_type,
        days, top_n, min_delay_value, international_mode,
    ))
    cached_report = perf_cache.get(cache_key)
    if cached_report is not None:
        return cached_report

    def _finalize(payload: dict, *, warnings: list[str] | None = None, notes: list[str] | None = None) -> dict:
        payload = enrich_calculations(payload, report_type=requested_type, top_n=top_n)
        result = enrich_report_payload(
            payload,
            report_type=requested_type,
            from_date=from_d,
            to_date=to_d,
            filters=filters,
            warnings=warnings,
            notes=notes,
        )
        perf_cache.set(cache_key, result, ttl=60)
        return result

    if requested_type == "netwerk":
        report_data = _run_report_queries(
            summary=lambda: traindb.summary_full_filtered(from_date=from_d, to_date=to_d, train_type=train_type),
            rows=lambda: stats_queries.get_network_report_rows(from_d, to_d, train_type, top_n),
            trend=lambda: stats_queries.get_analytics_rows("delay_by_date", from_d, to_d, train_type, None),
            weekdays=lambda: stats_queries.get_analytics_rows("delay_by_weekday", from_d, to_d, train_type, None),
        )
        summary, rows = report_data["summary"], report_data["rows"]
        trend, weekdays = report_data["trend"], report_data["weekdays"]
        weekday_labels = ["Ma", "Di", "Wo", "Do", "Vr", "Za", "Zo"]
        payload = {
            "rapport_type": "netwerk",
            "title": "Netwerk Rapport",
            "subtitle": f"{from_d} t/m {to_d}",
            "from_date": from_d,
            "to_date": to_d,
            "kpis": _kpis_from_summary(summary),
            "summary": summary,
            "reliability": compute_reliability_from_summary(summary),
            "charts": {
                "trend": [dict(r) | {"label": r["date"]} for r in trend],
                "by_weekday": [dict(r) | {"label": weekday_labels[int(r["weekday"]) % 7]} for r in weekdays],
                "routes": [dict(r) | {"route": f"{r['origin']} → {r['dest']}"} for r in rows['routes']],
                "by_type": [dict(r) for r in rows['by_type']],
            },
            "insights": generate_insights(summary, rows['routes'], rows['by_type']),
            "export_hint": "/api/analytics?view=route_reliability",
        }
        return _finalize(payload, notes=["Netwerkrapport gebruikt lokale TrainDB-historiek en expliciete rapportselectie."])

    if requested_type == "route":
        if not origin or not destination:
            raise HTTPException(422, "origin en destination zijn verplicht voor route rapport")
        summary = traindb.summary_full_filtered(from_date=from_d, to_date=to_d, origin=origin, destination=destination)
        pred = get_route_prediction_data(origin, destination)
        trend = stats_queries.get_route_report_trend(origin, destination, from_d, to_d)
        payload = {
            "rapport_type": "route",
            "title": f"Route Rapport: {origin} → {destination}",
            "subtitle": f"{from_d} t/m {to_d}",
            "from_date": from_d,
            "to_date": to_d,
            "kpis": _kpis_from_summary(summary),
            "summary": summary,
            "reliability": compute_reliability_from_summary(summary),
            "prediction": pred,
            "charts": {"trend": [dict(r) for r in trend]},
            "insights": [
                f"Route {origin} → {destination}: {summary.get('pct_on_time',0)}% op tijd over {summary.get('total',0)} ritten.",
                f"Verwachte vertraging: +{pred.get('predicted_delay_min',0)} min (confidence: {pred.get('confidence','laag')}).",
            ],
            "export_hint": f"/api/analytics?view=station_trend&station={origin}",
        }
        warnings = [] if summary.get("total", 0) else ["Geen historische ritten gevonden voor dit traject in de gekozen periode."]
        return _finalize(payload, warnings=warnings, notes=["Routerapport combineert TrainDB-historiek met routevoorspelling."])

    if requested_type == "station":
        if not station:
            raise HTTPException(422, "station is verplicht voor station rapport")
        report_data = _run_report_queries(
            summary=lambda: traindb.summary_full_filtered(from_date=from_d, to_date=to_d, station_name=station),
            intel=lambda: traindb.get_station_intelligence(station, days=_validate_days(days)),
            by_hour=lambda: stats_queries.get_analytics_rows("delay_by_hour", from_d, to_d, train_type, station),
        )
        summary, intel = report_data["summary"], report_data["intel"]
        by_hour = [dict(row) for row in report_data["by_hour"]]
        by_type = [dict(row) for row in intel.get("by_type", [])]
        station_calls = _summary_count(summary, "total", "total_trips") or int(intel.get("sample_size") or 0)
        delayed_calls = _summary_count(summary, "delayed", "delayed_trips")
        delay_rate = round((delayed_calls / station_calls) * 100, 1) if station_calls else 0
        payload = {
            "rapport_type": "station",
            "title": f"Station Rapport: {station}",
            "subtitle": f"{from_d} t/m {to_d}",
            "from_date": from_d,
            "to_date": to_d,
            "kpis": _kpis_from_summary(summary),
            "summary": summary,
            "reliability": compute_reliability_from_summary(summary),
            "charts": {
                "by_hour": by_hour,
                "by_weekday": [],
                "top_types": by_type,
                "by_type": by_type,
            },
            "insights": [
                f"Station {station}: {station_calls} haltepassages in de gekozen periode, {delay_rate}% met vertraging.",
                f"Station-intelligence sample: {int(intel.get('sample_size') or 0)} recente haltepassages.",
            ],
            "export_hint": f"/api/analytics?view=station_trend&station={station}",
        }
        warnings = [] if station_calls else ["Geen stationhistoriek gevonden voor deze selectie."]
        return _finalize(payload, warnings=warnings, notes=["Stationrapport gebruikt haltehistoriek, stationintelligentie en TrainDB-samenvattingen."])

    if requested_type == "vertraging":
        report_data = _run_report_queries(
            summary=lambda: traindb.summary_full_filtered(from_date=from_d, to_date=to_d, train_type=train_type),
            rows=lambda: stats_queries.get_network_report_rows(from_d, to_d, train_type, top_n),
        )
        summary, rows = report_data["summary"], report_data["rows"]
        routes = []
        for row in rows.get('routes', []):
            item = _row_dict(row)
            item["route"] = f"{item.get('origin','?')} → {item.get('dest','?')}"
            routes.append(item)
        if min_delay_value:
            routes = [r for r in routes if _delay_value(r) >= min_delay_value]
        if international_mode == "only":
            routes = [r for r in routes if _international_value(r)]
        elif international_mode == "no":
            routes = [r for r in routes if not _international_value(r)]
        top_delays = sorted(routes, key=_delay_value, reverse=True)[:top_n]
        distribution = rows.get("delay_distribution") or {}
        buckets = [
            {"label": "Op tijd", "value": distribution.get("on_time", 0), "severity": "ok"},
            {"label": "1-4 min", "value": distribution.get("minor", 0), "severity": "info"},
            {"label": "5-14 min", "value": distribution.get("moderate", 0), "severity": "warn"},
            {"label": "15+ min", "value": distribution.get("major", 0), "severity": "critical"},
            {"label": "Geannuleerd", "value": distribution.get("cancelled", 0), "severity": "critical"},
        ]
        payload = {
            "rapport_type": "vertraging",
            "title": "Vertragingsrapport",
            "subtitle": f"{from_d} t/m {to_d} · oorzaken en probleemroutes",
            "from_date": from_d,
            "to_date": to_d,
            "kpis": _kpis_from_summary(summary),
            "summary": summary,
            "reliability": compute_reliability_from_summary(summary),
            "charts": {"top_delays": top_delays, "delay_buckets": buckets, "routes": top_delays},
            "table": top_delays,
            "insights": [
                f"{summary.get('pct_on_time', 0)}% reed op tijd in deze selectie.",
                f"Gemiddelde vertraging: +{summary.get('avg_arrival_delay_min', 0)} minuten.",
                "Gebruik dit rapport om routes met structurele vertraging bovenaan te prioriteren.",
            ],
            "export_hint": "/api/rapport/typed?rapport_type=vertraging",
        }
        return _finalize(payload, notes=["Vertragingsrapport legt nadruk op vertragingimpact, buckets en probleemroutes."])

    if requested_type == "materieel":
        report_data = _run_report_queries(
            summary=lambda: traindb.summary_full_filtered(from_date=from_d, to_date=to_d, train_type=train_type),
            rows=lambda: stats_queries.get_network_report_rows(from_d, to_d, train_type, top_n),
        )
        summary, rows = report_data["summary"], report_data["rows"]
        by_type = [dict(r) for r in rows.get('by_type', [])]
        if international_mode == "only":
            by_type = [r for r in by_type if _international_value(r)]
        elif international_mode == "no":
            by_type = [r for r in by_type if not _international_value(r)]
        payload = {
            "rapport_type": "materieel",
            "title": "Trein- & typeanalyse",
            "subtitle": f"{from_d} t/m {to_d} · prestaties per treintype",
            "from_date": from_d,
            "to_date": to_d,
            "kpis": _kpis_from_summary(summary),
            "summary": summary,
            "reliability": compute_reliability_from_summary(summary),
            "charts": {"by_type": by_type, "routes": by_type},
            "table": by_type,
            "insights": [
                "Dit rapport groepeert prestaties per treintype zodat IC/S/L/P/internationaal apart te beoordelen zijn.",
                f"Treintypefilter: {train_type or 'alle types'}.",
                "Combineer dit met de live kaart voor actuele operationele impact.",
            ],
            "export_hint": "/api/rapport/typed?rapport_type=materieel",
        }
        return _finalize(payload, notes=["Treintypeanalyse gebruikt TrainDB-historiek gegroepeerd per treinsoort."])

    if requested_type == "persoonlijk":
        personal = store.get_trips(limit=5000, from_date=from_d, to_date=to_d)
        total = len(personal)
        delayed = sum(1 for t in personal if (t.get("delay_minutes") or 0) > 0)
        total_delay = sum((t.get("delay_minutes") or 0) for t in personal)
        on_time = total - delayed
        summary = {
            "total": total,
            "delayed": delayed,
            "on_time": on_time,
            "pct_on_time": round(on_time / total * 100) if total else 0,
            "avg_arrival_delay_min": round(total_delay / delayed, 1) if delayed else 0,
            "max_peak_delay_min": max((t.get("delay_minutes") or 0) for t in personal) if personal else 0,
        }
        route_counts: dict = {}
        for t in personal:
            r = f"{t.get('from_station','?')} → {t.get('to_station','?')}"
            route_counts.setdefault(r, {"route": r, "trips": 0, "delay_sum": 0})
            route_counts[r]["trips"] += 1
            route_counts[r]["delay_sum"] += t.get("delay_minutes") or 0
        top_routes = sorted(route_counts.values(), key=lambda x: -x["trips"])[:8]
        for r in top_routes:
            r["avg_delay_min"] = round(r["delay_sum"] / r["trips"], 1) if r["trips"] else 0
        payload = {
            "rapport_type": "persoonlijk",
            "title": "Persoonlijk Rapport",
            "subtitle": f"{from_d} t/m {to_d} · {total} ritten",
            "from_date": from_d,
            "to_date": to_d,
            "kpis": _kpis_from_summary(summary),
            "summary": summary,
            "reliability": compute_reliability_from_summary(summary),
            "charts": {"top_routes": top_routes},
            "table": top_routes,
            "insights": [f"{total} persoonlijke ritten, {summary['pct_on_time']}% op tijd.", f"Totaal verloren door vertraging: {total_delay} minuten."] if total else ["Geen persoonlijke ritten gevonden voor deze periode."],
            "export_hint": "/api/export/csv",
        }
        warnings = [] if total else ["Geen persoonlijke ritten gevonden voor deze periode."]
        return _finalize(payload, warnings=warnings, notes=["Persoonlijk rapport gebruikt uitsluitend persoonlijke ritten uit de trip store."])

    raise HTTPException(422, "Onbekend rapport_type: kies persoonlijk|station|route|netwerk|vertraging|materieel")



def get_report_data_quality_audit(from_date: Optional[str] = None, to_date: Optional[str] = None) -> dict:
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    if from_date and to_date:
        _validate_report_dates(from_date, to_date)
    return stats_queries.get_report_data_quality_audit_rows(from_date, to_date)

def get_composition_stats_overview(days: int = 30) -> dict:
    """Delegeer naar traindb voor samenstelling-statistieken."""
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")
    return traindb.get_composition_stats(days=days)
