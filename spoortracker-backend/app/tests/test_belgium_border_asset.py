from fastapi.testclient import TestClient

from app.main import app


def test_belgium_border_asset_is_available_and_uses_lat_lon_order():
    with TestClient(app) as client:
        response = client.get("/api/belgium-border")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["count"] == len(payload["coords"])
    assert payload["count"] >= 4
    for lat, lon in payload["coords"]:
        assert 49.0 <= float(lat) <= 52.3
        assert 2.0 <= float(lon) <= 6.8
