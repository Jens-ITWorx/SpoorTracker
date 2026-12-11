"""P8: connecties en HTTP-clients worden gesloten of hergebruikt."""
from __future__ import annotations

import asyncio
import sqlite3

import pytest

from app.db.connection import ClosingConnection
from app.integrations import http_clients


def _open(path) -> ClosingConnection:
    conn = sqlite3.connect(str(path), factory=ClosingConnection)
    conn.close_on_exit = True
    return conn


def _is_closed(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return True
    return False


def test_with_block_commits_and_closes(tmp_path):
    db = tmp_path / "t.db"
    conn = _open(db)
    with conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.execute("INSERT INTO t VALUES (1)")
    assert _is_closed(conn)
    with _open(db) as check:
        assert check.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1


def test_with_block_rolls_back_and_closes_on_error(tmp_path):
    db = tmp_path / "t.db"
    with _open(db) as conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
    conn = _open(db)
    with pytest.raises(RuntimeError), conn:
        conn.execute("INSERT INTO t VALUES (1)")
        raise RuntimeError("boom")
    assert _is_closed(conn)
    with _open(db) as check:
        assert check.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0


def test_nested_with_only_outer_block_closes(tmp_path):
    conn = _open(tmp_path / "t.db")
    with conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
        with conn:
            conn.execute("INSERT INTO t VALUES (1)")
        assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1
    assert _is_closed(conn)


def test_plain_closing_connection_keeps_sqlite_semantics(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "t.db"), factory=ClosingConnection)
    with conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
    assert not _is_closed(conn)
    conn.close()


def test_traindb_connections_close_after_with(tmp_path):
    from app.traindb import TrainDB

    db = TrainDB(data_dir=str(tmp_path))
    with db._conn() as conn:
        conn.execute("SELECT COUNT(*) FROM trips").fetchone()
    assert _is_closed(conn)


def test_shared_client_is_reused_per_loop_and_closed():
    async def scenario():
        first = http_clients.shared_client("probe", timeout=5)
        second = http_clients.shared_client("probe", timeout=5)
        assert first is second
        await http_clients.aclose_all()
        assert first.is_closed
        third = http_clients.shared_client("probe", timeout=5)
        assert third is not first
        await http_clients.aclose_all()
        return first

    first = asyncio.run(scenario())

    async def other_loop():
        client = http_clients.shared_client("probe", timeout=5)
        await http_clients.aclose_all()
        return client

    assert asyncio.run(other_loop()) is not first


def test_train_intelligence_counts_recovered_trips_after_main_query(tmp_path):
    """Regressie: de recovered-telling liep vroeger via een al afgesloten blok."""
    from app.config import now_bel
    from app.traindb import TrainDB

    db = TrainDB(data_dir=str(tmp_path))
    today = now_bel().strftime("%Y-%m-%d")
    with db._conn() as conn:
        conn.execute(
            "INSERT INTO trips (vehicle_id, shortname, train_number, train_type, trip_date,"
            " first_seen, last_seen, recovered) VALUES (?,?,?,?,?,?,?,1)",
            ("BE.NMBS.IC1234", "IC 1234", "1234", "IC", today, today, today),
        )
    result = db.get_train_intelligence_deep("IC1234")
    assert result["recovered_count"] == 1
