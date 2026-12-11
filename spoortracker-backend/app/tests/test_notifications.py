"""In-app meldingen voor favoriete trajecten en treinen."""
from __future__ import annotations

import asyncio
import json

from app.services import notifications_service as ns

NOW = 1_800_000_000


def _dep(number: str, minutes_from_now: int, delay_s: int = 0, canceled: str = "0", platform: str = "4"):
    return {
        "vehicle": f"BE.NMBS.IC{number}",
        "vehicleinfo": {"number": number, "shortname": f"IC {number}"},
        "time": str(NOW + minutes_from_now * 60),
        "delay": str(delay_s),
        "canceled": canceled,
        "platform": platform,
    }


def test_favorite_route_reads_metadata_and_label():
    assert ns.favorite_route({"origin": "Gent-Sint-Pieters", "destination": "Brussel-Zuid"}) == ("Gent-Sint-Pieters", "Brussel-Zuid")
    meta = {"metadata_json": json.dumps({"origin": "Leuven", "destination": "Hasselt"}), "origin": "", "destination": ""}
    assert ns.favorite_route(meta) == ("Leuven", "Hasselt")
    assert ns.favorite_route({"label": "Brugge → Oostende"}) == ("Brugge", "Oostende")
    assert ns.favorite_route({"label": "Gent-Sint-Pieters", "station_name": "Gent-Sint-Pieters"}) is None


def test_route_notifications_only_delayed_or_canceled_trains_on_the_route():
    deps = [
        _dep("1832", 20, delay_s=420),       # op traject, +7 → melding
        _dep("1833", 25, delay_s=120),       # op traject, +2 → geen
        _dep("9999", 30, delay_s=900),       # ander traject → geen
        _dep("1834", 40, canceled="1"),      # afgeschaft → melding
        _dep("1835", 200, delay_s=900),      # buiten 2 uur → geen
        _dep("1836", -20, delay_s=900),      # al vertrokken → geen
    ]
    items = ns.route_notifications("Gent-Sint-Pieters", "Brussel-Zuid", deps, {"1832", "1833", "1834", "1835", "1836"}, now_ts=NOW)
    assert [i["title"] for i in items] == ["IC 1832 vertrekt +7 min", "IC 1834 afgeschaft"]
    assert items[0]["level"] == "warning" and items[1]["level"] == "critical"
    assert "spoor 4" in items[0]["body"]


def test_notification_id_changes_when_delay_crosses_a_threshold():
    numbers = {"1832"}
    seven = ns.route_notifications("A", "B", [_dep("1832", 20, delay_s=420)], numbers, now_ts=NOW)[0]["id"]
    eight = ns.route_notifications("A", "B", [_dep("1832", 20, delay_s=480)], numbers, now_ts=NOW)[0]["id"]
    twelve = ns.route_notifications("A", "B", [_dep("1832", 20, delay_s=720)], numbers, now_ts=NOW)[0]["id"]
    assert seven == eight != twelve


def test_train_notification_uses_first_upcoming_stop():
    payload = {
        "vehicle": "BE.NMBS.IC404",
        "vehicleinfo": {"shortname": "IC 404"},
        "stops": {"stop": [
            {"station": "Kortrijk", "left": "1", "departureDelay": "0", "scheduledDepartureTime": str(NOW - 600)},
            {"station": "Waregem", "left": "0", "departureDelay": "540", "scheduledDepartureTime": str(NOW + 300)},
            {"station": "Leuven", "left": "0", "scheduledArrivalTime": str(NOW + 3600)},
        ]},
    }
    item = ns.train_notification("IC404", payload, now_ts=NOW)
    assert item and item["title"] == "IC 404 +9 min" and "Waregem" in item["body"]
    payload["stops"]["stop"][1]["departureDelay"] = "60"
    assert ns.train_notification("IC404", payload, now_ts=NOW) is None


def test_build_notifications_combines_sources_and_survives_failures(monkeypatch):
    ns._result_cache.clear()
    monkeypatch.setattr(ns, "route_train_numbers", lambda db, o, d: {"1832"} if o == "A" else {"1"})
    monkeypatch.setattr(ns.time, "time", lambda: NOW)

    favorites = [
        {"origin": "A", "destination": "B"},
        {"origin": "C", "destination": "D"},     # liveboard faalt → partial
        {"label": "IC 404", "vehicle_id": "BE.NMBS.IC404"},
    ]

    async def liveboard(station):
        if station == "C":
            raise RuntimeError("iRail 504")
        return [_dep("1832", 15, delay_s=900)]

    async def vehicle(ref):
        return {}

    result = asyncio.run(ns.build_notifications(
        "7", traindb=None, list_favorites=lambda uid: favorites,
        fetch_liveboard_raw=liveboard, fetch_vehicle_payload=vehicle,
    ))
    assert result["count"] == 1 and result["items"][0]["level"] == "critical"
    assert result["watching"] == {"routes": 2, "trains": 1}
    assert result["partial"] is True


def test_guest_gets_empty_notifications():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routers.user import router

    app = FastAPI()
    app.include_router(router)
    body = TestClient(app).get("/api/user/notifications").json()
    assert body["data"]["items"] == [] and body["meta"]["source"] == "guest"


def test_route_train_numbers_from_history(tmp_path, monkeypatch):
    from app.traindb import TrainDB

    ns._route_trains_cache.clear()
    db = TrainDB(data_dir=str(tmp_path))
    ts = NOW
    with db._conn() as conn:
        for trip_id, number, stops in ((1, "1832", ["Gent-Sint-Pieters", "Brussel-Zuid"]), (2, "500", ["Brussel-Zuid", "Gent-Sint-Pieters"])):
            conn.execute(
                "INSERT INTO trips (trip_id, vehicle_id, shortname, train_number, train_type, trip_date, first_seen, last_seen)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (trip_id, f"BE.NMBS.IC{number}", f"IC {number}", number, "IC", "2026-11-19", "x", "x"),
            )
            for seq, name in enumerate(stops):
                conn.execute(
                    "INSERT INTO trip_stops (departure_connection, trip_id, stop_seq, station_id, standard_name, sched_dep_ts, updated_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (f"c{trip_id}{seq}", trip_id, seq, name, name, ts, "x"),
                )
    monkeypatch.setattr(ns.time, "time", lambda: NOW)
    assert ns.route_train_numbers(db, "Gent-Sint-Pieters", "Brussel-Zuid") == {"1832"}
