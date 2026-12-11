from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.provenance import build_provenance


def test_build_provenance_derives_freshness_and_quality():
    provenance = build_provenance(
        source="runtime_registry",
        data_status="live",
        upstream_status="ok",
        count=12,
        contract="map_live",
    )

    assert provenance["source"] == "runtime_registry"
    assert provenance["freshness"] == "live"
    assert provenance["quality"] == "complete"
    assert provenance["contract"] == "map_live"
    assert provenance["generated_at"]


def test_map_live_exposes_provenance_contract():
    with TestClient(app) as client:
        payload = client.get("/api/map/live?limit=5").json()

    provenance = (payload.get("meta") or {}).get("provenance") or (payload.get("stats") or {}).get("provenance")
    assert provenance, payload
    assert provenance["source"]
    assert provenance["freshness"] in {"live", "recent", "stale", "snapshot", "empty", "unavailable", "unknown"}
    assert provenance["quality"] in {"complete", "partial", "empty", "unavailable", "unknown"}
    assert provenance["contract"] == "map_live"


def test_national_board_exposes_provenance_contract():
    with TestClient(app) as client:
        payload = client.get("/api/board/national?limit=5").json()

    provenance = payload["meta"].get("provenance")
    assert provenance, payload
    assert provenance["contract"] == "national_board"
    assert payload["meta"].get("freshness") == provenance["freshness"]
    assert payload["meta"].get("quality") == provenance["quality"]


def test_rapport_exposes_source_provenance():
    with TestClient(app) as client:
        payload = client.get("/api/rapport?days=30").json()

    meta = payload.get("meta") or {}
    provenance = meta.get("provenance")
    assert provenance, payload
    assert provenance["contract"] == "rapport_legacy"
    assert meta["records_considered"] == payload["total_trips"]
    assert meta["report_type"] in {"network", "personal"}


def test_planner_connections_exposes_provenance_contract(monkeypatch):
    from app.services.planner import planner_connections

    async def fake_fetch_connections(*args, **kwargs):
        return []

    monkeypatch.setattr(planner_connections, "fetch_connections", fake_fetch_connections)
    monkeypatch.setattr(planner_connections, "get_last_upstream_error", lambda source="connections": None)

    import asyncio
    payload = asyncio.run(planner_connections.get_connections_payload("Brussel-Centraal", "Gent-Sint-Pieters"))

    provenance = payload["meta"].get("provenance")
    assert provenance
    assert provenance["contract"] == "planner_connections"
    assert provenance["source"] == "irail_connections"
    assert payload["meta"].get("freshness") == provenance["freshness"]


def test_station_reference_endpoints_expose_provenance(monkeypatch):
    from app.services.stations import station_core
    import asyncio

    async def fake_station_list():
        return [{"standard_name": "Brussel-Centraal", "lat": 50.8467, "lon": 4.3525, "station_id": "BE.NMBS.008812005"}]

    monkeypatch.setattr(station_core, "fetch_stations_list", fake_station_list)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    monkeypatch.setattr(station_core, "_stations_geo_cache", None)
    monkeypatch.setattr(station_core, "_stations_names_cache", None)
    monkeypatch.setattr(station_core, "_stations_cache_ts", 0.0)

    stations = asyncio.run(station_core.get_stations_list())
    search = asyncio.run(station_core.get_station_search("bru"))

    assert stations["meta"]["provenance"]["contract"] == "stations_list"
    assert search["meta"]["provenance"]["contract"] == "station_search"
    assert stations["meta"].get("quality") in {"complete", "partial", "empty", "unknown"}


def test_liveboard_keeps_arrivals_and_departed_trains_out_of_day_and_preview(monkeypatch):
    import asyncio
    from datetime import datetime

    from app.services.stations import station_core

    now = datetime(2026, 12, 2, 22, 30, tzinfo=station_core.BEL_TZ)
    ts = int(now.timestamp())

    async def departures(station):
        return [
            {"trainNum": "IC1", "to": station, "sched_dep_ts": ts + 60},
            {"trainNum": "IC2", "to": "Gent", "left": True, "sched_dep_ts": ts - 180},
            {"trainNum": "IC3", "to": station, "sched_dep_ts": ts + 86400},
            {"trainNum": "IC4", "to": "Gent", "sched_dep_ts": ts + 86400},
        ]

    monkeypatch.setattr(station_core, "now_bel", lambda: now)
    monkeypatch.setattr(station_core, "fetch_liveboard", departures)
    monkeypatch.setattr(station_core.station_queries, "get_station_board_events", lambda *a, **kw: [])
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    board = asyncio.run(station_core.get_liveboard("Leuven"))

    assert board["trains"] == []
    assert board["count"] == 0
    assert [row["trainNum"] for row in board["next_day_trains"]] == ["IC4"]


