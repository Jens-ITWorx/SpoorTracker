import asyncio
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException


def test_verify_secret_fails_closed_without_configured_secret(monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "WEBHOOK_SECRET", "")
    monkeypatch.setattr(deps, "ALLOW_INSECURE_NO_AUTH", False)

    with pytest.raises(HTTPException) as exc:
        deps.verify_secret(x_webhook_secret="")

    assert exc.value.status_code == 403


def test_verify_secret_allows_local_insecure_bypass(monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "WEBHOOK_SECRET", "")
    monkeypatch.setattr(deps, "ALLOW_INSECURE_NO_AUTH", True)

    assert deps.verify_secret(x_webhook_secret="") is None


def test_verify_secret_accepts_correct_secret_and_rejects_wrong(monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "WEBHOOK_SECRET", "expected")
    monkeypatch.setattr(deps, "ALLOW_INSECURE_NO_AUTH", False)

    assert deps.verify_secret(x_webhook_secret="expected") is None
    with pytest.raises(HTTPException):
        deps.verify_secret(x_webhook_secret="wrong")


def test_verify_ai_secret_fails_closed_without_configured_secret(monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "AI_ANALYSIS_SECRET", "")
    monkeypatch.setattr(deps, "ALLOW_INSECURE_NO_AUTH", False)

    with pytest.raises(HTTPException) as exc:
        deps.verify_ai_secret(x_webhook_secret="", x_ai_secret="")

    assert exc.value.status_code == 403


def test_verify_ai_secret_allows_local_insecure_bypass(monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "AI_ANALYSIS_SECRET", "")
    monkeypatch.setattr(deps, "ALLOW_INSECURE_NO_AUTH", True)

    assert deps.verify_ai_secret(x_webhook_secret="", x_ai_secret="") is None


def test_verify_ai_secret_accepts_correct_secret_and_rejects_wrong(monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "AI_ANALYSIS_SECRET", "expected-ai")
    monkeypatch.setattr(deps, "ALLOW_INSECURE_NO_AUTH", False)

    assert deps.verify_ai_secret(x_webhook_secret="", x_ai_secret="expected-ai") is None
    with pytest.raises(HTTPException) as exc:
        deps.verify_ai_secret(x_webhook_secret="", x_ai_secret="wrong")

    assert exc.value.status_code == 403


def test_stations_list_uses_static_fallback_when_irail_fails(monkeypatch):
    from app.services.stations import station_core

    async def failing_fetch():
        raise RuntimeError("dns failed")

    monkeypatch.setattr(station_core, "fetch_stations_list", failing_fetch)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    monkeypatch.setattr(station_core, "_stations_geo_cache", None)
    monkeypatch.setattr(station_core, "_stations_names_cache", None)
    monkeypatch.setattr(station_core, "_stations_cache_ts", 0.0)

    payload = asyncio.run(station_core.get_stations_list())

    assert payload["count"] > 0
    assert payload["source"] == "static_fallback"
    assert payload["stale"] is True
    assert payload["meta"]["source"] == "static_fallback"
    assert any("Brussel" in station or "Brussels" in station for station in payload["stations"])


def test_stations_list_uses_last_successful_cache_when_irail_later_fails(monkeypatch):
    from app.services.stations import station_core

    calls = {"count": 0}

    async def flaky_fetch():
        calls["count"] += 1
        if calls["count"] == 1:
            return [
                {
                    "standard_name": "Brussel-Centraal",
                    "lat": 50.8467,
                    "lon": 4.3525,
                }
            ]
        raise RuntimeError("dns failed")

    monkeypatch.setattr(station_core, "fetch_stations_list", flaky_fetch)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    monkeypatch.setattr(station_core, "_stations_geo_cache", None)
    monkeypatch.setattr(station_core, "_stations_names_cache", None)
    monkeypatch.setattr(station_core, "_stations_cache_ts", 0.0)

    first = asyncio.run(station_core.get_stations_list())
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    second = asyncio.run(station_core.get_stations_list())

    assert first["source"] == "irail"
    assert second["source"] == "cache"
    assert second["stale"] is False
    assert second["stations"] == ["Brussel-Centraal"]


def test_station_search_prioritizes_brussels_aliases():
    from app.services.stations import station_core

    for query in ("bru", "brussel", "bruxelles"):
        payload = asyncio.run(station_core.get_station_search(query))
        names = [item.get("display_name") or item.get("name") for item in payload["results"][:5]]

        assert payload["meta"]["source"] == "static_station_index"
        assert any(name and ("Brussel" in name or "Brussels" in name or "Bruxelles" in name) for name in names)
        assert all("score" in item for item in payload["results"][:3])
        assert all(item.get("station_id") or item.get("uri") for item in payload["results"][:3])
        assert all(item.get("latitude") and item.get("longitude") for item in payload["results"][:3])


def test_map_feed_returns_db_stale_when_only_stale_positions_exist():
    from app.map_service import MapFeedService

    class FakeMapFeedService(MapFeedService):
        def __init__(self):
            pass

        def _candidate_trips(self, limit, **kwargs):
            return [{"trip_id": "t1"}]

        def _load_stops(self, trip_id):
            return [{"standard_name": "Brussel-Centraal"}]

        def _position_for_trip(self, trip, stops, now_ts, include_stops=False):
            return {
                "id": "IC 1",
                "shortname": "IC 1",
                "type": "IC",
                "lat": 50.8467,
                "lon": 4.3525,
                "active": False,
                "freshness": "stale",
                "freshness_s": 900,
                "last_seen": "2026-06-03T10:00:00+00:00",
                "delay": 0,
            }

        def _liveboard_position_feed(self, limit, train_type=None, active_only=True):
            return []

    payload = FakeMapFeedService().build_map_feed(limit=5)

    assert payload["count"] == 1
    assert payload["stats"]["source"] == "db_stale"
    assert payload["stats"]["stale"] is True
    assert payload["last_updated"] == "2026-06-03T10:00:00+00:00"


