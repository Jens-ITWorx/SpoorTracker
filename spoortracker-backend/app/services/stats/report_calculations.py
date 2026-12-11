from __future__ import annotations

"""Higher-level report calculations for analytics payloads.

The report endpoints already expose charts and KPI rows.  This module adds a
stable insight layer on top: delay buckets, trend summaries, top/best routes,
coverage scores and user-friendly recommendations.  The helpers are deliberately
pure and defensive so report endpoints can use them without making database
queries harder to reason about.
"""

from collections import Counter, defaultdict
from statistics import mean
from typing import Any, Iterable


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value in (None, ""):
            return default
        if isinstance(value, str) and value.endswith("%"):
            return float(value[:-1].strip() or default)
        return float(value)
    except Exception:
        return default


def _int(value: Any, default: int = 0) -> int:
    return int(round(_num(value, default)))


def _first_present(*values: Any, default: Any = 0) -> Any:
    for value in values:
        if value is not None and value != "":
            return value
    return default


def _cancelled_count(row: dict[str, Any]) -> int:
    return _int(_first_present(row.get("cancelled"), row.get("canceled"), row.get("cancelled_trips"), row.get("canceled_count")))


def _recomputed_pct_on_time(*, trips: int, delayed: int, cancelled: int) -> float:
    operational = max(0, trips - cancelled)
    if not operational:
        return 0
    on_time = max(0, operational - delayed)
    return round(100.0 * on_time / operational, 1)


def build_delay_buckets_from_summary(summary: dict[str, Any] | None) -> dict[str, Any]:
    summary = summary or {}
    total = _int(_first_present(summary.get("total"), summary.get("total_trips")))
    on_time = _int(_first_present(summary.get("on_time"), summary.get("on_time_trips")))
    delayed = _int(_first_present(summary.get("delayed"), summary.get("delayed_trips")))
    cancelled = _int(_first_present(summary.get("cancelled"), summary.get("canceled"), summary.get("canceled_count")))
    unknown = max(0, total - on_time - delayed - cancelled)
    # Aggregates do not always contain delay-distribution buckets.  Keep the
    # split explicit so the frontend knows which part is measured and which is
    # an estimate.
    minor = _int(_first_present(summary.get("minor_delay"), summary.get("light_delay")))
    moderate = _int(summary.get("moderate_delay"))
    major = _int(_first_present(summary.get("major_delay"), summary.get("heavy_delay")))
    estimated = False
    if delayed and not any((minor, moderate, major)):
        # Conservative fallback: do not invent precision, but still provide a
        # useful high-level chart.  Put delayed trips in unknown_delay.
        estimated = True
    return {
        "on_time": on_time,
        "minor": minor,
        "moderate": moderate,
        "major": major,
        "unknown_delay": delayed if estimated else max(0, delayed - minor - moderate - major),
        "cancelled": cancelled,
        "unknown": unknown,
        "total": total,
        "estimated_distribution": estimated,
        "labels": {
            "on_time": "Op tijd",
            "minor": "1-5 min",
            "moderate": "5-15 min",
            "major": "15+ min",
            "unknown_delay": "Vertraagd (onverdeeld)",
            "cancelled": "Geannuleerd",
            "unknown": "Onbekend",
        },
    }


def route_rankings(routes: Iterable[dict[str, Any]], *, top_n: int = 5) -> dict[str, list[dict[str, Any]]]:
    normalized: list[dict[str, Any]] = []
    for row in routes or []:
        item = dict(row)
        trips = _int(_first_present(item.get("trips"), item.get("total"), item.get("total_trips")))
        avg_delay = _num(_first_present(item.get("avg_delay_min"), item.get("avg_delay")))
        pct_on_time = item.get("pct_on_time")
        if pct_on_time is None:
            delayed = _int(_first_present(item.get("delayed"), item.get("delayed_trips")))
            pct_on_time = _recomputed_pct_on_time(
                trips=trips,
                delayed=delayed,
                cancelled=_cancelled_count(item),
            )
        item["trips"] = trips
        item["avg_delay_min"] = round(avg_delay, 1)
        item["pct_on_time"] = _num(pct_on_time)
        item["impact_score"] = round(avg_delay * max(trips, 1), 1)
        normalized.append(item)
    problem = sorted(
        [r for r in normalized if r.get("trips", 0) > 0],
        key=lambda r: (r.get("impact_score", 0), r.get("avg_delay_min", 0), r.get("trips", 0)),
        reverse=True,
    )[:top_n]
    stable = sorted(
        [r for r in normalized if r.get("trips", 0) >= 3],
        key=lambda r: (-r.get("pct_on_time", 0), r.get("avg_delay_min", 0), -r.get("trips", 0)),
    )[:top_n]
    return {"problem_routes": problem, "stable_routes": stable}