def test_overnight_liveboard_keeps_a_delayed_upcoming_departure(monkeypatch):
    import asyncio
    import threading
    from datetime import datetime

    from app.services.stations import station_core

    now = datetime(2026, 12, 2, 2, 30, tzinfo=station_core.BEL_TZ)
    ts = int(now.timestamp())
    caller_thread = threading.get_ident()

    async def departures(station):
        return [
            {"trainNum": "IC1", "to": "Gent", "sched_dep_ts": ts - 600, "delay_seconds": 720},
            {"trainNum": "IC2", "to": "Gent", "sched_dep_ts": ts + 300},
        ]

    def board_events(*args, **kwargs):
        assert threading.get_ident() != caller_thread
        return []

    monkeypatch.setattr(station_core, "now_bel", lambda: now)
    monkeypatch.setattr(station_core, "fetch_liveboard", departures)
    monkeypatch.setattr(station_core.station_queries, "get_station_board_events", board_events)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    board = asyncio.run(station_core.get_liveboard("Leuven"))

    assert [row["trainNum"] for row in board["trains"]] == ["IC1", "IC2"]


def test_liveboard_returns_board_and_reuses_recent_response(monkeypatch):
    from app.services.stations import station_core

    calls = []

    async def departures(station):
        calls.append(station)
        return [{"to": "Gent", "trainNum": "IC123", "sched_dep_ts": 0}]

    monkeypatch.setattr(station_core, "fetch_liveboard", departures)
    monkeypatch.setattr(station_core.station_queries, "get_station_board_events", lambda *a, **kw: [])
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    with TestClient(app) as client:
        board = client.get("/api/liveboard?station=Leuven").json()
        assert board["station"] == "Leuven"
        assert board["count"] == len(board["trains"]) == 1
        assert client.get("/api/liveboard?station=Leuven").json() == board
    assert calls == ["Leuven"]


def test_station_page_exposes_provenance_when_liveboard_empty(monkeypatch):
    from app.services.stations import station_core
    import asyncio

    async def fake_station_info(station):
        return {"departures": [], "arrivals": [], "meta": {"source": "test_liveboard"}}

    async def fake_stations():
        return [{"standard_name": "Brussel-Centraal", "lat": 50.8467, "lon": 4.3525, "station_id": "BE.NMBS.008812005"}]

    async def forbidden_composition(*_args, **_kwargs):
        raise AssertionError("station page must not wait for optional composition enrichment")

    monkeypatch.setattr(station_core, "fetch_station_info", fake_station_info)
    monkeypatch.setattr(station_core, "fetch_stations_list", fake_stations)
    monkeypatch.setattr(station_core, "fetch_composition", forbidden_composition)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = asyncio.run(station_core.get_station_page("Brussel-Centraal"))
    provenance = payload["meta"].get("provenance")

    assert provenance
    assert provenance["contract"] == "station_page"
    assert provenance["source"] == "irail_station_info+traindb+runtime"
    assert provenance["quality"] in {"partial", "empty", "unknown"}
    assert payload["compositions"] == []