def test_map_feed_candidate_query_ignores_finished_and_far_future_trips():
    from app.map_service import MapFeedService

    now_ts = int(datetime.now(timezone.utc).timestamp())
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "mapfeed-candidates.db"
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE trips (
                trip_id INTEGER PRIMARY KEY,
                vehicle_id TEXT,
                shortname TEXT,
                train_number TEXT,
                train_type TEXT,
                origin_id TEXT,
                dest_id TEXT,
                first_seen TEXT,
                last_seen TEXT,
                poll_count INTEGER,
                lat REAL,
                lon REAL,
                direction TEXT,
                trip_date TEXT
            );
            CREATE TABLE trip_stops (
                trip_id INTEGER,
                stop_seq INTEGER,
                sched_arr_ts INTEGER,
                sched_dep_ts INTEGER,
                arrival_delay INTEGER,
                departure_delay INTEGER
            );
            """
        )
        recent_iso = datetime.fromtimestamp(now_ts - 60, timezone.utc).isoformat()
        old_iso = datetime.fromtimestamp(now_ts - 6 * 3600, timezone.utc).isoformat()
        today = datetime.fromtimestamp(now_ts).date()
        rows = [
            (1, "BE.NMBS.IC1", "IC 1", "1", "IC", "A", "B", old_iso, old_iso, 1, None, None, "Ended", today.isoformat()),
            (2, "BE.NMBS.IC2", "IC 2", "2", "IC", "A", "B", recent_iso, recent_iso, 1, None, None, "Active", today.isoformat()),
            (3, "BE.NMBS.IC3", "IC 3", "3", "IC", "A", "B", old_iso, old_iso, 1, None, None, "Tomorrow", (today + timedelta(days=1)).isoformat()),
            # Historische rit uit de vorige maand: valt al buiten de prefilter.
            (4, "BE.NMBS.IC4", "IC 4", "4", "IC", "A", "B", old_iso, old_iso, 1, None, None, "Old", (today - timedelta(days=30)).isoformat()),
        ]
        conn.executemany("INSERT INTO trips VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        conn.executemany(
            "INSERT INTO trip_stops VALUES (?, ?, ?, ?, 0, 0)",
            [
                (1, 1, now_ts - 7200, now_ts - 7000),
                (1, 2, now_ts - 6900, now_ts - 6800),
                (2, 1, now_ts - 60, now_ts + 60),
                (2, 2, now_ts + 600, now_ts + 660),
                (3, 1, now_ts + 26 * 3600, now_ts + 26 * 3600 + 60),
                (3, 2, now_ts + 27 * 3600, now_ts + 27 * 3600 + 60),
            ],
        )
        conn.commit()
        conn.close()

        class DB:
            @contextmanager
            def _conn(self):
                connection = sqlite3.connect(db_path)
                connection.row_factory = sqlite3.Row
                try:
                    yield connection
                finally:
                    connection.close()

        candidates = MapFeedService(DB())._candidate_trips(limit=10, active_window=True, now_ts=now_ts)

    assert [row["trip_id"] for row in candidates] == [2]


def test_segment_estimates_anchor_to_station_coords_instead_of_straight_line():
    from app.map_service import MapFeedService

    now_ts = int(datetime.now(timezone.utc).timestamp())

    class FakeMapFeedService(MapFeedService):
        def __init__(self):
            pass

        def _station_lookup(self, station_id):
            return None

        def _station_name_for_trip_endpoint(self, trip_id, prefer="last"):
            return None

    trip = {
        "trip_id": 1,
        "vehicle_id": "BE.NMBS.IC1827",
        "shortname": "IC 1827",
        "train_number": "1827",
        "train_type": "IC",
        "first_seen": datetime.fromtimestamp(now_ts - 600, timezone.utc).isoformat(),
        "last_seen": datetime.fromtimestamp(now_ts, timezone.utc).isoformat(),
        "poll_count": 3,
        "min_ts": now_ts - 600,
        "max_ts": now_ts + 600,
    }
    stops = [
        {
            "stop_seq": 1,
            "standard_name": "Antwerpen-Centraal",
            "station_lat": 51.2172,
            "station_lon": 4.421101,
            "sched_dep_ts": now_ts - 60,
            "departure_delay": 0,
        },
        {
            "stop_seq": 2,
            "standard_name": "Antwerpen-Berchem",
            "station_lat": 51.19923,
            "station_lon": 4.43236,
            "sched_arr_ts": now_ts + 40,
            "arrival_delay": 0,
            "platform_scheduled": "6",
        },
    ]

    item = FakeMapFeedService()._position_for_trip(trip, stops, now_ts)

    assert item["position_source"] == "segment_station_anchor"
    assert item["position_confidence"] == "low"
    assert item["segment_pct"] == 60
    assert item["lat"] == 51.19923
    assert item["lon"] == 4.43236


def test_long_segment_estimates_do_not_draw_synthetic_midpoints():
    from app.map_service import MapFeedService

    now_ts = int(datetime.now(timezone.utc).timestamp())

    class FakeMapFeedService(MapFeedService):
        def __init__(self):
            pass

        def _station_lookup(self, station_id):
            return None

        def _station_name_for_trip_endpoint(self, trip_id, prefer="last"):
            return None

    trip = {
        "trip_id": 1,
        "vehicle_id": "BE.NMBS.P7444",
        "shortname": "P 7444",
        "train_number": "7444",
        "train_type": "P",
        "first_seen": datetime.fromtimestamp(now_ts - 600, timezone.utc).isoformat(),
        "last_seen": datetime.fromtimestamp(now_ts, timezone.utc).isoformat(),
        "poll_count": 3,
        "min_ts": now_ts - 600,
        "max_ts": now_ts + 600,
    }
    stops = [
        {
            "stop_seq": 1,
            "standard_name": "Ans",
            "station_lat": 50.662559,
            "station_lon": 5.507398,
            "sched_dep_ts": now_ts - 60,
            "departure_delay": 0,
        },
        {
            "stop_seq": 2,
            "standard_name": "Leuven",
            "station_lat": 50.881889,
            "station_lon": 4.715866,
            "sched_arr_ts": now_ts + 60,
            "arrival_delay": 0,
            "platform_scheduled": "4",
        },
    ]

    item = FakeMapFeedService()._position_for_trip(trip, stops, now_ts)

    assert item["position_source"] == "segment_station_anchor"
    assert item["position_confidence"] == "low"
    assert item["segment_pct"] == 50
    assert item["lat"] == 50.881889
    assert item["lon"] == 4.715866


def test_single_stop_station_call_is_not_a_visible_live_train():
    from app.map_service import MapFeedService

    now_ts = int(datetime.now(timezone.utc).timestamp())

    class FakeMapFeedService(MapFeedService):
        def __init__(self):
            pass

        def _station_lookup(self, station_id):
            return None

        def _station_name_for_trip_endpoint(self, trip_id, prefer="last"):
            return "Antwerpen-Centraal"

    trip = {
        "trip_id": 1,
        "vehicle_id": "BE.NMBS.IC1806",
        "shortname": "IC 1806",
        "train_number": "1806",
        "train_type": "IC",
        "first_seen": datetime.fromtimestamp(now_ts - 300, timezone.utc).isoformat(),
        "last_seen": datetime.fromtimestamp(now_ts, timezone.utc).isoformat(),
        "poll_count": 2,
        "min_ts": now_ts - 60,
        "max_ts": now_ts + 60,
    }
    stops = [
        {
            "stop_seq": 1,
            "standard_name": "Antwerpen-Centraal",
            "station_lat": 51.2172,
            "station_lon": 4.421101,
            "sched_arr_ts": now_ts,
            "sched_dep_ts": now_ts + 60,
            "arrival_delay": 0,
            "departure_delay": 0,
        }
    ]

    assert FakeMapFeedService()._position_for_trip(trip, stops, now_ts) is None


def test_station_anchor_positions_are_not_visually_offset():
    from app.map_service import _offset_overlapping_marker

    lat, lon = _offset_overlapping_marker(50.835282, 4.336936, "BE.NMBS.IC2003")

    assert lat == 50.835282
    assert lon == 4.336936


def test_liveboard_anchor_without_bounded_segment_stays_on_station():
    from app.map_service import MapFeedService

    now_ts = int(datetime.now(timezone.utc).timestamp())
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "mapfeed.db"
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE trips (
                trip_id INTEGER PRIMARY KEY,
                vehicle_id TEXT,
                shortname TEXT,
                train_number TEXT,
                train_type TEXT,
                origin_id TEXT,
                dest_id TEXT,
                first_seen TEXT,
                last_seen TEXT,
                poll_count INTEGER,
                direction TEXT
            );
            CREATE TABLE trip_stops (
                trip_id INTEGER,
                stop_seq INTEGER,
                station_id TEXT,
                standard_name TEXT,
                sched_arr_ts INTEGER,
                sched_dep_ts INTEGER,
                arrival_delay INTEGER,
                departure_delay INTEGER,
                left_station INTEGER,
                platform_current TEXT,
                platform_scheduled TEXT,
                updated_at TEXT,
                occupancy TEXT,
                occupancy_level TEXT
            );
            CREATE TABLE stations (
                station_id TEXT,
                standard_name TEXT,
                name_fr TEXT,
                uic TEXT,
                lat REAL,
                lon REAL
            );
            """
        )
        conn.execute(
            "INSERT INTO trips VALUES (1, 'BE.NMBS.IC2003', 'IC 2003', '2003', 'IC', 'A', 'B', ?, ?, 1, 'Essen')",
            (datetime.fromtimestamp(now_ts - 300, timezone.utc).isoformat(), datetime.fromtimestamp(now_ts, timezone.utc).isoformat()),
        )
        conn.execute(
            "INSERT INTO stations VALUES ('A', 'Brussel-Zuid/Bruxelles-Midi', '', '008814001', 50.835282, 4.336936)"
        )
        conn.execute(
            "INSERT INTO stations VALUES ('B', 'Essen', '', '008821386', 51.46278, 4.45108)"
        )
        conn.execute(
            "INSERT INTO trip_stops VALUES (1, 1, 'A', 'Brussel-Zuid/Bruxelles-Midi', ?, ?, 0, 0, 0, '', '', ?, '', '')",
            (now_ts + 120, now_ts + 300, datetime.fromtimestamp(now_ts, timezone.utc).isoformat()),
        )
        conn.execute(
            "INSERT INTO trip_stops VALUES (1, 2, 'B', 'Essen', ?, ?, 0, 0, 0, '', '', ?, '', '')",
            (now_ts + 3600, now_ts + 3660, datetime.fromtimestamp(now_ts, timezone.utc).isoformat()),
        )
        conn.commit()
        conn.close()

        class DB:
            @contextmanager
            def _conn(self):
                connection = sqlite3.connect(db_path)
                connection.row_factory = sqlite3.Row
                try:
                    yield connection
                finally:
                    connection.close()

        rows = MapFeedService(DB())._liveboard_position_feed(limit=10)

    assert len(rows) == 1
    assert rows[0]["position_source"] == "liveboard_station_anchor"
    assert rows[0]["position_confidence"] == "low"
    assert rows[0]["segment_pct"] == 0
    assert rows[0]["lat"] == 50.835282
    assert rows[0]["lon"] == 4.336936


