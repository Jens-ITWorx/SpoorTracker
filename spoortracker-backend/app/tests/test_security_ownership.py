from __future__ import annotations
from datetime import datetime,timedelta
import json,uuid
from fastapi.testclient import TestClient
from app import auth
from app.deps import profile_store
from app.main import app
from app.services import personal_service

def _new_user(prefix:str):
    suffix=uuid.uuid4().hex[:10]; return auth.create_user(f"{prefix}-{suffix}",f"Strong-{suffix}-Pass9")

def _session_client(client:TestClient,user_id:int)->str:
    token=auth.create_session(user_id); client.cookies.set(auth.SESSION_COOKIE,token); return token

def test_session_database_never_stores_raw_bearer_token():
    auth.init_auth_db(); user=_new_user("session-hash"); token=auth.create_session(user["id"])
    with auth._auth_conn() as conn: stored=conn.execute("SELECT token FROM sessions WHERE user_id=? ORDER BY created_at DESC LIMIT 1",(user["id"],)).fetchone()[0]
    assert stored!=token; assert len(stored)==64; assert auth.get_session_user(token)["id"]==user["id"]

def test_hashed_session_cleanup_removes_expired_without_raw_token_storage():
    auth.init_auth_db(); user=_new_user("session-expire"); token=auth.create_session(user["id"]); assert auth.get_session_user(token) is not None
    with auth._auth_conn() as conn: conn.execute("UPDATE sessions SET expires_at=? WHERE user_id=?",((datetime.now()-timedelta(days=1)).isoformat(),user["id"])); conn.commit()
    assert auth.cleanup_sessions()>=1; assert auth.get_session_user(token) is None

def test_guest_client_id_cannot_select_authenticated_profile_namespace():
    with TestClient(app) as client:
        user=_new_user("profile-owner"); owner_key=f"user:{user['id']}"; profile_store.set_section(owner_key,"my_line",{"private_marker":"owner-only"}); guest=client.get("/api/profile",headers={"X-Client-Id":owner_key}); assert guest.status_code==401; _session_client(client,user["id"]); authenticated=client.get("/api/profile",headers={"X-Client-Id":"attacker-controlled"}); assert authenticated.status_code==200; auth_payload=authenticated.json(); assert auth_payload["client_id"]==owner_key; assert auth_payload["my_line"]["private_marker"]=="owner-only"

def test_user_trip_export_and_personal_report_are_user_scoped():
    with TestClient(app) as client:
        user_a=_new_user("export-a"); user_b=_new_user("export-b"); personal_service.create_user_trip(str(user_a["id"]),{"origin_name":"A-Origin","destination_name":"A-Destination","trip_date":"2026-08-20","planned_departure":"08:00"}); personal_service.create_user_trip(str(user_b["id"]),{"origin_name":"B-Origin","destination_name":"B-Destination","trip_date":"2026-08-20","planned_departure":"09:00"}); _session_client(client,user_a["id"]); exported=client.get("/api/user/trips/export/json"); assert exported.status_code==200; payload=json.loads(exported.text); text=json.dumps(payload); assert "A-Origin" in text; assert "B-Origin" not in text; report=client.get("/api/reports/personal?from_date=2026-08-01&to_date=2026-08-31"); assert report.status_code==200; report_text=json.dumps(report.json()); assert "A-Origin" in report_text; assert "B-Origin" not in report_text; legacy_export=client.get("/api/export/csv"); assert legacy_export.status_code==403

def test_user_cannot_patch_another_users_trip_by_numeric_id():
    with TestClient(app) as client:
        user_a=_new_user("patch-a"); user_b=_new_user("patch-b"); trip_b=personal_service.create_user_trip(str(user_b["id"]),{"origin_name":"Private-B-Origin","destination_name":"Private-B-Destination","trip_date":"2026-08-21","planned_departure":"10:00","notes":"unchanged"}); _session_client(client,user_a["id"]); response=client.patch(f"/api/user/trips/{trip_b['trip_id']}",json={"notes":"stolen"}); assert response.status_code==404; still_b=personal_service.get_user_trip(str(user_b["id"]),trip_b["trip_id"]); assert still_b is not None; assert still_b["notes"]=="unchanged"; assert personal_service.get_user_trip(str(user_a["id"]),trip_b["trip_id"]) is None

def test_notes_only_patch_preserves_existing_status():
    with TestClient(app) as client:
        user=_new_user("patch-status"); trip=personal_service.create_user_trip(str(user["id"]),{"origin_name":"Status-Origin","destination_name":"Status-Destination","trip_date":"2026-08-22","planned_departure":"11:00","status":"completed","notes":"before"}); _session_client(client,user["id"]); response=client.patch(f"/api/user/trips/{trip['trip_id']}",json={"notes":"after"}); assert response.status_code==200; updated=personal_service.get_user_trip(str(user["id"]),trip["trip_id"]); assert updated is not None; assert updated["notes"]=="after"; assert updated["status"]=="completed"
