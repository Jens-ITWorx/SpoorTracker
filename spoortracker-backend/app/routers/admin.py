"""SpoorTrack — Admin router."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from ..auth import require_admin
from ..presenters import admin_presenter
from ..services import admin_service, health_service

router = APIRouter()


async def _read_json_body(request: Request) -> dict:
    try:
        return await request.json()
    except Exception as exc:
        raise HTTPException(400, "Ongeldige JSON body") from exc


@router.get("/api/admin/users")
async def admin_list_users(admin: dict = Depends(require_admin)):
    return admin_presenter.passthrough(admin_service.list_users())


@router.post("/api/admin/users")
async def admin_create_user(request: Request, admin: dict = Depends(require_admin)):
    return admin_presenter.passthrough(admin_service.create_user_from_body(await _read_json_body(request)))


@router.patch("/api/admin/users/{user_id}")
async def admin_update_user(user_id: int, request: Request, admin: dict = Depends(require_admin)):
    return admin_presenter.passthrough(admin_service.update_user(user_id, await _read_json_body(request)))


@router.delete("/api/admin/users/{user_id}")
async def admin_delete_user(user_id: int, admin: dict = Depends(require_admin)):
    return admin_presenter.passthrough(admin_service.delete_user(user_id, admin.get("user_id") or admin.get("id")))


@router.post("/api/admin/users/{user_id}/reset-password")
async def admin_reset_password(user_id: int, request: Request, admin: dict = Depends(require_admin)):
    body = await _read_json_body(request)
    return admin_presenter.passthrough(admin_service.reset_password(user_id, body.get("password", "")))


@router.get("/api/admin/sessions")
async def admin_sessions(admin: dict = Depends(require_admin)):
    return admin_presenter.passthrough(admin_service.sessions_summary())


@router.post("/api/admin/sessions/cleanup")
async def admin_cleanup_sessions(admin: dict = Depends(require_admin)):
    return admin_presenter.passthrough(admin_service.cleanup_expired_sessions())


@router.get("/api/admin/login-log")
async def admin_login_log(admin: dict = Depends(require_admin), limit: int = 50):
    return admin_presenter.passthrough(admin_service.recent_login_log(limit))


@router.get("/health")
def health():
    """Backwards-compatible cheap liveness endpoint."""
    return admin_presenter.passthrough(admin_service.health_payload())


@router.get("/health/live")
def health_live():
    return health_service.liveness_payload()


@router.get("/health/ready")
def health_ready():
    payload, status_code = health_service.readiness_payload()
    return JSONResponse(payload, status_code=status_code)


@router.get("/api/health/metrics", dependencies=[Depends(require_admin)])
def get_health_metrics():
    return admin_presenter.passthrough(admin_service.health_metrics_payload())


@router.get("/api/system/status", dependencies=[Depends(require_admin)])
def get_system_status():
    return admin_presenter.passthrough(admin_service.system_status_payload(include_admin=True))


@router.get("/api/datahub/status", dependencies=[Depends(require_admin)])
def get_datahub_status():
    return admin_presenter.passthrough(admin_service.datahub_status_payload(include_admin=True))


@router.get("/api/cache/stats", dependencies=[Depends(require_admin)])
def get_cache_stats():
    return admin_presenter.passthrough(admin_service.cache_stats_payload())


@router.post("/api/cache/invalidate", dependencies=[Depends(require_admin)])
async def invalidate_cache(request: Request, prefix: str = ""):
    body_prefix = ""
    try:
        body = await request.json()
        if isinstance(body, dict):
            body_prefix = str(body.get("prefix") or "")
    except Exception:
        body_prefix = ""
    return admin_presenter.passthrough(admin_service.invalidate_cache_entries(body_prefix or prefix))


@router.get("/api/logs", dependencies=[Depends(require_admin)])
def get_logs(level: str = "INFO", limit: int = 500):
    return admin_presenter.passthrough(admin_service.logs_payload(level=level, limit=limit))


@router.get("/api/logs/download", dependencies=[Depends(require_admin)])
def download_logs(combined: bool = True):
    return admin_service.download_logs_response(combined=combined)


@router.get("/api/logs/stats", dependencies=[Depends(require_admin)])
def get_log_stats():
    return admin_presenter.passthrough(admin_service.log_stats_payload())


@router.post("/api/admin/maintenance", tags=["admin"])
async def run_maintenance(force: bool = False, _user=Depends(require_admin)):
    return admin_presenter.passthrough(admin_service.run_maintenance(force=force))


@router.get("/api/gtfs/status", dependencies=[Depends(require_admin)])
def get_gtfs_status():
    return admin_presenter.passthrough(admin_service.gtfs_status_payload())


@router.post("/api/gtfs/refresh", dependencies=[Depends(require_admin)])
async def refresh_gtfs(force: bool = False, background_tasks: BackgroundTasks = None):
    return admin_presenter.passthrough(admin_service.refresh_gtfs(force=force, background_tasks=background_tasks))


@router.get("/api/gtfs/schedule/{train_number}")
def get_gtfs_schedule(train_number: str, trip_date: Optional[str] = None):
    return admin_presenter.passthrough(admin_service.gtfs_schedule_payload(train_number, trip_date))


@router.get("/api/gtfs/station-coords")
def get_gtfs_station_coords():
    return admin_presenter.passthrough(admin_service.gtfs_station_coords_payload())


@router.get("/api/debug/db-status", dependencies=[Depends(require_admin)])
def debug_db_status():
    return admin_presenter.passthrough(admin_service.debug_db_status_payload())


@router.get("/api/realtime/admin-status", dependencies=[Depends(require_admin)])
def api_realtime_admin_status():
    return admin_presenter.passthrough(admin_service.realtime_admin_status_payload())


@router.get("/api/debug/poller", dependencies=[Depends(require_admin)])
def debug_poller():
    return admin_presenter.passthrough(admin_service.debug_poller_payload())
