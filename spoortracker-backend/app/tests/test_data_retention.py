"""Data-retentie: ritten 24 mnd, detail-logs 12 mnd, aggregaten blijven altijd."""
from __future__ import annotations

from datetime import date

from app.realtime_runtime.maintenance import run_snapshot_maintenance
from app.repositories.retention import apply_retention, cutoff_date

TODAY = date(2026, 11, 20)
OLD_TRIP = "2024-10-01"     # ouder dan 730 dagen
KEEP_TRIP = "2025-06-01"    # binnen 730 dagen, maar ouder dan 365
RECENT = "2026-11-19"


def _seed(db):
    with db._conn() as conn:
        for idx, trip_date in enumerate((OLD_TRIP, KEEP_TRIP, RECENT), start=1):
            conn.execute(
                "INSERT INTO trips (trip_id, vehicle_id, shortname, train_number, train_type, trip_date, first_seen, last_seen)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (idx, f"BE.NMBS.IC{idx}", f"IC {idx}", str(idx), "IC", trip_date, trip_date, trip_date),
            )
            for seq in range(3):
                conn.execute(
                    "INSERT INTO trip_stops (departure_connection, trip_id, stop_seq, station_id, standard_name, updated_at)"
                    " VALUES (?,?,?,?,?,?)",
                    (f"conn-{idx}-{seq}", idx, seq, f"S{seq}", f"Station {seq}", trip_date),
                )
            conn.execute(
                "INSERT INTO platform_changes (trip_date, vehicle_id, station_id, station_name, platform_sched, platform_actual, recorded_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (trip_date, f"BE.NMBS.IC{idx}", "S1", "Station 1", "1", "2", trip_date),
            )
            conn.execute(
                "INSERT INTO occupancy_log (trip_date, vehicle_id, station_id, station_name, occupancy, recorded_at)"
                " VALUES (?,?,?,?,?,?)",
                (trip_date, f"BE.NMBS.IC{idx}", "S1", "Station 1", "high", trip_date),
            )
            conn.execute(
                "INSERT INTO daily_stats (stat_date, train_type, total_trips, computed_at) VALUES (?,?,?,?)",
                (trip_date, "IC", 10, trip_date),
            )


def _count(db, sql):
    with db._conn() as conn:
        return conn.execute(sql).fetchone()[0]


def test_retention_removes_only_expired_trips_and_logs(tmp_path):
    from app.traindb import TrainDB

    db = TrainDB(data_dir=str(tmp_path))
    _seed(db)

    result = apply_retention(db._conn, trip_days=730, log_days=365, today=TODAY, pause_s=0)

    assert result["trip_cutoff"] == cutoff_date(730, today=TODAY)
    assert result["trips"] == 1 and result["trip_stops"] == 3
    assert _count(db, "SELECT COUNT(*) FROM trips") == 2
    assert _count(db, "SELECT COUNT(*) FROM trip_stops WHERE trip_id = 1") == 0
    assert _count(db, "SELECT COUNT(*) FROM trip_stops") == 6
    # Logs: 12 maanden → zowel de rit van 2024 als die van juni 2025 verdwijnen.
    assert result["logs"]["platform_changes"] == 2
    assert _count(db, "SELECT COUNT(*) FROM platform_changes") == 1
    assert _count(db, "SELECT COUNT(*) FROM occupancy_log") == 1
    # Aggregaten blijven altijd.
    assert _count(db, "SELECT COUNT(*) FROM daily_stats") == 3


def test_retention_is_idempotent_and_batches(tmp_path):
    from app.repositories import retention
    from app.traindb import TrainDB

    db = TrainDB(data_dir=str(tmp_path))
    _seed(db)
    first = retention.prune_trips(db._conn, cutoff="2026-01-01", batch_size=1, pause_s=0)
    assert first == {"trips": 2, "trip_stops": 6}
    assert retention.prune_trips(db._conn, cutoff="2026-01-01", batch_size=1, pause_s=0) == {"trips": 0, "trip_stops": 0}


def test_traindb_maintenance_runs_retention(tmp_path, monkeypatch):
    from app.traindb import TrainDB

    db = TrainDB(data_dir=str(tmp_path))
    monkeypatch.setattr(db, "vacuum", lambda: None)
    result = db.maintenance()
    assert "retention" in result and "retention_error" not in result


def test_snapshot_maintenance_vacuums_only_after_deletes():
    class Repo:
        vacuums = 0

        def __init__(self, deleted):
            self.deleted = deleted

        def cleanup_older_than(self, *, days):
            return self.deleted

        def prune_to_limit(self, *, max_records):
            return 0

        def vacuum(self):
            Repo.vacuums += 1

    run_snapshot_maintenance(Repo(5), max_age_days=30)
    assert Repo.vacuums == 1
    run_snapshot_maintenance(Repo(0), max_age_days=30)
    assert Repo.vacuums == 1
