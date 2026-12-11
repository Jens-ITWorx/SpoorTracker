import pytest

from app.services import train_service
from app.services.stations import station_core


@pytest.mark.unit
def test_train_detail_payload_exposes_availability_when_sections_missing():
    payload = {
        "service_id": "IC 404",
        "trip_date": "2026-06-08",
        "live": {"status": "scheduled", "stops": []},
        "composition": {},
        "insights": {},
        "reliability": None,
        "propagation": {},
    }

    data = train_service.get_train_detail_payload(payload)

    assert data["availability"]["identity"] is True
    assert data["availability"]["stops"] is False
    assert data["availability"]["composition"] is False
    assert "stops" in data["missing_reasons"]
    assert "composition" in data["missing_reasons"]
    assert any(m["section"] == "stops" for m in data["messages"])


@pytest.mark.unit
def test_train_detail_payload_preserves_available_sections():
    payload = {
        "service_id": "IC 123",
        "live": {"status": "running", "stops": [{"station": "Brussel-Centraal"}]},
        "stops": [{"station": "Brussel-Centraal"}],
        "composition": {"unit_count": 1, "units": [{"order": 1}]},
        "insights": {"summary": {"total": 10}},
        "reliability": 92,
        "propagation": {"items": [1]},
    }

    data = train_service.get_train_detail_payload(payload)

    assert data["availability"]["stops"] is True
    assert data["availability"]["composition"] is True
    assert data["availability"]["insights"] is True
    assert data["availability"]["reliability"] is True
    assert "stops" not in data["missing_reasons"]


@pytest.mark.unit
def test_station_availability_contract_for_empty_station_payload():
    availability, reasons, messages = station_core._station_availability(
        live_data={"departures": [], "arrivals": []},
        geo={},
        facilities={"available_services": []},
        summary={},
        runtime_context={"trains": [], "insights": {"active_count": 0}},
        alerts=[],
    )

    assert availability["identity"] is True
    assert availability["liveboard"] is False
    assert availability["geo"] is False
    assert availability["facilities"] is False
    assert "liveboard" in reasons
    assert any(m["section"] == "runtime" for m in messages)
