"""SpoorTrack — Personal router."""
import os, uuid, logging, io, csv, json
from datetime import datetime, timezone, date, timedelta
from typing import Optional
from pathlib import Path

from fastapi import APIRouter, Request, Response, HTTPException, Header, Depends, Query, Cookie, BackgroundTasks
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..config import (DATA_DIR, STATION_BOARD_MAX_PAST_SEC, STATION_BOARD_LEFT_GRACE_SEC,
                     EXPORT_MAX_ROWS, GUIDE_UPDATE_INTERVAL_S, GUIDE_UPDATE_MIN_S,
                     GUIDE_UPDATE_MAX_S, INT_TRAIN_PREFIXES,
                     now_bel, ts_to_bel, ts_to_bel_hhmm, operational_day, board_day, BEL_TZ)
from ..auth import (
    get_optional_user, require_login, require_admin, require_auth,
    get_optional_user as optional_auth,
    SESSION_COOKIE, ROLE_ADMIN, ROLE_USER,
    create_user, get_user_by_id, get_user_by_username, list_users,
    update_user_role, set_user_active, change_password,
    create_session, get_session_user, invalidate_session,
    get_auth_setting, set_auth_setting, UserStore,
    revoke_session, get_session, active_session_count, cleanup_sessions,
    get_current_user, get_current_user_optional, is_admin, is_authenticated,
    get_auth_client_id,
)
from ..deps import (traindb, store, profile_store, get_client_id,
                   verify_secret, verify_ai_secret, sender_allowed,
                   WEBHOOK_SECRET, AI_ANALYSIS_SECRET, ALLOW_INSECURE_NO_AUTH,
                   DEFAULT_CLIENT_ID, ALLOWED_SENDERS)
from ..irail import (fetch_delay, fetch_liveboard, fetch_liveboard_raw,
                    fetch_vehicle_raw, fetch_connections, fetch_composition, fetch_disturbances,
                    fetch_stations_list, fetch_all_vehicles, fetch_arrivals, fetch_station_info,
                    station_to_id, STATION_NAME_MAP)
from ..services.external_service import analyze_prompt, get_vehicle_live as fetch_vehicle_live_service
from ..services import personal_service, trips_service, user_trip_exports
from ..services.planner_service import _build_smart_alerts
from ..presenters import personal_presenter, trips_presenter
from ..poller import get_cached_disturbances
from ..triplogic import (enrich_trip, trip_signature, build_trip_alerts,
                        compute_connection_risk, valid_trip_id, normalize_text,
                        build_trip_segments, segment_risk_label)
from ..parser import parse_nmbs_mail
from ..helpers import (
    _norm_station_name, _time_to_minutes, _row_time_minutes, _row_weekday,
    _apply_history_filters, _compute_history_summary,
    _fmt_db_station_event, _merge_station_trains,
    compute_reliability_score, compute_reliability_from_summary,
    _score_summary, reliability_for_prediction, reliability_badge_dict,
    _validate_limit, _validate_days, _sanitize_search,
    _fmt_departure, _fmt_db_train, _train_type, _ts_to_time, _dedup_alerts,
)

log = logging.getLogger("spoortrack")
router = APIRouter()


@router.get("/api/alerts/smart", dependencies=[Depends(require_auth)])
async def get_smart_alerts_endpoint(client_id: str = Depends(get_client_id)):
    return _build_smart_alerts(client_id)


@router.get("/api/my-line", dependencies=[Depends(require_auth)])
def get_my_line(client_id: str = Depends(get_client_id)):
    return profile_store.get_section(client_id, "my_line", {}) or {}


@router.post("/api/my-line", dependencies=[Depends(require_auth)])
async def save_my_line(request: Request, client_id: str = Depends(get_client_id)):
    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise HTTPException(400, "Configuratie moet een object zijn")
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if len(encoded) > 16 * 1024:
            raise HTTPException(413, "Configuratie is te groot")
        profile_store.set_section(client_id, "my_line", data)
        return personal_presenter.format_my_line({"status": "ok", "client_id": client_id, "config": data})
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "Ongeldige JSON")


