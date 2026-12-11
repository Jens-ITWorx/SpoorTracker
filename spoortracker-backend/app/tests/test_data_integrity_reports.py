from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.repositories.stations.stations_aggregations import summary_full_filtered
from app.repositories.stations.stations_filters import build_summary_filters
from app.repositories import stats_queries
from app.services import trips_service


class MiniDB:
    def __init__(self, path: Path):
        self.path = path

    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn


def test_station_detail_filter_uses_exact_indexable_predicate():
    sql, params = build_summary_filters(station_name="Gent-Sint-Pieters", station_name_exact=True)

    assert "s.standard_name = ?" in sql
    assert "t.direction = ?" in sql
    assert "LIKE" not in sql
    assert params == ["Gent-Sint-Pieters", "Gent-Sint-Pieters"]
    with sqlite3.connect(":memory:") as conn:
        conn.executescript("""
            CREATE TABLE trips(trip_id INTEGER PRIMARY KEY, direction TEXT);
            CREATE TABLE trip_stops(trip_id INTEGER, standard_name TEXT);
            CREATE INDEX idx_name ON trip_stops(standard_name);
            INSERT INTO trips VALUES (1,'Brussel'),(2,'Gent-Sint-Pieters'),(3,'Gentbrugge');
            INSERT INTO trip_stops VALUES (1,'Gent-Sint-Pieters'),(1,'Gent-Sint-Pieters'),(3,'Gentbrugge');
        """)
        statement = f"SELECT t.trip_id FROM trips t WHERE {sql} ORDER BY t.trip_id"
        assert conn.execute(statement, params).fetchall() == [(1,), (2,)]
        plan = [row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + statement, params)]
        assert any("idx_name" in step for step in plan)
        assert not any("CORRELATED" in step for step in plan)


def test_public_history_filter_keeps_partial_station_matching():
    sql, params = build_summary_filters(station_name="Gent")

    assert "LIKE" in sql
    assert params == ["%Gent%", "%Gent%"]


def test_derived_trip_stops_preserve_explicit_zero_current_delay(monkeypatch):
    """A recovered trip with current delay 0 must not fall back to stale delay."""

    class FakeTrainDB:
        def canonical_trip_full(self, trip_id: str):
            assert trip_id == "42"
            return {
                "origin_name": "Alpha",
                "dest_name": "Beta",
                "first_dep_ts": 1_800_000_000,
                "last_arr_ts": 1_800_003_600,
                "current_delay_s": 0,
                "last_delay_s": 600,
            }

    monkeypatch.setattr(trips_service.trips_repository, "get_trip_stops", lambda trip_id: [])
    monkeypatch.setattr(trips_service.trips_repository, "require_traindb", lambda: FakeTrainDB())

    stops = trips_service.get_trip_stops(42)

    assert stops[0]["role"] == "origin"
    assert stops[0]["departure_delay"] == 0
    assert stops[1]["role"] == "destination"
    assert stops[1]["arrival_delay"] == 600


