from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app import config
from app.build_info import IRAIL_USER_AGENT, REVISION, VERSION
from app.integrations import irail_client
from app.main import app
from app.services import admin_service, health_service


def test_build_identity_is_shared_across_runtime_surfaces():
    assert app.version == VERSION
    assert health_service.liveness_payload()["version"] == VERSION
    assert health_service.liveness_payload()["revision"] == REVISION
    assert admin_service.health_payload()["version"] == VERSION
    assert admin_service.system_status_payload()["version"] == VERSION
    assert config.IRAIL_UA == IRAIL_USER_AGENT
    assert irail_client.DEFAULT_HEADERS["User-Agent"] == IRAIL_USER_AGENT

    with TestClient(app) as client:
        response = client.get("/api/auth/me")
    assert response.headers["x-spoortrack-version"] == VERSION


def test_package_metadata_matches_runtime_version():
    repo_root = Path(__file__).resolve().parents[3]
    package = json.loads((repo_root / "package.json").read_text(encoding="utf-8"))
    assert package["version"] == VERSION


def test_runtime_modules_do_not_embed_competing_version_literals():
    app_root = Path(__file__).resolve().parents[1]
    runtime_modules = (
        Path(config.__file__),
        Path(irail_client.__file__),
        Path(admin_service.__file__),
        Path(health_service.__file__),
        app_root / "main.py",
    )
    for path in runtime_modules:
        text = path.read_text(encoding="utf-8")
        assert '"4.0.0"' not in text, path
        assert "SpoorTrack/4.2" not in text, path
