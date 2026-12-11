"""Authenticated, user-scoped report generation for personal trips."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import HTTPException

from ..config import EXPORT_MAX_ROWS, now_bel
from ..helpers import compute_reliability_from_summary, _validate_days
from . import personal_service
from .stats.report_calculations import enrich_calculations
from .stats.report_engine import enrich_report_payload


def _validate_dates(from_date: str, to_date: str) -> None:
    try:
        start = datetime.strptime(from_date, "%Y-%m-%d").date()
        end = datetime.strptime(to_date, "%Y-%m-%d").date()
    except Exception as exc:
        raise HTTPException(422, "from_date en to_date moeten YYYY-MM-DD zijn") from exc
    if start > end:
        raise HTTPException(422, "from_date mag niet na to_date liggen")
    if (end - start).days > 3660:
        raise HTTPException(422, "Rapportperiode is te breed; kies maximaal 10 jaar")


def _kpis(summary: dict) -> list[dict]:
    return [
        {"id": "total", "label": "Ritten", "value": summary.get("total", 0), "color": "blue", "format": "number"},
        {"id": "pct_on_time", "label": "Op tijd", "value": f"{summary.get('pct_on_time', 0)}%", "color": "green", "format": "percent"},
        {"id": "avg_delay", "label": "Gem. vertraging", "value": f"+{summary.get('avg_arrival_delay_min', 0)} min", "color": "yellow", "format": "duration"},
        {"id": "max_delay", "label": "Max. vertraging", "value": f"{summary.get('max_peak_delay_min', 0)} min", "color": "red", "format": "duration"},
    ]


def get_personal_report(
    user_id: str,
    *,
    from_date: str | None = None,
    to_date: str | None = None,
    days: int = 30,
    top_n: int = 10,
) -> dict:
    now = now_bel()
    safe_days = _validate_days(days)
    safe_top_n = max(1, min(100, int(top_n or 10)))
    from_d = from_date or (now - timedelta(days=safe_days)).strftime("%Y-%m-%d")
    to_d = to_date or now.strftime("%Y-%m-%d")
    _validate_dates(from_d, to_d)

    result = personal_service.list_user_trips(
        str(user_id),
        limit=EXPORT_MAX_ROWS,
        offset=0,
        from_date=from_d,
        to_date=to_d,
    )
    trips = list(result.get("data") or [])
    total = len(trips)
    operational = [t for t in trips if str(t.get("status") or "").lower() not in {"cancelled", "canceled"}]
    delay_values = [max(0, int(t.get("delay_minutes") or 0)) for t in operational]
    delayed = sum(1 for delay in delay_values if delay > 0)
    on_time = len(operational) - delayed
    total_delay = sum(delay_values)

    summary = {
        "total": total,
        "operational_trips": len(operational),
        "delayed": delayed,
        "on_time": on_time,
        "pct_on_time": round(on_time / len(operational) * 100, 1) if operational else 0,
        "avg_arrival_delay_min": round(total_delay / len(operational), 1) if operational else 0,
        "max_peak_delay_min": max(delay_values, default=0),
        "total_delay_min": total_delay,
        "cancelled": total - len(operational),
    }

    route_counts: dict[str, dict] = {}
    for trip in trips:
        origin = trip.get("origin_name") or "Onbekend"
        destination = trip.get("destination_name") or "Onbekend"
        route = f"{origin} → {destination}"
        item = route_counts.setdefault(route, {"route": route, "trips": 0, "delay_sum": 0})
        item["trips"] += 1
        item["delay_sum"] += max(0, int(trip.get("delay_minutes") or 0))

    top_routes = sorted(route_counts.values(), key=lambda item: (-item["trips"], item["route"]))[:safe_top_n]
    for item in top_routes:
        item["avg_delay_min"] = round(item["delay_sum"] / item["trips"], 1) if item["trips"] else 0

    payload = {
        "rapport_type": "persoonlijk",
        "title": "Persoonlijk Rapport",
        "subtitle": f"{from_d} t/m {to_d} · {total} ritten",
        "from_date": from_d,
        "to_date": to_d,
        "kpis": _kpis(summary),
        "summary": summary,
        "reliability": compute_reliability_from_summary(summary),
        "charts": {"top_routes": top_routes},
        "table": top_routes,
        "insights": [
            f"{total} persoonlijke ritten, {summary['pct_on_time']}% op tijd.",
            f"Totaal verloren door vertraging: {total_delay} minuten.",
        ] if total else ["Geen persoonlijke ritten gevonden voor deze periode."],
        "export_hint": "/api/user/trips/export/csv",
    }
    payload = enrich_calculations(payload, report_type="persoonlijk", top_n=safe_top_n)
    return enrich_report_payload(
        payload,
        report_type="persoonlijk",
        from_date=from_d,
        to_date=to_d,
        filters={"days": safe_days, "top_n": safe_top_n},
        warnings=[] if total else ["Geen persoonlijke ritten gevonden voor deze periode."],
        notes=["Persoonlijk rapport gebruikt uitsluitend user_id-scoped personal_db-data."],
    )