def make_integrity_db(tmp_path: Path) -> MiniDB:
    path = tmp_path / "integrity.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE stations (
            station_id TEXT PRIMARY KEY,
            standard_name TEXT,
            lat REAL,
            lon REAL
        );
        CREATE TABLE trips (
            trip_id INTEGER PRIMARY KEY,
            trip_date TEXT,
            train_type TEXT,
            shortname TEXT,
            vehicle_id TEXT,
            direction TEXT,
            origin_id TEXT,
            dest_id TEXT,
            delay_at_dest_s INTEGER,
            peak_delay_s INTEGER,
            recovered INTEGER DEFAULT 0,
            stop_count INTEGER DEFAULT 0,
            has_composition INTEGER DEFAULT 0,
            poll_count INTEGER DEFAULT 0
        );
        CREATE TABLE trip_stops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trip_id INTEGER,
            stop_seq INTEGER,
            station_id TEXT,
            standard_name TEXT,
            sched_arr_ts INTEGER,
            sched_dep_ts INTEGER,
            arrival_delay INTEGER DEFAULT 0,
            departure_delay INTEGER DEFAULT 0,
            arr_canceled INTEGER DEFAULT 0,
            dep_canceled INTEGER DEFAULT 0,
            left_station INTEGER DEFAULT 0,
            platform_current TEXT,
            platform_normal TEXT
        );
        """
    )
    conn.executemany(
        "INSERT INTO stations(station_id, standard_name) VALUES(?,?)",
        [("A", "Alpha"), ("B", "Beta"), ("C", "Gamma")],
    )
    # Trip 1: legacy-shaped data where arrival_delay=0 but departure_delay=300.
    # Old COALESCE(arrival, departure, 0) classified this as on-time.  It must
    # count as delayed because source data explicitly reports +5m at destination.
    conn.execute(
        "INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id) VALUES(1,'2026-06-10','IC','IC 1','BE:1','Beta','A','B')"
    )
    conn.executemany(
        """
        INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay)
        VALUES(?,?,?,?,?,?,?,?)
        """,
        [
            (1, 1, "A", "Alpha", 1000, 1060, 0, 0),
            (1, 2, "B", "Beta", 2000, 2060, 0, 300),
        ],
    )
    # Trip 2: train type S, on time.  Used to verify train_type filters on the
    # report by-type table are not silently ignored.
    conn.execute(
        "INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id) VALUES(2,'2026-06-10','S','S 2','BE:2','Gamma','A','C')"
    )
    conn.executemany(
        """
        INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay)
        VALUES(?,?,?,?,?,?,?,?)
        """,
        [
            (2, 1, "A", "Alpha", 3000, 3060, 0, 0),
            (2, 2, "C", "Gamma", 4000, 4060, 0, 0),
        ],
    )
    conn.commit()
    conn.close()
    return MiniDB(path)


def test_summary_does_not_hide_departure_delay_when_arrival_is_zero(tmp_path):
    db = make_integrity_db(tmp_path)
    summary = summary_full_filtered(db, from_date="2026-06-10", to_date="2026-06-10", train_type="IC")
    assert summary["total"] == 1
    assert summary["delayed"] == 1
    assert summary["on_time"] == 0
    assert summary["avg_delay_min"] == 5.0
    assert summary["avg_delay_min_delayed"] == 5.0


def test_network_report_by_type_respects_train_type_filter(tmp_path, monkeypatch):
    db = make_integrity_db(tmp_path)
    monkeypatch.setattr(stats_queries, "traindb", db)
    rows = stats_queries.get_network_report_rows("2026-06-10", "2026-06-10", "IC", 10)
    assert [dict(row)["type"] for row in rows["by_type"]] == ["IC"]
    assert dict(rows["by_type"][0])["avg_delay_min"] == 5.0


def test_network_stats_are_trip_level_not_station_call_totals(tmp_path, monkeypatch):
    db = make_integrity_db(tmp_path)
    monkeypatch.setattr(stats_queries, "traindb", db)
    rows = stats_queries.get_network_stats_rows("2026-06-10")
    total = dict(rows["total_row"])
    assert total["total"] == 2
    assert total["delayed"] == 1
    assert total["on_time"] == 1
    assert total["pct_on_time"] == 50.0


def test_station_event_presenter_uses_effective_arrival_departure_delay():
    from app.helpers import _fmt_db_station_event

    row = {
        "shortname": "IC 88",
        "vehicle_id": "BE.NMBS.88",
        "train_type": "IC",
        "sched_arr_ts": 2000,
        "sched_dep_ts": 2060,
        "arrival_delay": 0,
        "departure_delay": 300,
        "origin_name": "Alpha",
        "dest_name": "Beta",
        "platform_normal": "4",
        "platform_current": "4",
    }

    event = _fmt_db_station_event(row, "Alpha")
    assert event["delay"] == 5
    assert event["delay_min"] == 5


def test_triplogic_connection_risk_preserves_zero_arrival_but_uses_arrival_when_present():
    from app.triplogic import compute_connection_risk, build_trip_alerts

    assert compute_connection_risk({"delay_arrival_minutes": 0, "delay_minutes": 12}) == "low"
    assert compute_connection_risk({"delay_arrival_minutes": 12, "delay_minutes": 0}) == "medium"
    alerts = build_trip_alerts({"delay_arrival_minutes": 0, "delay_minutes": 12})
    assert not [a for a in alerts if a.get("code") == "delay"]


def test_occupancy_stats_use_effective_peak_delay_not_departure_only(tmp_path):
    db = make_integrity_db(tmp_path)
    # Add a recent trip where only arrival delay is present. Departure-only peak
    # logic would incorrectly report 0.
    with db._conn() as conn:
        conn.execute(
            "INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id) VALUES(3,'2026-06-10','IC','IC 3','BE:3','Beta','A','B')"
        )
        conn.execute(
            """
            INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay)
            VALUES(3,1,'A','Alpha',strftime('%s','now')-60,strftime('%s','now'),420,0)
            """
        )
        conn.commit()

    from app.repositories.trips.trips_aggregations import TripsAggregationsDB

    class OccupancyDB(MiniDB, TripsAggregationsDB):
        pass

    payload = OccupancyDB(db.path).get_occupancy_stats(days=1)
    assert any(row["avg_peak_delay"] >= 7 for row in payload["by_hour"])


def test_canonical_destination_delay_is_not_peak_delay(tmp_path):
    from app.canonical import CanonicalDB

    db = make_integrity_db(tmp_path)
    with db._conn() as conn:
        conn.execute(
            "INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id) VALUES(10,'2026-06-10','IC','IC 10','BE:10','Gamma','A','C')"
        )
        conn.executemany(
            """
            INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay)
            VALUES(?,?,?,?,?,?,?,?)
            """,
            [
                (10, 1, "A", "Alpha", 1000, 1060, 0, 0),
                (10, 2, "B", "Beta", 2000, 2060, 0, 600),
                (10, 3, "C", "Gamma", 3000, 3060, 0, 0),
            ],
        )
        conn.commit()

    class CanonicalMiniDB(MiniDB, CanonicalDB):
        pass

    payload = CanonicalMiniDB(db.path).canonical_trip_full("10")
    assert payload["last_delay_s"] == 0
    assert payload["max_delay_s"] == 600
    assert payload["last_delay_min"] == 0
    assert payload["max_delay_min"] == 10


def test_report_calculations_preserve_explicit_zero_values():
    from app.services.stats.report_calculations import route_rankings, build_delay_buckets_from_summary

    buckets = build_delay_buckets_from_summary({"total": 5, "on_time": 0, "on_time_trips": 4, "delayed": 5})
    assert buckets["on_time"] == 0
    assert buckets["unknown_delay"] == 5

    ranking = route_rankings([
        {"route": "A → B", "trips": 10, "avg_delay_min": 0, "avg_delay": 12, "delayed": 0},
    ])
    assert ranking["problem_routes"][0]["avg_delay_min"] == 0
    assert ranking["problem_routes"][0]["pct_on_time"] == 100


def test_map_delay_seconds_does_not_promote_small_seconds_to_minutes():
    from app.map_service import _best_delay_seconds

    assert _best_delay_seconds(20) == 20
    assert _best_delay_seconds(0, 29, 5) == 29
    assert _best_delay_seconds(300, 0) == 300


def test_report_engine_delay_buckets_preserve_explicit_zero_summary_values():
    from app.services.stats.report_engine import delay_buckets_from_summary

    buckets = delay_buckets_from_summary({"total": 7, "on_time": 0, "on_time_trips": 6, "delayed": 7})
    assert buckets == {"on_time": 0, "delayed": 7, "cancelled": 0, "unknown": 0}


def test_personal_trip_store_stats_uses_effective_arrival_departure_delay(tmp_path):
    from app.store import TripStore

    store = TripStore(str(tmp_path))
    store.save_trip({
        "id": "trip-1",
        "from_station": "Alpha",
        "to_station": "Beta",
        "departure_date": "2026-06-09",
        "departure_time": "08:00",
        "arrival_time": "09:00",
        "status": "past",
        "delay_minutes": 0,
        "delay_departure_minutes": 5,
        "delay_arrival_minutes": 0,
    })
    stats = store.get_stats()
    assert stats["past_trips"] == 1
    assert stats["pct_delayed"] == 100
    assert stats["total_delay_minutes"] == 5
    assert stats["avg_delay_minutes"] == 5


def test_legacy_report_uses_destination_delay_not_peak_delay(monkeypatch):
    from app.services.stats import stats_reports

    monkeypatch.setattr(stats_reports.store, "get_trips", lambda **kwargs: [])
    monkeypatch.setattr(stats_reports.traindb, "query_trips", lambda **kwargs: [
        {
            "trip_date": "2026-06-10",
            "first_dep_ts": None,
            "origin_name": "Alpha",
            "dest_name": "Beta",
            "shortname": "IC 1",
            "last_delay_s": 0,
            "max_delay_s": 600,
        }
    ])
    payload = stats_reports.get_report("2026-06-10", "2026-06-10", None, None)
    assert payload["status_counts"] == {"on_time": 1, "light_delay": 0, "heavy_delay": 0}
    assert payload["raw_trips"][0]["delay"] == 0


def test_legacy_report_route_filter_accepts_ascii_arrow(monkeypatch):
    from app.services.stats import stats_reports

    monkeypatch.setattr(stats_reports.store, "get_trips", lambda **kwargs: [])
    monkeypatch.setattr(stats_reports.traindb, "query_trips", lambda **kwargs: [
        {
            "trip_date": "2026-06-10",
            "first_dep_ts": None,
            "origin_name": "Alpha",
            "dest_name": "Beta",
            "shortname": "IC 1",
            "last_delay_s": 0,
        },
        {
            "trip_date": "2026-06-10",
            "first_dep_ts": None,
            "origin_name": "Gamma",
            "dest_name": "Delta",
            "shortname": "IC 2",
            "last_delay_s": 300,
        },
    ])

    payload = stats_reports.get_report("2026-06-10", "2026-06-10", "Alpha -> Beta", None)

    assert payload["total_trips"] == 1
    assert payload["raw_trips"][0]["from_station"] == "Alpha"
    assert payload["raw_trips"][0]["to_station"] == "Beta"


def test_stats_queries_prefer_recomputed_last_stop_over_stale_cached_positive(tmp_path, monkeypatch):
    db = make_integrity_db(tmp_path)
    with db._conn() as conn:
        conn.execute(
            """
            INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id, delay_at_dest_s, peak_delay_s)
            VALUES(20,'2026-06-10','IC','IC 20','BE:20','Gamma','A','C',900,900)
            """
        )
        conn.executemany(
            """
            INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay)
            VALUES(?,?,?,?,?,?,?,?)
            """,
            [
                (20, 1, "A", "Alpha", 1000, 1060, 0, 0),
                (20, 2, "B", "Beta", 2000, 2060, 0, 900),
                (20, 3, "C", "Gamma", 3000, 3060, 0, 0),
            ],
        )
        conn.commit()

    monkeypatch.setattr(stats_queries, "traindb", db)
    rows = stats_queries.get_network_stats_rows("2026-06-10")
    total = dict(rows["total_row"])
    # Trip 20 recovered by destination.  A stale cached +900s destination delay
    # must not make it delayed; recomputed last stop has priority.
    assert total["total"] == 3
    assert total["delayed"] == 1
    assert total["on_time"] == 2


def test_summary_filters_prefer_recomputed_last_stop_over_stale_cached_positive(tmp_path):
    db = make_integrity_db(tmp_path)
    with db._conn() as conn:
        conn.execute(
            """
            INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id, delay_at_dest_s, peak_delay_s)
            VALUES(21,'2026-06-10','IC','IC 21','BE:21','Gamma','A','C',900,900)
            """
        )
        conn.executemany(
            """
            INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay)
            VALUES(?,?,?,?,?,?,?,?)
            """,
            [
                (21, 1, "A", "Alpha", 1000, 1060, 0, 0),
                (21, 2, "B", "Beta", 2000, 2060, 0, 900),
                (21, 3, "C", "Gamma", 3000, 3060, 0, 0),
            ],
        )
        conn.commit()

    summary = summary_full_filtered(db, from_date="2026-06-10", to_date="2026-06-10", train_type="IC")
    assert summary["total"] == 2
    assert summary["delayed"] == 1
    assert summary["on_time"] == 1
    assert summary["recovered_count"] == 1


def test_data_quality_audit_detects_negative_raw_stop_delay(tmp_path, monkeypatch):
    db = make_integrity_db(tmp_path)
    with db._conn() as conn:
        conn.execute(
            """
            INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id)
            VALUES(30,'2026-06-10','IC','IC 30','BE:30','Beta','A','B')
            """
        )
        conn.execute(
            """
            INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay)
            VALUES(30,1,'A','Alpha',1000,1060,-120,0)
            """
        )
        conn.commit()

    monkeypatch.setattr(stats_queries, "traindb", db)
    audit = stats_queries.get_report_data_quality_audit_rows("2026-06-10", "2026-06-10")
    assert audit["checks"]["negative_stop_delays"] == 1
    assert audit["checks"]["negative_dest_delay_trips"] == 1
    assert audit["status"] == "error"


def test_station_board_delay_helper_preserves_station_minutes_and_explicit_seconds():
    from app.services.stations.station_core import _station_board_delay_seconds

    assert _station_board_delay_seconds({"delay": 5}) == 300
    assert _station_board_delay_seconds({"delay_min": 5, "delay": 300}) == 300
    assert _station_board_delay_seconds({"delay_seconds": 300, "delay": 5}) == 300


class DashboardMiniDB(MiniDB):
    def get_dashboard_cached(self, max_age_s=300):
        return None

    def set_dashboard_cache(self, payload):
        self.cached_payload = payload


def make_dashboard_db(tmp_path: Path) -> DashboardMiniDB:
    db = make_integrity_db(tmp_path)
    with db._conn() as conn:
        conn.executescript(
            """
            CREATE TABLE daily_aggregates (
                agg_date TEXT,
                station_id TEXT,
                station_name TEXT,
                total_trips INTEGER DEFAULT 0,
                on_time_trips INTEGER DEFAULT 0,
                delayed_trips INTEGER DEFAULT 0,
                avg_delay_s REAL DEFAULT 0,
                max_delay_s REAL DEFAULT 0,
                platform_changes INTEGER DEFAULT 0,
                cancelled_trips INTEGER DEFAULT 0
            );
            CREATE TABLE route_stats (
                route_month TEXT,
                origin_name TEXT,
                dest_name TEXT,
                train_type TEXT,
                trips INTEGER,
                on_time INTEGER,
                delayed INTEGER,
                avg_delay_s REAL,
                max_delay_s REAL,
                computed_at TEXT
            );
            CREATE TABLE occupancy_log (
                station_name TEXT,
                occupancy TEXT,
                trip_date TEXT
            );
            CREATE TABLE platform_changes (
                station_name TEXT,
                trip_date TEXT
            );
            CREATE TABLE service_alerts (
                header TEXT,
                body TEXT,
                alert_type TEXT,
                first_seen TEXT,
                last_seen TEXT,
                alert_date TEXT
            );
            """
        )
        # These are station-call aggregates and deliberately overcount the same
        # 2 trips across two stations. Dashboard overview must not use them as
        # network trip totals.
        conn.executemany(
            "INSERT INTO daily_aggregates(agg_date, station_id, station_name, total_trips, on_time_trips, delayed_trips, avg_delay_s, max_delay_s) VALUES(?,?,?,?,?,?,?,?)",
            [
                ("2026-06-10", "A", "Alpha", 2, 1, 1, 150, 300),
                ("2026-06-10", "B", "Beta", 2, 1, 1, 150, 300),
            ],
        )
        conn.commit()
    return DashboardMiniDB(db.path)


def test_reports_dashboard_overview_is_trip_level_not_station_call_level(tmp_path, monkeypatch):
    from app.routers import dashboard
    from app.repositories import stats_queries

    db = make_dashboard_db(tmp_path)
    monkeypatch.setattr(dashboard, "traindb", db)
    monkeypatch.setattr(stats_queries, "traindb", db)
    monkeypatch.setattr(dashboard, "now_bel", lambda: datetime(2026, 6, 11, tzinfo=timezone.utc))

    payload = dashboard.get_reports_dashboard(days=1, top_n=3)
    assert payload["overview"]["total_trips"] == 2
    assert payload["overview"]["on_time_trips"] == 1
    assert payload["overview"]["delayed_trips"] == 1
    assert payload["overview"]["station_count"] == 2
    assert payload["trend"][0]["total_trips"] == 2


def test_network_stats_excludes_cancelled_from_punctuality_denominator(tmp_path, monkeypatch):
    db = make_integrity_db(tmp_path)
    with db._conn() as conn:
        conn.execute(
            "INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id) VALUES(40,'2026-06-10','IC','IC 40','BE:40','Beta','A','B')"
        )
        conn.execute(
            """
            INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay, arr_canceled, dep_canceled)
            VALUES(40,1,'B','Beta',1000,1060,0,0,1,1)
            """
        )
        conn.commit()
    monkeypatch.setattr(stats_queries, "traindb", db)
    rows = stats_queries.get_network_stats_rows("2026-06-10")
    total = dict(rows["total_row"])
    assert total["total"] == 3
    assert total["cancelled"] == 1
    assert total["on_time"] == 1
    assert total["delayed"] == 1
    # 1 on-time / 2 operational trips; cancelled trips are not silently treated
    # as on-time or delayed in punctuality percentages.
    assert total["pct_on_time"] == 50.0


def test_station_reliability_excludes_cancelled_stop_from_punctuality(tmp_path, monkeypatch):
    db = make_integrity_db(tmp_path)
    with db._conn() as conn:
        conn.execute(
            "INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id) VALUES(41,'2026-06-10','IC','IC 41','BE:41','Beta','A','B')"
        )
        conn.execute(
            """
            INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay, arr_canceled, dep_canceled)
            VALUES(41,1,'B','Beta',1000,1060,0,0,1,1)
            """
        )
        conn.commit()
    monkeypatch.setattr(stats_queries, "traindb", db)
    row = dict(stats_queries.get_station_reliability_row("Beta", "2026-06-10"))
    assert row["total"] == 2
    assert row["operational_total"] == 1
    # Existing Beta calls in this fixture: one delayed operational destination
    # stop and one cancelled stop.  The cancelled stop is excluded from score.
    assert row["on_time"] == 0
    assert row["avg_min"] == 5.0


def test_route_summary_excludes_cancelled_from_operational_punctuality(tmp_path, monkeypatch):
    db = make_integrity_db(tmp_path)
    with db._conn() as conn:
        conn.execute(
            "INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id) VALUES(42,'2026-06-10','IC','IC 42','BE:42','Beta','A','B')"
        )
        conn.execute(
            """
            INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay, arr_canceled, dep_canceled)
            VALUES(42,1,'B','Beta',1000,1060,0,0,1,1)
            """
        )
        conn.commit()
    monkeypatch.setattr(stats_queries, "traindb", db)
    row = dict(stats_queries.get_route_db_summary("Alpha", "Beta", "2026-06-10"))
    assert row["total"] == 2
    assert row["operational_total"] == 1
    assert row["on_time"] == 0
    assert row["avg_delay_min"] == 5.0


def test_network_heatmap_excludes_cancelled_stops_from_delay_average(tmp_path, monkeypatch):
    db = make_integrity_db(tmp_path)
    with db._conn() as conn:
        for trip_id in range(30, 35):
            conn.execute(
                """
                INSERT INTO trips(trip_id, trip_date, train_type, shortname, vehicle_id, direction, origin_id, dest_id)
                VALUES(?,?,?,?,?,?,?,?)
                """,
                (trip_id, "2026-06-10", "IC", f"IC {trip_id}", f"BE:{trip_id}", "Beta", "A", "B"),
            )
            cancelled = 1 if trip_id == 34 else 0
            delay = 3600 if cancelled else 0
            conn.execute(
                """
                INSERT INTO trip_stops(trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay, arr_canceled, dep_canceled)
                VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                (trip_id, 1, "A", "Alpha", 1_800_000_000, 1_800_000_060, delay, delay, cancelled, cancelled),
            )
        conn.commit()

    monkeypatch.setattr(stats_queries, "traindb", db)

    rows = stats_queries.get_analytics_rows("network_heatmap", "2026-06-10", "2026-06-10", "IC", None)
    alpha = next(dict(row) for row in rows if row["station"] == "Alpha")

    assert alpha["trips"] >= 5
    assert alpha["operational_stops"] >= 4
    assert alpha["cancelled_stops"] >= 1
    assert alpha["avg_delay_min"] == 0.0

    trend_rows = stats_queries.get_analytics_rows("delay_by_date", "2026-06-10", "2026-06-10", "IC", None)
    trend = dict(trend_rows[0])
    assert trend["date"] == "2026-06-10"
    assert trend["trips"] >= 5
    assert 0.0 <= trend["pct_on_time"] <= 100.0
    assert trend["avg_delay_min"] >= 0.0


