"""Business and orchestration logic for admin and system endpoints."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import BackgroundTasks, HTTPException
from fastapi.responses import StreamingResponse

from ..auth import UserStore, active_session_count, cleanup_sessions
from ..build_info import VERSION
from ..config import DATA_DIR
from ..deps import traindb, store, profile_store, AI_ANALYSIS_SECRET, WEBHOOK_SECRET, ALLOW_INSECURE_NO_AUTH
from ..logger import get_all_log_files, get_buffer
from ..poller import get_cached_disturbances
from ..realtime import realtime_manager
from ..cache import TTLCache
from ..provenance import build_provenance, merge_provenance

user_store = UserStore()


# Eén begrensde cache-implementatie voor de hele backend (app/cache).


api_cache = TTLCache()


def _require_user_store() -> UserStore:
    if not user_store:
        raise HTTPException(503, "Gebruikersbeheer niet beschikbaar")
    return user_store


def list_users() -> dict:
    users = _require_user_store().list_users()
    for user in users:
        user.pop("password_hash", None)
    return {"users": users, "count": len(users)}


def _coerce_role(value: object) -> str:
    role = str(value or "user").strip().lower()
    if role not in {"user", "admin"}:
        raise HTTPException(422, "Rol moet 'user' of 'admin' zijn")
    return role


def _users_snapshot() -> list[dict]:
    return _require_user_store().list_users()


def _find_user_or_404(user_id: int) -> dict:
    for user in _users_snapshot():
        if int(user.get("user_id", -1)) == int(user_id):
            return user
    raise HTTPException(404, "Gebruiker niet gevonden")


def _active_admin_count_after(user_id: int, *, role: str | None = None, is_active: bool | None = None, deleted: bool = False) -> int:
    count = 0
    for user in _users_snapshot():
        current_id = int(user.get("user_id", -1))
        if deleted and current_id == int(user_id):
            continue
        next_role = role if current_id == int(user_id) and role is not None else str(user.get("role") or "user")
        next_active = is_active if current_id == int(user_id) and is_active is not None else bool(user.get("is_active"))
        if next_role == "admin" and next_active:
            count += 1
    return count


def _ensure_not_removing_last_admin(user_id: int, *, role: str | None = None, is_active: bool | None = None, deleted: bool = False) -> None:
    target = _find_user_or_404(user_id)
    if str(target.get("role")) != "admin" and not deleted:
        return
    if _active_admin_count_after(user_id, role=role, is_active=is_active, deleted=deleted) < 1:
        raise HTTPException(400, "Minstens één actief adminaccount is vereist")


def create_user_from_body(body: dict) -> dict:
    role = _coerce_role(body.get("role", "user"))
    try:
        user = _require_user_store().create_user(
            username=body.get("username", ""),
            password=body.get("password", ""),
            role=role,
            display_name=body.get("display_name") or body.get("email"),
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    user.pop("password_hash", None)
    return {"ok": True, "user": user}


def update_user(user_id: int, body: dict) -> dict:
    allowed = {k: v for k, v in body.items() if k in ("role", "is_active", "display_name")}
    if not allowed:
        raise HTTPException(422, "Geen geldige velden opgegeven")
    if "role" in allowed:
        allowed["role"] = _coerce_role(allowed["role"])
    if "is_active" in allowed:
        allowed["is_active"] = bool(allowed["is_active"])
    _ensure_not_removing_last_admin(
        user_id,
        role=allowed.get("role"),
        is_active=allowed.get("is_active"),
    )
    _require_user_store().update_user(user_id, **allowed)
    return {"ok": True}


def delete_user(user_id: int, admin_user_id: int) -> dict:
    if int(user_id) == int(admin_user_id):
        raise HTTPException(400, "Kan eigen account niet verwijderen")
    _ensure_not_removing_last_admin(user_id, deleted=True)
    _require_user_store().delete_user(user_id)
    return {"ok": True}


def reset_password(user_id: int, password: str) -> dict:
    try:
        _require_user_store().change_password(user_id, password)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"ok": True}


def sessions_summary() -> dict:
    return {"active_sessions": active_session_count()}


def cleanup_expired_sessions() -> dict:
    removed = cleanup_sessions()
    return {"ok": True, "removed": removed}


def recent_login_log(limit: int = 50) -> dict:
    return {"log": _require_user_store().recent_logins(limit)}


def health_payload() -> dict:
    """Return a cheap liveness response without touching NAS-backed SQLite.

    Detailed database figures remain available through the authenticated
    ``/api/health/metrics`` endpoint. The public health route is also used by
    Docker and nginx during startup, so a slow or busy data volume must never
    make a healthy API look unreachable.
    """
    cached = api_cache.get("health:summary")
    if cached is not None:
        return {**cached, "timestamp": datetime.now(timezone.utc).isoformat()}
    payload = {
        "status": "ok" if traindb and store else "degraded",
        "version": VERSION,
        "trips": None,
        "total_trips": None,
        "last_poll": None,
        "db_size_mb": None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "security": {
            "webhook_secret_configured": bool(WEBHOOK_SECRET),
            "ai_secret_configured": bool(AI_ANALYSIS_SECRET),
            "allow_insecure_no_auth": ALLOW_INSECURE_NO_AUTH,
        },
        "features": {"profiles": True, "routines": True, "favorites": True, "alerts": True, "daybook": True},
    }
    api_cache.set("health:summary", payload, ttl_s=30)
    return payload


def health_metrics_payload() -> dict:
    metrics: dict = {}
    try:
        db_path = os.path.join(DATA_DIR, "trains.db")
        metrics["db_size_mb"] = round(os.path.getsize(db_path) / 1024 / 1024, 2)
    except Exception:
        metrics["db_size_mb"] = None
    try:
        ts_path = os.path.join(DATA_DIR, "trip_store.db")
        metrics["tripstore_size_mb"] = round(os.path.getsize(ts_path) / 1024 / 1024, 2)
    except Exception:
        metrics["tripstore_size_mb"] = None
    if traindb:
        stats = traindb.stats()
        metrics["traindb_trips"] = stats.get("trips", 0)
        metrics["traindb_stops"] = stats.get("stops", 0)
        metrics["traindb_stations"] = stats.get("stations", 0)
        metrics["daily_aggregates"] = stats.get("daily_aggregates", 0)
    else:
        metrics["traindb_trips"] = metrics["traindb_stops"] = 0
    metrics["personal_trips"] = store.count_trips()
    try:
        from ..poller import _last_poll_ts, _last_poll_errors
        metrics["last_poll_ts"] = _last_poll_ts
        metrics["last_poll_errors"] = _last_poll_errors
        metrics["poll_lag_s"] = round((datetime.now(timezone.utc).timestamp() - (_last_poll_ts or 0)), 0) if _last_poll_ts else None
    except Exception:
        metrics["last_poll_ts"] = None
        metrics["last_poll_errors"] = 0
        metrics["poll_lag_s"] = None
    try:
        dist = get_cached_disturbances()
        metrics["disturbances_cached"] = len(dist) if dist else 0
    except Exception:
        metrics["disturbances_cached"] = 0
    metrics["generated_at"] = datetime.now(timezone.utc).isoformat()
    return metrics


def system_status_payload(*, include_admin: bool = False) -> dict:
    admin_mode = ALLOW_INSECURE_NO_AUTH or bool(include_admin)
    db_stats = traindb.stats() if traindb else {}
    profile_dir = Path(DATA_DIR) / "profiles"
    profile_count = len(list(profile_dir.glob("*.json"))) if profile_dir.exists() else 0
    last_poll = None
    latest_errors = []
    if traindb:
        try:
            with traindb._conn() as conn:
                row = conn.execute("SELECT polled_at, source, trips_new, trips_upd, stops_new, stops_upd, duration_ms, error FROM poll_log ORDER BY id DESC LIMIT 1").fetchone()
                if row:
                    last_poll = dict(row)
                latest_errors = [dict(r) for r in conn.execute("SELECT polled_at, source, error FROM poll_log WHERE error IS NOT NULL AND TRIM(error) != '' ORDER BY id DESC LIMIT 5").fetchall()]
        except Exception:
            pass
    base = {
        "status": "ok",
        "version": VERSION,
        "last_poll": db_stats.get("last_poll"),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "security": {"webhook_secret_configured": bool(WEBHOOK_SECRET), "ai_secret_configured": bool(AI_ANALYSIS_SECRET)},
    }
    if admin_mode:
        base.update({"db": db_stats, "profiles": profile_count, "last_poll_entry": last_poll, "recent_poll_errors": latest_errors, "allow_insecure_no_auth": ALLOW_INSECURE_NO_AUTH, "data_dir": DATA_DIR})
    else:
        base["db"] = {"trips": db_stats.get("trips", 0), "last_poll": db_stats.get("last_poll")}
    return base


def cache_stats_payload() -> dict:
    return {"cache": api_cache.stats()}


def invalidate_cache_entries(prefix: str = "") -> dict:
    api_cache.invalidate(prefix)
    return {"invalidated": True, "prefix": prefix or "(all)"}


def logs_payload(level: str = "INFO", limit: int = 500) -> dict:
    entries = get_buffer(level=level, limit=min(limit, 2000))
    return {"entries": entries, "count": len(entries), "level": level}


def download_logs_response(combined: bool = True) -> StreamingResponse:
    files = get_all_log_files()
    if not files:
        raise HTTPException(404, "Geen logbestanden gevonden")
    if combined:
        parts = []
        for path in reversed(files):
            try:
                parts.append(path.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                pass
        content = "\n".join(parts)
    else:
        try:
            content = files[0].read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            raise HTTPException(500, "Logbestand niet leesbaar") from exc
    return StreamingResponse(iter([content]), media_type="text/plain", headers={"Content-Disposition": "attachment; filename=spoortrack.log"})


def log_stats_payload() -> dict:
    files = get_all_log_files()
    result = []
    for path in files:
        stat = path.stat() if path.exists() else None
        result.append({"file": path.name, "size_kb": round(stat.st_size / 1024, 1) if stat else 0, "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat() if stat else None})
    buf = get_buffer(level="ERROR", limit=50)
    return {"files": result, "recent_errors": len(buf), "buffer_size": 2000}


def run_maintenance(force: bool = False) -> dict:
    return {"ok": True, "result": traindb.maintenance(force=force)}


def _station_reference_status() -> dict:
    stations_csv = Path(__file__).resolve().parents[1] / "stations.csv"
    count = 0
    if stations_csv.exists():
        try:
            lines = stations_csv.read_text(encoding="utf-8", errors="ignore").splitlines()
            count = max(0, len(lines) - 1)
        except Exception:
            count = 0
    return {
        "status": "ok" if count else "warning",
        "source": "static_station_index",
        "path": str(stations_csv),
        "count": count,
        "message": f"{count} stations in de statische referentie-index." if count else "Stationindex is leeg of niet leesbaar.",
    }


def _traindb_source_status() -> dict:
    stats = traindb.stats() if traindb else {}
    return {
        "status": "ok" if stats.get("trips", 0) or stats.get("last_poll") else "warming",
        "source": "local_traindb",
        "trips": stats.get("trips", 0),
        "stops": stats.get("stops", 0),
        "stations": stats.get("stations", 0),
        "last_poll": stats.get("last_poll"),
        "db_size_mb": stats.get("db_size_mb"),
    }


def _db_file_status(path: str | None) -> dict:
    if not path:
        return {"exists": False, "size_mb": None, "path": None}
    file_path = Path(path)
    if not file_path.exists():
        return {"exists": False, "size_mb": None, "path": str(file_path)}
    try:
        return {
            "exists": True,
            "path": str(file_path),
            "size_mb": round(file_path.stat().st_size / 1024 / 1024, 2),
        }
    except Exception:
        return {"exists": True, "path": str(file_path), "size_mb": None}


def _parse_iso_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        normalized = str(value).rstrip("Z")
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except Exception:
        return None


def _table_exists_and_stats(conn, table_name: str) -> tuple[bool, int, str | None]:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,)
    ).fetchone()
    if not row:
        return False, 0, None
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
    count_row = conn.execute(f"SELECT MAX(rowid) FROM {table_name}").fetchone()
    count = int((count_row or [0])[0] or 0)
    for col in ("last_seen", "updated_at", "first_seen", "recorded_at", "computed_at", "polled_at", "created_at", "modified_at"):
        if col in cols:
            latest_row = conn.execute(
                f"SELECT {col} FROM {table_name} WHERE {col} IS NOT NULL ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            latest = latest_row[0] if latest_row else None
            if latest:
                return True, count, str(latest)
    return True, count, None


def _poll_source_health(conn) -> dict:
    now_ts = datetime.now(timezone.utc)
    sources: dict[str, dict] = {}
    for source in ("liveboard", "vehicle", "disturbances", "composition"):
        row = conn.execute(
            """
            SELECT polled_at, duration_ms, error, trips_new, trips_upd, stops_new, stops_upd
            FROM poll_log
            WHERE source = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (source,)
        ).fetchone()
        if not row:
            sources[source] = {
                "status": "never",
                "polled_at": None,
                "lag_s": None,
                "last_error": None,
                "duration_ms": None,
            }
            continue
        parsed = _parse_iso_ts(row["polled_at"])
        lag_s = round((now_ts - parsed).total_seconds()) if parsed else None
        if lag_s is None:
            status = "unknown"
        elif lag_s > 1200:
            status = "stale"
        elif lag_s > 600:
            status = "warning"
        else:
            status = "ok"
        sources[source] = {
            "status": status,
            "polled_at": row["polled_at"],
            "lag_s": lag_s,
            "last_error": row["error"],
            "duration_ms": row["duration_ms"],
            "trips_new": row["trips_new"],
            "trips_upd": row["trips_upd"],
            "stops_new": row["stops_new"],
            "stops_upd": row["stops_upd"],
        }
    return sources


