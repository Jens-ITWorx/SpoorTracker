"""SpoorTrack — Trains router."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter

from ..presenters import train_presenter
from ..services import train_service

router = APIRouter()


@router.get("/api/train-insights/{service_id}")
def get_train_insights_endpoint(service_id: str):
    result = train_service.get_train_insights(service_id)
    return train_presenter.present_train_insights(result)


@router.get("/api/train-page/{service_id}")
async def get_train_page(service_id: str, date: Optional[str] = None):
    result = await train_service.get_train_page(service_id, date)
    return train_presenter.present_train_page(result)


@router.get("/api/delay-propagation")
def get_delay_propagation(vehicle_id: str, trip_date: Optional[str] = None, limit: int = 10):
    result = train_service.get_delay_propagation(vehicle_id, trip_date, limit)
    return train_presenter.present_delay_propagation(result)


@router.get("/api/occupancy-stats")
def get_occupancy_stats(days: int = 30):
    result = train_service.get_occupancy_stats(days)
    return train_presenter.present_occupancy_stats(result)


@router.get("/api/platform-intelligence")
def get_platform_intelligence(station: str, days: int = 60):
    result = train_service.get_platform_intelligence(station, days)
    return train_presenter.present_platform_intelligence(result)


@router.get("/api/predict")
def predict_punctuality(
    from_station: str,
    to_station: str,
    weekday: Optional[int] = None,
    hour: Optional[int] = None,
):
    result = train_service.predict_today(from_station, to_station, weekday, hour)
    return train_presenter.present_predict_punctuality(result)


@router.get("/api/explain-route")
def explain_route(
    from_station: str,
    to_station: str,
    reliability_score: Optional[int] = None,
):
    result = train_service.explain_route(
        from_station,
        to_station,
        reliability_score=reliability_score,
    )
    return train_presenter.present_explain_route(result)


@router.get("/api/train-intelligence-deep")
def get_train_intelligence_deep_endpoint(service_id: str, days: int = 60):
    result = train_service.get_train_intelligence_deep(service_id, days)
    return train_presenter.present_train_intelligence_deep(result)


@router.get("/api/composition/{train_id}/history")
def get_composition_history(train_id: str, days: int = 90):
    """
    Historische wagonsamenstellingen voor één trein.
    Toont hoe de samenstelling varieert per dag (seizoensgebonden, werkdag/weekend).
    days: terugkijkvenster (max 365).
    """
    from ..deps import traindb
    data = traindb.get_composition_history(train_id, days=min(days, 365))
    return {"vehicle_id": train_id, "days": days, "history": data, "count": len(data)}


@router.get("/api/composition/{train_id}/detail")
async def get_composition_detail(train_id: str, date: Optional[str] = None):
    """
    Gedetailleerde wagonssamenstelling voor één rit inclusief per-wagon faciliteiten.
    Haalt live van iRail als er geen historische data beschikbaar is.
    date: datum YYYY-MM-DD, standaard vandaag.
    """
    from ..deps import traindb
    from ..config import now_bel
    trip_date = date or now_bel().strftime("%Y-%m-%d")
    # Probeer uit historische cache
    cached = traindb.get_composition_for_trip(train_id, trip_date)
    if cached:
        cached["source"] = "cache"
        return cached
    # Fallback: live van iRail
    from ..services import station_service
    live = await station_service.get_composition(train_id=train_id, date=date)
    live["source"] = "live"
    return live


@router.get("/api/composition-stats")
def get_composition_stats(days: int = 30):
    """
    Netwerk-brede statistieken over wagonsamenstellingen:
    capaciteit per treintype, faciliteiten-dekking, materiaalverdeling.
    days: terugkijkvenster.
    """
    from ..deps import traindb
    return traindb.get_composition_stats(days=min(days, 180))


@router.get("/api/train/{service_id}/route")
async def get_train_route(service_id: str, date: Optional[str] = None):
    result = await train_service.get_train_route(service_id, trip_date=date)
    return train_presenter.present_train_page(result)


@router.get("/api/vehicle-alerts")
def get_vehicle_alerts(
    vehicle_id: Optional[str] = None,
    trip_date: Optional[str] = None,
    days: int = 7,
):
    """
    Historische alerts die meekwamen in /vehicle responses.
    Aanvullend op /api/stats/alerts (die van /disturbances komen).
    """
    from ..deps import traindb
    data = traindb.get_vehicle_alerts_history(
        vehicle_id=vehicle_id, trip_date=trip_date, days=min(days, 90)
    )
    return {"count": len(data), "alerts": data}


@router.get("/api/train/{service_id}")
async def get_train_detail(service_id: str, date: Optional[str] = None):
    """
    Unified trein-detail endpoint — alles in één call.

    Geeft voor een aanklikbare trein:
    - Live status (huidige halte, volgende halte, vertraging, voortgang)
    - Alle haltes met GPS-coördinaten, tijden, per-stop vertraging en bezetting
    - Wagonssamenstelling per wagon met faciliteiten
    - Faciliteiten-samenvatting op trein-niveau
    - Actieve storingen en alerts
    - Historische inzichten (probleemstops, weekdagpatroon, uurpatroon)
    - Reistijden (gepland vs werkelijk)
    - Betrouwbaarheidsscore

    Parameters:
    - service_id: bijv. "IC 1832" of "IC1832" of "BE.NMBS.IC1832"
    - date: datum YYYY-MM-DD (standaard: vandaag)
    """
    result = await train_service.get_train_detail(service_id, trip_date=date)
    return train_presenter.present_train_page(result)


@router.get("/api/train/{service_id}/stops")
def get_train_stops_history(
    service_id: str,
    date: Optional[str] = None,
    days: int = 30,
):
    """
    Historische stop-data voor één trein vanuit de DB.
    Geeft per halte: arr/dep delay, delay_change, dwell_time, platform, bezetting.

    Als `date` opgegeven is: stops van die specifieke rit.
    Anders: geaggregeerde stop-statistieken over de afgelopen `days` dagen
            (gemiddeld, max, % op tijd, delay_change per halte).
    """
    from ..deps import traindb
    from ..config import now_bel

    if not traindb:
        from fastapi import HTTPException
        raise HTTPException(503, "traindb niet beschikbaar")

    if date:
        with traindb._conn() as conn:
            trip = conn.execute(
                "SELECT trip_id FROM trips WHERE vehicle_id LIKE ? AND trip_date = ? LIMIT 1",
                (f"%{service_id.replace(' ','')}%", date)
            ).fetchone()
            if not trip:
                trip = conn.execute(
                    "SELECT trip_id FROM trips WHERE shortname LIKE ? AND trip_date = ? LIMIT 1",
                    (f"%{service_id}%", date)
                ).fetchone()
        if not trip:
            return {"service_id": service_id, "date": date, "stops": [], "source": "db_miss"}
        stops = traindb.get_trip_stops(trip["trip_id"])
        return {
            "service_id": service_id,
            "date":       date,
            "trip_id":    trip["trip_id"],
            "stops":      stops,
            "source":     "db",
        }

    # Aggregated over days
    deep = traindb.get_train_intelligence_deep(service_id, days=min(days, 180))
    return {
        "service_id":  service_id,
        "days":        days,
        "stops":       deep.get("stops", []),
        "sample_size": deep.get("sample_size", 0),
        "source":      "aggregated",
    }
