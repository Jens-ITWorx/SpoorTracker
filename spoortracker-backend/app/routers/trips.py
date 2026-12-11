"""SpoorTrack — Trips router."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from ..auth import require_admin, require_auth
from ..deps import verify_secret
from ..presenters import trips_presenter
from ..services import trips_service

router = APIRouter()


@router.post("/api/backfill", dependencies=[Depends(require_admin)])
async def trigger_backfill(days: int = 3, background_tasks: BackgroundTasks = None):
    return trips_presenter.present_backfill(await trips_service.trigger_backfill(days, background_tasks))


@router.get("/api/history")
def get_history(
    from_dt: Optional[str] = None,
    to_dt: Optional[str] = None,
    station: Optional[str] = None,
    train_id: Optional[str] = None,
    train_type: Optional[str] = None,
    origin: Optional[str] = None,
    destination: Optional[str] = None,
    time_from: Optional[str] = None,
    time_to: Optional[str] = None,
    weekday: Optional[int] = None,
    min_delay: Optional[int] = None,
    max_delay: Optional[int] = None,
    delayed_only: bool = False,
    include_recovered: bool = False,
    recovered_only: bool = False,
    has_composition: Optional[bool] = None,
    min_stop_count: Optional[int] = None,
    sort_by: str = 'date_desc',
    limit: int = 200,
    offset: int = 0,
    section: Literal["full", "rows", "summary"] = "full",
    canceled_only: bool = False,
):
    """Nationale treinhistoriek met uitgebreide filters."""
    return trips_presenter.present_history(trips_service.get_history(
        from_dt, to_dt, station, train_id, train_type, origin, destination,
        time_from, time_to, weekday, min_delay, max_delay, delayed_only,
        include_recovered, sort_by, limit, offset,
        recovered_only=recovered_only,
        has_composition=has_composition,
        min_stop_count=min_stop_count,
        section=section,
        canceled_only=canceled_only,
    ))


@router.get("/api/history/stats")
def get_history_stats():
    return trips_presenter.present_history_stats(trips_service.get_history_stats())


@router.get("/api/history/export")
def export_history_csv(
    from_dt: Optional[str] = None,
    to_dt: Optional[str] = None,
    station: Optional[str] = None,
    train_type: Optional[str] = None,
    origin: Optional[str] = None,
    destination: Optional[str] = None,
    time_from: Optional[str] = None,
    time_to: Optional[str] = None,
    weekday: Optional[int] = None,
    min_delay: Optional[int] = None,
    max_delay: Optional[int] = None,
    train_id: Optional[str] = None,
    delayed_only: bool = False,
    include_recovered: bool = False,
    recovered_only: bool = False,
    canceled_only: bool = False,
):
    return trips_presenter.present_export(trips_service.export_history_csv(
        from_dt=from_dt, to_dt=to_dt, station=station, train_type=train_type,
        origin=origin, destination=destination, time_from=time_from, time_to=time_to,
        weekday=weekday, min_delay=min_delay, max_delay=max_delay,
        train_id=train_id, delayed_only=delayed_only, include_recovered=include_recovered,
        recovered_only=recovered_only, canceled_only=canceled_only,
    ))


@router.get("/api/history/export/xlsx")
def export_history_xlsx(
    from_dt: Optional[str] = None,
    to_dt: Optional[str] = None,
    station: Optional[str] = None,
    train_type: Optional[str] = None,
    origin: Optional[str] = None,
    destination: Optional[str] = None,
    time_from: Optional[str] = None,
    time_to: Optional[str] = None,
    weekday: Optional[int] = None,
    min_delay: Optional[int] = None,
    max_delay: Optional[int] = None,
    train_id: Optional[str] = None,
    delayed_only: bool = False,
    include_recovered: bool = False,
    recovered_only: bool = False,
    canceled_only: bool = False,
):
    return trips_presenter.present_export(trips_service.export_history_xlsx(
        from_dt=from_dt, to_dt=to_dt, station=station, train_type=train_type,
        origin=origin, destination=destination, time_from=time_from, time_to=time_to,
        weekday=weekday, min_delay=min_delay, max_delay=max_delay,
        train_id=train_id, delayed_only=delayed_only, include_recovered=include_recovered,
        recovered_only=recovered_only, canceled_only=canceled_only,
    ))


@router.get("/api/trip-stops/{trip_id}")
def get_trip_stops_endpoint(trip_id: int):
    return trips_presenter.present_trip_stops(trips_service.get_trip_stops(trip_id))


@router.get("/api/history/map")
def get_history_map(from_date: Optional[str] = None, to_date: Optional[str] = None):
    return trips_presenter.present_history_map(trips_service.get_history_map(from_date, to_date))


# Legacy TripStore endpoints are intentionally admin-only. Authenticated users
# must use the canonical user_id-scoped /api/user/trips endpoints instead.
@router.get("/api/trips", dependencies=[Depends(require_admin)])
def get_trips(from_date: Optional[str] = None, to_date: Optional[str] = None):
    return trips_presenter.present_trips(trips_service.get_trips(from_date, to_date))


@router.get("/api/history/routes/db")
def get_db_routes(from_date: Optional[str] = None, to_date: Optional[str] = None):
    return trips_presenter.present_db_routes(trips_service.get_db_routes(from_date, to_date))


@router.get("/api/stats")
def get_stats():
    return trips_presenter.present_stats(trips_service.get_stats())


@router.get("/api/daybook")
def get_daybook(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    train_type: Optional[str] = None,
    granularity: str = "month",
):
    return trips_presenter.present_daybook(trips_service.get_daybook(from_date, to_date, train_type, granularity))


@router.get("/api/history/daybook")
def get_history_daybook(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    granularity: str = "week",
    train_type: Optional[str] = None,
):
    return trips_presenter.present_daybook(trips_service.get_history_daybook(from_date, to_date, granularity, train_type))


@router.get("/api/trips/alerts", dependencies=[Depends(require_admin)])
def get_trip_alerts(limit: int = 50):
    return trips_presenter.present_trip_alerts(trips_service.get_trip_alerts(limit))


@router.get("/api/trips/export/json", dependencies=[Depends(require_admin)])
def export_json(from_date: Optional[str] = None, to_date: Optional[str] = None):
    return trips_presenter.present_export(trips_service.export_json(from_date, to_date))


@router.get("/api/trips/{trip_id}", dependencies=[Depends(require_admin)])
def get_trip(trip_id: str):
    return trips_presenter.present_trip(trips_service.get_trip(trip_id))


@router.post("/api/trips", dependencies=[Depends(require_admin)])
async def add_trip(request: Request):
    try:
        trip = await request.json()
    except Exception:
        raise HTTPException(400, "Ongeldige JSON")
    return trips_presenter.present_add_trip(trips_service.add_trip(trip))


@router.delete("/api/trips/{trip_id}", dependencies=[Depends(verify_secret)])
def delete_trip(trip_id: str):
    return trips_presenter.present_delete_trip(trips_service.delete_trip(trip_id))


@router.post("/api/trips/refresh-delays", dependencies=[Depends(verify_secret)])
async def refresh_delays():
    return trips_presenter.present_refresh_delays(await trips_service.refresh_delays())


@router.get("/api/trips/{trip_id}/alternatives", dependencies=[Depends(require_admin)])
async def get_trip_alternatives(trip_id: str, limit: int = 5):
    return trips_presenter.present_trip_alternatives(await trips_service.get_trip_alternatives(trip_id, limit))


@router.get("/api/export/csv", dependencies=[Depends(require_admin)])
def export_csv(from_date: Optional[str] = None, to_date: Optional[str] = None):
    return trips_presenter.present_export(trips_service.export_csv(from_date, to_date))
