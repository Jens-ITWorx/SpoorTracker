from fastapi import APIRouter, HTTPException, Query

from ..deps import traindb
from ..map_service import MapFeedService
from ..services import station_service

router = APIRouter()


@router.get('/api/map/live')
async def api_map_live(
    limit: int = Query(500, ge=1, le=1000),
    train_type: str | None = Query(None),
    active_only: bool = Query(True),
):
    return await station_service.get_map_live(limit=limit, train_type=train_type, active_only=active_only)


@router.get('/api/map/train/{vehicle_id}')
async def api_map_train(vehicle_id: str):
    row = MapFeedService(traindb).get_train_detail(vehicle_id)
    if not row:
        raise HTTPException(status_code=404, detail='Train not found')
    return row
