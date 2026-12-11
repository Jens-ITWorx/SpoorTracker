import pytest

from app.services import train_service


@pytest.mark.unit
def test_train_detail_payload_shape():
    payload = {
        "service_id": "IC 123",
        "trip_date": "2026-04-19",
        "train_type": "IC",
        "direction": "Antwerpen-Centraal",
        "live": {
            "status": "running",
            "current_delay": 4,
            "current_stop": "Brussel-Centraal",
            "next_stop": "Mechelen",
            "progress_pct": 50,
            "last_left": 2,
            "total_stops": 4,
            "alerts": [],
            "stops": [
                {"station": "Brussel-Centraal"},
                {"station": "Mechelen"},
            ],
        },
        "composition": {
            "unit_count": 2,
            "units": [{"order": 1}, {"order": 2}],
            "total_seats_1": 10,
            "total_seats_2": 100,
            "has_bike": True,
            "has_toilet": True,
            "has_ac": True,
            "has_bar": False,
        },
        "insights": {"summary": {"total": 12}, "trend": {}, "recent_trips": []},
        "reliability": 88,
        "propagation": {},
        "timestamp": "2026-04-19T12:00:00+00:00",
    }

    data = train_service.get_train_detail_payload(payload)

    assert data["id"] == "IC 123"
    assert data["composition"]["unit_count"] == 2
    assert data["history"]["reliability_score"] == 88
    assert data["next_stop"] == "Mechelen"
    assert data["current_delay_min"] == 4
    assert data["delay_minutes"] == 4
    assert data["delay_seconds"] == 240


@pytest.mark.unit
def test_train_detail_payload_prefers_explicit_delay_units():
    payload = {
        "service_id": "IC 456",
        "live": {
            "status": "running",
            "current_delay": 999,
            "current_delay_min": 5,
            "delay_seconds": 300,
        },
        "composition": {},
        "insights": {},
    }

    data = train_service.get_train_detail_payload(payload)

    assert data["current_delay_min"] == 5
    assert data["delay_minutes"] == 5
    assert data["delay_seconds"] == 300


@pytest.mark.unit
def test_get_train_detail_calls_train_page(monkeypatch):
    import asyncio

    async def fake_get_train_page(service_id, trip_date=None):
        return {
            "service_id": service_id,
            "trip_date": trip_date or "2026-04-19",
            "train_type": "IC",
            "direction": "Antwerpen-Centraal",
            "live": {"status": "scheduled", "stops": []},
            "composition": {},
            "insights": {"summary": {}},
            "reliability": None,
            "propagation": {},
            "timestamp": "2026-04-19T12:00:00+00:00",
        }

    monkeypatch.setattr(train_service, "get_train_page", fake_get_train_page)
    data = asyncio.run(train_service.get_train_detail("IC 999"))

    assert data["service_id"] == "IC 999"
    assert data["status"] == "scheduled"


@pytest.mark.unit
def test_get_train_route_uses_lightweight_vehicle_payload(monkeypatch):
    import asyncio

    calls = []

    async def fake_fetch_vehicle(service_id, trip_date=None):
        calls.append(("vehicle", service_id, trip_date))
        return {
            "direction": "Oostende",
            "vehicleinfo": {"type": "IC"},
            "stops": [
                {"station": "Brussel-Zuid", "left": True, "departure_delay_min": 2},
                {"station": "Gent-Sint-Pieters", "left": False},
                {"station": "Oostende", "left": False},
            ],
        }

    def forbidden(*args, **kwargs):
        raise AssertionError("route endpoint must not load heavy train intelligence")

    monkeypatch.setattr(train_service, "fetch_vehicle", fake_fetch_vehicle)
    monkeypatch.setattr(train_service, "get_train_insights", forbidden)
    monkeypatch.setattr(train_service, "fetch_composition", forbidden)

    data = asyncio.run(train_service.get_train_route("BE.NMBS.1526", "2026-06-17"))

    assert calls == [("vehicle", "BE.NMBS.1526", "2026-06-17")]
    assert data["meta"]["contract"] == "train_route"
    assert data["availability"]["route"] is True
    assert data["availability"]["composition"] is False
    assert data["live"]["current_stop"] == "Brussel-Zuid"
    assert data["live"]["next_stop"] == "Gent-Sint-Pieters"
    assert len(data["stops"]) == 3
