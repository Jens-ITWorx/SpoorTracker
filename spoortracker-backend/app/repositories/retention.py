"""Data-retentie voor trains.db.

Beleid (afgesproken 2026-11-20, instelbaar via env in config.py):
- ritten (`trips`) en hun haltes (`trip_stops`): TRIP_RETENTION_DAYS (730)
- detail-logs (samenstelling, bezetting, perronwissels, koppelingen, alerts):
  LOG_RETENTION_DAYS (365)
- aggregaten (`daily_stats`, `daily_aggregates`, `route_stats`) en
  stamgegevens blijven altijd staan; rapportage over oudere periodes leunt
  daarop.

Deletes lopen in kleine batches met een commit per batch, zodat de poller
(die op dezelfde database schrijft) nooit lang op een write-lock wacht.
"""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date, timedelta

from ..config import now_bel

ConnFactory = Callable[[], AbstractContextManager[sqlite3.Connection]]

# (tabel, datumkolom) — datumkolom bevat 'YYYY-MM-DD'.
LOG_TABLES: tuple[tuple[str, str], ...] = (
    ("composition_log", "trip_date"),
    ("occupancy_log", "trip_date"),
    ("platform_changes", "trip_date"),
    ("coupling_detections", "trip_date"),
    ("vehicle_alerts_log", "trip_date"),
    ("service_alerts", "alert_date"),
)


def _existing_tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _delete_in_batches(conn_factory: ConnFactory, sql: str, params: tuple, *, batch_size: int, pause_s: float) -> int:
    """Voer een `DELETE ... WHERE rowid IN (SELECT ... LIMIT ?)` herhaald uit."""
    total = 0
    while True:
        with conn_factory() as conn:
            deleted = conn.execute(sql, (*params, batch_size)).rowcount or 0
        total += deleted
        if deleted < batch_size:
            return total
        if pause_s:
            time.sleep(pause_s)


def prune_logs(conn_factory: ConnFactory, *, cutoff: str, batch_size: int = 5000, pause_s: float = 0.05) -> dict[str, int]:
    with conn_factory() as conn:
        tables = _existing_tables(conn)
    result: dict[str, int] = {}
    for table, column in LOG_TABLES:
        if table not in tables:
            continue
        result[table] = _delete_in_batches(
            conn_factory,
            f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE {column} < ? LIMIT ?)",
            (cutoff,),
            batch_size=batch_size,
            pause_s=pause_s,
        )
    return result


def prune_trips(conn_factory: ConnFactory, *, cutoff: str, batch_size: int = 500, pause_s: float = 0.05) -> dict[str, int]:
    """Verwijder ritten vóór `cutoff` en hun haltes, per batch ritten."""
    trips_deleted = 0
    stops_deleted = 0
    while True:
        with conn_factory() as conn:
            ids = [r[0] for r in conn.execute(
                "SELECT trip_id FROM trips WHERE trip_date < ? ORDER BY trip_id LIMIT ?",
                (cutoff, batch_size),
            )]
            if not ids:
                break
            marks = ",".join("?" * len(ids))
            # Expliciet, niet via ON DELETE CASCADE: werkt ook als foreign_keys uit staat.
            stops_deleted += conn.execute(f"DELETE FROM trip_stops WHERE trip_id IN ({marks})", ids).rowcount or 0
            trips_deleted += conn.execute(f"DELETE FROM trips WHERE trip_id IN ({marks})", ids).rowcount or 0
        if len(ids) < batch_size:
            break
        if pause_s:
            time.sleep(pause_s)
    return {"trips": trips_deleted, "trip_stops": stops_deleted}


def cutoff_date(days: int, *, today: date | None = None) -> str:
    return ((today or now_bel().date()) - timedelta(days=max(1, int(days)))).isoformat()


def apply_retention(
    conn_factory: ConnFactory,
    *,
    trip_days: int,
    log_days: int,
    today: date | None = None,
    pause_s: float = 0.05,
) -> dict:
    trip_cutoff = cutoff_date(trip_days, today=today)
    log_cutoff = cutoff_date(log_days, today=today)
    return {
        "trip_cutoff": trip_cutoff,
        "log_cutoff": log_cutoff,
        "logs": prune_logs(conn_factory, cutoff=log_cutoff, pause_s=pause_s),
        **prune_trips(conn_factory, cutoff=trip_cutoff, pause_s=pause_s),
    }