def test_liveboard_feed_rejects_unbounded_stale_future_segment():
    from app.map_service import MapFeedService

    now_ts = int(datetime.now(timezone.utc).timestamp())
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "mapfeed.db"
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE trips (
                trip_id INTEGER PRIMARY KEY,
                vehicle_id TEXT,
                shortname TEXT,
                train_number TEXT,
                train_type TEXT,
                origin_id TEXT,
                dest_id TEXT,
                first_seen TEXT,
                last_seen TEXT,
                poll_count INTEGER,
                direction TEXT
            );
            CREATE TABLE trip_stops (
                trip_id INTEGER,
                stop_seq INTEGER,
                station_id TEXT,
                standard_name TEXT,
                sched_arr_ts INTEGER,
                sched_dep_ts INTEGER,
                arrival_delay INTEGER,
                departure_delay INTEGER,
                left_station INTEGER,
                platform_current TEXT,
                platform_scheduled TEXT,
                updated_at TEXT,
                occupancy TEXT,
                occupancy_level TEXT
            );
            CREATE TABLE stations (
                station_id TEXT,
                standard_name TEXT,
                name_fr TEXT,
                uic TEXT,
                lat REAL,
                lon REAL
            );
            """
        )
        updated_at = datetime.fromtimestamp(now_ts, timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO trips VALUES (1, 'BE.NMBS.IC3703', 'IC 3703', '3703', 'IC', 'A', 'B', ?, ?, 88, 'Airport')",
            (updated_at, updated_at),
        )
        conn.execute("INSERT INTO stations VALUES ('B', 'Airport', '', '008819406', 50.896456, 4.482076)")
        conn.execute(
            "INSERT INTO trip_stops VALUES (1, 0, 'B', 'Airport', NULL, ?, 0, 0, 0, '3', '3', ?, 'low', 'low')",
            (now_ts + 26 * 3600, updated_at),
        )
        conn.execute(
            "INSERT INTO trip_stops VALUES (1, 1, 'B', 'Airport', ?, ?, 240, 0, 1, '3', '3', ?, 'low', 'low')",
            (now_ts - 22 * 3600, now_ts - 22 * 3600, updated_at),
        )
        conn.commit()
        conn.close()

        class DB:
            @contextmanager
            def _conn(self):
                connection = sqlite3.connect(db_path)
                connection.row_factory = sqlite3.Row
                try:
                    yield connection
                finally:
                    connection.close()

        rows = MapFeedService(DB())._liveboard_position_feed(limit=10)

    assert rows == []


@pytest.mark.parametrize("db_failure", [False, True])
@pytest.mark.parametrize("geojson", [False, True])
def test_map_live_uses_filtered_snapshot_stale_fallback(monkeypatch, db_failure, geojson):
    from app.services.stations import station_core

    class FakeMapFeedService:
        def __init__(self, db):
            pass

        def build_map_feed(self, **kwargs):
            if db_failure:
                raise RuntimeError("local feed unavailable")
            return {
                "timestamp": "2026-06-03T10:01:00+00:00",
                "count": 0,
                "trains": [],
                "stats": {"source": "db_map_feed", "stale": False},
            }

    class FakeSnapshotStore:
        def latest(self):
            trains = [
                {"id": "BE.NMBS.1", "type": "L", "lat": 50.84, "lon": 4.35},
                {"id": "BE.NMBS.2", "type": "IC", "lat": 50.85, "lon": 4.36},
            ]
            snapshot = {"trains": trains}
            if geojson:
                snapshot = {"features": [
                    {"geometry": {"type": "Point", "coordinates": [row["lon"], row["lat"]]},
                     "properties": {"id": row["id"], "type": row["type"]}}
                    for row in trains
                ]}
            return {
                "generated_at": "2026-06-03T09:59:00+00:00",
                "recorded_at": "2026-06-03T10:00:00+00:00",
                "snapshot": snapshot,
            }

        def latest_persisted(self):
            return None

    monkeypatch.setattr(station_core, "MapFeedService", FakeMapFeedService)
    monkeypatch.setattr(station_core, "runtime_snapshot_store", FakeSnapshotStore())
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    monkeypatch.setattr(station_core, "_last_map_payload", {})

    payload = asyncio.run(station_core.get_map_live(limit=1, train_type="ic"))

    assert [row["id"] for row in payload["trains"]] == ["BE.NMBS.2"]
    assert payload["count"] == 1
    assert payload["meta"]["source"] == "snapshot_stale"
    assert payload["meta"]["stale"] is True
    assert payload["meta"]["last_updated"] == "2026-06-03T09:59:00+00:00"


def test_national_board_exposes_stale_or_empty_meta(monkeypatch):
    from app.routers import dashboard

    class FakeMapFeedService:
        def __init__(self, db):
            pass

        def build_map_feed(self, **kwargs):
            sched_dep_ts = int(datetime.now(timezone.utc).timestamp()) + 600
            return {
                "timestamp": "2026-06-03T10:01:00+00:00",
                "last_updated": "2026-06-03T10:00:00+00:00",
                "count": 1,
                "trains": [
                    {
                        "id": "IC 1",
                        "shortname": "IC 1",
                        "delay": 0,
                        "lat": 50.8,
                        "lon": 4.3,
                        "board_station": "Brussel-Centraal",
                        "destination": "Gent-Sint-Pieters",
                        "sched_dep_ts": sched_dep_ts,
                    }
                ],
                "stats": {"source": "db_stale", "stale": True},
            }

    monkeypatch.setattr(dashboard, "MapFeedService", FakeMapFeedService)
    # The endpoint caches built boards briefly; drop entries cached by earlier
    # API-level tests so this direct call exercises the fake map feed.
    dashboard._api_cache.invalidate("national_board:")

    payload = dashboard.get_national_board(limit=5)

    assert payload["count"] == 1
    assert payload["meta"]["source"] == "db_stale"
    assert payload["meta"]["stale"] is True
    assert payload["meta"]["last_updated"] == "2026-06-03T10:00:00+00:00"


def test_station_id_variants_include_padded_irail_uic():
    from app.map_service import _station_id_variants

    variants = _station_id_variants("BE.NMBS.8812005")

    assert "008812005" in variants
    assert "BE.NMBS.008812005" in variants
    assert "http://irail.be/stations/NMBS/008812005" in variants


def test_map_live_uses_direct_mapfeed_when_registry_has_only_positionless_rows(monkeypatch):
    from app.services.stations import station_core

    class FakeMapFeedService:
        def __init__(self, db):
            pass

        def build_map_feed(self, **kwargs):
            return {
                "timestamp": "2026-06-03T10:01:00+00:00",
                "count": 1,
                "trains": [
                    {
                        "id": "BE.NMBS.1234",
                        "shortname": "IC 1234",
                        "type": "IC",
                        "lat": 50.8467,
                        "lon": 4.3525,
                        "delay": 0,
                    }
                ],
                "stats": {"source": "db_interpolation_plus_liveboard", "accepted": 1, "visible_count": 1},
            }

    class PositionlessRegistry:
        def ingest_many(self, rows, source):
            self.rows = list(rows)

        def cleanup_stale(self):
            pass

        def map_snapshot(self, **kwargs):
            return {
                "timestamp": "2026-06-03T10:01:01+00:00",
                "count": 0,
                "trains": [],
                "stats": {"source": "runtime_registry", "registry": {"total_count": 6074}},
            }

    monkeypatch.setattr(station_core, "MapFeedService", FakeMapFeedService)
    monkeypatch.setattr(station_core, "runtime_registry", PositionlessRegistry())
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = asyncio.run(station_core.get_map_live(limit=10))

    assert payload["count"] == 1
    assert payload["trains"][0]["lat"] == 50.8467
    assert payload["stats"]["source"] == "db_map_feed_direct"
    assert payload["stats"]["direct_fallback_reason"] == "registry_snapshot_without_positions"
    assert payload["stats"]["visible_train_count"] == 1
    assert payload["stats"]["active_train_count"] == 1
    assert payload["stats"]["registry_total_count"] == 6074
    assert any(w["code"] == "registry_total_diagnostic_only" for w in payload["stats"]["warnings"])


def test_map_live_falls_back_to_irail_trains_when_local_mapfeed_empty(monkeypatch):
    from app.services.stations import station_core

    class EmptyMapFeedService:
        def __init__(self, db):
            pass

        def build_map_feed(self, **kwargs):
            return {
                "timestamp": "2026-06-10T18:00:00+00:00",
                "count": 0,
                "trains": [],
                "stats": {"source": "db_interpolation_plus_liveboard", "accepted": 0, "visible_count": 0},
            }

    async def fake_fetch_all_vehicles():
        return [
            {
                "trainNum": "IC 1234",
                "type": "IC",
                "lat": 50.8467,
                "lon": 4.3525,
                "delay": 300,
                "delay_seconds": 300,
                "direction": "Antwerpen-Centraal",
            }
        ]

    monkeypatch.setattr(station_core, "MapFeedService", EmptyMapFeedService)
    monkeypatch.setattr(station_core, "fetch_all_vehicles", fake_fetch_all_vehicles)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = asyncio.run(station_core.get_map_live(limit=10))

    assert payload["count"] == 1
    assert payload["stats"]["source"] == "irail_trains_direct_primary"
    assert payload["stats"]["irail_trains_endpoint_used"] is True
    assert payload["stats"]["position_strategy"] == "direct_irail_vehicle_coordinates_primary"
    assert payload["trains"][0]["delay"] == 300
    assert payload["trains"][0]["delay_minutes"] == 5


def test_map_live_merge_keeps_direct_position_but_uses_local_delay_context():
    from app.services.stations import station_core

    direct_payload = {
        "count": 1,
        "trains": [
            {
                "id": "BE.NMBS.IC1511",
                "shortname": "IC 1511",
                "type": "IC",
                "lat": 50.8,
                "lon": 4.3,
                "delay": 60,
                "delay_seconds": 60,
                "delay_minutes": 1,
                "delay_min": 1,
                "destination": "Genk",
            }
        ],
        "stats": {"source": "irail_trains_direct"},
    }
    local_payload = {
        "count": 1,
        "trains": [
            {
                "id": "BE.NMBS.IC1511",
                "shortname": "IC 1511",
                "lat": 51.1,
                "lon": 4.9,
                "delay": 0,
                "delay_seconds": 0,
                "delay_minutes": 0,
                "delay_min": 0,
                "current_delay_min": 0,
                "previous_stop": "Leuven",
                "next_stop": "Tienen",
            }
        ],
        "stats": {"source": "db_map_feed"},
    }

    merged = station_core._merge_direct_positions_with_local_context(direct_payload, local_payload, limit=10)
    train = merged["trains"][0]

    assert train["lat"] == 50.8
    assert train["lon"] == 4.3
    assert train["delay"] == 0
    assert train["delay_seconds"] == 0
    assert train["delay_minutes"] == 0
    assert train["delay_min"] == 0
    assert train["current_delay_min"] == 0
    assert train["delay_source"] == "local_route_context"


def test_all_vehicles_404_is_diagnostic_and_negative_cached(monkeypatch):
    from app import irail

    calls = {"count": 0}

    async def missing_trains_endpoint():
        calls["count"] += 1
        response = httpx.Response(404, request=httpx.Request("GET", "https://api.irail.be/v1/trains"))
        raise httpx.HTTPStatusError("missing trains endpoint", request=response.request, response=response)

    irail._NEGATIVE_CACHE.clear()
    irail.clear_upstream_error("all_vehicles")
    monkeypatch.setattr(irail, "fetch_trains_payload", missing_trains_endpoint)

    assert asyncio.run(irail.fetch_all_vehicles()) == []
    assert asyncio.run(irail.fetch_all_vehicles()) == []

    assert calls["count"] == 1
    error = irail.get_last_upstream_error("all_vehicles")
    assert error is not None
    assert "HTTPStatusError" in error["message"]


def test_parse_all_vehicles_payload_keeps_irail_delay_seconds_explicit():
    from app.integrations.irail_parser import parse_all_vehicles_payload
    from app.realtime_runtime.models import normalize_delay_seconds

    rows = parse_all_vehicles_payload([
        {
            "vehicle": "BE.NMBS.IC1234",
            "locationY": "50.8",
            "locationX": "4.3",
            "delay": "300",
            "direction": {"name": "Gent-Sint-Pieters"},
            "time": "1780000000",
        }
    ])

    assert rows[0]["delay"] == 300
    assert rows[0]["delay_seconds"] == 300
    assert rows[0]["delay_minutes"] == 5
    assert normalize_delay_seconds(rows[0]) == 300


def test_parse_all_vehicles_payload_accepts_coordinate_aliases():
    from app.integrations.irail_parser import parse_all_vehicles_payload

    rows = parse_all_vehicles_payload([
        {
            "id": "IC 1111",
            "lat": "50.8467",
            "lon": "4.3525",
            "delay": "0",
        },
        {
            "vehicleinfo": {"shortname": "IC 2222"},
            "location": {"latitude": "51.2194", "longitude": "4.4025"},
            "delay": "60",
        },
        {
            "trainNum": "IC 3333",
            "coordinates": [3.7174, 51.0543],
            "delay": "120",
        },
    ])

    assert len(rows) == 3
    assert rows[0]["lat"] == 50.8467
    assert rows[0]["lon"] == 4.3525
    assert rows[1]["lat"] == 51.2194
    assert rows[1]["lon"] == 4.4025
    assert rows[2]["lat"] == 51.0543
    assert rows[2]["lon"] == 3.7174


def test_map_live_prefers_direct_vehicle_positions_over_empty_local_context(monkeypatch):
    from app.services.stations import station_core

    class EmptyMapFeedService:
        def __init__(self, db):
            pass

        def build_map_feed(self, **kwargs):
            return {
                "timestamp": "2026-06-10T18:00:00+00:00",
                "count": 0,
                "trains": [],
                "stats": {"source": "db_interpolation_plus_liveboard", "accepted": 0, "visible_count": 0},
            }

    async def fake_fetch_all_vehicles():
        return [
            {
                "trainNum": "IC 4321",
                "type": "IC",
                "lat": 50.8467,
                "lon": 4.3525,
                "delay": 0,
                "delay_seconds": 0,
                "direction": "Antwerpen-Centraal",
            }
        ]

    monkeypatch.setattr(station_core, "MapFeedService", EmptyMapFeedService)
    monkeypatch.setattr(station_core, "fetch_all_vehicles", fake_fetch_all_vehicles)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = asyncio.run(station_core.get_map_live(limit=10))

    assert payload["count"] == 1
    assert payload["stats"]["source"] == "irail_trains_direct_primary"
    assert payload["stats"]["position_strategy"] == "direct_irail_vehicle_coordinates_primary"
    assert payload["trains"][0]["context_source"] == "direct_irail_only"


def test_map_current_delay_prefers_next_stop_context_over_past_arrival_delay():
    from app.map_service import _current_map_delay_seconds

    delay = _current_map_delay_seconds(
        current={"arrival_delay": 60, "departure_delay": 0},
        upcoming={"arrival_delay": 0, "departure_delay": 0},
    )

    assert delay == 0


def test_map_current_delay_ignores_trip_peak_when_next_stop_is_on_time():
    from app.map_service import _current_map_delay_seconds

    delay = _current_map_delay_seconds(
        previous={"arrival_delay": 60, "departure_delay": 0},
        upcoming={"arrival_delay": 0, "departure_delay": 0},
        fallback=300,
    )

    assert delay == 0


def test_map_current_delay_uses_previous_stop_before_future_delay():
    from app.map_service import _current_map_delay_seconds

    delay = _current_map_delay_seconds(
        previous={"arrival_delay": 0, "departure_delay": 0},
        upcoming={"arrival_delay": 240, "departure_delay": 300},
    )

    assert delay == 0


def test_map_current_delay_uses_upcoming_delay_when_no_current_context_exists():
    from app.map_service import _current_map_delay_seconds

    delay = _current_map_delay_seconds(
        upcoming={"arrival_delay": 240, "departure_delay": 300},
    )

    assert delay == 240


def test_map_delay_reconciliation_uses_vehicle_current_stop_context(monkeypatch):
    from app.services.stations import station_core

    async def fake_fetch_vehicle(train_id, date_str=None):
        return {
            "service_id": train_id,
            "stops": [
                {"station": "Halle", "left": True, "arrival_delay_min": 0, "departure_delay_min": 0},
                {"station": "Brussel-Zuid", "left": False, "arrival_delay_min": 5, "departure_delay_min": 5},
            ],
        }

    monkeypatch.setattr(station_core, "fetch_vehicle", fake_fetch_vehicle)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = {
        "count": 1,
        "trains": [
            {
                "id": "BE.NMBS.S23662",
                "delay": 300,
                "delay_seconds": 300,
                "delay_minutes": 5,
                "current_delay_min": 5,
            }
        ],
        "stats": {},
    }

    result = asyncio.run(station_core._reconcile_map_delays_with_vehicle_context(payload))
    train = result["trains"][0]

    assert train["delay"] == 0
    assert train["delay_seconds"] == 0
    assert train["delay_minutes"] == 0
    assert train["current_delay_min"] == 0
    assert train["delay_source"] == "vehicle_current_stop"


def test_map_delay_reconciliation_neutralizes_unverified_international_delay(monkeypatch):
    from app.services.stations import station_core

    async def fake_fetch_vehicle(train_id, date_str=None):
        return {}

    monkeypatch.setattr(station_core, "fetch_vehicle", fake_fetch_vehicle)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = {
        "count": 1,
        "trains": [
            {
                "id": "BE.NMBS.EUR9329",
                "type": "INT",
                "delay": 3540,
                "delay_seconds": 3540,
                "delay_minutes": 59,
                "current_delay_min": 59,
            }
        ],
        "stats": {},
    }

    result = asyncio.run(station_core._reconcile_map_delays_with_vehicle_context(payload))
    train = result["trains"][0]

    assert train["delay"] == 0
    assert train["delay_seconds"] == 0
    assert train["delay_minutes"] == 0
    assert train["current_delay_min"] == 0
    assert train["delay_source"] == "vehicle_context_unavailable"


def test_map_delay_reconciliation_updates_on_time_rows_from_vehicle_context(monkeypatch):
    from app.services.stations import station_core

    async def fake_fetch_vehicle(train_id, date_str=None):
        return {
            "service_id": train_id,
            "stops": [
                {"station": "Halle", "left": True, "arrival_delay_min": 0, "departure_delay_min": 2},
                {"station": "Brussel-Zuid", "left": False, "arrival_delay_min": 2, "departure_delay_min": 2},
            ],
        }

    monkeypatch.setattr(station_core, "fetch_vehicle", fake_fetch_vehicle)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = {
        "count": 1,
        "trains": [
            {
                "id": "BE.NMBS.IC3415",
                "delay": 0,
                "delay_seconds": 0,
                "delay_minutes": 0,
                "current_delay_min": 0,
                "previous_stop": "Brussel-Centraal/Bruxelles-Central",
                "next_stop": "Schaarbeek/Schaerbeek",
            }
        ],
        "stats": {},
    }

    result = asyncio.run(station_core._reconcile_map_delays_with_vehicle_context(payload, limit=10))
    train = result["trains"][0]

    assert train["delay"] == 120
    assert train["delay_seconds"] == 120
    assert train["delay_minutes"] == 2
    assert train["current_delay_min"] == 2
    assert train["delay_source"] == "vehicle_current_stop"
    assert train["previous_stop"] == "Halle"
    assert train["next_stop"] == "Brussel-Zuid"


def test_map_delay_reconciliation_accepts_vehicle_stops_without_service_id(monkeypatch):
    from app.services.stations import station_core

    async def fake_fetch_vehicle(train_id, date_str=None):
        return {
            "stops": [
                {"station": "Luik-Sint-Lambertus", "left": False, "arrival_delay_min": 0, "departure_delay_min": 0},
            ],
        }

    monkeypatch.setattr(station_core, "fetch_vehicle", fake_fetch_vehicle)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = {
        "count": 1,
        "trains": [
            {
                "id": "BE.NMBS.S415017",
                "delay": 300,
                "delay_seconds": 300,
                "delay_minutes": 5,
                "current_delay_min": 5,
                "next_stop": "Liege-Saint-Lambert",
            }
        ],
        "stats": {},
    }

    result = asyncio.run(station_core._reconcile_map_delays_with_vehicle_context(payload, limit=10))
    train = result["trains"][0]

    assert train["delay"] == 0
    assert train["delay_source"] == "vehicle_current_stop"
    assert train["current_stop"] == "Luik-Sint-Lambertus"
    assert train["next_stop"] == "Luik-Sint-Lambertus"


def test_map_delay_reconciliation_uses_board_day_like_train_detail(monkeypatch):
    from app.services.stations import station_core

    monkeypatch.setattr(station_core, "board_day", lambda: "2026-07-04")

    async def fake_fetch_vehicle(train_id, date_str=None):
        if date_str != "2026-07-04":
            return {}
        return {
            "service_id": train_id,
            "stops": [
                {"station": "Bosvoorde/Boitsfort", "left": True, "arrival_delay_min": 1, "departure_delay_min": 1},
                {"station": "Watermaal/Watermael", "left": False, "arrival_delay_min": 1, "departure_delay_min": 1},
                {"station": "Zottegem", "left": False, "arrival_delay_min": 1, "departure_delay_min": 1},
            ],
        }

    monkeypatch.setattr(station_core, "fetch_vehicle", fake_fetch_vehicle)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = {
        "count": 1,
        "trains": [
            {
                "id": "BE.NMBS.S86588",
                "delay": 0,
                "delay_seconds": 0,
                "delay_minutes": 0,
                "current_delay_min": 0,
                "previous_stop": "Etterbeek",
                "next_stop": "Zottegem",
            }
        ],
        "stats": {},
    }

    result = asyncio.run(station_core._reconcile_map_delays_with_vehicle_context(payload, limit=10))
    train = result["trains"][0]

    assert train["delay"] == 60
    assert train["delay_source"] == "vehicle_current_stop"
    assert train["previous_stop"] == "Bosvoorde/Boitsfort"
    assert train["next_stop"] == "Watermaal/Watermael"


def test_map_delay_reconciliation_verifies_visible_trains_in_parallel(monkeypatch):
    from app.services.stations import station_core

    active_calls = 0
    max_active_calls = 0
    lock = asyncio.Lock()

    async def fake_fetch_vehicle(train_id, date_str=None):
        nonlocal active_calls, max_active_calls
        async with lock:
            active_calls += 1
            max_active_calls = max(max_active_calls, active_calls)
        await asyncio.sleep(0.02)
        async with lock:
            active_calls -= 1
        return {
            "service_id": train_id,
            "stops": [
                {"station": "Brussel-Centraal", "left": False, "arrival_delay_min": 0, "departure_delay_min": 0},
            ],
        }

    monkeypatch.setattr(station_core, "fetch_vehicle", fake_fetch_vehicle)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    payload = {
        "count": 12,
        "trains": [
            {
                "id": f"BE.NMBS.IC{i}",
                "delay": 0,
                "delay_seconds": 0,
                "delay_minutes": 0,
                "current_delay_min": 0,
            }
            for i in range(12)
        ],
        "stats": {},
    }

    asyncio.run(station_core._reconcile_map_delays_with_vehicle_context(payload, limit=12))

    assert max_active_calls >= 8


def test_map_delay_reconciliation_shares_inflight_vehicle_context(monkeypatch):
    from app.services.stations import station_core

    calls = 0
    if hasattr(station_core, "_map_vehicle_context_inflight"):
        station_core._map_vehicle_context_inflight.clear()

    async def fake_fetch_vehicle(train_id, date_str=None):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return {
            "service_id": train_id,
            "stops": [
                {"station": "Brussel-Centraal", "left": False, "arrival_delay_min": 0, "departure_delay_min": 0},
            ],
        }

    monkeypatch.setattr(station_core, "fetch_vehicle", fake_fetch_vehicle)
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    def payload():
        return {
            "count": 1,
            "trains": [
                {
                    "id": "BE.NMBS.IC1234",
                    "delay": 0,
                    "delay_seconds": 0,
                    "delay_minutes": 0,
                    "current_delay_min": 0,
                }
            ],
            "stats": {},
        }

    async def run_two_requests():
        await asyncio.gather(
            station_core._reconcile_map_delays_with_vehicle_context(payload(), limit=1),
            station_core._reconcile_map_delays_with_vehicle_context(payload(), limit=1),
        )

    asyncio.run(run_two_requests())

    assert calls == 1


def test_irail_shared_client_is_reused_within_one_loop():
    from app.integrations import irail_client

    async def grab_twice():
        first = irail_client._get_shared_client()
        second = irail_client._get_shared_client()
        return first, second

    first, second = asyncio.run(grab_twice())
    assert first is second
    assert not first.is_closed

    # A new event loop must get a fresh client bound to that loop.
    async def grab_again():
        return irail_client._get_shared_client()

    third = asyncio.run(grab_again())
    assert third is not first

    asyncio.run(irail_client.aclose_shared_client())


def test_station_core_ttl_cache_prunes_expired_entries(monkeypatch):
    from app.services.stations import station_core

    cache = station_core._TTLCache()
    fake_now = [1_000_000.0]
    monkeypatch.setattr(station_core._time_module, "time", lambda: fake_now[0])

    cache.set("old", "value", ttl_s=10)
    assert cache.get("old") == "value"

    # Expire the entry and advance past the prune interval; a new set() must
    # evict the stale key instead of letting the store grow forever.
    fake_now[0] += 120
    cache.set("new", "value2", ttl_s=10)
    assert "old" not in cache._store
    assert cache.get("new") == "value2"


def test_station_core_ttl_cache_caps_total_entries(monkeypatch):
    from app.services.stations import station_core

    cache = station_core._TTLCache(max_entries=100)

    for i in range(150):
        cache.set(f"key:{i}", i, ttl_s=3600)

    assert len(cache._store) <= 100


def test_live_train_map_coalesces_concurrent_builds(monkeypatch):
    from app.services.stations import station_core

    station_core._live_map_inflight.clear()
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    builds = 0

    async def fake_build(limit, filter_type, active_only, cache_key):
        nonlocal builds
        builds += 1
        await asyncio.sleep(0.05)
        return {"timestamp": "t", "count": 0, "trains": [], "stats": {"source": "test"}}

    monkeypatch.setattr(station_core, "_build_live_train_map", fake_build)

    async def burst():
        return await asyncio.gather(*(
            station_core.get_live_train_map(limit=100) for _ in range(8)
        ))

    results = asyncio.run(burst())

    assert builds == 1
    assert all(r["stats"]["source"] == "test" for r in results)


def test_db_maintenance_job_runs_traindb_maintenance():
    from contextlib import suppress
    from app.jobs.db_maintenance import start_db_maintenance

    calls: list[int] = []

    class FakeDb:
        def maintenance(self):
            calls.append(1)
            return {"vacuum_skipped": True}

    async def run():
        task = start_db_maintenance(FakeDb(), startup_delay_s=0, interval_s=3600)
        for _ in range(50):
            await asyncio.sleep(0.01)
            if calls:
                break
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert calls, "db maintenance loop should call traindb.maintenance()"


def test_live_train_map_serves_warm_payload_while_refreshing(monkeypatch):
    from app.services.stations import station_core

    station_core._live_map_inflight.clear()
    station_core._last_map_payload.clear()
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())

    build_started = asyncio.Event()
    release_build = asyncio.Event()

    async def slow_build(limit, filter_type, active_only, cache_key):
        build_started.set()
        await release_build.wait()
        return {"timestamp": "t2", "count": 1, "trains": [{}], "stats": {"data_status": "live"}}

    monkeypatch.setattr(station_core, "_build_live_train_map", slow_build)

    async def scenario():
        cache_key = "live_train_map:v5:500::True"
        warm = {"timestamp": "t1", "count": 7, "trains": [], "stats": {"data_status": "live"}}
        station_core._last_map_payload[cache_key] = (station_core._time_module.time(), warm)

        # Met een warme payload mag het request niet op de trage build wachten.
        served = await asyncio.wait_for(station_core.get_live_train_map(limit=500), timeout=1)
        assert served["count"] == 7
        # De achtergrondtaak is gepland maar krijgt pas runtime na een yield.
        for _ in range(20):
            await asyncio.sleep(0.01)
            if build_started.is_set():
                break
        assert build_started.is_set()

        # De achtergrondbuild loopt door en vervangt de warme payload.
        release_build.set()
        for _ in range(50):
            await asyncio.sleep(0.01)
            if station_core._last_map_payload[cache_key][1]["count"] == 1:
                break
        assert station_core._last_map_payload[cache_key][1]["count"] == 1

    asyncio.run(scenario())
    station_core._last_map_payload.clear()


def test_map_delay_reconciliation_respects_fetch_budget(monkeypatch):
    from app.services.stations import station_core

    station_core._map_vehicle_context_inflight.clear()
    monkeypatch.setattr(station_core, "perf_cache", station_core._TTLCache())
    monkeypatch.setattr(station_core, "_MAP_VEHICLE_FETCH_BUDGET", 5)

    calls = 0

    async def fake_fetch_vehicle(train_id, date_str=None):
        nonlocal calls
        calls += 1
        return {"service_id": train_id, "stops": [
            {"station": "Brussel-Centraal", "left": False, "arrival_delay_min": 0, "departure_delay_min": 0},
        ]}

    monkeypatch.setattr(station_core, "fetch_vehicle", fake_fetch_vehicle)

    payload = {
        "count": 20,
        "trains": [
            {"id": f"BE.NMBS.IC{i}", "delay": 0, "delay_seconds": 0, "delay_minutes": 0, "current_delay_min": 0}
            for i in range(20)
        ],
        "stats": {},
    }

    asyncio.run(station_core._reconcile_map_delays_with_vehicle_context(payload, limit=20))

    assert calls == 5, f"budget van 5 fetches overschreden: {calls}"


def test_canonical_trip_names_fall_back_to_stop_endpoints():
    """Regressie: ritten zonder origin_id/dest_id/direction toonden
    "Vertrek onbekend -> bestemming onbekend" terwijl trip_stops de volledige
    route bevat. De canonieke namen vallen nu terug op de eerste/laatste halte."""
    import tempfile
    from app.traindb import TrainDB

    db = TrainDB(data_dir=tempfile.mkdtemp())
    with db._conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO trips (vehicle_id, shortname, train_number, train_type,
                               trip_date, origin_id, dest_id, direction,
                               first_seen, last_seen, poll_count)
            VALUES ('BE.NMBS.IC541', 'IC 541', '541', 'IC',
                    '2026-07-13', NULL, NULL, '',
                    '2026-07-13T10:00:00+00:00', '2026-07-13T10:00:00+00:00', 1)
            """
        )
        trip_id = cur.lastrowid
        for seq, name in [(1, "Oostende"), (2, "Brugge"), (3, "Eupen")]:
            conn.execute(
                """
                INSERT INTO trip_stops (trip_id, stop_seq, station_id, standard_name,
                                        sched_dep_ts, arrival_delay, departure_delay, updated_at)
                VALUES (?, ?, ?, ?, ?, 0, 0, ?)
                """,
                (trip_id, seq, f"BE.NMBS.00{seq}", name, 1760000000 + seq * 600, "2026-07-13T10:00:00+00:00"),
            )
        conn.commit()

    assert db.canonical_trip_origin(trip_id) == "Oostende"
    assert db.canonical_trip_destination(trip_id) == "Eupen"

    bulk = db.canonical_origin_dest_bulk([trip_id])
    assert bulk[trip_id]["origin_name"] == "Oostende"
    assert bulk[trip_id]["dest_name"] == "Eupen"
