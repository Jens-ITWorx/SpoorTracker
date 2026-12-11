from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.realtime_runtime.health import evaluate_realtime_health
from app.services._shared import build_train_insights_payload
from app.traindb import TrainDB


def test_stale_retired_records_do_not_degrade_active_runtime_health():
    now = datetime.now(timezone.utc)
    status = {
        "started": True,
        "connections": 1,
        "registry": {
            "total_count": 2,
            "active_count": 1,
            "stale_count": 1,
            "max_freshness_s": 900,
            "active_max_freshness_s": 20,
        },
        "snapshots": {"count": 1, "latest_recorded_at": now.isoformat()},
        "intelligence": {"delay_density": 0.0},
        "last_error": None,
    }

    result = evaluate_realtime_health(status, now=now)

    assert result["status"] == "healthy"
    assert result["registry_freshness_s"] == 20


def test_weekday_punctuality_never_exceeds_one_hundred_percent():
    rows = [
        {
            "trip_date": f"2026-06-{(index % 28) + 1:02d}",
            "last_delay_s": 0,
            "max_delay_s": 0,
            "first_dep_ts": 1780000000 + index * 3600,
            "shortname": "IC 1",
        }
        for index in range(60)
    ]

    result = build_train_insights_payload(rows, "IC 1", "1")

    assert result["data_points"] == 60
    assert all(0 <= item["pct_on_time"] <= 100 for item in result["weekday_profile"])


def test_poll_log_cleanup_preserves_recent_iso_timestamps(tmp_path):
    db = TrainDB(str(tmp_path))
    now = datetime.now(timezone.utc)
    recent = now.isoformat()
    old = (now - timedelta(days=120)).isoformat()
    with db._conn() as conn:
        conn.executemany(
            """INSERT INTO poll_log
               (polled_at, source, trips_new, trips_upd, stops_new, stops_upd, duration_ms, error)
               VALUES (?, 'unit', 0, 0, 0, 0, 1, NULL)""",
            [(recent,), (old,)],
        )

    db.maintenance(force=False)

    with db._conn() as conn:
        remaining = [row[0] for row in conn.execute("SELECT polled_at FROM poll_log").fetchall()]
    assert recent in remaining
    assert old not in remaining


def test_alert_identity_migration_deduplicates_null_vehicle_ids(tmp_path):
    db = TrainDB(str(tmp_path))
    now = datetime.now(timezone.utc).isoformat()
    with db._conn() as conn:
        conn.executemany(
            """INSERT INTO service_alerts
               (alert_date, vehicle_id, station_id, header, body, alert_type, first_seen, last_seen)
               VALUES ('2026-07-12', NULL, NULL, 'Netwerkmelding', 'tekst', 'disturbance', ?, ?)""",
            [(now, now), (now, now)],
        )
        conn.execute("DELETE FROM schema_migrations WHERE version=15")

    migrated = TrainDB(str(tmp_path))

    with migrated._conn() as conn:
        rows = conn.execute(
            "SELECT vehicle_id, COUNT(*) FROM service_alerts WHERE header='Netwerkmelding' GROUP BY vehicle_id"
        ).fetchall()
    assert [tuple(row) for row in rows] == [("", 1)]
