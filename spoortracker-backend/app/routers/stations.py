"""SpoorTrack — Stations router."""
from typing import Optional

from fastapi import APIRouter, Query

from ..presenters import station_presenter
from ..services import station_service

router = APIRouter()


@router.get("/api/liveboard")
async def get_liveboard(station: str = "Brussel-Centraal"):
    result = await station_service.get_liveboard(station=station)
    return station_presenter.format_liveboard(result)


@router.get("/api/stations")
async def get_national_overview():
    result = await station_service.get_national_overview()
    return station_presenter.format_national_overview(result)




@router.get("/api/stations-list")
async def get_stations_list():
    result = await station_service.get_stations_list()
    return station_presenter.format_stations_list(result)


@router.get("/api/station-info")
async def get_station_info_endpoint(station: str):
    result = await station_service.get_station_info(station=station)
    return station_presenter.format_station_info(result)


@router.get("/api/station-page")
async def get_station_page(station: str, tab: str = "overview", days: int = 60):
    result = await station_service.get_station_page(station=station, tab=tab, days=days)
    return station_presenter.format_station_page(result)


@router.get("/api/station-runtime")
async def get_station_runtime_endpoint(station: str, limit: int = Query(50, ge=1, le=1000)):
    result = station_service.get_station_runtime(station=station, limit=limit)
    return station_presenter.format_station_runtime(result)


@router.get("/api/station-search")
async def get_station_search(q: str):
    result = await station_service.get_station_search(q=q)
    return station_presenter.format_station_search(result)


@router.get("/api/vehicle/{service_id}")
async def get_vehicle(service_id: str, date: Optional[str] = None):
    result = await station_service.get_vehicle(service_id=service_id, date=date)
    return station_presenter.format_vehicle(result)


@router.get("/api/belgium-border")
async def get_belgium_border():
    result = await station_service.get_belgium_border()
    return station_presenter.format_belgium_border(result)


@router.get("/api/all-vehicles")
async def get_all_vehicles(limit: int = Query(500, ge=1, le=1000)):
    result = await station_service.get_all_vehicles(limit=limit)
    return station_presenter.format_map_feed(result)


@router.get("/api/composition/{train_id}")
async def get_composition(train_id: str, date: Optional[str] = None):
    result = await station_service.get_composition(train_id=train_id, date=date)
    return station_presenter.format_composition(result)
