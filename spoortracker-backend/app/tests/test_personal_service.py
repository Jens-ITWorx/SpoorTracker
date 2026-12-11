from pathlib import Path

import app.personal_db as personal_db
from app.services import personal_service


def test_personal_trip_crud(tmp_path, monkeypatch):
    db_path = tmp_path / "profile.db"
    monkeypatch.setattr(personal_db, "DB_PATH", db_path)
    personal_db.init_personal_db()

    created = personal_service.create_user_trip("u1", {
        "origin_name": "Gent-Sint-Pieters",
        "destination_name": "Brussel-Zuid",
        "trip_date": "2026-04-18",
        "planned_departure": "2026-04-18T08:00:00+02:00",
        "status": "planned",
    })
    assert created["trip_id"] > 0

    listed = personal_service.list_user_trips("u1", limit=10, offset=0)
    assert listed["meta"]["count"] == 1
    assert listed["data"][0]["origin_name"] == "Gent-Sint-Pieters"

    updated = personal_service.update_user_trip("u1", created["trip_id"], {"status": "completed", "delay_minutes": 4})
    assert updated["status"] == "completed"
    assert updated["delay_minutes"] == 4

    assert personal_service.delete_user_trip("u1", created["trip_id"]) is True
    assert personal_service.list_user_trips("u1", limit=10, offset=0)["meta"]["count"] == 0


def test_personal_dashboard_counts(tmp_path, monkeypatch):
    db_path = tmp_path / "profile.db"
    monkeypatch.setattr(personal_db, "DB_PATH", db_path)
    personal_db.init_personal_db()

    personal_service.create_user_trip("u2", {"origin_name": "A", "destination_name": "B", "delay_minutes": 3})
    personal_service.add_user_favorite("u2", {"favorite_type": "station", "station_name": "Gent"})
    personal_service.create_routine("u2", {"name": "Werk", "origin_name": "A", "destination_name": "B"})

    dashboard = personal_service.build_user_dashboard("u2")
    assert dashboard["ok"] is True
    assert dashboard["data"]["trip_count"] == 1
    assert dashboard["data"]["favorite_count"] == 1
    assert dashboard["data"]["routine_count"] == 1
