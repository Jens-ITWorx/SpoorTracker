from __future__ import annotations

from pathlib import Path
import importlib
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def admin_client(tmp_path):
    auth_mod = importlib.import_module("app.auth")
    auth_router = importlib.import_module("app.routers.auth")
    admin_router = importlib.import_module("app.routers.admin")
    original_db_path = auth_mod.AUTH_DB_PATH

    auth_mod.AUTH_DB_PATH = str(Path(tmp_path) / f"auth-admin-{uuid.uuid4().hex}.db")
    auth_mod.init_auth_db()
    auth_mod.create_user("root", "rootPass123", role="admin")

    app = FastAPI()
    app.include_router(auth_router.router)
    app.include_router(admin_router.router)
    client = TestClient(app)
    login = client.post("/api/auth/login", json={"username": "root", "password": "rootPass123"})
    assert login.status_code == 200

    try:
        yield client, auth_mod
    finally:
        auth_mod.AUTH_DB_PATH = original_db_path


def test_admin_can_create_regular_and_admin_user(admin_client):
    client, _auth_mod = admin_client

    regular = client.post(
        "/api/admin/users",
        json={"username": "viewer", "password": "viewerPass123", "role": "user", "display_name": "Viewer"},
    )
    assert regular.status_code == 200
    assert regular.json()["user"]["role"] == "user"

    admin = client.post(
        "/api/admin/users",
        json={"username": "ops", "password": "opsPass123", "role": "admin"},
    )
    assert admin.status_code == 200
    assert admin.json()["user"]["role"] == "admin"

    users = client.get("/api/admin/users")
    assert users.status_code == 200
    roles = {item["username"]: item["role"] for item in users.json()["users"]}
    assert roles["viewer"] == "user"
    assert roles["ops"] == "admin"


def test_admin_create_rejects_invalid_role(admin_client):
    client, _auth_mod = admin_client

    response = client.post(
        "/api/admin/users",
        json={"username": "badrole", "password": "badRole123", "role": "superadmin"},
    )
    assert response.status_code == 422


def test_admin_cannot_remove_last_active_admin_or_delete_self(admin_client):
    client, _auth_mod = admin_client

    users = client.get("/api/admin/users").json()["users"]
    root = next(user for user in users if user["username"] == "root")
    root_id = int(root["user_id"])

    demote = client.patch(f"/api/admin/users/{root_id}", json={"role": "user"})
    assert demote.status_code == 400

    disable = client.patch(f"/api/admin/users/{root_id}", json={"is_active": False})
    assert disable.status_code == 400

    delete_self = client.delete(f"/api/admin/users/{root_id}")
    assert delete_self.status_code == 400
