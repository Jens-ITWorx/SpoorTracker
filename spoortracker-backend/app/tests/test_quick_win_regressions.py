"""Regressies uit de verbeteraudit van 2026-11 (quick wins)."""
from __future__ import annotations

from datetime import date, timedelta

from app.main import _is_ai_endpoint
from app.poller import _run_nightly_stats_sync
from app.traindb import TrainDB


def test_nightly_job_keeps_daily_stats_as_permanent_aggregate(tmp_path):
    """Retentiebeleid 2026-11-20: aggregaten (daily_stats) blijven altijd staan."""
    db = TrainDB(str(tmp_path))
    old = (date.today() - timedelta(days=400)).isoformat()
    recent = (date.today() - timedelta(days=10)).isoformat()
    with db._conn() as conn:
        conn.execute("INSERT INTO daily_stats(stat_date, train_type, computed_at) VALUES (?, 'IC', datetime('now'))", (old,))
        conn.execute("INSERT INTO daily_stats(stat_date, train_type, computed_at) VALUES (?, 'IC', datetime('now'))", (recent,))
        conn.commit()

    _run_nightly_stats_sync(db)

    with db._conn() as conn:
        remaining = {r[0] for r in conn.execute("SELECT stat_date FROM daily_stats")}
    assert old in remaining
    assert recent in remaining


def test_ai_rate_limit_scope_matches_only_ai_routes():
    for path in ("/api/ai/analyze/IC123", "/api/ai-analyse", "/api/reports/ai-draft"):
        assert _is_ai_endpoint(path), path
    for path in (
        "/api/trains/IC123",
        "/api/train-page/IC123",
        "/api/trips/detail/1",
        "/webhook/mail",
        "/api/daily-stats",
        "/api/stations/available",
    ):
        assert not _is_ai_endpoint(path), path


def test_route_prediction_payload_accepts_sqlite_rows():
    """/api/route-insights gaf een 500: repositories leveren sqlite3.Row."""
    import sqlite3
    from datetime import datetime

    from app.services._shared import build_route_prediction_payload

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT 'Brussel-Zuid' AS origin_name, 'Antwerpen-Centraal' AS dest_name, 120 AS last_delay_s,"
        " 300 AS max_delay_s, 3 AS sqlite_wd, 8 AS dep_hour, 'IC' AS train_type"
        " UNION ALL SELECT 'Brussel-Zuid', 'Antwerpen-Centraal', 0, 60, 4, 17, 'S'"
    ).fetchall()
    assert isinstance(rows[0], sqlite3.Row)

    payload = build_route_prediction_payload("Brussel-Zuid", "Antwerpen-Centraal", rows, datetime(2026, 11, 18, 8, 0))

    assert isinstance(payload, dict)
