"""Fail-closed startup guards for persistent SpoorTracker SQLite state."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Protocol


class _TrainDbLike(Protocol):
    db_path: str

    def _conn(self) -> sqlite3.Connection: ...


# Critical schema that runtime code introduced through migrations. The guard is
# deliberately independent from the migration registry: a migration version is
# not considered sufficient evidence when its SQL may have failed partially.
_REQUIRED_COLUMNS: dict[str, set[str]] = {
    "trips": {
        "lat",
        "lon",
        "total_stops",
        "recovered",
        "reliability_score",
        "peak_delay_s",
        "delay_at_dest_s",
        "stop_count",
        "total_travel_time_s",
        "actual_travel_time_s",
        "has_composition",
    },
    "trip_stops": {
        "occupancy",
        "role",
        "platform_scheduled",
        "dep_canceled",
        "arr_canceled",
        "delay_change_s",
        "dwell_time_s",
        "occupancy_level",
    },
}

_REQUIRED_TABLES = {
    "schema_migrations",
    "kv_store",
    "map_train_cache",
    "composition_log",
    "vehicle_alerts_log",
    "service_alerts",
}

_REQUIRED_INDEXES = {
    "idx_map_cache_active",
    "idx_trips_peak_delay",
    "idx_trips_recovered",
    "idx_stops_delay_change",
    "idx_stops_station_change",
    "idx_comp_date",
    "idx_comp_vehicle",
    "idx_alert_identity_v2",
}

_MIN_SCHEMA_VERSION = 15


def assert_existing_sqlite_readable(path: str | Path) -> None:
    """Refuse to let a malformed existing DB be silently replaced.

    Temporary locking is left to SQLite's normal connection busy-timeout path;
    structural ``DatabaseError`` failures are fatal before ``TrainDB`` gets a
    chance to quarantine-and-recreate an apparently healthy empty database.
    """
    db_path = Path(path)
    if not db_path.exists() or db_path.stat().st_size == 0:
        return
    try:
        conn = sqlite3.connect(str(db_path), timeout=5)
        try:
            conn.execute("PRAGMA schema_version").fetchone()
            conn.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
        finally:
            conn.close()
    except sqlite3.OperationalError:
        # Lock/mount availability is handled by the normal startup connection
        # and readiness path rather than being mislabeled as corruption here.
        return
    except sqlite3.DatabaseError as exc:
        raise RuntimeError(f"Bestaande TrainDB is structureel onleesbaar: {db_path}") from exc


def verify_train_schema(traindb: _TrainDbLike) -> None:
    """Verify actual schema state instead of trusting migration bookkeeping."""
    missing: list[str] = []
    with traindb._conn() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }

        for table in sorted(_REQUIRED_TABLES - tables):
            missing.append(f"table:{table}")

        for table, required_columns in _REQUIRED_COLUMNS.items():
            if table not in tables:
                missing.append(f"table:{table}")
                continue
            columns = {
                row[1]
                for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for column in sorted(required_columns - columns):
                missing.append(f"column:{table}.{column}")

        for index in sorted(_REQUIRED_INDEXES - indexes):
            missing.append(f"index:{index}")

        if "schema_migrations" in tables:
            row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            applied = int((row or [0])[0] or 0)
            if applied < _MIN_SCHEMA_VERSION:
                missing.append(f"migration_version:{applied}<{_MIN_SCHEMA_VERSION}")

    if missing:
        preview = ", ".join(missing[:20])
        if len(missing) > 20:
            preview += f", +{len(missing) - 20} meer"
        raise RuntimeError(
            "TrainDB schema is incompleet ondanks startupmigraties; "
            f"weiger runtime om dataverlies/contractdrift te voorkomen: {preview}"
        )
