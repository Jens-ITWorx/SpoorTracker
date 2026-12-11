"""Routefilter op gedenormaliseerde eerste/laatste-haltenaam (migratie 16)."""
from __future__ import annotations

import asyncio

from app.poller import _backfill_trip_endpoint_names
from app.repositories.trips.trips_filters import build_trip_filters
from app.traindb import TrainDB

NOW = "2026-11-19T08:00:00+00:00"


def _stop(sid: str, name: str, ts: int, dep_conn: str = "") -> dict:
    return {
        "stationinfo": {"id": sid, "standardname": name, "locationX": "4.3", "locationY": "50.8"},
        "station": name,
        "scheduledArrivalTime": str(ts),
        "scheduledDepartureTime": str(ts),
        "arrivalDelay": "0",
        "departureDelay": "0",
        "departureConnection": dep_conn,
    }


def _trip(db: TrainDB, vehicle: str, day: str, direction: str = "") -> int:
    with db._conn() as conn:
        return conn.execute(
            "INSERT INTO trips(vehicle_id, shortname, train_number, train_type, trip_date, direction,"
            " first_seen, last_seen, poll_count) VALUES (?,?,?,?,?,?,?,?,1) RETURNING trip_id",
            (vehicle, vehicle[-6:], vehicle[-4:], "IC", day, direction, NOW, NOW),
        ).fetchone()[0]


def _seed(db: TrainDB) -> dict[str, int]:
    ids = {
        "bxl_antw": _trip(db, "BE.NMBS.IC1001", "2026-11-18"),
        "antw_bxl": _trip(db, "BE.NMBS.IC1002", "2026-11-18"),
        "gent_antw": _trip(db, "BE.NMBS.IC1003", "2026-11-18"),
        "no_stops": _trip(db, "BE.NMBS.IC1004", "2026-11-18", direction="Antwerpen-Centraal"),
    }
    db.ingest_vehicle("BE.NMBS.IC1001", "2026-11-18", [
        _stop("BE.NMBS.008814001", "Brussel-Zuid", 1000, "c1-0"),
        _stop("BE.NMBS.008822004", "Mechelen", 1900, "c1-1"),
        _stop("BE.NMBS.008821006", "Antwerpen-Centraal", 2800),
    ], NOW)
    db.ingest_vehicle("BE.NMBS.IC1002", "2026-11-18", [
        _stop("BE.NMBS.008821006", "Antwerpen-Centraal", 1000, "c2-0"),
        _stop("BE.NMBS.008814001", "Brussel-Zuid", 2800),
    ], NOW)
    db.ingest_vehicle("BE.NMBS.IC1003", "2026-11-18", [
        _stop("BE.NMBS.008892007", "Gent-Sint-Pieters", 1000, "c3-0"),
        _stop("BE.NMBS.008821006", "Antwerpen-Centraal", 3000),
    ], NOW)
    return ids


def _matching(db: TrainDB, **filters) -> set[int]:
    where, params = build_trip_filters(**filters)
    with db._conn() as conn:
        rows = conn.execute(f"SELECT t.trip_id FROM trips t WHERE {' AND '.join(where)}", params).fetchall()
    return {r[0] for r in rows}


def _names(db: TrainDB, trip_id: int):
    with db._conn() as conn:
        row = conn.execute("SELECT first_stop_name, last_stop_name FROM trips WHERE trip_id=?", (trip_id,)).fetchone()
    return tuple(row)


def _reset_names(db: TrainDB) -> None:
    with db._conn() as conn:
        conn.execute("UPDATE trips SET first_stop_name=NULL, last_stop_name=NULL")


def test_migration_adds_endpoint_columns(tmp_path):
    db = TrainDB(str(tmp_path))
    with db._conn() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(trips)")}
        applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    assert {"first_stop_name", "last_stop_name"} <= cols
    assert 16 in applied


def test_ingest_vehicle_fills_endpoint_names(tmp_path):
    db = TrainDB(str(tmp_path))
    ids = _seed(db)
    assert _names(db, ids["bxl_antw"]) == ("Brussel-Zuid", "Antwerpen-Centraal")
    assert _names(db, ids["no_stops"]) == (None, None)


def test_route_filter_same_result_before_and_after_backfill(tmp_path):
    db = TrainDB(str(tmp_path))
    ids = _seed(db)
    cases = [
        dict(origin="Brussel-Zuid", destination="Antwerpen-Centraal"),
        dict(origin="Antwerpen", destination="Brussel"),
        dict(origin="Gent"),
        dict(destination="Antwerpen-Centraal"),
    ]
    expected = [
        {ids["bxl_antw"]},
        {ids["antw_bxl"]},
        {ids["gent_antw"]},
        {ids["bxl_antw"], ids["gent_antw"], ids["no_stops"]},  # no_stops via direction
    ]

    _reset_names(db)  # zoals vlak na de migratie: subquery-fallback
    assert [_matching(db, **c) for c in cases] == expected

    after = 0
    while (after := db.backfill_trip_endpoint_names(after, 2)) is not None:
        pass
    assert _names(db, ids["no_stops"]) == ("", "")
    assert [_matching(db, **c) for c in cases] == expected


def test_backfill_is_batched_idempotent_and_skips_filled_rows(tmp_path):
    db = TrainDB(str(tmp_path))
    ids = _seed(db)
    _reset_names(db)
    with db._conn() as conn:
        conn.execute("UPDATE trips SET first_stop_name='handmatig', last_stop_name='handmatig' WHERE trip_id=?",
                     (ids["gent_antw"],))

    batches = asyncio.run(_backfill_trip_endpoint_names(db, batch_size=1, pause_s=0))

    assert batches == 4
    assert _names(db, ids["bxl_antw"]) == ("Brussel-Zuid", "Antwerpen-Centraal")
    assert _names(db, ids["gent_antw"]) == ("handmatig", "handmatig")  # al gevuld: niet overschreven
    assert db.backfill_trip_endpoint_names(max(ids.values()), 10) is None


def test_stop_seq_correction_updates_endpoint_names(tmp_path):
    db = TrainDB(str(tmp_path))
    trip_id = _trip(db, "BE.NMBS.IC1005", "2026-11-18")
    # Liveboard zet de hub-stop eerst op stop_seq 0 ...
    db.ingest_liveboard([{
        "vehicle": "BE.NMBS.IC1005", "vehicleinfo": {"shortname": "IC 1005"},
        "stationinfo": {"id": "BE.NMBS.008822004", "standardname": "Mechelen"},
        "time": "1900", "delay": "0", "departureConnection": "c5-1",
    }], "2026-11-18T08:00:00+00:00")
    assert _names(db, trip_id)[0] == "Mechelen"
    # ... de vehicle-poll corrigeert de volgorde: Mechelen is een tussenhalte.
    db.ingest_vehicle("BE.NMBS.IC1005", "2026-11-18", [
        _stop("BE.NMBS.008814001", "Brussel-Zuid", 1000, "c5-0"),
        _stop("BE.NMBS.008822004", "Mechelen", 1900, "c5-1"),
        _stop("BE.NMBS.008821006", "Antwerpen-Centraal", 2800),
    ], NOW)
    assert _names(db, trip_id) == ("Brussel-Zuid", "Antwerpen-Centraal")
    assert trip_id not in _matching(db, origin="Mechelen")
