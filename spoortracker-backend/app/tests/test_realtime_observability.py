from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import app
from app.routers import realtime as realtime_router
from app.realtime_runtime.observability import (
    build_runtime_observability,
    classify_upstream_error,
    overlay_live_map_observability,
)


def test_runtime_observability_reports_coverage_and_quality():
    now = datetime(2026, 6, 8, 12, 0, tzinfo=timezone.utc)
    status = {
        "registry": {
            "total_count": 3,
            "active_count": 2,
            "delayed_count": 1,
            "stale_count": 1,
            "cancelled_count": 0,
            "max_freshness_s": 45,
            "avg_freshness_s": 20,
            "latest_seen_at": now.isoformat(),
        },
        "snapshots": {
            "count": 1,
            "latest_recorded_at": (now - timedelta(seconds=30)).isoformat(),
        },
        "poller": {"status": "ok", "lag_s": 20, "last_poll_errors": 0},
        "intelligence": {"delay_density": 0.5, "avg_delay_minutes": 3},
    }
    snapshot = {
        "trains": [
            {"id": "BE.NMBS.IC.1", "shortname": "IC 1", "type": "IC", "lat": 50.8, "lon": 4.3, "destination": "Gent", "next_stop": "Brussel", "trip_id": "t1", "delay_seconds": 0},
            {"id": "BE.NMBS.IC.2", "shortname": "IC 2", "type": "IC", "lat": 50.9, "lon": 4.4, "destination": "Antwerpen", "next_stop": "Mechelen", "stop_count": 4, "delay_seconds": 600},
            {"id": "BE.NMBS.IC.3", "shortname": "IC 3", "type": "IC", "destination": "Leuven"},
        ]
    }

    payload = build_runtime_observability(status, snapshot=snapshot, now=now)

    assert payload["version"] == "runtime_observability_v1"
    assert payload["coverage"]["position"]["known"] == 2
    assert payload["coverage"]["position"]["ratio"] == 0.667
    assert payload["coverage"]["route_context"]["known"] == 2
    assert payload["summary"]["quality_score"] > 0
    assert payload["summary"]["quality_label"] in {"sterk", "bruikbaar", "beperkt", "bronprobleem", "zwak"}
    assert "total_trains" not in payload["summary"]
    assert payload["summary"]["visible_train_count"] == 2
    assert payload["summary"]["active_train_count"] == 2
    assert payload["summary"]["registry_total_count"] == 3
    assert payload["summary"]["snapshot_count"] == 1
    assert payload["source_freshness"]["status"] == "fresh"


def test_runtime_observability_excludes_retained_registry_records_from_live_staleness():
    now = datetime(2026, 7, 12, 21, 22, tzinfo=timezone.utc)
    trains = [
        {
            "id": f"BE.NMBS.IC.{index}",
            "shortname": f"IC {index}",
            "type": "IC",
            "lat": 50.8,
            "lon": 4.3,
            "origin": "Brussel",
            "destination": "Gent",
            "next_stop": "Aalst",
            "delay_seconds": 0,
        }
        for index in range(43)
    ]
    payload = build_runtime_observability(
        {
            "registry": {
                "total_count": 84,
                "active_count": 43,
                "stale_count": 41,
                "active_max_freshness_s": 63,
                "active_avg_freshness_s": 63,
                "max_freshness_s": 860,
                "avg_freshness_s": 238,
            },
            "snapshots": {"count": 2, "latest_recorded_at": now.isoformat()},
            "poller": {"status": "ok", "lag_s": 57, "last_poll_errors": 0},
            "intelligence": {},
        },
        snapshot={"trains": trains},
        now=now,
    )

    assert payload["summary"]["registry_total_count"] == 84
    assert payload["summary"]["active_train_count"] == 43
    assert payload["summary"]["active_ratio"] == 1.0
    assert payload["summary"]["stale_train_count"] == 0
    assert payload["summary"]["stale_ratio"] == 0.0
    assert payload["freshness"]["registry_avg_freshness_s"] == 63
    assert all(warning["code"] != "high_stale_ratio" for warning in payload["warnings"])


def test_runtime_observability_classifies_source_errors():
    assert classify_upstream_error("Temporary failure in name resolution") == "dns_error"
    assert classify_upstream_error("request timeout") == "timeout"
    assert classify_upstream_error("HTTP 429 Too Many Requests") == "rate_limited"
    assert classify_upstream_error("sqlite database is locked") == "db_write_error"


