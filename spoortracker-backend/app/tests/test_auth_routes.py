from __future__ import annotations

from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pathlib import Path
import importlib
import uuid

import pytest


@pytest.fixture
def auth_client(tmp_path):
    """
    Lightweight auth-only app for endpoint smoke tests.
    This avoids side effects from global startup jobs in app.main.
    """
    auth_mod = importlib.import_module("app.auth")
    auth_router = importlib.import_module("app.routers.auth")
    original_db_path = auth_mod.AUTH_DB_PATH

    auth_mod.AUTH_DB_PATH = str(Path(tmp_path) / f"auth-{uuid.uuid4().hex}.db")
    auth_mod.init_auth_db()

    app = FastAPI()
    app.include_router(auth_router.router)
    client = TestClient(app)
    try:
        yield client, auth_mod
    finally:
        auth_mod.AUTH_DB_PATH = original_db_path


def _login(client: TestClient, username: str, password: str):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_auth_login_smoke_and_me(auth_client):
    client, auth_mod = auth_client

    user = auth_mod.create_user("user-smoke", "smokePass123")
    assert user["username"] == "user-smoke"

    login = _login(client, "user-smoke", "smokePass123")
    assert login.status_code == 200
    assert login.json().get("ok") is True
    assert auth_mod.SESSION_COOKIE in login.headers.get("set-cookie", "")

    me = client.get("/api/auth/me")
    payload = me.json()
    assert me.status_code == 200
    assert payload.get("authenticated") is True
    assert payload.get("username") == "user-smoke"


def test_auth_logout_sets_guest(auth_client):
    client, auth_mod = auth_client

    user = auth_mod.create_user("logout-user", "logoutPass123")
    _ = _login(client, "logout-user", "logoutPass123")

    logged_out = client.post("/api/auth/logout")
    assert logged_out.status_code == 200
    assert logged_out.json() == {"ok": True}

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json().get("authenticated") is False


def test_auth_wrong_login_does_not_500(auth_client):
    client, auth_mod = auth_client
    auth_mod.create_user("wrong-user", "wrongPass123")

    wrong = _login(client, "wrong-user", "bad-password")
    assert wrong.status_code in {401, 429}
    assert wrong.status_code != 500


def test_auth_change_password_happy_and_invalid_payload(auth_client):
    client, auth_mod = auth_client
    auth_mod.create_user("pwd-user", "oldPass123")

    login = _login(client, "pwd-user", "oldPass123")
    assert login.status_code == 200

    change = client.post(
        "/api/auth/change-password",
        json={"current_password": "oldPass123", "new_password": "newPass123"},
    )
    assert change.status_code == 200
    assert change.json().get("ok") is True

    changed = _login(client, "pwd-user", "oldPass123")
    assert changed.status_code == 401

    re_login = _login(client, "pwd-user", "newPass123")
    assert re_login.status_code == 200

    invalid = client.post(
        "/api/auth/change-password",
        json={"current_password": "newPass123", "new_password": "short"},
    )
    assert invalid.status_code == 422


def test_route_registry_has_no_duplicate_method_path_pairs():
    main_app = importlib.import_module("app.main").app
    seen = {}
    duplicates = {}
    for route in main_app.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in route.methods or []:
            if method in {"HEAD", "OPTIONS"}:
                continue
            key = (method, route.path)
            duplicates.setdefault(key, []).append(route.name)

    dupes = {key: names for key, names in duplicates.items() if len(names) > 1}
    assert not dupes, f"Duplicate (method, path) geregistreerd: {dupes}"