def test_occupancy_by_hour_parses_iso_recorded_at(monkeypatch):
    """Regressie: recorded_at is ISO-tekst; de query las het als epoch en gaf hour=NULL."""
    import sqlite3
    from contextlib import contextmanager

    from app.repositories import stats_queries

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE occupancy_log (trip_date TEXT, vehicle_id TEXT, station_id TEXT,"
        " station_name TEXT, occupancy TEXT, recorded_at TEXT)"
    )
    conn.executemany(
        "INSERT INTO occupancy_log VALUES (?,?,?,?,?,?)",
        [
            ("2026-11-19", "IC1", "S", "Gent-Sint-Pieters", "high", "2026-11-19T07:15:00+00:00"),
            ("2026-11-19", "IC2", "S", "Gent-Sint-Pieters", "low", "2026-11-19T15:40:00.123456+00:00"),
            ("2026-11-19", "IC3", "S", "Gent-Sint-Pieters", "medium", "1795590000"),  # oud epochformaat
        ],
    )

    class _Db:
        @contextmanager
        def _conn(self):
            yield conn

    monkeypatch.setattr(stats_queries, "traindb", _Db())
    rows = [dict(r) for r in stats_queries.get_analytics_rows("occupancy_by_hour", "2026-11-19", "2026-11-19", None, None)]

    assert rows, "verwacht minstens één uur"
    assert all(r["hour"] is not None and 0 <= r["hour"] <= 23 for r in rows)
    assert sum(r["total"] for r in rows) == 3
