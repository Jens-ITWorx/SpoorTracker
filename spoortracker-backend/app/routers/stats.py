"""SpoorTrack — Stats router."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response

from ..auth import get_optional_user, require_admin, require_auth
from ..deps import get_client_id
from ..presenters import stats_presenter
from ..services import stats_service, trips_service, user_report_service
from ..services.external_service import analyze_prompt, get_disturbance_payload
from ..services.stats.report_engine import build_legacy_report_meta
from ..services.stats.report_pdf import build_report_pdf

log = logging.getLogger("spoortrack")
router = APIRouter()


def _has_query_value(value: Optional[str]) -> bool:
    return bool(str(value or "").strip())


@router.get("/api/network-stats")
def get_network_stats(days: int = 30):
    return stats_presenter.present_network_stats(stats_service.get_network_stats(days))


@router.get("/api/network-stats/delay-heatmap")
def get_delay_heatmap(days: int = 30):
    """Per station: genereert of absorbeert het netto vertraging?"""
    return stats_service.get_network_delay_heatmap(days=min(days, 365))


@router.get("/api/daily-aggregates")
def get_daily_aggregates_endpoint(
    from_date: str,
    to_date: str,
    station: Optional[str] = None,
    train_type: Optional[str] = None,
):
    return stats_presenter.present_daily_aggregates(
        stats_service.get_daily_aggregates(from_date, to_date, station, train_type)
    )


@router.post("/api/daily-aggregates/rebuild", dependencies=[Depends(require_admin)])
def rebuild_daily_aggregates(
    days: int = 7,
    background_tasks: BackgroundTasks = None,
):
    return stats_presenter.present_rebuild_daily_aggregates(
        stats_service.rebuild_daily_aggregates(days, background_tasks)
    )


@router.get("/api/reliability")
def get_reliability(
    kind: str = "station",
    name: str = "",
    from_station: str = "",
    to_station: str = "",
    days: int = 60,
):
    return stats_presenter.present_reliability(
        stats_service.get_reliability(kind, name, from_station, to_station, days)
    )


@router.get("/api/route-insights")
def get_route_insights_endpoint(
    from_station: str,
    to_station: str,
    dt: Optional[str] = None,
    days: int = 90,
):
    return stats_presenter.present_route_insights(
        stats_service.get_route_insights(from_station, to_station, dt, days)
    )


@router.get("/api/dashboard", dependencies=[Depends(require_auth)])
def get_personal_dashboard(request: Request, client_id: str = Depends(get_client_id)):
    return stats_presenter.present_dashboard(stats_service.get_personal_dashboard(request, client_id))


@router.get("/api/stats/daily")
def get_daily_stats(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    train_type: Optional[str] = None,
):
    return stats_presenter.present_daily_stats(
        stats_service.get_daily_stats(from_date, to_date, train_type)
    )


@router.get("/api/stats/routes")
def get_route_stats(month: Optional[str] = None, top_n: int = 20):
    return stats_presenter.present_route_stats(stats_service.get_route_stats(month, top_n))


@router.get("/api/stats/platform-changes")
def get_platform_changes(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    station: Optional[str] = None,
):
    return stats_presenter.present_platform_changes(
        stats_service.get_platform_changes(from_date, to_date, station)
    )


@router.get("/api/stats/alerts")
def get_service_alerts(from_date: Optional[str] = None, limit: int = 50):
    return stats_presenter.present_service_alerts(
        stats_service.get_service_alerts(from_date, limit)
    )


@router.get("/api/stats/occupancy")
def get_occupancy_stats(
    from_date: Optional[str] = None,
    station: Optional[str] = None,
):
    return stats_presenter.present_occupancy(
        stats_service.get_occupancy_stats(from_date, station)
    )


@router.get("/api/analytics")
def get_analytics(
    view: str = "delay_by_hour",
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    train_type: Optional[str] = None,
    station: Optional[str] = None,
    origin: Optional[str] = None,
    destination: Optional[str] = None,
    days: int = 30,
):
    if _has_query_value(origin) or _has_query_value(destination):
        raise HTTPException(
            422,
            "origin en destination worden niet ondersteund door /api/analytics; gebruik /api/reports/route voor routefilters",
        )
    return stats_presenter.present_analytics(
        stats_service.get_analytics(view, from_date, to_date, train_type, station, days)
    )


@router.post("/api/admin/compute-stats", dependencies=[Depends(require_admin)])
def trigger_compute_stats(date: Optional[str] = None):
    return stats_presenter.present_compute_stats(stats_service.trigger_compute_stats(date))


@router.get("/api/couplings")
def get_couplings(
    station: Optional[str] = None,
    train_id: Optional[str] = None,
    days: int = 30,
):
    if _has_query_value(station) or _has_query_value(train_id):
        raise HTTPException(
            422,
            "station en train_id worden nog niet ondersteund door /api/couplings; laat deze filters weg",
        )
    return stats_presenter.present_couplings(stats_service.get_couplings(days))


@router.get("/api/disturbances")
async def get_disturbances(live: bool = True):
    return stats_presenter.present_disturbances(await get_disturbance_payload(live))


@router.get("/api/reports/data-quality", dependencies=[Depends(require_admin)])
def get_report_data_quality(from_date: Optional[str] = None, to_date: Optional[str] = None):
    """Admin-only report data-integrity diagnostics."""
    return stats_service.get_report_data_quality_audit(from_date, to_date)


@router.get("/api/reports/capabilities", dependencies=[Depends(get_optional_user)])
def get_report_capabilities():
    """Frontend contract for report filters and export capabilities."""
    common = ["from_date", "to_date", "train_type", "top_n"]
    return {
        "status": "ok",
        "version": "r59-report-rc",
        "export": {
            "pdf": True,
            "json": True,
            "csv": True,
            "print": True,
            "ai_draft": True,
        },
        "filters": {
            "netwerk": common,
            "station": ["station", "from_date", "to_date", "top_n"],
            "route": ["origin", "destination", "from_date", "to_date", "top_n"],
            "persoonlijk": ["from_date", "to_date", "top_n"],
            "vertraging": [*common, "min_delay", "include_international"],
            "materieel": [*common, "include_international"],
        },
        "constraints": {
            "top_n": {"min": 1, "max": 100, "default": 10},
            "days": {"min": 1, "max": 365, "default": 30},
            "include_international": ["yes", "only", "no"],
        },
    }


@router.post("/api/reports/pdf", dependencies=[Depends(require_auth)])
async def export_report_pdf(request: Request):
    """Generate a deterministic backend-side PDF for an authenticated report."""
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(400, "Ongeldige JSON voor PDF-export") from exc
    if not isinstance(body, dict):
        raise HTTPException(400, "PDF-export verwacht een rapportobject")
    import json
    if len(json.dumps(body, ensure_ascii=False, default=str)) > 500_000:
        raise HTTPException(413, "PDF-exportpayload is te groot")
    pdf = build_report_pdf(body)
    filename = str(body.get("filename") or "spoortracker-rapport.pdf").replace('"', "").replace("/", "-").replace("\\", "-")[:120]
    if not filename.lower().endswith(".pdf"):
        filename = f"{filename}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/api/reports/ai-draft", dependencies=[Depends(require_admin)])
async def generate_report_ai_draft(request: Request):
    """Generate a real AI-written report draft from the selected report data."""
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(400, "Ongeldige JSON voor AI-rapport") from exc
    if not isinstance(body, dict):
        raise HTTPException(400, "AI-rapport verwacht een object")
    prompt = str(body.get("prompt") or "").strip()[:2000]
    payload = body.get("report") if isinstance(body.get("report"), dict) else body
    import json
    if len(json.dumps(payload, ensure_ascii=False, default=str)) > 500_000:
        raise HTTPException(413, "AI-rapportpayload is te groot")
    compact = {
        "reportType": payload.get("reportType"),
        "period": {"from": payload.get("fromDate"), "to": payload.get("toDate")},
        "filters": payload.get("filters") or {
            "station": payload.get("station"),
            "origin": payload.get("origin"),
            "destination": payload.get("destination"),
            "trainType": payload.get("trainType"),
            "topN": payload.get("topN"),
        },
        "summary": payload.get("summary"),
        "typed_meta": ((payload.get("typed") or {}).get("meta") if isinstance(payload.get("typed"), dict) else None),
        "kpis": ((payload.get("typed") or {}).get("kpis") if isinstance(payload.get("typed"), dict) else None),
        "insights": ((payload.get("typed") or {}).get("insights") if isinstance(payload.get("typed"), dict) else None),
        "recommendations": ((payload.get("typed") or {}).get("recommendations") if isinstance(payload.get("typed"), dict) else None),
        "tableRows": payload.get("tableRows"),
        "live": payload.get("live"),
    }
    system_prompt = (
        "Je bent de rapportage-assistent van SpoorTracker. Schrijf in helder Nederlands. "
        "Baseer je strikt op de meegegeven data. Maak onzekerheid, fallbackdata en datakwaliteit expliciet. "
        "Geef een professioneel rapportconcept met: korte samenvatting, kerncijfers, risico's, interpretatie, acties en datakwaliteit. "
        "Verzin geen bronnen, cijfers of oorzaken die niet uit de payload blijken."
    )
    report_json = json.dumps(compact, ensure_ascii=False, default=str)[:18000]
    full_prompt = (
        "Gebruikersvraag:\n"
        f"{prompt or 'Maak een professioneel rapportconcept.'}\n\n"
        "Rapportpayload JSON:\n"
        f"{report_json}"
    )
    result = await analyze_prompt(prompt=full_prompt, system_prompt=system_prompt)
    return {
        "status": "ok",
        "source": result.get("source") or "unknown",
        "model": result.get("model"),
        "text": result.get("text") or "",
    }


@router.get("/api/reports/network", dependencies=[Depends(require_auth)])
def get_report_network(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    train_type: Optional[str] = None,
    min_delay: Optional[int] = None,
    include_international: Optional[str] = None,
    days: int = 30,
    top_n: int = 10,
):
    return stats_presenter.present_typed_report(
        stats_service.get_typed_report("netwerk", from_date, to_date, None, None, None, train_type, days, top_n)
    )


@router.get("/api/reports/station", dependencies=[Depends(require_auth)])
def get_report_station(
    station: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    days: int = 30,
    top_n: int = 10,
):
    return stats_presenter.present_typed_report(
        stats_service.get_typed_report("station", from_date, to_date, station, None, None, None, days, top_n)
    )


@router.get("/api/reports/route", dependencies=[Depends(require_auth)])
def get_report_route(
    origin: str,
    destination: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    days: int = 30,
    top_n: int = 10,
):
    return stats_presenter.present_typed_report(
        stats_service.get_typed_report("route", from_date, to_date, None, origin, destination, None, days, top_n)
    )


@router.get("/api/reports/personal", dependencies=[Depends(require_auth)])
def get_report_personal(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    days: int = 30,
    top_n: int = 10,
    user: dict = Depends(require_auth),
):
    return stats_presenter.present_typed_report(
        user_report_service.get_personal_report(
            str(user["id"]), from_date=from_date, to_date=to_date, days=days, top_n=top_n
        )
    )


@router.get("/api/reports/delays", dependencies=[Depends(require_auth)])
def get_report_delays(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    train_type: Optional[str] = None,
    min_delay: Optional[int] = None,
    include_international: Optional[str] = None,
    days: int = 30,
    top_n: int = 10,
):
    return stats_presenter.present_typed_report(
        stats_service.get_typed_report("vertraging", from_date, to_date, None, None, None, train_type, days, top_n, min_delay, include_international)
    )


@router.get("/api/reports/train-types", dependencies=[Depends(require_auth)])
def get_report_train_types(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    train_type: Optional[str] = None,
    include_international: Optional[str] = None,
    days: int = 30,
    top_n: int = 10,
):
    return stats_presenter.present_typed_report(
        stats_service.get_typed_report("materieel", from_date, to_date, None, None, None, train_type, days, top_n, None, include_international)
    )


@router.get("/api/rapport/typed", dependencies=[Depends(require_auth)])
def get_rapport_typed(
    rapport_type: str = "netwerk",
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    station: Optional[str] = None,
    origin: Optional[str] = None,
    destination: Optional[str] = None,
    train_type: Optional[str] = None,
    min_delay: Optional[int] = None,
    include_international: Optional[str] = None,
    days: int = 30,
    top_n: int = 10,
    user: dict = Depends(require_auth),
):
    if str(rapport_type or "").strip().lower() in {"persoonlijk", "personal"}:
        return stats_presenter.present_typed_report(
            user_report_service.get_personal_report(
                str(user["id"]), from_date=from_date, to_date=to_date, days=days, top_n=top_n
            )
        )
    return stats_presenter.present_typed_report(
        stats_service.get_typed_report(
            rapport_type,
            from_date,
            to_date,
            station,
            origin,
            destination,
            train_type,
            days,
            top_n,
            min_delay,
            include_international,
        )
    )


@router.get("/api/rapport")
def get_rapport(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    route: Optional[str] = None,
    train_type: Optional[str] = None,
):
    """Public legacy compatibility report backed only by national TrainDB data.

    Personal reporting is deliberately excluded here. Authenticated users must
    use /api/reports/personal for user-scoped personal data.
    """
    if _has_query_value(route):
        raise HTTPException(
            422,
            "route wordt niet ondersteund door de publieke legacy /api/rapport; gebruik /api/reports/route na aanmelden",
        )
    history = trips_service.get_history(
        from_dt=from_date,
        to_dt=to_date,
        train_type=train_type,
        limit=1,
        offset=0,
    )
    summary = dict(history.get("summary") or {})
    total_trips = int(history.get("total") or summary.get("total") or summary.get("total_trips") or 0)
    payload = {
        "total_trips": total_trips,
        "data_source": "national_db",
        "summary": summary,
        "monthly": [],
        "routes": [],
        "reasons": [],
        "weekdays": [],
        "status_counts": {
            "on_time": int(summary.get("on_time") or summary.get("on_time_trips") or 0),
            "light_delay": 0,
            "heavy_delay": int(summary.get("delayed") or summary.get("delayed_trips") or 0),
        },
        "raw_trips": [],
    }
    payload["meta"] = build_legacy_report_meta(
        {"total_trips": total_trips},
        source="national_db",
        report_type="network",
        from_date=from_date,
        to_date=to_date,
        route=None,
        train_type=train_type,
    )
    return stats_presenter.present_report(payload)


@router.get("/api/stats/composition")
def get_composition_stats_overview(days: int = 30):
    """Statistieken over wagonsamenstellingen in het netwerk."""
    return stats_service.get_composition_stats_overview(days=min(days, 180))
