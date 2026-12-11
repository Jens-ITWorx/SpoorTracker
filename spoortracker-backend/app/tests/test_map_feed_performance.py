"""Map-feed performance-regressies: één connectie per build en batch-stops."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.map_service import MapFeedService
from app.traindb import TrainDB


def _seed_active_trip(db: TrainDB, now_ts: int) -> None:
    now_iso = datetime.fromtimestamp(now_ts, timezone.utc).isoformat()
    today = datetime.fromtimestamp(now_ts).date().isoformat()
    old_day = (datetime.fromtimestamp(now_ts) - timedelta(days=40)).date().isoformat()
    with db._conn() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO stations(station_id, uic, standard_name, lon, lat, updated_at) VALUES (?,?,?,?,?,?)",
            [
                ("BE.NMBS.008814001", "8814001", "Brussel-Zuid", 4.336531, 50.835707, now_iso),
                ("BE.NMBS.008821006", "8821006", "Antwerpen-Centraal", 4.421101, 51.2172, now_iso),
            ],
        )
        for trip_id, vehicle, trip_date, dep in (
            (1, "BE.NMBS.IC1832", today, now_ts - 600),
            (2, "BE.NMBS.IC1999", old_day, now_ts - 40 * 86400),
        ):
            conn.execute(
                "INSERT INTO trips(trip_id, vehicle_id, shortname, train_number, train_type, trip_date, origin_id, dest_id,"
                " direction, first_seen, last_seen, poll_count) VALUES (?,?,?,?,?,?,?,?,?,?,?,1)",
                (trip_id, vehicle, vehicle[-6:-4] + " " + vehicle[-4:], vehicle[-4:], "IC", trip_date,
                 "BE.NMBS.008814001", "BE.NMBS.008821006", "Antwerpen-Centraal",
                 now_iso if trip_id == 1 else "2020-01-01T00:00:00+00:00",
                 now_iso if trip_id == 1 else "2020-01-01T00:00:00+00:00"),
            )
            for seq, station, name, offset in (
                (0, "BE.NMBS.008814001", "Brussel-Zuid", 0),
                (1, "BE.NMBS.008821006", "Antwerpen-Centraal", 2400),
            ):
                conn.execute(
                    "INSERT INTO trip_stops(departure_connection, trip_id, stop_seq, station_id, standard_name,"
                    " sched_arr_ts, sched_dep_ts, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                    (f"conn-{trip_id}-{seq}", trip_id, seq, station, name, dep + offset, dep + offset, now_iso),
                )
        conn.commit()


def test_build_map_feed_uses_a_single_connection(tmp_path):
    db = TrainDB(str(tmp_path))
    now_ts = int(datetime.now(timezone.utc).timestamp())
    _seed_active_trip(db, now_ts)

    opened = []
    original = db._conn

    def counting_conn():
        opened.append(1)
        return original()

    db._conn = counting_conn
    result = MapFeedService(db).build_map_feed(limit=50, active_only=True, use_cache=False)

    assert len(opened) == 1
    assert result["stats"]["candidates"] == 1  # historische rit valt buiten de prefilter


def test_endpoint_names_from_preloaded_stops_match_sql_lookup(tmp_path):
    db = TrainDB(str(tmp_path))
    now_ts = int(datetime.now(timezone.utc).timestamp())
    _seed_active_trip(db, now_ts)

    sql_service = MapFeedService(db)
    expected = (
        sql_service._station_name_for_trip_endpoint(1, "first"),
        sql_service._station_name_for_trip_endpoint(1, "last"),
    )

    preloaded = MapFeedService(db)
    preloaded._preload_stops([1])
    actual = (
        preloaded._station_name_for_trip_endpoint(1, "first"),
        preloaded._station_name_for_trip_endpoint(1, "last"),
    )

    assert expected == ("Brussel-Zuid", "Antwerpen-Centraal")
    assert actual == expected
    assert [s["standard_name"] for s in preloaded._load_stops(1)] == [
        s["standard_name"] for s in sql_service._load_stops(1)
    ]