def train_type_rankings(rows: Iterable[dict[str, Any]], *, top_n: int = 8) -> dict[str, Any]:
    types: list[dict[str, Any]] = []
    for row in rows or []:
        item = dict(row)
        trips = _int(_first_present(item.get("total_trips"), item.get("trips"), item.get("total")))
        delayed = _int(_first_present(item.get("delayed_trips"), item.get("delayed")))
        avg_delay = _num(_first_present(item.get("avg_delay_min"), item.get("avg_delay")))
        pct_on_time = item.get("pct_on_time")
        if pct_on_time is None:
            pct_on_time = _recomputed_pct_on_time(
                trips=trips,
                delayed=delayed,
                cancelled=_cancelled_count(item),
            )
        item["train_type"] = item.get("train_type") or item.get("tt") or item.get("type") or "Onbekend"
        item["trips"] = trips
        item["delayed"] = delayed
        item["pct_on_time"] = _num(pct_on_time)
        item["avg_delay_min"] = round(avg_delay, 1)
        item["impact_score"] = round(avg_delay * max(trips, 1), 1)
        types.append(item)
    return {
        "types": sorted(types, key=lambda r: r.get("trips", 0), reverse=True)[:top_n],
        "best_types": sorted([t for t in types if t.get("trips", 0) >= 3], key=lambda r: (-r.get("pct_on_time", 0), r.get("avg_delay_min", 0)))[:top_n],
        "worst_types": sorted([t for t in types if t.get("trips", 0) >= 3], key=lambda r: (r.get("impact_score", 0), r.get("avg_delay_min", 0)), reverse=True)[:top_n],
    }


def trend_summary(series: Iterable[dict[str, Any]], *, value_keys: tuple[str, ...] = ("avg_delay_min", "value", "pct_on_time")) -> dict[str, Any]:
    values: list[float] = []
    for row in series or []:
        for key in value_keys:
            if key in row and row.get(key) not in (None, ""):
                values.append(_num(row.get(key)))
                break
    if not values:
        return {"points": 0, "direction": "unknown", "delta": 0, "average": 0, "latest": None}
    delta = round(values[-1] - values[0], 2) if len(values) >= 2 else 0
    if abs(delta) < 0.5:
        direction = "stable"
    elif delta > 0:
        direction = "up"
    else:
        direction = "down"
    return {
        "points": len(values),
        "direction": direction,
        "delta": delta,
        "average": round(mean(values), 2),
        "latest": values[-1],
    }


def coverage_score(*, records: int, chart_coverage: dict[str, Any] | None = None, required_fields: dict[str, int] | None = None) -> dict[str, Any]:
    chart_coverage = chart_coverage or {}
    chart_count = _int(chart_coverage.get("chart_count"))
    populated = _int(chart_coverage.get("populated_charts"))
    chart_ratio = (populated / chart_count) if chart_count else (1 if records else 0)
    field_ratio = 1.0
    missing_fields: list[str] = []
    if required_fields:
        total = len(required_fields)
        ok = 0
        for key, value in required_fields.items():
            if _int(value) > 0:
                ok += 1
            else:
                missing_fields.append(key)
        field_ratio = ok / total if total else 1.0
    record_ratio = 1.0 if records >= 100 else (records / 100.0 if records > 0 else 0.0)
    score = round((record_ratio * 0.45 + chart_ratio * 0.35 + field_ratio * 0.20) * 100)
    if score >= 80:
        label = "sterk"
    elif score >= 45:
        label = "bruikbaar"
    elif score > 0:
        label = "beperkt"
    else:
        label = "geen data"
    return {
        "score": score,
        "label": label,
        "records": records,
        "chart_ratio": round(chart_ratio, 2),
        "field_ratio": round(field_ratio, 2),
        "missing_fields": missing_fields,
    }


