from __future__ import annotations

from pathlib import Path

from .config import DATA_DIR
from .db.connection import open_sqlite

DB_PATH = Path(DATA_DIR) / "profile.db"


def get_conn():
    return open_sqlite(str(DB_PATH), timeout=10, foreign_keys=True)


def init_personal_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS user_trips (
                trip_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                origin_id TEXT,
                origin_name TEXT,
                destination_id TEXT,
                destination_name TEXT,
                trip_date TEXT,
                planned_departure TEXT,
                planned_arrival TEXT,
                actual_departure TEXT,
                actual_arrival TEXT,
                vehicle_id TEXT,
                train_number TEXT,
                train_type TEXT,
                platform_origin TEXT,
                platform_destination TEXT,
                delay_minutes INTEGER DEFAULT 0,
                status TEXT DEFAULT 'planned',
                notes TEXT,
                source TEXT DEFAULT 'user',
                segments_json TEXT,
                score_json TEXT,
                planner_context_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_trip_favorites (
                favorite_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                favorite_type TEXT NOT NULL,
                label TEXT,
                station_id TEXT,
                station_name TEXT,
                origin_id TEXT,
                origin_name TEXT,
                destination_id TEXT,
                destination_name TEXT,
                vehicle_id TEXT,
                train_number TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_trip_routines (
                routine_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                origin_id TEXT,
                origin_name TEXT,
                destination_id TEXT,
                destination_name TEXT,
                weekday_mask TEXT,
                preferred_departure_time TEXT,
                preferred_arrival_time TEXT,
                is_enabled INTEGER DEFAULT 1,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_recent_searches_v2 (
                search_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                origin_id TEXT,
                origin_name TEXT,
                destination_id TEXT,
                destination_name TEXT,
                via_id TEXT,
                via_name TEXT,
                search_type TEXT DEFAULT 'planner',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_user_trips_user_id ON user_trips(user_id);
            CREATE INDEX IF NOT EXISTS idx_user_trips_user_date ON user_trips(user_id, trip_date);
            CREATE INDEX IF NOT EXISTS idx_user_trip_favorites_user_id ON user_trip_favorites(user_id);
            CREATE INDEX IF NOT EXISTS idx_user_trip_routines_user_id ON user_trip_routines(user_id);
            CREATE INDEX IF NOT EXISTS idx_user_recent_searches_v2_user_id ON user_recent_searches_v2(user_id, created_at DESC);
            """
        )
        existing = {row[1] for row in conn.execute("PRAGMA table_info(user_trips)").fetchall()}
        migrations = {
            "segments_json": "TEXT",
            "score_json": "TEXT",
            "planner_context_json": "TEXT",
        }
        for column, column_type in migrations.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE user_trips ADD COLUMN {column} {column_type}")