def test_runtime_observability_uses_live_map_contract_for_position_coverage():
    observability = build_runtime_observability(
        {
            "registry": {"total_count": 2, "active_count": 2, "stale_count": 0, "max_freshness_s": 600},
            "snapshots": {"count": 0},
            "poller": {"status": "ok", "last_poll_errors": 0},
            "intelligence": {},
        },
        snapshot={},
        now=datetime(2026, 6, 8, 12, 0, tzinfo=timezone.utc),
    )

    assert observability["coverage"]["position"]["ratio"] == 0
    assert any(warning["code"] == "low_position_coverage" for warning in observability["warnings"])

    overlaid = overlay_live_map_observability(
        observability,
        {
            "count": 2,
            "stats": {
                "visible_train_count": 2,
                "active_train_count": 2,
                "raw_source_count": 2,
                "data_status": "live",
            },
            "trains": [
                {
                    "id": "BE.NMBS.IC1",
                    "shortname": "IC 1",
                    "type": "IC",
                    "lat": 50.8,
                    "lon": 4.3,
                    "origin": "Oostende",
                    "destination": "Eupen",
                    "next_stop": "Gent-Sint-Pieters",
                    "stop_count": 8,
                    "delay_seconds": 0,
                },
                {
                    "id": "BE.NMBS.IC2",
                    "shortname": "IC 2",
                    "type": "IC",
                    "lat": 50.9,
                    "lon": 4.4,
                    "origin": "Brussel-Zuid",
                    "destination": "Antwerpen-Centraal",
                    "next_stop": "Mechelen",
                    "trip_id": 42,
                    "delay_seconds": 120,
                },
            ],
        },
    )

    assert overlaid["summary"]["visible_train_count"] == 2
    assert overlaid["summary"]["active_train_count"] == 2
    assert overlaid["coverage"]["position"]["ratio"] == 1
    assert overlaid["coverage"]["route_context"]["ratio"] == 1
    assert overlaid["summary"]["quality_score"] >= 88
    assert not any(warning["code"] == "low_position_coverage" for warning in overlaid["warnings"])
    assert not any(warning["code"] == "low_route_coverage" for warning in overlaid["warnings"])
    assert not any(warning["code"] == "registry_stale" for warning in overlaid["warnings"])


def test_realtime_status_helper_overlays_live_map_contract(monkeypatch):
    class StubManager:
        def status(self):
            return {
                "health": {"status": "warming"},
                "registry": {"total_count": 1, "active_count": 1, "stale_count": 0},
                "snapshots": {"count": 0},
                "poller": {"status": "ok", "last_poll_errors": 0},
                "intelligence": {},
                "observability": build_runtime_observability(
                    {
                        "registry": {"total_count": 1, "active_count": 1, "stale_count": 0},
                        "snapshots": {"count": 0},
                        "poller": {"status": "ok", "last_poll_errors": 0},
                        "intelligence": {},
                    },
                    snapshot={},
                    now=datetime(2026, 6, 8, 12, 0, tzinfo=timezone.utc),
                ),
            }

    async def fake_get_map_live(limit=1000):
        assert limit == 1000
        return {
            "count": 1,
            "stats": {"visible_train_count": 1, "active_train_count": 1, "raw_source_count": 1},
            "trains": [
                {
                    "id": "BE.NMBS.IC1",
                    "shortname": "IC 1",
                    "type": "IC",
                    "lat": 50.8,
                    "lon": 4.3,
                    "destination": "Gent",
                    "next_stop": "Brussel",
                    "stop_count": 3,
                    "delay_seconds": 0,
                }
            ],
        }

    monkeypatch.setattr(realtime_router, "realtime_manager", StubManager())
    monkeypatch.setattr(realtime_router.station_service, "get_map_live", fake_get_map_live)

    import asyncio

    status = asyncio.run(realtime_router._status_with_live_map_contract())

    assert status["observability"]["summary"]["visible_train_count"] == 1
    assert status["observability"]["coverage"]["position"]["ratio"] == 1
    assert "map_contract" in status["health"]["observability"]
    assert not any(
        warning["code"] == "low_position_coverage"
        for warning in status["observability"]["warnings"]
    )


def test_realtime_status_and_observability_endpoint_expose_contract():
    with TestClient(app) as client:
        status = client.get("/api/realtime/status")
        assert status.status_code == 200
        status_body = status.json()
        data = status_body["data"]
        assert "observability" in data
        assert data["observability"]["version"] == "runtime_observability_v1"
        assert "coverage" in data["observability"]
        assert "source_freshness" in data["observability"]

        response = client.get("/api/realtime/observability")
        assert response.status_code == 200
        body = response.json()
        assert body["meta"]["source"] == "runtime_observability"
        assert body["meta"]["contract"] == "runtime_observability_v1"
        assert body["data"]["version"] == "runtime_observability_v1"
        assert "summary" in body["data"]
        assert "coverage" in body["data"]
