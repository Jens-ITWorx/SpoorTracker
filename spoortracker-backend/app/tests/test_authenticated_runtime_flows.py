from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app import auth
from app.tests.auth_helpers import authenticate_test_client


def test_authenticated_user_trip_flow_initializes_personal_schema():
    username="trip-flow-user"; password="tripFlowPass123"
    with TestClient(app) as client:
        auth.create_user(username,password,role="user"); login=client.post("/api/auth/login",json={"username":username,"password":password}); assert login.status_code==200,login.text
        initial=client.get("/api/user/trips"); assert initial.status_code==200,initial.text; assert "data" in initial.json()
        created=client.post("/api/user/trips",json={"origin_name":"Brussel-Centraal","destination_name":"Gent-Sint-Pieters","trip_date":"2026-06-09","planned_departure":"08:15","source":"user"}); assert created.status_code==200,created.text
        created_payload=created.json(); created_trip=created_payload.get("data") or created_payload.get("trip") or created_payload; trip_id=created_trip.get("trip_id"); assert trip_id
        detail=client.get(f"/api/user/trips/{trip_id}"); assert detail.status_code==200,detail.text; detail_payload=detail.json(); detail_trip=detail_payload.get("data") or detail_payload.get("trip") or detail_payload; assert detail_trip.get("route_label")=="Brussel-Centraal → Gent-Sint-Pieters"

def test_system_status_requires_admin_and_query_key_cannot_unlock_it():
    with TestClient(app) as client:
        public_status=client.get("/api/system/status"); query_status=client.get("/api/system/status?admin_key=nope"); assert public_status.status_code==401; assert query_status.status_code==401
        authenticate_test_client(client,role="admin"); admin_status=client.get("/api/system/status"); assert admin_status.status_code==200; payload=admin_status.json(); assert "data_dir" in payload; assert "db" in payload

def test_datahub_status_requires_admin():
    with TestClient(app) as client:
        assert client.get("/api/datahub/status").status_code==401; authenticate_test_client(client,role="admin"); response=client.get("/api/datahub/status"); assert response.status_code==200; payload=response.json(); assert payload.get("status")=="ok"; assert "sources" in payload

def test_smart_alerts_endpoint_returns_payload_for_authenticated_user():
    from app.routers import auth as auth_router
    username="smart-alerts-user"; password="smartAlertsPass123"
    with TestClient(app) as client:
        auth.create_user(username,password,role="user"); auth_router._login_attempts.clear(); login=client.post("/api/auth/login",json={"username":username,"password":password}); assert login.status_code==200,login.text
        response=client.get("/api/alerts/smart"); assert response.status_code==200,response.text; payload=response.json(); assert "alerts" in payload; assert "counts" in payload