@router.get("/api/profile", dependencies=[Depends(require_auth)])
def get_profile(client_id: str = Depends(get_client_id)):
    data = profile_store.load(client_id)
    data["client_id"] = client_id
    return data


@router.get("/api/user/profile", dependencies=[Depends(require_auth)])
def get_user_profile(client_id: str = Depends(get_client_id)):
    data = profile_store.load(client_id)
    data["client_id"] = client_id
    data["storage"] = "sqlite"
    return data


@router.get("/api/user/profile/summary", dependencies=[Depends(require_auth)])
def get_user_profile_summary(client_id: str = Depends(get_client_id)):
    return profile_store.get_sqlite_summary(client_id)


@router.get("/api/favorites")
def get_favorites(client_id: str = Depends(get_client_id)):
    return personal_presenter.format_favorites(personal_service.get_favorites(client_id=client_id))


@router.post("/api/favorites", dependencies=[Depends(verify_secret)])
async def add_favorite(request: Request, client_id: str = Depends(get_client_id)):
    try:
        item = await request.json()
    except Exception:
        raise HTTPException(400, "Ongeldige JSON")
    return personal_presenter.format_favorite_mutation(personal_service.add_favorite(client_id=client_id, item=item))


@router.delete("/api/favorites/{route}", dependencies=[Depends(verify_secret)])
def delete_favorite(route: str, client_id: str = Depends(get_client_id)):
    return personal_presenter.format_favorite_mutation(personal_service.delete_favorite(client_id=client_id, route=route))


@router.get("/api/routines")
def get_routines(client_id: str = Depends(get_client_id)):
    items = profile_store.get_section(client_id, "routines", [])
    return personal_presenter.format_routines({"routines": items, "count": len(items)})


@router.post("/api/routines", dependencies=[Depends(verify_secret)])
async def add_routine(request: Request, client_id: str = Depends(get_client_id)):
    try:
        item = await request.json()
    except Exception:
        raise HTTPException(400, "Ongeldige JSON")
    item.setdefault('id', str(uuid.uuid4()))
    item.setdefault('days', [0,1,2,3,4])
    item.setdefault('enabled', True)
    item.setdefault('created_at', datetime.now(timezone.utc).isoformat())
    routines = profile_store.get_section(client_id, 'routines', [])
    routines = [r for r in routines if r.get('id') != item['id']]
    routines.append(item)
    profile_store.set_section(client_id, 'routines', routines)
    return personal_presenter.format_routine_mutation({"status": "ok", "routine": item, "count": len(routines)})


@router.delete("/api/routines/{routine_id}", dependencies=[Depends(verify_secret)])
def delete_routine(routine_id: str, client_id: str = Depends(get_client_id)):
    routines = profile_store.get_section(client_id, 'routines', [])
    routines = [r for r in routines if r.get('id') != routine_id]
    profile_store.set_section(client_id, 'routines', routines)
    return personal_presenter.format_routine_mutation({"status": "deleted", "count": len(routines)})


@router.patch("/api/routines/{routine_id}", dependencies=[Depends(verify_secret)])
async def toggle_routine(routine_id: str, request: Request, client_id: str = Depends(get_client_id)):
    try:
        patch = await request.json()
    except Exception:
        raise HTTPException(400, "Ongeldige JSON")
    routines = profile_store.get_section(client_id, 'routines', [])
    for r in routines:
        if r.get('id') == routine_id:
            r.update({k: v for k, v in patch.items() if k in ('enabled', 'note', 'departure_time', 'arrival_time', 'days')})
            break
    profile_store.set_section(client_id, 'routines', routines)
    return personal_presenter.format_routine_toggle({"status": "ok"})


