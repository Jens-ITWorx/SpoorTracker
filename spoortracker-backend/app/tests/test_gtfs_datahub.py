from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def test_gtfs_status_reports_placeholder_capabilities(tmp_path):
    from app.gtfs import GTFSFeed

    feed = GTFSFeed(data_dir=tmp_path)
    status = feed.status()

    assert status["available"] is False
    assert status["mode"] == "placeholder"
    assert status["source"] == "placeholder_safe"
    assert status["capabilities"]["schedule_lookup"] is True
    assert status["capabilities"]["route_calculation"] is False
    assert "stops" in status["missing_required_tables"]
    assert status["quality"]


def test_gtfs_download_and_import_is_explicitly_skipped(tmp_path):
    from app.gtfs import GTFSFeed

    result = GTFSFeed(data_dir=tmp_path).download_and_import(force=True)

    assert result["ok"] is True
    assert result["status"] == "skipped"
    assert result["skipped"] is True
    assert "GTFS_FEED_PATH" in result["reason"] or "GTFS_FEED_URL" in result["reason"]


def test_datahub_status_summarizes_sources_for_admin(admin_api_client):
    response = admin_api_client.get("/api/datahub/status")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "ok"
    assert set(["backend", "realtime", "irail", "station_index", "traindb", "gtfs"]).issubset(payload["sources"].keys())
    assert payload["sources"]["gtfs"]["mode"] in {"active", "placeholder", "error"}
    assert any(check["id"] == "gtfs_complete" for check in payload["quality"])
    assert any(action["id"] == "gtfs_refresh" for action in payload["actions"])


def test_gtfs_schedule_returns_404_when_no_local_gtfs_database(tmp_path, monkeypatch):
    from app import deps
    from app.main import app

    monkeypatch.setattr(deps, "_DATA_DIR", str(tmp_path))
    client = TestClient(app)

    response = client.get("/api/gtfs/schedule/IC1234")

    assert response.status_code == 404
