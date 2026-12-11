from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app


def test_critical_runtime_endpoints_stay_smoke_green():
    endpoints = [
        "/health",
        "/api/auth/me",
        "/api/realtime/status",
        "/api/realtime/observability",
        "/api/map/live?limit=5",
        "/api/board/national?limit=5",
        "/api/stations-list",
        "/api/station-search?q=bru",
        "/api/rapport?days=30",
        "/api/user/trips",
        "/api/user/favorites",
        "/api/datahub/status",
    ]

    with TestClient(app) as client:
        failures = []
        for endpoint in endpoints:
            response = client.get(endpoint)
            if response.status_code >= 500:
                failures.append(f"{endpoint}: {response.status_code} {response.text[:160]}")
            assert response.headers.get("content-type", "").startswith("application/json")

    assert failures == []


def test_release_critical_payload_shapes_remain_stable(admin_api_client):
    realtime_envelope = admin_api_client.get("/api/realtime/status").json()
    realtime = realtime_envelope.get("data", realtime_envelope)
    assert "connectivity" in realtime
    assert "backend" in realtime["connectivity"]
    assert "transport" in realtime["connectivity"]
    assert "data" in realtime["connectivity"]
    assert "upstream" in realtime["connectivity"]
    assert "observability" in realtime
    assert realtime["observability"]["version"] == "runtime_observability_v1"

    board = admin_api_client.get("/api/board/national?limit=5").json()
    assert "trains" in board
    assert "meta" in board
    assert "data_status" in board["meta"]
    assert "upstream_status" in board["meta"]

    response = admin_api_client.get("/api/datahub/status")
    assert response.status_code == 200, response.text
    datahub = response.json()
    assert "sources" in datahub
    assert "gtfs" in datahub["sources"]
    assert "station_index" in datahub["sources"]


def test_release_audit_expands_lazy_fastapi_routes_for_duplicate_detection():
    repo_root = Path(__file__).resolve().parents[3]
    audit_path = repo_root / "scripts" / "release_audit.py"
    spec = importlib.util.spec_from_file_location("spoortracker_release_audit", audit_path)
    assert spec is not None and spec.loader is not None
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)

    def first_endpoint():
        return None

    def second_endpoint():
        return None

    routes = (
        SimpleNamespace(path="/api/example", methods={"GET"}, endpoint=first_endpoint),
        SimpleNamespace(path="/api/example", methods={"GET"}, endpoint=second_endpoint),
    )
    lazy_router = SimpleNamespace(effective_route_contexts=lambda: routes)
    fake_app = SimpleNamespace(routes=[lazy_router])

    duplicates = audit._find_route_duplicates(fake_app)

    assert len(duplicates) == 1
    assert duplicates[0].startswith("GET /api/example:")
    assert "first_endpoint" in duplicates[0]
    assert "second_endpoint" in duplicates[0]
