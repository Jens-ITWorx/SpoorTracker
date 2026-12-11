import app.personal_db as personal_db
from app.services import personal_service


def _prepare(tmp_path, monkeypatch):
    db_path = tmp_path / "profile.db"
    monkeypatch.setattr(personal_db, "DB_PATH", db_path)
    personal_db.init_personal_db()


def test_user_trip_accepts_current_frontend_fields(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)

    created = personal_service.create_user_trip("u-r7", {
        "origin_name": "Gent-Sint-Pieters",
        "destination_name": "Brussel-Centraal",
        "trip_date": "2026-06-08",
        "planned_departure": "08:12",
        "vehicle_id": "BE.NMBS.IC1234",
        "train_type": "IC",
        "notes": "werkrit",
        "source": "manual",
    })

    assert created["origin_name"] == "Gent-Sint-Pieters"
    assert created["destination_name"] == "Brussel-Centraal"
    assert created["planned_departure"] == "08:12"
    assert created["departure_display"] == "08:12"
    assert created["completeness"] == "complete"
    assert created["availability"]["route"] is True
    assert created["availability"]["timing"] is True
    assert created["can_open_train_detail"] is True


def test_user_trip_legacy_aliases_are_normalised(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)

    created = personal_service.create_user_trip("u-r7", {
        "origin": "Antwerpen-Centraal",
        "destination": "Mechelen",
        "date": "2026-06-09",
        "departure_time": "2026-06-09T09:15:00+02:00",
        "train_id": "BE.NMBS.L5678",
        "note": "legacy client",
    })

    assert created["origin_name"] == "Antwerpen-Centraal"
    assert created["destination_name"] == "Mechelen"
    assert created["trip_date"] == "2026-06-09"
    assert created["planned_departure"] == "2026-06-09T09:15:00+02:00"
    assert created["departure_display"] == "09:15"
    assert created["vehicle_id"] == "BE.NMBS.L5678"
    assert created["completeness"] == "complete"


def test_incomplete_user_trip_reports_missing_reasons(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)

    created = personal_service.create_user_trip("u-r7", {
        "origin_name": "Leuven",
        "source": "mail",
    })

    assert created["completeness"] == "partial"
    assert created["availability"]["route"] is False
    assert "destination" in created["missing_reasons"]
    assert "timing" in created["missing_reasons"]
    assert created["messages"]
    assert created["can_open_train_detail"] is False

    listed = personal_service.list_user_trips("u-r7", limit=10)
    assert listed["meta"]["partial_count"] == 1
    assert listed["data"][0]["route_label"] == "Leuven"


def test_favorite_contract_includes_domain_fields(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)

    fav = personal_service.add_user_favorite("u-r7", {
        "favorite_type": "route",
        "label": "Werkroute",
        "origin_name": "Gent-Sint-Pieters",
        "destination_name": "Brussel-Centraal",
        "meta": {"source": "planner"},
    })
    assert fav["label"] == "Werkroute"

    rows = personal_service.list_user_favorites("u-r7", favorite_type="route")
    assert rows[0]["domain_type"] == "favorite"
    assert rows[0]["availability"]["route"] is True
    assert rows[0]["origin"] == "Gent-Sint-Pieters"
    assert rows[0]["destination"] == "Brussel-Centraal"


def test_user_trip_detail_reuses_presented_domain_contract(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)

    created = personal_service.create_user_trip("u-r8", {
        "origin_name": "Brussel-Centraal",
        "destination_name": "Namen",
        "trip_date": "2026-06-10",
        "planned_departure": "10:44",
        "source": "planner",
    })
    detail = personal_service.get_user_trip("u-r8", created["trip_id"])

    assert detail is not None
    assert detail["trip_id"] == created["trip_id"]
    assert detail["domain_type"] == "user_trip"
    assert detail["route_label"] == "Brussel-Centraal → Namen"
    assert detail["availability"]["route"] is True
    assert detail["availability"]["timing"] is True
    assert "missing_reasons" in detail
    assert personal_service.get_user_trip("other-user", created["trip_id"]) is None


def test_planner_saved_user_trip_preserves_segments_and_score(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)

    created = personal_service.create_user_trip("u-r28", {
        "origin_name": "Brussel-Centraal",
        "destination_name": "Gent-Sint-Pieters",
        "trip_date": "2026-06-12",
        "planned_departure": "08:10",
        "planned_arrival": "08:46",
        "source": "planner",
        "segments": [
            {
                "segment_index": 1,
                "from": "Brussel-Centraal",
                "to": "Gent-Sint-Pieters",
                "departure_time": "08:10",
                "arrival_time": "08:46",
                "train_id": "BE.NMBS.IC.1234",
                "train_number": "IC 1234",
                "train_type": "IC",
                "delay_minutes": 3,
                "runtime_matched": True,
            }
        ],
        "planner_score": {
            "version": "planner_score_v1",
            "overall": 87,
            "score_label": "Sterk aanbevolen",
            "components": {"speed": 90, "reliability": 85, "transfer": 100, "comfort": 90, "live": 80},
        },
        "planner_context": {"travel_mode": "depart", "sort_by": "reliable", "saved_from": "planner_result"},
    })

    assert created["availability"]["segments"] is True
    assert created["availability"]["planner_score"] is True
    assert created["segment_count"] == 1
    assert created["segments"][0]["from"] == "Brussel-Centraal"
    assert created["segments"][0]["to"] == "Gent-Sint-Pieters"
    assert created["segments"][0]["delay_minutes"] == 3
    assert created["planner_score"]["overall"] == 87
    assert created["planner_context"]["saved_from"] == "planner_result"

    detail = personal_service.get_user_trip("u-r28", created["trip_id"])
    assert detail is not None
    assert detail["segments"][0]["train_number"] == "IC 1234"
    assert detail["planner_score"]["score_label"] == "Sterk aanbevolen"
    assert "segments" not in detail["missing_reasons"]