def recommendations_for_report(report_type: str, payload: dict[str, Any], calculations: dict[str, Any]) -> list[dict[str, str]]:
    summary = payload.get("summary") or {}
    total = _int(_first_present(summary.get("total"), summary.get("total_trips")))
    pct_on_time = _num(summary.get("pct_on_time"))
    avg_delay = _num(_first_present(summary.get("avg_arrival_delay_min"), summary.get("avg_delay_min")))
    recs: list[dict[str, str]] = []
    if total <= 0:
        return [{"severity": "info", "title": "Nog geen analyseerbare data", "message": "Deze selectie bevat nog geen ritten om betrouwbare conclusies te trekken."}]
    if pct_on_time and pct_on_time < 60:
        recs.append({"severity": "warning", "title": "Lage stiptheid", "message": f"Slechts {round(pct_on_time)}% van de ritten reed op tijd in deze selectie."})
    if avg_delay >= 10:
        recs.append({"severity": "warning", "title": "Hoge gemiddelde vertraging", "message": f"De gemiddelde vertraging ligt rond +{round(avg_delay, 1)} minuten."})
    problem_routes = (calculations.get("route_rankings") or {}).get("problem_routes") or []
    if problem_routes:
        route = problem_routes[0]
        recs.append({"severity": "info", "title": "Belangrijkste probleemroute", "message": f"{route.get('route') or route.get('origin', '?')} heeft de hoogste gecombineerde vertragingimpact."})
    if not recs:
        recs.append({"severity": "ok", "title": "Geen duidelijke alarmsignalen", "message": "Deze selectie bevat geen uitgesproken probleemindicatoren."})
    return recs


def enrich_calculations(payload: dict[str, Any], *, report_type: str, top_n: int = 5) -> dict[str, Any]:
    payload = dict(payload or {})
    charts = payload.get("charts") if isinstance(payload.get("charts"), dict) else {}
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    routes = charts.get("routes") or charts.get("top_delays") or []
    by_type = charts.get("by_type") or payload.get("table") or []
    trend = charts.get("trend") or charts.get("daily") or charts.get("monthly") or []
    chart_delay_buckets = charts.get("delay_buckets") or []
    if isinstance(chart_delay_buckets, list):
        measured = {str(item.get("label", "")).strip().lower(): _int(item.get("value")) for item in chart_delay_buckets if isinstance(item, dict)}
        summary = {
            **summary,
            "on_time": measured.get("op tijd", summary.get("on_time")),
            "minor_delay": measured.get("1-4 min", summary.get("minor_delay")),
            "moderate_delay": measured.get("5-14 min", summary.get("moderate_delay")),
            "major_delay": measured.get("15+ min", summary.get("major_delay")),
            "cancelled": measured.get("geannuleerd", summary.get("cancelled")),
        }
        measured_delayed = sum(_int(summary.get(key)) for key in ("minor_delay", "moderate_delay", "major_delay"))
        if measured_delayed:
            summary["delayed"] = measured_delayed
    calculations = dict(payload.get("calculations") or {})
    calculations.setdefault("delay_buckets", build_delay_buckets_from_summary(summary))
    if routes:
        calculations.setdefault("route_rankings", route_rankings(routes, top_n=top_n))
    if by_type:
        calculations.setdefault("train_type_rankings", train_type_rankings(by_type, top_n=top_n))
    if trend:
        calculations.setdefault("trend", trend_summary(trend))
    payload["calculations"] = calculations
    payload["recommendations"] = recommendations_for_report(report_type, payload, calculations)
    return payload
