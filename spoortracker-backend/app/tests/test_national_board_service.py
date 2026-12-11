from __future__ import annotations

from datetime import datetime, timezone

from app.services.board import NationalBoardService
from app.traindb import TrainDB


class FakeMapFeedService:
    def __init__(self, db):
        self.db = db

    def build_map_feed(self, **kwargs):
        dep_ts = int(datetime.now(timezone.utc).timestamp()) + 600
        return {
            "timestamp": "2026-06-03T10:01:00+00:00",
            "last_updated": "2026-06-03T10:00:00+00:00",
            "count": 2,
            "trains": [
                {
                    "id": "BE.NMBS.1234",
                    "shortname": "IC 1234",
                    "train_number": "1234",
                    "type": "IC",
                    "lat": 50.8467,
                    "lon": 4.3525,
                    "delay": 180,
                    "destination": "Gent-Sint-Pieters",
                    "origin": "Brussel-Centraal",
                    "board_station": "Brussel-Centraal",
                    "station": "Brussel-Centraal",
                    "sched_dep_ts": dep_ts,
                    "last_seen": "2026-06-03T10:00:00+00:00",
                    "occupancy": "medium",
                    "occupancy_source": "live",
                },
                {
                    "id": "BE.NMBS.9999",
                    "shortname": "IC 9999",
                    "train_number": "9999",
                    "type": "IC",
                    "lat": 51.036,
                    "lon": 3.710,
                    "delay": 0,
                    "destination": "Gent-Sint-Pieters",
                    "board_station": "Gent-Sint-Pieters",
                    "station": "Gent-Sint-Pieters",
                    "sched_dep_ts": dep_ts + 60,
                    "origin": "Brussel-Centraal",
                    "last_seen": "2026-06-03T10:00:00+00:00",
                }
            ],
            "stats": {"source": "map_context_test", "stale": False, "data_status": "live", "upstream_status": "ok"},
        }


def _seed_board_trip(db: TrainDB) -> int:
    dep_ts = int(datetime.now(timezone.utc).timestamp()) + 600
    now_iso = datetime.now(timezone.utc).isoformat()
    with db._conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO stations(station_id, uic, standard_name, lon, lat, updated_at)
            VALUES(?,?,?,?,?,?)
            """,
            ("BE.NMBS.008812005", "8812005", "Brussel-Centraal", 4.357, 50.845, now_iso),
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO stations(station_id, uic, standard_name, lon, lat, updated_at)
            VALUES(?,?,?,?,?,?)
            """,
            ("BE.NMBS.008892007", "8892007", "Gent-Sint-Pieters", 3.710, 51.036, now_iso),
        )
        cur = conn.execute(
            """
            INSERT INTO trips(vehicle_id, shortname, train_number, train_type, trip_date, origin_id, dest_id, direction, first_seen, last_seen, poll_count)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "BE.NMBS.1234",
                "IC 1234",
                "1234",
                "IC",
                datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "BE.NMBS.008812005",
                "BE.NMBS.008892007",
                "Gent-Sint-Pieters",
                now_iso,
                now_iso,
                2,
            ),
        )
        trip_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO trip_stops(departure_connection, trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay, platform_normal, platform_current, left_station, arr_canceled, dep_canceled, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "test-conn-1234-brussels",
                trip_id,
                0,
                "BE.NMBS.008812005",
                "Brussel-Centraal",
                dep_ts - 120,
                dep_ts,
                0,
                180,
                "5",
                "6",
                0,
                0,
                0,
                now_iso,
            ),
        )
        conn.execute(
            """
            INSERT INTO trip_stops(departure_connection, trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay, platform_normal, platform_current, left_station, arr_canceled, dep_canceled, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "test-conn-1234-gent-terminal",
                trip_id,
                1,
                "BE.NMBS.008892007",
                "Gent-Sint-Pieters",
                dep_ts + 1800,
                dep_ts + 1800,
                0,
                0,
                "1",
                "1",
                0,
                0,
                0,
                now_iso,
            ),
        )
        conn.execute(
            """
            INSERT INTO trip_stops(departure_connection, trip_id, stop_seq, station_id, standard_name, sched_arr_ts, sched_dep_ts, arrival_delay, departure_delay, platform_normal, platform_current, left_station, arr_canceled, dep_canceled, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "test-conn-1234-gent-stale-duplicate",
                trip_id,
                2,
                "BE.NMBS.008892007",
                "Gent-Sint-Pieters",
                dep_ts + 1860,
                dep_ts + 1860,
                0,
                0,
                "1",
                "1",
                0,
                0,
                0,
                now_iso,
            ),
        )
        conn.commit()
    return dep_ts


def test_national_board_service_prefers_departure_rows_over_map_feed(tmp_path):
    db = TrainDB(data_dir=str(tmp_path))
    dep_ts = _seed_board_trip(db)

    payload = NationalBoardService(db, map_service_factory=FakeMapFeedService).build_board(limit=10, sort_by="departure")

    assert payload["count"] == 1
    row = payload["trains"][0]
    assert row["board_source"] == "traindb_stop_departure"
    assert row["board_station"] == "Brussel-Centraal"
    assert row["destination"] == "Gent-Sint-Pieters"
    assert row["platform"] == "6"
    assert row["sched_dep_ts"] == dep_ts
    assert all(item["board_station"] != "Gent-Sint-Pieters" for item in payload["trains"])
    assert row["delay_seconds"] == 180
    assert row["map_context_available"] is True
    assert payload["meta"]["service"] == "national_board_service"
    assert payload["meta"]["board_semantics"] == "departure_event_board"
    assert payload["meta"]["primary_source"] == "traindb_departures"
    assert payload["meta"]["provenance"]["contract"] == "national_board"
    assert payload["source_stats"]["source_coverage"]["traindb_departures"] >= 1


def test_national_board_departure_delay_zero_is_not_overwritten_by_arrival_or_map_context(tmp_path):
    db = TrainDB(data_dir=str(tmp_path))
    dep_ts = _seed_board_trip(db)
    with db._conn() as conn:
        conn.execute(
            """
            UPDATE trip_stops
            SET arrival_delay = 900, departure_delay = 0
            WHERE standard_name = 'Brussel-Centraal' AND sched_dep_ts = ?
            """,
            (dep_ts,),
        )
        conn.commit()

    payload = NationalBoardService(db, map_service_factory=FakeMapFeedService).build_board(limit=10, sort_by="departure")

    assert payload["count"] == 1
    row = payload["trains"][0]
    assert row["board_source"] == "traindb_stop_departure"
    assert row["delay_seconds"] == 0
    assert row["delay_minutes"] == 0
    assert row["status"] == "on_time"


def test_national_board_service_falls_back_to_mapfeed_when_no_departures(tmp_path):
    db = TrainDB(data_dir=str(tmp_path))

    payload = NationalBoardService(db, map_service_factory=FakeMapFeedService).build_board(limit=10)

    assert payload["count"] == 1
    assert payload["trains"][0]["board_source"] == "mapfeed_fallback"
    assert payload["trains"][0]["board_station"] == "Brussel-Centraal"
    assert all(item["board_station"] != item["destination"] for item in payload["trains"])
    assert payload["meta"]["source"] == "map_context_test"
    assert payload["meta"]["source_coverage"]["fallback_rows"] == 1
    assert payload["meta"]["provenance"]["contract"] == "national_board"