def test_station_page_runs_expensive_aggregates_concurrently(monkeypatch):
    from app.services.stations import station_core
    import asyncio
    import threading

    barrier = threading.Barrier(3)

    def concurrent_result(result):
        barrier.wait(timeout=2)
        return result

    async def fake_station_info(_station):
        return {"departures": [], "arrivals": [], "meta": {"source": "test_liveboard"}}

    monkeypatch.setattr(station_core, "fetch_station_info", fake_station_info)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    monkeypatch.setattr(station_core, "_stations_geo_cache", {"Parallel-Test": [50.0, 4.0]})
    monkeypatch.setattr(
        station_core.station_queries,
        "get_station_intelligence",
        lambda *_args, **_kwargs: concurrent_result({}),
    )
    monkeypatch.setattr(
        station_core.station_queries,
        "get_platform_intelligence",
        lambda *_args, **_kwargs: concurrent_result({}),
    )
    monkeypatch.setattr(
        station_core.station_queries,
        "summary_full_filtered",
        lambda *_args, **_kwargs: concurrent_result({}),
    )
    monkeypatch.setattr(station_core.station_queries, "get_platform_changes", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(station_core.station_queries, "get_occupancy", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(station_core.station_queries, "get_service_alerts", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(station_core.station_queries, "get_trending_routes", lambda *_args, **_kwargs: [])

    payload = asyncio.run(station_core.get_station_page("Parallel-Test"))

    assert payload["station"] == "Parallel-Test"
    assert barrier.n_waiting == 0


def test_station_drawer_profiles_skip_unrequested_sources_and_preserve_board_rows(monkeypatch):
    import asyncio
    from app.services.stations import station_core

    calls = []
    departure = {"trainNum": "IC 123", "platform": "4", "departure_delay_min": 3}

    async def live(station, *, board_timeout_s):
        calls.append(("board", station, board_timeout_s))
        return {"departures": [departure], "arrivals": [], "meta": {
            "name": station, "board_status": {"departures": "ok", "arrivals": "unavailable"},
        }}

    def platform_changes(_db, *, station_name, station_id, limit):
        calls.append(("changes", station_name, station_id, limit))
        return [{"station_id": station_id, "platform_actual": "4"}]

    cache = station_core._TTLCache()
    monkeypatch.setattr(station_core, "perf_cache", cache)
    monkeypatch.setattr(station_core, "fetch_station_info", live)
    monkeypatch.setattr(station_core.station_queries, "get_platform_changes", platform_changes)
    for key in ("summary_full_filtered", "get_station_intelligence", "get_platform_intelligence", "get_trending_routes",
                "get_occupancy", "get_service_alerts"):
        monkeypatch.setattr(station_core.station_queries, key, lambda *args, **kwargs: calls.append("unexpected"))

    board = asyncio.run(station_core.get_station_page("Gent-Sint-Pieters", tab="board"))
    assert board["departures"] == [departure]
    assert board["availability"]["departures"] and not board["availability"]["arrivals"]
    assert board["meta"]["provenance"]["upstream_status"] == "degraded" and board["missing_reasons"]["arrivals"]
    assert board["station_id"] == "BE.NMBS.008892007"
    assert board["meta"]["history_status"] == "deferred"
    assert asyncio.run(station_core.get_station_page("Gent-Sint-Pieters", tab="board")) == board

    info = asyncio.run(station_core.get_station_page("Gent-Sint-Pieters", tab="info"))
    assert info["station_id"] == board["station_id"]
    assert info["facilities"]["available_services"]
    assert info["meta"]["history_status"] == "deferred" and "summary" not in info
    assert info["platform_changes"][0]["platform_actual"] == "4"
    assert calls == [("board", "Gent-Sint-Pieters", 6), ("changes", "Gent-Sint-Pieters", board["station_id"], 10)]


def test_optional_next_day_timeout_preserves_todays_station_departure(monkeypatch):
    import asyncio
    from app import irail

    async def upstream(_station, *, date, time, arrdep):
        if time == "0400":
            await asyncio.sleep(10)
        return {"departures": {"departure": [{"vehicle": "BE.NMBS.IC123"}]}}

    monkeypatch.setattr(irail, "fetch_liveboard_payload", upstream)
    rows = asyncio.run(irail.fetch_station_board_raw("Gent-Sint-Pieters", "2026-11-26", timeout_s=0.05))
    assert [row["vehicle"] for row in rows] == ["BE.NMBS.IC123"]


def test_user_trip_and_favorites_envelopes_include_provenance():
    with TestClient(app) as client:
        trips = client.get("/api/user/trips").json()
        favorites = client.get("/api/user/favorites").json()

    assert trips["meta"]["provenance"]["contract"] == "user_trips"
    assert favorites["meta"]["provenance"]["contract"] == "user_favorites"
    assert trips["meta"]["provenance"]["source"] == "guest"


def test_datahub_exposes_top_level_provenance_contract(admin_api_client):
    response = admin_api_client.get("/api/datahub/status")
    assert response.status_code == 200, response.text
    payload = response.json()

    provenance = payload["meta"].get("provenance")
    assert provenance
    assert provenance["contract"] == "datahub_status"
    assert "sources" in payload and "gtfs" in payload["sources"]
