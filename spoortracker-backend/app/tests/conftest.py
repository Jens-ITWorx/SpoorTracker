"""
SpoorTrack pytest configuratie.
Zorgt ervoor dat de project root op sys.path staat zodat alle tests
portable zijn ongeacht vanwaar pytest gestart wordt.
"""
import sys
import os
import tempfile
from pathlib import Path

# Project root = 2 levels up van tests/
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

# Keep pytest runtime databases/logs outside the repository, even when a
# developer shell has DATA_DIR/SPOORTRACK_DATA_DIR pointed at local dev data.
os.environ["SPOORTRACK_DATA_DIR"] = tempfile.mkdtemp(prefix="spoortracker-test-data-")
os.environ.setdefault("SPOORTRACK_DISABLE_BACKGROUND_JOBS", "true")


def pytest_configure(config):
    """Registreer custom markers."""
    config.addinivalue_line("markers", "slow: trage tests (overgeslagen met -m 'not slow')")
    config.addinivalue_line("markers", "integration: tests die echte DB vereisen")
    config.addinivalue_line("markers", "unit: pure unit tests zonder I/O")


import pytest
from fastapi.testclient import TestClient


def _authenticated_api_client(tmp_path: Path, *, role: str):
    """Yield a full-app client backed by an isolated authenticated session."""
    from app import auth as auth_mod
    from app.main import app

    original_db_path = auth_mod.AUTH_DB_PATH
    auth_mod.AUTH_DB_PATH = str(tmp_path / f"auth-{role}.db")
    try:
        auth_mod.init_auth_db()
        user = auth_mod.create_user(
            f"contract-{role}",
            "fixturePass123",
            role=role,
        )
        token = auth_mod.create_session(user["id"])
        with TestClient(app) as client:
            client.cookies.set(auth_mod.SESSION_COOKIE, token)
            yield client
    finally:
        auth_mod.AUTH_DB_PATH = original_db_path


@pytest.fixture
def authenticated_api_client(tmp_path):
    yield from _authenticated_api_client(tmp_path, role="user")


@pytest.fixture
def admin_api_client(tmp_path):
    yield from _authenticated_api_client(tmp_path, role="admin")


@pytest.fixture(autouse=True)
def _reset_live_map_state():
    """Voorkom dat warme kaartpayloads/inflight-taken tussen tests lekken."""
    try:
        from app.services.stations import station_core
        station_core._last_map_payload.clear()
        station_core._live_map_inflight.clear()
        station_core._map_vehicle_context_inflight.clear()
    except Exception:
        pass
    yield
