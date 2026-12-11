from __future__ import annotations
from fastapi.testclient import TestClient
from app.main import app
from app.services.stats import stats_reports

def test_legacy_rapport_is_public_network_only(monkeypatch):
    def forbidden_personal_store(*_args,**_kwargs): raise AssertionError("public legacy rapport must never read the global personal TripStore")
    monkeypatch.setattr(stats_reports.store,"get_trips",forbidden_personal_store)
    with TestClient(app) as client: response=client.get("/api/rapport?from_date=2026-01-01&to_date=2026-01-31")
    assert response.status_code==200; payload=response.json(); assert payload["data_source"]=="national_db"; assert payload["meta"]["contract"]=="rapport_legacy"; assert payload["meta"]["report_type"]=="network"; assert isinstance(payload["summary"],dict); assert payload["total_trips"]==payload["meta"]["records_considered"]

def test_legacy_rapport_rejects_ambiguous_route_filter_for_public_contract():
    with TestClient(app) as client: response=client.get("/api/rapport?route=Brussel-Centraal%20%E2%86%92%20Gent-Sint-Pieters")
    assert response.status_code==422; assert "/api/reports/route" in response.text

def test_personal_report_stays_authenticated():
    with TestClient(app) as client: response=client.get("/api/reports/personal?days=30")
    assert response.status_code==401