@router.post("/api/routines/apply", dependencies=[Depends(verify_secret)])
def apply_routines(days_ahead: int = 7, client_id: str = Depends(get_client_id)):
    routines = profile_store.get_section(client_id, 'routines', [])
    created = []
    today = now_bel().date()
    for offset in range(max(0, days_ahead) + 1):
        target = today + timedelta(days=offset)
        weekday = target.weekday()
        for r in routines:
            if not r.get('enabled', True) or weekday not in (r.get('days') or []):
                continue
            trip = enrich_trip({
                'train_id': r.get('train_id', ''),
                'from_station': r.get('from_station'),
                'to_station': r.get('to_station'),
                'departure_date': target.isoformat(),
                'departure_time': r.get('departure_time'),
                'arrival_time': r.get('arrival_time'),
                'note': r.get('note', ''),
                'source': 'routine',
                'connection_buffer_minutes': r.get('connection_buffer_minutes'),
            })
            if store.find_by_signature(trip['signature']):
                continue
            store.save_trip(trip)
            created.append(trip)
    return personal_presenter.format_routines_apply({"status": "ok", "created": len(created), "trips": created[:50]})


async def get_vehicle_live(train_id: str, date: Optional[str] = None):
    """Live rit-detail voor één trein (alle stops + huidige vertraging)."""
    return await fetch_vehicle_live_service(train_id, date)


@router.post("/api/ai-analyse", dependencies=[Depends(require_admin)])
async def ai_analyse(request: Request):
    """Proxy voor AI-analyse via Anthropic API — API-key blijft veilig op de server."""
    body = await request.json()
    prompt = body.get("prompt", "")
    system_prompt = body.get("system", "")
    return await analyze_prompt(prompt=prompt, system_prompt=system_prompt)


# ── PWA bestanden ─────────────────────────────────────────

@router.get("/api/planner/recent", dependencies=[Depends(require_auth)])
def get_planner_recent(client_id: str = Depends(get_client_id)):
    searches = profile_store.get_section(client_id, "planner_recent", [])
    return personal_presenter.format_recent({"searches": searches[:8]})


@router.post("/api/planner/recent", dependencies=[Depends(require_auth)])
async def save_planner_recent(request: Request, client_id: str = Depends(get_client_id)):
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Ongeldige JSON")
    searches = body.get("searches", [])
    if not isinstance(searches, list):
        raise HTTPException(400, "searches moet een lijst zijn")
    # Valideer en saniteer
    clean = []
    for s in searches[:8]:
        if isinstance(s, dict) and s.get("from") and s.get("to"):
            clean.append({
                "from": str(s["from"])[:100],
                "to":   str(s["to"])[:100],
                "ts":   int(s.get("ts") or 0),
            })
    profile_store.set_section(client_id, "planner_recent", clean)
    return personal_presenter.format_recent({"status": "ok", "count": len(clean)})


@router.get("/api/user/routines", dependencies=[Depends(require_auth)])
def get_user_routines(client_id: str = Depends(get_client_id)):
    return get_routines(client_id)


@router.get("/api/user/recent", dependencies=[Depends(require_auth)])
def get_user_recent(client_id: str = Depends(get_client_id)):
    searches = profile_store.get_section(client_id, "planner_recent", [])
    return personal_presenter.format_recent({"searches": searches[:8], "count": len(searches[:8])})


@router.get("/api/user/stats")
def get_user_stats(user: dict | None = Depends(get_current_user_optional), client_id: str = Depends(get_client_id)):
    if not user:
        return personal_presenter.format_user_stats({"total_trips": 0, "guest": True})
    insights = traindb.get_user_insights(user_id=str(user['id']))
    return personal_presenter.format_user_stats({
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "client_id": client_id,
            "storage": "sqlite",
            "summary": profile_store.get_sqlite_summary(client_id),
        },
        "trip_stats": insights,
    })


@router.get("/api/user/trips/export/json", dependencies=[Depends(require_auth)])
def export_user_trips_json(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    return user_trip_exports.export_user_trips_json(str(user['id']), from_date, to_date)


@router.get("/api/user/trips/export/csv", dependencies=[Depends(require_auth)])
def export_user_trips_csv(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    return user_trip_exports.export_user_trips_csv(str(user['id']), from_date, to_date)


@router.get("/api/user/recent-searches", dependencies=[Depends(require_auth)])
def get_user_recent_searches(client_id: str = Depends(get_client_id)):
    return personal_presenter.format_recent_searches(personal_service.get_recent_searches(client_id=client_id))


# ── Logging API ────────────────────────────────────────────────────
