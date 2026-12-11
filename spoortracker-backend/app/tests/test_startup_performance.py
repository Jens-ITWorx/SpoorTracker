from __future__ import annotations

import asyncio
import sqlite3

from app import poller
from app import traindb as traindb_module
from app.jobs import startup_tasks
from app.services import admin_service
from app.traindb import TrainDB


def test_startup_health_check_does_not_scan_the_complete_database(tmp_path, monkeypatch):
    db_path = tmp_path / "trains.db"
    db_path.touch()
    statements: list[str] = []

    class FakeConnection:
        def execute(self, statement: str):
            statements.append(statement)
            return self

        def fetchone(self):
            return (0,)

        def close(self):
            return None

    monkeypatch.setattr(traindb_module.sqlite3, "connect", lambda *_args, **_kwargs: FakeConnection())
    db = TrainDB.__new__(TrainDB)
    db.db_path = str(db_path)

    db._ensure_healthy()

    assert any("schema_version" in statement for statement in statements)
    assert all("integrity_check" not in statement for statement in statements)


def test_startup_health_check_quarantines_an_unreadable_sqlite_file(tmp_path):
    db_path = tmp_path / "trains.db"
    db_path.write_bytes(b"this is not a sqlite database")
    db = TrainDB.__new__(TrainDB)
    db.db_path = str(db_path)

    db._ensure_healthy()

    assert not db_path.exists()
    assert len(list(tmp_path.glob("trains.db.corrupt_*"))) == 1


def test_startup_health_check_does_not_quarantine_a_transient_lock(tmp_path, monkeypatch):
    db_path = tmp_path / "trains.db"
    db_path.touch()

    def locked_connection(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(traindb_module.sqlite3, "connect", locked_connection)
    db = TrainDB.__new__(TrainDB)
    db.db_path = str(db_path)

    db._ensure_healthy()

    assert db_path.exists()
    assert not list(tmp_path.glob("trains.db.corrupt_*"))


def test_nightly_maintenance_is_offloaded_from_the_api_event_loop(monkeypatch):
    database = object()
    calls: list[tuple[object, tuple[object, ...]]] = []

    def fake_maintenance(candidate):
        assert candidate is database

    async def fake_to_thread(function, *args):
        calls.append((function, args))
        function(*args)

    monkeypatch.setattr(poller, "_run_nightly_stats_sync", fake_maintenance)
    monkeypatch.setattr(poller.asyncio, "to_thread", fake_to_thread)

    asyncio.run(poller.run_nightly_stats(database))

    assert calls == [(fake_maintenance, (database,))]


def test_lifespan_yields_before_the_live_poller_can_take_the_event_loop(monkeypatch):
    events: list[str] = []

    for name in ("init_auth_db", "init_personal_db", "_ensure_storage_ready", "_ensure_admin_exists"):
        monkeypatch.setattr(startup_tasks, name, lambda: None)

    async def start_realtime():
        events.append("realtime")
        await asyncio.sleep(0)

    def start_live(**_kwargs):
        events.append("live-poller-created")
        return object()

    async def idle_bootstrap(**_kwargs):
        await asyncio.sleep(3600)

    async def no_op(*_args, **_kwargs):
        return None

    monkeypatch.delenv("SPOORTRACK_DISABLE_BACKGROUND_JOBS", raising=False)
    monkeypatch.setattr(startup_tasks, "start_realtime_manager", start_realtime)
    monkeypatch.setattr(startup_tasks, "start_live_poller", start_live)
    monkeypatch.setattr(startup_tasks, "start_mail_poller", lambda **_kwargs: None)
    monkeypatch.setattr(startup_tasks, "start_session_cleanup", lambda: None)
    monkeypatch.setattr(startup_tasks, "start_gtfs_refresh", lambda: None)
    monkeypatch.setattr(startup_tasks, "start_db_maintenance", lambda _db: None)
    monkeypatch.setattr(startup_tasks, "_prime_live_data_if_stale", idle_bootstrap)
    monkeypatch.setattr(startup_tasks, "stop_live_poller", no_op)
    monkeypatch.setattr(startup_tasks, "stop_mail_poller", no_op)
    monkeypatch.setattr(startup_tasks, "_close_irail_client", no_op)

    async def exercise_lifespan():
        async with startup_tasks.create_lifespan(poll_interval=60)(None):
            events.append("lifespan-yielded")

    asyncio.run(exercise_lifespan())

    assert events == ["realtime", "live-poller-created", "lifespan-yielded"]


def test_public_health_check_never_waits_for_database_statistics(monkeypatch):
    class SlowDatabase:
        def stats(self):
            raise AssertionError("liveness must not query trains.db")

        def count_trips(self):
            raise AssertionError("liveness must not query trip_store.db")

    admin_service.api_cache.invalidate("health:summary")
    monkeypatch.setattr(admin_service, "traindb", SlowDatabase())
    monkeypatch.setattr(admin_service, "store", SlowDatabase())

    payload = admin_service.health_payload()

    assert payload["status"] == "ok"
    assert payload["total_trips"] is None
