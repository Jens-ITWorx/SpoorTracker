from __future__ import annotations

from datetime import datetime, timedelta, timezone


def test_connectivity_model_separates_backend_from_upstream_unavailable():
    from app.realtime_runtime.health import build_connectivity_model

    payload = build_connectivity_model(
        {
            "started": True,
            "connections": 0,
            "registry": {"total_count": 0, "active_count": 0, "max_freshness_s": 0},
            "snapshots": {"count": 0},
            "poller": {"status": "unavailable", "last_poll_errors": 2, "lag_s": 1200},
            "last_error": None,
        }
    )

    assert payload["backend"]["status"] == "online"
    assert payload["transport"]["status"] == "polling_ready"
    assert payload["upstream"]["status"] == "unavailable"
    assert payload["status"] == "degraded"
    assert "Backend is bereikbaar" in payload["message"]


def test_connectivity_model_reports_stale_snapshot_without_backend_offline():
    from app.realtime_runtime.health import build_connectivity_model

    now = datetime(2026, 6, 8, 12, 0, tzinfo=timezone.utc)
    payload = build_connectivity_model(
        {
            "started": False,
            "connections": 0,
            "registry": {"total_count": 0, "active_count": 0, "max_freshness_s": 0},
            "snapshots": {
                "count": 1,
                "latest_recorded_at": (now - timedelta(minutes=12)).isoformat(),
            },
            "poller": {"status": "ok", "last_poll_errors": 0, "lag_s": 30},
            "last_error": None,
        },
        now=now,
    )

    assert payload["backend"]["status"] == "online"
    assert payload["data"]["status"] == "snapshot_stale"
    assert payload["status"] == "degraded"
    assert payload["severity"] == "warning"


def test_connectivity_model_uses_the_active_registry_freshness_window():
    from app.realtime_runtime.health import build_connectivity_model

    payload = build_connectivity_model(
        {
            "started": True,
            "connections": 1,
            "registry": {
                "total_count": 48,
                "active_count": 36,
                "stale_count": 12,
                "active_max_freshness_s": 169,
                "max_freshness_s": 945,
            },
            "snapshots": {"count": 1},
            "poller": {"status": "ok", "last_poll_errors": 0, "lag_s": 22},
            "last_error": None,
        }
    )

    assert payload["data"]["status"] == "live"
    assert payload["status"] == "healthy"


def test_realtime_status_endpoint_exposes_layered_connectivity():
    from fastapi.testclient import TestClient
    from app.main import app

    response = TestClient(app).get("/api/realtime/status")

    assert response.status_code == 200
    body = response.json()
    data = body["data"]
    connectivity = data["connectivity"]

    assert body["meta"]["source"] == "runtime"
    assert connectivity["backend"]["status"] == "online"
    assert "transport" in connectivity
    assert "data" in connectivity
    assert "upstream" in connectivity
    assert data["health"]["status"] in {"healthy", "warming", "stale", "empty", "degraded", "error"}


def test_map_live_meta_distinguishes_empty_from_backend_error(monkeypatch):
    from app.services.stations import station_core

    class EmptyMapFeedService:
        def __init__(self, db):
            pass

        def build_map_feed(self, **kwargs):
            return {
                "timestamp": "2026-06-08T12:00:00+00:00",
                "count": 0,
                "trains": [],
                "stats": {"source": "db_map_feed"},
            }

    monkeypatch.setattr(station_core, "MapFeedService", EmptyMapFeedService)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    monkeypatch.setattr(station_core, "_snapshot_stale_fallback", lambda limit, **kwargs: None)

    import asyncio

    payload = asyncio.run(station_core.get_map_live(limit=5))

    assert payload["count"] == 0
    assert payload["stats"]["upstream_status"] == "ok"
    assert payload["stats"]["data_status"] == "empty"


def test_planner_reports_upstream_unavailable_when_irail_facade_returns_empty_after_error(monkeypatch):
    import asyncio
    from app import irail
    from app.services.planner import planner_connections

    async def fake_fetch_connections(*args, **kwargs):
        irail.remember_upstream_error("connections", RuntimeError("dns failed"))
        return []

    monkeypatch.setattr(planner_connections, "fetch_connections", fake_fetch_connections)
    monkeypatch.setattr(planner_connections, "_get_route_prediction", lambda *args, **kwargs: {"sample_size": 0})

    payload = asyncio.run(planner_connections.get_connections_payload("Brussel-Centraal", "Gent-Sint-Pieters"))

    assert payload["count"] == 0
    assert payload["meta"]["upstream_status"] == "unavailable"
    assert payload["meta"]["empty_reason"] == "upstream_unavailable"
    assert payload["message"]
