from __future__ import annotations

import sqlite3

import pytest

from app.traindb import _MigrationAwareConnection, _MigrationExecutionAbort, _STRICT_SCHEMA_INIT


def _connection(path):
    conn = sqlite3.connect(path, factory=_MigrationAwareConnection)
    conn.row_factory = sqlite3.Row
    return conn


def test_duplicate_column_is_the_only_tolerated_migration_error(tmp_path):
    conn = _connection(tmp_path / "duplicate.db")
    conn.execute("CREATE TABLE sample(id INTEGER PRIMARY KEY, existing TEXT)")
    conn.commit()
    token = _STRICT_SCHEMA_INIT.set(True)
    try:
        with conn:
            conn.execute("ALTER TABLE sample ADD COLUMN existing TEXT")
    finally:
        _STRICT_SCHEMA_INIT.reset(token)
        conn.close()


def test_arbitrary_migration_error_cannot_be_swallowed_or_marked_applied(tmp_path):
    conn = _connection(tmp_path / "rollback.db")
    conn.execute("CREATE TABLE sample(id INTEGER PRIMARY KEY)")
    conn.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT)")
    conn.commit()

    token = _STRICT_SCHEMA_INIT.set(True)
    try:
        with pytest.raises(_MigrationExecutionAbort):
            with conn:
                try:
                    conn.execute("ALTER TABLE missing_table ADD COLUMN impossible TEXT")
                except Exception:
                    # Mirrors the legacy migration executor. The fail-closed
                    # fence inherits BaseException specifically so it cannot be
                    # swallowed by this broad compatibility handler.
                    pass
                conn.execute(
                    "INSERT INTO schema_migrations(version,name,applied_at) VALUES(?,?,?)",
                    (99, "must_not_apply", "2026-08-30T00:00:00+00:00"),
                )
    finally:
        _STRICT_SCHEMA_INIT.reset(token)

    assert conn.execute("SELECT COUNT(*) FROM schema_migrations WHERE version=99").fetchone()[0] == 0
    conn.close()
