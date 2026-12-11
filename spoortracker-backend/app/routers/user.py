from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from ..api_response import envelope
from pydantic import BaseModel, Field

from ..auth import get_current_user, get_current_user_optional
from ..deps import traindb
from ..provenance import build_provenance
from ..services.user_trip_mutations import update_user_trip as update_user_trip_mutation

router = APIRouter()


class UserTripIn(BaseModel):
    origin_id: Optional[str] = None
    origin_name: Optional[str] = None
    destination_id: Optional[str] = None
    destination_name: Optional[str] = None
    trip_date: Optional[str] = None
    planned_departure: Optional[str] = None
    planned_arrival: Optional[str] = None
    actual_departure: Optional[str] = None
    actual_arrival: Optional[str] = None
    vehicle_id: Optional[str] = None
    train_number: Optional[str] = None
    train_type: Optional[str] = None
    platform_origin: Optional[str] = None
    platform_destination: Optional[str] = None
    delay_minutes: int = 0
    status: str = 'planned'
    notes: Optional[str] = None
    source: str = 'manual'
    segments: Optional[list[dict[str, Any]]] = None
    planner_score: Optional[dict[str, Any]] = None
    score: Optional[dict[str, Any]] = None
    planner_context: Optional[dict[str, Any]] = None

    # Backwards-compatible aliases accepted by older clients and tests.
    origin: Optional[str] = None
    destination: Optional[str] = None
    departure_time: Optional[str] = None
    arrival_time: Optional[str] = None
    note: Optional[str] = None


class FavoriteIn(BaseModel):
    type: str = Field(..., min_length=2)
    value: str = Field(..., min_length=1)
    label: Optional[str] = None
    meta: dict = Field(default_factory=dict)


class SearchHistoryIn(BaseModel):
    query: Optional[str] = None
    origin: Optional[str] = None
    destination: Optional[str] = None
    meta: dict = Field(default_factory=dict)


@router.get('/api/user/trips')
def api_user_trips(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: dict | None = Depends(get_current_user_optional),
):
    if not user:
        return envelope([], entity='user_trip', filters={'limit': limit, 'offset': offset, 'guest': True}, count=0, source='guest', contract='user_trips')
    from ..services.personal_service import list_user_trips
    result = list_user_trips(user_id=str(user['id']), limit=limit, offset=offset)
    items = result.get('data', result) if isinstance(result, dict) else result
    total = result.get('meta', {}).get('count', len(items)) if isinstance(result, dict) else len(items)
    service_meta = result.get('meta', {}) if isinstance(result, dict) else {}
    provenance = build_provenance(
        source='personal_db',
        count=total,
        data_status='empty' if total == 0 else 'recent',
        contract='user_trips',
        quality='partial' if service_meta.get('partial_count') or service_meta.get('minimal_count') else None,
        notes=['Personal user trips with completeness counts and frontend-safe domain fields.'],
    )
    response = envelope(items, entity='user_trip', filters={'limit': limit, 'offset': offset}, count=total, source='db', provenance=provenance, contract='user_trips')
    response['meta'].update({k: v for k, v in service_meta.items() if k not in {'count', 'limit', 'offset'}})
    return response


@router.post('/api/user/trips')
def api_user_trips_add(payload: UserTripIn, user: dict = Depends(get_current_user)):
    item = traindb.save_user_trip(user_id=user['id'], trip=payload.model_dump(exclude_none=True))
    return envelope(item, entity='user_trip', source='db', contract='user_trip_detail')


@router.get('/api/user/trips/{trip_id}')
def api_user_trip_detail(trip_id: int, user: dict = Depends(get_current_user)):
    item = traindb.get_user_trip(user_id=user['id'], trip_id=trip_id)
    if not item:
        raise HTTPException(status_code=404, detail='Rit niet gevonden')
    return envelope(item, entity='user_trip', source='db', contract='user_trip_detail')


@router.get('/api/user/favorites')
def api_user_favorites(
    type: Optional[str] = Query(default=None),
    user: dict | None = Depends(get_current_user_optional),
):
    if not user:
        return envelope([], entity='favorite', filters={'type': type, 'guest': True}, count=0, source='guest', contract='user_favorites')
    items = traindb.get_user_favorites(user_id=user['id'], favorite_type=type, limit=500)
    return envelope(items, entity='favorite', filters={'type': type}, source='db', contract='user_favorites')