def datahub_status_payload(include_admin: bool = False) -> dict:
    cache_key = f"datahub:status:{int(include_admin)}"
    cached = api_cache.get(cache_key)
    if cached is not None:
        return cached
    from ..gtfs import GTFSFeed
    from ..poller import get_poll_observability
    from ..realtime_runtime.health import build_connectivity_model
    from ..auth import AUTH_DB_PATH
    from ..realtime_runtime.snapshots import default_snapshot_repository

    gtfs = GTFSFeed(data_dir=DATA_DIR)
    gtfs_status = gtfs.status()
    station_status = _station_reference_status()
    train_status = _traindb_source_status()
    poll_status = get_poll_observability()
    connectivity = build_connectivity_model(realtime_manager.status() if realtime_manager else {})

    table_status: dict[str, dict] = {}
    poll_sources: dict[str, dict] = {}
    if traindb:
        try:
            with traindb._conn() as conn:
                tables_to_check = (
                    "trips",
                    "trip_stops",
                    "stations",
                    "poll_log",
                    "occupancy_log",
                    "platform_changes",
                    "service_alerts",
                    "vehicle_alerts_log",
                    "composition_log",
                    "coupling_detections",
                    "daily_stats",
                    "route_stats",
                    "map_train_cache",
                )
                for table in tables_to_check:
                    exists, count, last_seen = _table_exists_and_stats(conn, table)
                    table_status[table] = {
                        "exists": exists,
                        "row_count": count,
                        "latest_activity": last_seen,
                    }
                poll_sources = _poll_source_health(conn)
        except Exception:
            table_status = {}
            poll_sources = {}

    try:
        snapshot_path = default_snapshot_repository().db_path
    except Exception:
        snapshot_path = None

    storage_status = {
        "trains_db": _db_file_status(getattr(traindb, "db_path", None)),
        "trip_store_db": _db_file_status(getattr(store, "db_path", None)),
        "profile_store_db": _db_file_status(getattr(profile_store, "db_path", None)),
        "auth_db": _db_file_status(AUTH_DB_PATH),
        "runtime_snapshots_db": _db_file_status(snapshot_path),
    }
    stale_tables = [name for name, info in table_status.items() if not info.get("exists")]
    missing_storage = [name for name, info in storage_status.items() if not info.get("exists")]
    stale_polls = [
        f"{source} ({detail.get('lag_s')}s)"
        for source, detail in poll_sources.items()
        if (detail or {}).get("status") in {"stale", "never"}
    ]
    warning_polls = [
        f"{source} ({detail.get('lag_s')}s)"
        for source, detail in poll_sources.items()
        if (detail or {}).get("status") == "warning" and bool((detail or {}).get("last_error"))
    ]
    sources = {
        "backend": {
            "status": "ok",
            "source": "fastapi",
            "version": VERSION,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
        "realtime": {
            "status": connectivity.get("status"),
            "severity": connectivity.get("severity"),
            "message": connectivity.get("message"),
            "transport": connectivity.get("transport", {}),
            "data": connectivity.get("data", {}),
            "upstream": connectivity.get("upstream", {}),
        },
        "irail": {
            "status": poll_status.get("status", "unknown"),
            "source": "irail_poller",
            "last_poll_ts": poll_status.get("last_poll_ts"),
            "lag_s": poll_status.get("lag_s"),
            "last_poll_errors": poll_status.get("last_poll_errors", 0),
            "last_error": poll_status.get("last_error"),
        },
        "poll_sources": poll_sources,
        "station_index": station_status,
        "traindb": train_status,
        "gtfs": gtfs_status,
        "storage": storage_status,
        "table_status": table_status,
    }
    quality = [
        {
            "id": "station_index_populated",
            "label": "Stationindex gevuld",
            "status": "ok" if station_status.get("count", 0) else "warning",
            "message": station_status.get("message"),
        },
        {
            "id": "gtfs_complete",
            "label": "GTFS compleet",
            "status": "ok" if gtfs_status.get("available") else "placeholder",
            "message": "GTFS-database bevat de vereiste tabellen." if gtfs_status.get("available") else gtfs_status.get("reason"),
        },
        {
            "id": "traindb_populated",
            "label": "Lokale treinhistoriek",
            "status": "ok" if train_status.get("trips", 0) else "warming",
            "message": f"{train_status.get('trips', 0)} ritten in TrainDB.",
        },
        {
            "id": "storage_files_present",
            "label": "Persistente opslagbestanden",
            "status": "ok" if not missing_storage else "warning",
            "message": "Alle opslagbestanden aanwezig." if not missing_storage else f"Ontbrekend: {', '.join(missing_storage)}",
        },
        {
            "id": "poll_sources_freshness",
            "label": "Polling-gezondheid per iRail feed",
            "status": "ok" if not (stale_polls or warning_polls) else "warning",
            "message": (
                "Polling is up-to-date."
                if not (stale_polls or warning_polls)
                else f"Problemen bij: {', '.join([*(stale_polls or []), *(warning_polls or [])])}"
            ),
        },
    ]
    for table_name, info in table_status.items():
        quality.append({
            "id": f"table_{table_name}",
            "label": f"TrainDB table {table_name}",
            "status": "ok" if info["exists"] else "missing",
            "message": (
                f"{table_name}: {info['row_count']} rijen"
                + (f", laatste update {info['latest_activity']}" if info["latest_activity"] else "")
            ),
        })
    quality.extend(gtfs_status.get("quality") or [])
    actions = [
        {"id": "gtfs_refresh", "label": "GTFS-refresh aanvragen", "admin_required": True, "enabled": True, "endpoint": "/api/gtfs/refresh"},
        {"id": "station_lookup", "label": "Stationindex raadplegen", "admin_required": False, "enabled": True, "endpoint": "/api/stations-list"},
        {"id": "schedule_lookup", "label": "Dienstregeling opzoeken", "admin_required": False, "enabled": True, "endpoint": "/api/gtfs/schedule/{train_number}"},
        {"id": "snapshot_maintenance", "label": "Snapshotonderhoud", "admin_required": True, "enabled": True, "endpoint": "/api/realtime/snapshots/maintenance"},
    ]
    warning_items = [item.get("message") for item in quality if item.get("status") in {"warning", "placeholder", "missing", "unavailable"}]
    provenance = build_provenance(
        source="backend+realtime+irail+station_index+traindb+gtfs",
        count=len(sources),
        upstream_status=(sources.get("irail") or {}).get("status", "unknown"),
        data_status="recent",
        quality="partial" if warning_items else "complete",
        warnings=warning_items,
        contract="datahub_status",
        notes=["Datahub is a read-only operational summary across backend data sources."],
    )
    payload = {
        "status": "ok",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "meta": merge_provenance({"source": "datahub", "contract": "datahub_status"}, provenance),
        "sources": sources,
        "quality": quality,
        "actions": actions,
        "capabilities": {
            "gtfs_route_calculation": False,
            "irail_live_planner": True,
            "local_snapshots": True,
            "manual_refresh": include_admin,
        },
    }
    if include_admin:
        payload["admin"] = {
            "data_dir": str(DATA_DIR),
            "gtfs_db_path": gtfs_status.get("db_path"),
            "train_db_path": getattr(traindb, "db_path", None),
            "table_status": table_status,
            "poll_sources": poll_sources,
            "storage_status": storage_status,
            "stale_tables": stale_tables,
        }
    api_cache.set(cache_key, payload, ttl_s=30)
    return payload


def gtfs_status_payload() -> dict:
    try:
        from ..deps import _DATA_DIR
        from ..gtfs import GTFSFeed
        gtfs = GTFSFeed(data_dir=_DATA_DIR)
        return gtfs.status()
    except Exception as exc:
        return {"error": str(exc), "available": False}


def refresh_gtfs(force: bool = False, background_tasks: BackgroundTasks = None) -> dict:
    from ..deps import _DATA_DIR
    from ..gtfs import GTFSFeed

    def _do_refresh():
        gtfs = GTFSFeed(data_dir=_DATA_DIR)
        return gtfs.download_and_import(force=force)

    source_configured = bool(os.getenv("GTFS_FEED_PATH") or os.getenv("GTFS_FEED_URL"))
    if background_tasks and source_configured:
        background_tasks.add_task(_do_refresh)
        return {
            "ok": True,
            "status": "started",
            "message": "GTFS-refresh gestart op achtergrond.",
            "source_configured": True,
        }
    result = _do_refresh()
    return {
        "ok": bool(result.get("ok", True)),
        "status": result.get("status"),
        "message": result.get("reason") or result.get("message") or "GTFS-refresh uitgevoerd.",
        "source_configured": source_configured,
        "result": result,
    }


def gtfs_schedule_payload(train_number: str, trip_date: Optional[str] = None) -> dict:
    from ..config import now_bel
    from ..deps import _DATA_DIR
    from ..gtfs import GTFSFeed
    if not trip_date:
        trip_date = now_bel().strftime("%Y-%m-%d")
    gtfs = GTFSFeed(data_dir=_DATA_DIR)
    schedule = gtfs.get_trip_schedule(train_number, trip_date)
    if not schedule:
        raise HTTPException(404, f"Geen dienstregeling gevonden voor {train_number} op {trip_date}")
    return {"train_number": train_number, "trip_date": trip_date, "stops": schedule}


def gtfs_station_coords_payload() -> dict:
    from ..deps import _DATA_DIR
    from ..gtfs import GTFSFeed
    gtfs = GTFSFeed(data_dir=_DATA_DIR)
    stations = gtfs.get_all_station_coords()
    return {"stations": stations, "count": len(stations)}


def debug_db_status_payload() -> dict:
    from ..auth import AUTH_DB_PATH
    try:
        from ..realtime_runtime.snapshots import default_snapshot_repository
        snapshot_path = default_snapshot_repository().db_path
    except Exception:
        snapshot_path = None

    table_rows = {}
    last_poll = None
    if traindb:
        try:
            with traindb._conn() as conn:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
                for table in ("trips", "trip_stops", "stations", "poll_log", "service_alerts", "composition_log"):
                    if table in tables:
                        try:
                            table_rows[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                        except Exception:
                            table_rows[table] = None
                if "poll_log" in tables:
                    row = conn.execute(
                        "SELECT polled_at, source, trips_new, trips_upd, stops_new, stops_upd, duration_ms, error FROM poll_log ORDER BY id DESC LIMIT 1"
                    ).fetchone()
                    if row:
                        last_poll = dict(row)
        except Exception:
            tables = []
    else:
        tables = []
    return {
        "status": "ok",
        "data_dir": str(DATA_DIR),
        "train_db": _db_file_status(getattr(traindb, "db_path", None)),
        "trip_store_db": _db_file_status(getattr(store, "db_path", None)),
        "profile_store_db": _db_file_status(getattr(profile_store, "db_path", None)),
        "auth_db": _db_file_status(AUTH_DB_PATH),
        "runtime_snapshots_db": _db_file_status(snapshot_path),
        "tables": table_rows,
        "last_poll": last_poll,
    }


def realtime_admin_status_payload() -> dict:
    return realtime_manager.status()


def debug_poller_payload() -> dict:
    with traindb._conn() as conn:
        row = conn.execute("SELECT polled_at, source, trips_new, trips_upd, stops_new, stops_upd, duration_ms, error FROM poll_log ORDER BY datetime(polled_at) DESC LIMIT 1").fetchone()
    return {"status": "ok", "last_poll": dict(row) if row else None, "poll_interval": os.getenv("POLL_INTERVAL", "60")}
