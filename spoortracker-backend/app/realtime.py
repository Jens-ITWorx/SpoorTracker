from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Optional

from .realtime_runtime import build_connectivity_model, build_runtime_observability, evaluate_realtime_health, runtime_registry, runtime_snapshot_store
from .realtime_runtime.intelligence import build_network_intelligence

log = logging.getLogger("spoortrack.realtime")


class RealtimeManager:
    """Centrale realtime manager voor live map snapshots.

    Lazy-initialized zodat test/importscenario's niet meteen de volledige
    FastAPI routerlaag of websockettypes hoeven te laden.
    """

    def __init__(self, interval_seconds: int = 5):
        self.interval_seconds = interval_seconds
        self.builder = None
        self.hub = None
        self._started = False
        self._last_snapshot_at: Optional[str] = None
        self._last_error: Optional[str] = None
        self._sse_limit = max(1, int(os.getenv("REALTIME_SSE_MAX_CONNECTIONS", "20")))
        self._sse_semaphore = asyncio.Semaphore(self._sse_limit)

    def _ensure_runtime(self) -> None:
        if self.builder is not None and self.hub is not None:
            return
        from .irail import fetch_stations_list, fetch_vehicle
        from .map_runtime import MapSnapshotBuilder, MapSocketHub
        from .services import station_service

        async def get_all_vehicles() -> list[dict[str, Any]]:
            payload = await station_service.get_all_vehicles(limit=1000)
            if isinstance(payload, dict):
                return payload.get("trains", []) or payload.get("vehicles", []) or []
            return payload or []

        async def _fetch_vehicle_route(train_id: str, date_str: Optional[str] = None) -> dict[str, Any]:
            return await fetch_vehicle(train_id, date_str)

        async def _fetch_station_info(station_id_or_name: str, _date_str: Optional[str] = None) -> dict[str, Any]:
            return await station_service.get_station_info(station=station_id_or_name)

        self.builder = MapSnapshotBuilder(
            fetch_all_vehicles=get_all_vehicles,
            fetch_vehicle=_fetch_vehicle_route,
            fetch_stations_list=fetch_stations_list,
            fetch_station_info=_fetch_station_info,
        )
        self.hub = MapSocketHub(self.builder, interval_seconds=self.interval_seconds)

    async def start(self) -> None:
        self._ensure_runtime()
        if self._started:
            return
        await self.hub.start()
        self._started = True
        log.info("Realtime manager gestart (interval=%ss)", self.hub.interval_seconds)

    async def snapshot(self, *, persist: bool = True) -> dict[str, Any]:
        self._ensure_runtime()
        try:
            payload = await self.builder.build_snapshot()
            if persist:
                runtime_snapshot_store.record(payload, source="realtime_manager")
            self._last_snapshot_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            self._last_error = None
            return payload
        except Exception as exc:
            self._last_error = str(exc)
            raise

    async def sse_stream(self, heartbeat_seconds: int = 15) -> AsyncIterator[str]:
        if self._sse_semaphore.locked():
            yield self._format_sse("error", {"message": "maximum SSE connections reached"})
            return
        async with self._sse_semaphore:
            try:
                payload = await self.snapshot(persist=False)
                yield self._format_sse("snapshot", payload)
            except Exception as exc:
                yield self._format_sse("error", {"message": str(exc)})

            tick = 0
            while True:
                await asyncio.sleep(self.interval_seconds)
                tick += self.interval_seconds
                try:
                    payload = await self.snapshot(persist=False)
                    yield self._format_sse("snapshot", payload)
                except Exception as exc:
                    yield self._format_sse("error", {"message": str(exc)})
                if heartbeat_seconds > 0 and tick >= heartbeat_seconds:
                    tick = 0
                    yield self._format_sse("heartbeat", {"ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")})

    def status(self) -> dict[str, Any]:
        connections = len(self.hub.connections) if self.hub is not None else 0
        snapshot_record = runtime_snapshot_store.latest()
        snapshot = snapshot_record.get("snapshot") if snapshot_record else {}
        registry = runtime_registry.metrics()
        poller_status = self._poller_observability()
        payload: dict[str, Any] = {
            "enabled": True,
            "started": self._started,
            "interval_seconds": self.interval_seconds,
            "connections": connections,
            "last_snapshot_at": self._last_snapshot_at,
            "last_error": self._last_error,
            "registry": registry,
            "snapshots": runtime_snapshot_store.summary(),
            "poller": poller_status,
            "intelligence": build_network_intelligence(snapshot or {}, status={"registry": registry}),
        }
        payload["health"] = evaluate_realtime_health(payload)
        payload["connectivity"] = build_connectivity_model(payload)
        payload["observability"] = build_runtime_observability(payload, snapshot=snapshot or {})
        return payload

    @staticmethod
    def _poller_observability() -> dict[str, Any]:
        try:
            from .poller import get_poll_observability

            return get_poll_observability()
        except Exception as exc:
            return {
                "status": "unknown",
                "last_poll_ts": None,
                "lag_s": None,
                "last_poll_errors": 0,
                "last_error": str(exc),
            }

    @staticmethod
    def _format_sse(event: str, data: dict[str, Any]) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


realtime_manager = RealtimeManager()
