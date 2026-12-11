from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from typing import Optional
from datetime import datetime, timezone

from ..auth import require_admin, get_current_user, get_current_user_optional
from ..deps import traindb
from .admin import get_health_metrics, get_logs, invalidate_cache
from .auth import change_password as auth_change_password
from .stations import get_station_page, get_station_search
from .trains import get_train_page
from ..api_response import envelope
from .planner import get_connections
from .stats import get_analytics as stats_analytics, get_occupancy_stats as stats_occupancy, get_platform_changes as stats_platform_changes

router = APIRouter(tags=["compat"])


@router.get("/api/admin/metrics")
def compat_admin_metrics(admin: dict = Depends(require_admin)):
    return get_health_metrics()


@router.get("/api/admin/logs")
def compat_admin_logs(level: str = "INFO", limit: int = 500, admin: dict = Depends(require_admin)):
    return get_logs(level=level, limit=limit)


@router.post("/api/admin/cache/invalidate")
def compat_admin_cache_invalidate(prefix: str = "", admin: dict = Depends(require_admin)):
    return invalidate_cache(prefix=prefix)


@router.post("/api/auth/password")
async def compat_change_password(request: Request, user: dict = Depends(get_current_user)):
    """Frontend compat: verwacht old_pw/new_pw in plaats van current_password/new_password."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Ongeldige JSON body")
    normalized = {
        "current_password": body.get("current_password") or body.get("old_pw") or body.get("oldPassword") or "",
        "new_password": body.get("new_password") or body.get("new_pw") or body.get("newPassword") or "",
    }

    class _CompatRequest:
        async def json(self):
            return normalized

    return await auth_change_password(_CompatRequest(), user)


@router.get("/api/stations/search")
async def compat_stations_search(q: str):
    return await get_station_search(q=q)


@router.get("/api/stations/page")
async def compat_stations_page(name: str = Query(...), tab: str = "overview", days: int = 60):
    raw = await get_station_page(station=name, tab=tab, days=days)
    normalized = raw
    return envelope(normalized, entity="station_page", includes=["station", "boards", "raw"], filters={"name": name, "tab": tab, "days": days})


@router.get("/api/vehicle/page")
async def compat_vehicle_page(id: str = Query(...), date: Optional[str] = None):
    raw = await get_train_page(service_id=id, date=date)
    normalized = raw
    return envelope(normalized, entity="vehicle_page", includes=["vehicle", "route", "history", "raw"], filters={"id": id, "date": date})


@router.get("/api/planner/search")
async def compat_planner_search(
    from_: str = Query(..., alias="from"),
    to: str = Query(...),
    sort_by: str = "reliable",
    time: Optional[str] = None,
    date: Optional[str] = None,
):
    return await get_connections(from_=from_, to_=to, sort_by=sort_by, time=time, date=date)


@router.get("/api/reports/analytics")
def compat_reports_analytics(
    view: str = "delay_by_hour",
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    train_type: Optional[str] = None,
    station: Optional[str] = None,
    days: int = 30,
    admin_or_user: dict | None = Depends(get_current_user_optional),
):
    return stats_analytics(view=view, from_date=from_date, to_date=to_date, train_type=train_type, station=station, days=days)


@router.get("/api/reports/occupancy")
def compat_reports_occupancy(from_date: Optional[str] = None, station: Optional[str] = None):
    return stats_occupancy(from_date=from_date, station=station)


@router.get("/api/reports/platform-changes")
def compat_reports_platform_changes(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    station: Optional[str] = None,
):
    return stats_platform_changes(from_date=from_date, to_date=to_date, station=station)


@router.get("/api/ai/analyze/{service_id}")
def compat_ai_analyze(service_id: str):
    """Lokale backend-analyse zodat de frontend een bruikbare tekst krijgt zonder externe AI-call."""
    from .trains import get_train_intelligence_deep_endpoint
    insights = get_train_intelligence_deep_endpoint(service_id=service_id)
    summary = insights.get("summary", {}) if isinstance(insights, dict) else {}
    total = int(summary.get("total") or 0)
    pct = int(summary.get("pct_on_time") or 0)
    avg_delay = round(float(summary.get("avg_arrival_delay_min") or 0), 1)
    max_delay = round(float(summary.get("max_peak_delay_min") or 0), 1)
    trend = insights.get("trend", {}) if isinstance(insights, dict) else {}
    common_issue = None
    if isinstance(trend, dict):
        by_weekday = trend.get("by_weekday") or []
        if by_weekday:
            common_issue = max(by_weekday, key=lambda x: x.get("avg_delay_min") or 0)

    lines = []
    if total <= 0:
        lines.append("Nog geen historische gegevens beschikbaar voor deze trein in de backend.")
    else:
        lines.append(f"Historische analyse voor {service_id}: {pct}% op tijd over {total} geregistreerde ritten.")
        lines.append(f"Gemiddelde aankomstvertraging: {avg_delay} minuten. Piekvertraging: {max_delay} minuten.")
        if common_issue and common_issue.get("avg_delay_min", 0) > 0:
            lines.append(
                f"Meeste vertragingen lijken voor te komen op {common_issue.get('weekday_label','bepaalde dagen')} met gemiddeld {common_issue.get('avg_delay_min',0)} minuten vertraging."
            )
        if pct >= 90:
            lines.append("Deze trein oogt historisch stabiel; grote bijkomende vertraging is minder waarschijnlijk.")
        elif pct >= 75:
            lines.append("Deze trein is redelijk stabiel, maar beperkte extra vertraging blijft plausibel bij drukke trajecten.")
        else:
            lines.append("Deze trein is historisch minder stabiel; extra vertraging of propagatie op het traject is aannemelijk.")

    return {
        "service_id": service_id,
        "analysis": " ".join(lines),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "local_backend_intelligence",
        "summary": summary,
        "insights": insights,
    }
