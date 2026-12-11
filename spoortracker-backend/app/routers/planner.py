"""SpoorTrack — Planner router."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from ..presenters import planner_presenter
from ..services import planner_service

router = APIRouter()


@router.get("/api/route-prediction")
def get_route_prediction_endpoint(from_station: str, to_station: str, dt: Optional[str] = None):
    result = planner_service.get_route_prediction_payload(from_station, to_station, dt)
    return planner_presenter.format_route_prediction(result)


@router.get("/api/planner/guide")
async def get_planner_guide(
    from_station: Optional[str] = None,
    to_station: Optional[str] = None,
    from_: Optional[str] = Query(None, alias="from"),
    to_: Optional[str] = Query(None, alias="to"),
    time: Optional[str] = None,
    date: Optional[str] = None,
    conn_idx: int = 0,
):
    from_station = from_station or from_
    to_station = to_station or to_
    if not from_station or not to_station:
        raise HTTPException(422, "from en to zijn verplicht")
    result = await planner_service.get_planner_guide_payload(
        from_station=from_station,
        to_station=to_station,
        time=time,
        date=date,
        conn_idx=conn_idx,
    )
    return planner_presenter.format_planner_guide(result)


@router.get("/api/connections")
async def get_connections(
    from_station: Optional[str] = None,
    to_station: Optional[str] = None,
    from_: Optional[str] = Query(None, alias="from"),
    to_: Optional[str] = Query(None, alias="to"),
    time: Optional[str] = None,
    date_str: Optional[str] = None,
    date: Optional[str] = None,
    sort_by: str = "reliable",
    travel_mode: str = "depart",
    max_transfers: Optional[int] = None,
    only_direct: bool = False,
):
    from_station = from_station or from_
    to_station = to_station or to_
    if not from_station or not to_station:
        raise HTTPException(422, "from en to zijn verplicht")
    result = await planner_service.get_connections_payload(
        from_station=from_station,
        to_station=to_station,
        time=time,
        date_str=date_str,
        date=date,
        sort_by=sort_by,
        travel_mode=travel_mode,
        max_transfers=max_transfers,
        only_direct=only_direct,
    )
    return planner_presenter.format_connections(result)


@router.get("/api/planner/advanced")
async def get_planner_advanced(
    from_station: Optional[str] = None,
    to_station:   Optional[str] = None,
    from_:        Optional[str] = Query(None, alias="from"),
    to_:          Optional[str] = Query(None, alias="to"),
    time:         Optional[str] = None,
    date:         Optional[str] = None,
    sort_by:      str = "reliable",
    travel_mode:  str = "depart",
    max_transfers: Optional[int] = None,
    only_direct: bool = False,
):
    """Uitgebreide verbindingenzoeker met betrouwbaarheids-enrichment."""
    from_s = from_station or from_
    to_s   = to_station   or to_
    if not from_s or not to_s:
        raise HTTPException(422, "from_station en to_station zijn verplicht")
    result = await planner_service.get_connections_payload(
        from_station=from_s, to_station=to_s,
        time=time, date_str=date, sort_by=sort_by, travel_mode=travel_mode, max_transfers=max_transfers, only_direct=only_direct,
    )
    return planner_presenter.format_connections(result)
