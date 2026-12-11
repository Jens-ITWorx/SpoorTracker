from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from ..realtime import realtime_manager
from ..realtime_runtime import (
    build_runtime_observability,
    evaluate_realtime_health,
    overlay_live_map_observability,
    runtime_event_store,
    runtime_registry,
    runtime_snapshot_store,
)
from ..realtime_runtime.alerts import build_runtime_alerts
from ..realtime_runtime.intelligence import build_network_intelligence
from ..presenters import realtime_presenter
from ..services import station_service
from ..auth import require_admin

router = APIRouter(tags=["realtime"])


@router.get("/api/realtime/status")
async def realtime_status():
    return realtime_presenter.format_realtime_status(await _status_with_live_map_contract())


@router.get("/api/realtime/map")
async def realtime_map_snapshot():
    payload = await realtime_manager.snapshot()
    return realtime_presenter.format_realtime_snapshot(payload)


@router.get("/api/realtime/snapshots")
async def realtime_snapshot_history(limit: int = 20):
    records = runtime_snapshot_store.list_records(limit=limit)
    return realtime_presenter.format_realtime_snapshot_history(
        records,
        summary=runtime_snapshot_store.summary(),
    )


@router.get("/api/realtime/snapshots/latest")
async def realtime_snapshot_latest():
    return realtime_presenter.format_realtime_snapshot_latest(runtime_snapshot_store.latest())


@router.get("/api/realtime/snapshots/persisted", dependencies=[Depends(require_admin)])
async def realtime_persisted_snapshot_history(limit: int = 20):
    records = await asyncio.to_thread(runtime_snapshot_store.list_persisted, limit=limit)
    return realtime_presenter.format_realtime_persisted_snapshot_history(
        records,
        summary=runtime_snapshot_store.summary(),
    )


@router.get("/api/realtime/snapshots/persisted/index", dependencies=[Depends(require_admin)])
async def realtime_persisted_snapshot_index(limit: int = 20):
    records = await asyncio.to_thread(runtime_snapshot_store.list_persisted_index, limit=limit)
    return realtime_presenter.format_realtime_persisted_snapshot_history(
        records,
        summary=runtime_snapshot_store.summary(),
    )


@router.get("/api/realtime/snapshots/persisted/latest", dependencies=[Depends(require_admin)])
async def realtime_persisted_snapshot_latest():
    return realtime_presenter.format_realtime_persisted_snapshot_latest(
        await asyncio.to_thread(runtime_snapshot_store.latest_persisted)
    )


@router.get("/api/realtime/snapshots/persisted/{snapshot_id}", dependencies=[Depends(require_admin)])
async def realtime_persisted_snapshot_by_id(snapshot_id: int):
    return realtime_presenter.format_realtime_persisted_snapshot_lookup(
        await asyncio.to_thread(runtime_snapshot_store.get_persisted, snapshot_id)
    )


@router.get("/api/realtime/snapshots/persisted/{snapshot_id}/replay", dependencies=[Depends(require_admin)])
async def realtime_persisted_snapshot_replay(snapshot_id: int):
    return realtime_presenter.format_realtime_persisted_snapshot_replay(
        await asyncio.to_thread(runtime_snapshot_store.get_persisted, snapshot_id)
    )


@router.get("/api/realtime/health")
async def realtime_health():
    status = await _status_with_live_map_contract()
    health = status.get("health") or evaluate_realtime_health(status)
    if isinstance(health, dict):
        health = {**health, "connectivity": status.get("connectivity"), "observability": status.get("observability")}
    return realtime_presenter.format_realtime_health(health)


@router.get("/api/realtime/lifecycle-events")
async def realtime_lifecycle_events(limit: int = 50):
    events = runtime_event_store.list_events(limit=limit)
    return realtime_presenter.format_realtime_lifecycle_events(
        events,
        summary=runtime_event_store.summary(),
    )


@router.get("/api/realtime/train/{train_id}")
async def realtime_train_context(train_id: str, event_limit: int = 20):
    return realtime_presenter.format_realtime_train_context(
        runtime_registry.train_context(
            train_id,
            event_store=runtime_event_store,
            event_limit=event_limit,
        )
    )


@router.get("/api/realtime/intelligence")
async def realtime_network_intelligence():
    intelligence, _health = _latest_network_intelligence_with_health()
    intelligence["alerts"] = build_runtime_alerts(intelligence, _health)
    return realtime_presenter.format_realtime_network_intelligence(
        intelligence
    )


@router.get("/api/realtime/alerts")
async def realtime_alerts():
    intelligence, health = _latest_network_intelligence_with_health()
    return realtime_presenter.format_realtime_alerts(
        build_runtime_alerts(intelligence, health)
    )


@router.get("/api/realtime/diagnostics", dependencies=[Depends(require_admin)])
async def realtime_diagnostics(event_limit: int = 20):
    status = realtime_manager.status()
    health = evaluate_realtime_health(status)
    latest = runtime_snapshot_store.latest()
    snapshot = latest.get("snapshot") if latest else {}
    intelligence = build_network_intelligence(snapshot or {}, status=status)
    alerts = build_runtime_alerts(intelligence, health)
    return realtime_presenter.format_realtime_diagnostics(
        {
            "status": status,
            "health": health,
            "intelligence": intelligence,
            "alerts": alerts,
            "snapshot_summary": runtime_snapshot_store.summary(),
            "latest_snapshot": latest,
            "lifecycle_events": runtime_event_store.list_events(limit=event_limit),
            "event_summary": runtime_event_store.summary(),
        }
    )


