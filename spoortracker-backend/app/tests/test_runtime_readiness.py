from __future__ import annotations
from fastapi.testclient import TestClient
import pytest
from app.main import app
from app import config
from app.services import health_service
from app.tests.auth_helpers import authenticate_test_client

def test_liveness_and_readiness_are_distinct_and_public():
    with TestClient(app) as client: live=client.get("/health/live"); ready=client.get("/health/ready")
    assert live.status_code==200; assert live.json()["probe"]=="liveness"; assert live.json()["status"]=="ok"; assert ready.status_code==200; assert ready.json()["probe"]=="readiness"; assert ready.json()["ready"] is True; assert ready.json()["checks"]["data_dir"]["ok"] is True; assert ready.json()["checks"]["traindb"]["ok"] is True

def test_readiness_returns_503_when_persistent_storage_is_not_ready(monkeypatch):
    monkeypatch.setattr(health_service,"_check_data_dir",lambda:(False,"data_dir: simulated"))
    with TestClient(app) as client: response=client.get("/health/ready")
    assert response.status_code==503; payload=response.json(); assert payload["ready"] is False; assert payload["checks"]["data_dir"]["ok"] is False

def test_explicit_invalid_data_directory_fails_closed(tmp_path,monkeypatch):
    blocking_file=tmp_path/"not-a-directory"; blocking_file.write_text("block",encoding="utf-8"); monkeypatch.setenv("SPOORTRACK_DATA_DIR",str(blocking_file/"data")); monkeypatch.delenv("DATA_DIR",raising=False)
    with pytest.raises(RuntimeError,match="data-directory"): config.resolve_data_dir()

def test_debug_database_and_poller_routes_require_admin():
    with TestClient(app) as client: db_status=client.get("/api/debug/db-status"); poller=client.get("/api/debug/poller")
    assert db_status.status_code==401; assert poller.status_code==401

def test_internal_reference_database_manifests_require_admin():
    protected=("/api/meta/databases","/api/meta/reference","/api/meta/reference/markdown","/api/meta/reference/file")
    with TestClient(app) as client:
        for path in protected: assert client.get(path).status_code==401,path
        routes=client.get("/api/meta/routes"); assert routes.status_code==200; authenticate_test_client(client,role="admin"); databases=client.get("/api/meta/databases"); assert databases.status_code==200; assert isinstance(databases.json().get("data"),list)