@router.post('/api/user/favorites')
def api_user_favorites_add(payload: FavoriteIn, user: dict = Depends(get_current_user)):
    item = traindb.save_user_favorite(
        user_id=user['id'],
        favorite_type=payload.type,
        favorite_value=payload.value,
        label=payload.label,
        payload=payload.meta,
    )
    return envelope(item, entity='favorite', source='db')


@router.delete('/api/user/favorites')
def api_user_favorites_delete(
    type: str = Query(..., min_length=2),
    value: str = Query(..., min_length=1),
    user: dict = Depends(get_current_user),
):
    deleted = traindb.delete_user_favorite(user_id=user['id'], favorite_type=type, favorite_value=value)
    if not deleted:
        raise HTTPException(status_code=404, detail='Favoriet niet gevonden')
    return envelope({'deleted': True}, entity='favorite', filters={'type': type, 'value': value}, source='db')


@router.get('/api/user/notifications')
async def api_user_notifications(user: dict | None = Depends(get_current_user_optional)):
    """Live vertragingen op favoriete trajecten/treinen (belletje in de app)."""
    if not user:
        return envelope({'items': [], 'count': 0, 'watching': {'routes': 0, 'trains': 0}}, entity='notifications',
                        filters={'guest': True}, source='guest', contract='user_notifications')
    from ..irail import fetch_liveboard_raw
    from ..integrations.irail_client import fetch_vehicle_payload
    from ..services.notifications_service import build_notifications
    from ..services.personal_service import list_user_favorites

    data = await build_notifications(
        str(user['id']),
        traindb=traindb,
        list_favorites=lambda uid: list_user_favorites(uid, limit=100),
        fetch_liveboard_raw=fetch_liveboard_raw,
        fetch_vehicle_payload=fetch_vehicle_payload,
    )
    return envelope(data, entity='notifications', source='live', contract='user_notifications')


@router.get('/api/user/history')
def api_user_history(
    limit: int = Query(20, ge=1, le=100),
    user: dict = Depends(get_current_user),
):
    items = traindb.get_user_search_history(user_id=user['id'], limit=limit)
    return envelope(items, entity='search_history', filters={'limit': limit}, source='db')


@router.post('/api/user/history')
def api_user_history_add(payload: SearchHistoryIn, user: dict = Depends(get_current_user)):
    item = traindb.save_user_search_history(
        user_id=user['id'],
        query=payload.query or '',
        origin=payload.origin,
        destination=payload.destination,
        payload=payload.meta,
    )
    return envelope(item, entity='search_history', source='db')


@router.get('/api/user/insights')
def api_user_insights(user: dict | None = Depends(get_current_user_optional)):
    if not user:
        return envelope({'total_trips': 0, 'pct_on_time': None, 'avg_delay_min': None, 'guest': True}, entity='user_insights', source='guest')
    return envelope(traindb.get_user_insights(user_id=user['id']), entity='user_insights', source='db')


@router.get('/api/user/personal-dashboard')
def api_user_personal_dashboard(user: dict | None = Depends(get_current_user_optional)):
    if not user:
        return envelope({
            'insights': {'total_trips': 0, 'guest': True},
            'recent_trips': [],
            'favorites': [],
            'recent_searches': [],
            'guest': True,
        }, entity='personal_dashboard', includes=['insights', 'recent_trips', 'favorites', 'recent_searches'], source='guest')
    trips = traindb.get_user_trips(user_id=user['id'], limit=10, offset=0)
    favorites = traindb.get_user_favorites(user_id=user['id'], limit=20)
    history = traindb.get_user_search_history(user_id=user['id'], limit=10)
    insights = traindb.get_user_insights(user_id=user['id'])
    return envelope({
        'insights': insights,
        'recent_trips': trips,
        'favorites': favorites,
        'recent_searches': history,
    }, entity='personal_dashboard', includes=['insights', 'recent_trips', 'favorites', 'recent_searches'], source='db')


@router.delete('/api/user/trips/{trip_id}')
def api_user_trip_delete(trip_id: int, user: dict = Depends(get_current_user)):
    deleted = traindb.delete_user_trip(user_id=user['id'], trip_id=trip_id)
    if not deleted:
        raise HTTPException(status_code=404, detail='Rit niet gevonden')
    return envelope({'deleted': True}, entity='user_trip', source='db')


@router.patch('/api/user/trips/{trip_id}')
def api_user_trip_update(trip_id: int, payload: dict, user: dict = Depends(get_current_user)):
    updated = update_user_trip_mutation(user_id=user['id'], trip_id=trip_id, updates=payload)
    if not updated:
        raise HTTPException(status_code=404, detail='Rit niet gevonden of geen wijzigingen')
    return envelope(updated, entity='user_trip', source='db')
