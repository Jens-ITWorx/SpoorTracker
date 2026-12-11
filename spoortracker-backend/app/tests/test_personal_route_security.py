from fastapi.testclient import TestClient

from app.main import app


def test_stored_profile_routes_require_authentication():
    with TestClient(app) as client:
        assert client.get("/api/profile", headers={"X-Client-Id": "someone-else"}).status_code == 401
        assert client.get("/api/my-line", headers={"X-Client-Id": "someone-else"}).status_code == 401
        assert client.post("/api/my-line", json={"from": "A"}).status_code == 401


def test_my_line_accepts_only_bounded_objects(authenticated_api_client):
    assert authenticated_api_client.post("/api/my-line", json=["not", "an", "object"]).status_code == 400
    oversized = {"note": "x" * (17 * 1024)}
    assert authenticated_api_client.post("/api/my-line", json=oversized).status_code == 413
    response = authenticated_api_client.post("/api/my-line", json={"from": "Brussel", "to": "Gent"})
    assert response.status_code == 200
