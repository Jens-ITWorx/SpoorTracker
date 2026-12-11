from __future__ import annotations

import zipfile
from pathlib import Path


def _write_minimal_gtfs_zip(path: Path) -> Path:
    files = {
        "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\nS1,Brussel-Centraal,50.845,4.357\nS2,Gent-Sint-Pieters,51.036,3.710\n",
        "routes.txt": "route_id,route_short_name,route_long_name,route_type\nIC,IC,InterCity,2\n",
        "trips.txt": "route_id,service_id,trip_id,trip_headsign,trip_short_name\nIC,WK,T1,Gent-Sint-Pieters,IC1234\n",
        "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\nT1,08:00:00,08:02:00,S1,1\nT1,08:35:00,08:36:00,S2,2\n",
        "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nWK,1,1,1,1,1,0,0,20260101,20261231\n",
        "feed_info.txt": "feed_publisher_name,feed_publisher_url,feed_lang,feed_start_date,feed_end_date,feed_version\nSpoorTracker Test,https://example.invalid,nl,20260101,20261231,test\n",
    }
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return path


def test_gtfs_imports_local_zip_and_exposes_status(tmp_path):
    from app.gtfs import GTFSFeed

    feed_zip = _write_minimal_gtfs_zip(tmp_path / "gtfs.zip")
    feed = GTFSFeed(data_dir=tmp_path)

    result = feed.download_and_import(force=True, source_path=feed_zip)

    assert result["ok"] is True
    assert result["status"] == "imported"
    assert result["counts"]["stops"] == 2
    assert result["counts"]["trips"] == 1
    assert result["counts"]["stop_times"] == 2

    status = feed.status()
    assert status["available"] is True
    assert status["mode"] == "active"
    assert status["counts"]["stops"] == 2
    assert status["service_calendar"]["start_date"] == "20260101"
    assert status["service_calendar"]["end_date"] == "20261231"
    assert status["capabilities"]["import"] is True


def test_gtfs_schedule_lookup_uses_imported_feed(tmp_path):
    from app.gtfs import GTFSFeed

    feed_zip = _write_minimal_gtfs_zip(tmp_path / "gtfs.zip")
    feed = GTFSFeed(data_dir=tmp_path)
    assert feed.download_and_import(force=True, source_path=feed_zip)["ok"] is True

    schedule = feed.get_trip_schedule("IC1234")

    assert len(schedule) == 2
    assert schedule[0]["stop_name"] == "Brussel-Centraal"
    assert schedule[1]["stop_name"] == "Gent-Sint-Pieters"
    assert schedule[0]["route_short_name"] == "IC"


def test_gtfs_import_reports_missing_required_files(tmp_path):
    from app.gtfs import GTFSFeed

    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("stops.txt", "stop_id,stop_name\nS1,Test\n")

    result = GTFSFeed(data_dir=tmp_path).download_and_import(force=True, source_path=bad_zip)

    assert result["ok"] is False
    assert result["status"] == "error"
    assert "mist vereiste bestanden" in result["error"]


def test_gtfs_refresh_without_source_returns_immediate_skipped_result(tmp_path, monkeypatch):
    from app import deps
    from app.services import admin_service

    monkeypatch.setenv("GTFS_FEED_PATH", "")
    monkeypatch.setenv("GTFS_FEED_URL", "")
    monkeypatch.setattr(deps, "_DATA_DIR", str(tmp_path))

    result = admin_service.refresh_gtfs(force=True, background_tasks=object())

    assert result["ok"] is True
    assert result["status"] == "skipped"
    assert result["source_configured"] is False
    assert result["result"]["skipped"] is True


def test_gtfs_rejects_unsafe_zip_expansion(tmp_path, monkeypatch):
    from app import gtfs as gtfs_module

    monkeypatch.setattr(gtfs_module, "GTFS_MAX_COMPRESSION_RATIO", 2)
    archive = tmp_path / "bomb.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("stops.txt", "A" * 10000)
    result = gtfs_module.GTFSFeed(data_dir=tmp_path).download_and_import(force=True, source_path=archive)
    assert result["ok"] is False
    assert "compression ratio" in result["error"]