@router.post("/api/realtime/snapshots/maintenance", dependencies=[Depends(require_admin)])
async def realtime_snapshot_maintenance(
    max_age_days: int = Query(7, ge=1, le=365),
    max_records: int = Query(5000, ge=100, le=100_000),
):
    return realtime_presenter.format_realtime_snapshot_maintenance(
        runtime_snapshot_store.run_maintenance(
            max_age_days=max_age_days,
            max_records=max_records,
        )
    )


@router.post("/api/realtime/cleanup-stale", dependencies=[Depends(require_admin)])
async def realtime_cleanup_stale():
    before_event_count = runtime_event_store.summary().get("count", 0)
    runtime_registry.cleanup_stale()
    events = runtime_event_store.list_events()
    try:
        new_events = events[int(before_event_count or 0):]
    except Exception:
        new_events = events
    return realtime_presenter.format_realtime_cleanup(
        {
            "metrics": runtime_registry.metrics(),
            "events": new_events,
            "event_summary": runtime_event_store.summary(),
        }
    )


def _latest_network_intelligence_with_health() -> tuple[dict, dict]:
    latest = runtime_snapshot_store.latest()
    snapshot = latest.get("snapshot") if latest else {}
    status = realtime_manager.status()
    intelligence = build_network_intelligence(snapshot or {}, status=status)
    health = evaluate_realtime_health(status)
    return intelligence, health


@router.get("/api/realtime/observability")
async def realtime_observability():
    status = await _status_with_live_map_contract()
    observability = status.get("observability") or build_runtime_observability(status)
    return realtime_presenter.format_realtime_observability(observability)


async def _status_with_live_map_contract() -> dict:
    status = realtime_manager.status()
    try:
        live_map = await station_service.get_map_live(limit=1000)
    except Exception:
        return status
    observability = overlay_live_map_observability(status.get("observability") or {}, live_map)
    status = {**status, "observability": observability}
    health = status.get("health")
    if isinstance(health, dict):
        status["health"] = {**health, "observability": observability}
    return status


@router.get("/api/realtime/capabilities")
async def realtime_capabilities():
    return realtime_presenter.format_realtime_capabilities({
        "sse_path": "/api/realtime/events",
        "snapshot_path": "/api/realtime/map",
        "snapshot_history_path": "/api/realtime/snapshots",
        "snapshot_latest_path": "/api/realtime/snapshots/latest",
        "persisted_snapshot_history_path": "/api/realtime/snapshots/persisted",
        "persisted_snapshot_index_path": "/api/realtime/snapshots/persisted/index",
        "persisted_snapshot_latest_path": "/api/realtime/snapshots/persisted/latest",
        "persisted_snapshot_by_id_path": "/api/realtime/snapshots/persisted/{snapshot_id}",
        "persisted_snapshot_replay_path": "/api/realtime/snapshots/persisted/{snapshot_id}/replay",
        "status_path": "/api/realtime/status",
        "health_path": "/api/realtime/health",
        "lifecycle_events_path": "/api/realtime/lifecycle-events",
        "train_context_path": "/api/realtime/train/{train_id}",
        "network_intelligence_path": "/api/realtime/intelligence",
        "alerts_path": "/api/realtime/alerts",
        "observability_path": "/api/realtime/observability",
        "diagnostics_path": "/api/realtime/diagnostics",
        "snapshot_maintenance_path": "/api/realtime/snapshots/maintenance",
        "cleanup_stale_path": "/api/realtime/cleanup-stale",
        "station_runtime_path": "/api/station-runtime",
        "websocket_paths": [
            "/api/realtime/ws",
            "/ws/live-trains",
            "/api/ws/live-trains",
        ],
        "message_types": ["snapshot", "heartbeat"],
        "notes": [
            "WebSocket stuurt een initiële snapshot meteen na connectie.",
            "Bij stille periodes kunnen heartbeat-berichten verstuurd worden om de verbinding levend te houden.",
            "SSE gebruikt events 'snapshot', 'heartbeat' en 'error'.",
        ],
    })


@router.get("/api/realtime/events")
async def realtime_events():
    return StreamingResponse(
        realtime_manager.sse_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.websocket("/api/realtime/ws")
async def realtime_ws(websocket: WebSocket):
    await realtime_manager.start()
    connected = await realtime_manager.hub.connect(websocket)
    if not connected:
        return
    try:
        while True:
            # Client mag pings / control events sturen; inhoud negeren we bewust.
            await websocket.receive_text()
    except WebSocketDisconnect:
        await realtime_manager.hub.disconnect(websocket)
    except Exception:
        await realtime_manager.hub.disconnect(websocket)
        raise


@router.websocket("/ws/live-trains")
async def realtime_ws_live_trains(websocket: WebSocket):
    await realtime_ws(websocket)


@router.websocket("/api/ws/live-trains")
async def realtime_ws_live_trains_api(websocket: WebSocket):
    await realtime_ws(websocket)
