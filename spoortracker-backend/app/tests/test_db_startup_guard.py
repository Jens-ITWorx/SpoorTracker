from __future__ import annotations
import sqlite3
import pytest
from app.db.startup_guard import assert_existing_sqlite_readable,verify_train_schema

def test_existing_malformed_train_db_is_rejected(tmp_path):
    db_path=tmp_path/"trains.db"; db_path.write_bytes(b"this is not sqlite")
    with pytest.raises(RuntimeError,match="structureel onleesbaar"): assert_existing_sqlite_readable(db_path)

def test_schema_guard_rejects_bookkeeping_without_actual_migration_state(tmp_path):
    db_path=tmp_path/"partial.db"; conn=sqlite3.connect(db_path); conn.executescript("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT); INSERT INTO schema_migrations VALUES(15, 'claimed-current', '2026-08-26T00:00:00Z'); CREATE TABLE trips(id INTEGER PRIMARY KEY); CREATE TABLE trip_stops(id INTEGER PRIMARY KEY);"); conn.close()
    class PartialDb:
        def _conn(self):
            connection=sqlite3.connect(db_path); connection.row_factory=sqlite3.Row; return connection
    with pytest.raises(RuntimeError,match="schema is incompleet"): verify_train_schema(PartialDb())
