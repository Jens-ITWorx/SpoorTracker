import sqlite3

from app.services import admin_service


def test_table_status_uses_fast_rowid_estimate_and_recent_activity():
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE trip_stops (id INTEGER PRIMARY KEY, recorded_at TEXT)')
    conn.executemany(
        'INSERT INTO trip_stops (recorded_at) VALUES (?)',
        [('2026-07-24T12:00:00Z',), ('2026-07-25T12:00:00Z',), ('2026-07-26T12:00:00Z',)],
    )

    exists, count, latest = admin_service._table_exists_and_stats(conn, 'trip_stops')

    assert exists is True
    assert count == 3
    assert latest == '2026-07-26T12:00:00Z'


def test_table_status_handles_missing_tables():
    conn = sqlite3.connect(':memory:')

    assert admin_service._table_exists_and_stats(conn, 'missing') == (False, 0, None)
