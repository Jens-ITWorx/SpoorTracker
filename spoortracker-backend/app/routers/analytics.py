from fastapi import APIRouter, Query
from ..deps import traindb

router = APIRouter()


@router.get('/api/analytics/overview')
def analytics_overview(days: int = Query(7, ge=1, le=90)):
    return traindb.analytics_overview(days=days)


@router.get('/api/analytics/stations')
def analytics_stations(
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(25, ge=1, le=200),
    min_trips: int = Query(1, ge=1, le=1000),
    sort_by: str = Query('traffic'),
):
    return {
        'days': days,
        'limit': limit,
        'sort_by': sort_by,
        'rows': traindb.analytics_station_rankings(days=days, limit=limit, min_trips=min_trips, sort_by=sort_by),
    }


@router.get('/api/analytics/routes')
def analytics_routes(
    month: str | None = Query(None, pattern=r'^\d{4}-\d{2}$'),
    limit: int = Query(25, ge=1, le=200),
    min_trips: int = Query(3, ge=1, le=1000),
    sort_by: str = Query('traffic'),
):
    return {
        'month': month,
        'limit': limit,
        'sort_by': sort_by,
        'rows': traindb.analytics_route_rankings(month=month, limit=limit, min_trips=min_trips, sort_by=sort_by),
    }


@router.get('/api/analytics/services')
def analytics_services(
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(25, ge=1, le=200),
    min_runs: int = Query(2, ge=1, le=500),
    sort_by: str = Query('worst'),
):
    return {
        'days': days,
        'limit': limit,
        'sort_by': sort_by,
        'rows': traindb.analytics_service_rankings(days=days, limit=limit, min_runs=min_runs, sort_by=sort_by),
    }


@router.get('/api/analytics/heatmap')
def analytics_heatmap(
    from_date: str | None = None,
    to_date: str | None = None,
    station_name: str | None = None,
    vehicle_id: str | None = None,
):
    rows = traindb.get_map_data(from_date=from_date, to_date=to_date, station_name=station_name, vehicle_id=vehicle_id)
    return {'count': len(rows), 'rows': rows}
