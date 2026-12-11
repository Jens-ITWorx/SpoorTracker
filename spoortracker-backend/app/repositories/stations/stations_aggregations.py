from __future__ import annotations

from datetime import datetime, timedelta

from .stations_filters import build_summary_filters
from ...services.stats.delay_policy import stop_delay_sql, trip_destination_delay_expr, trip_last_cancelled_subquery, trip_peak_delay_expr


def summary_full_filtered(db,
                          from_date=None, to_date=None,
                          station_id=None, station_name=None, station_name_exact: bool = False,
                          vehicle_id=None, train_type=None,
                          delayed_only=False, include_recovered=False,
                          origin=None, destination=None,
                          time_from=None, time_to=None,
                          weekday=None,
                          min_delay_s=None, max_delay_s=None,
                          recovered_only: bool = False,
                          has_composition: bool | None = None,
                          min_stop_count: int | None = None,
                          canceled_only: bool = False,
                          include_train_search: bool = False) -> dict:
    w, params = build_summary_filters(
        from_date=from_date, to_date=to_date,
        station_id=station_id, station_name=station_name, station_name_exact=station_name_exact,
        vehicle_id=vehicle_id, train_type=train_type,
        delayed_only=delayed_only, include_recovered=include_recovered,
        origin=origin, destination=destination,
        time_from=time_from, time_to=time_to,
        weekday=weekday,
        min_delay_s=min_delay_s, max_delay_s=max_delay_s,
        recovered_only=recovered_only,
        has_composition=has_composition,
        min_stop_count=min_stop_count,
        canceled_only=canceled_only,
        include_train_search=include_train_search,
    )

    last_delay_expr = trip_destination_delay_expr("t", "s")
    peak_delay_expr = trip_peak_delay_expr("t", "s")
    agg_sql = f"""
        WITH trip_metrics AS MATERIALIZED (
            SELECT
                {last_delay_expr} AS last_delay_s,
                {peak_delay_expr} AS peak_delay_s,
                COALESCE({trip_last_cancelled_subquery()}, 0) AS last_cancelled
            FROM trips t WHERE {w}
        )
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN COALESCE(last_delay_s,0) > 0 AND COALESCE(last_cancelled,0)=0 THEN 1 ELSE 0 END) AS delayed,
            AVG(COALESCE(last_delay_s,0)) AS avg_delay_all_s,
            AVG(CASE WHEN COALESCE(last_delay_s,0) > 0 THEN last_delay_s END) AS avg_delay_delayed_s,
            AVG(COALESCE(peak_delay_s,0)) AS avg_peak_s,
            MAX(COALESCE(peak_delay_s,0)) AS max_peak_s,
            SUM(CASE WHEN COALESCE(peak_delay_s,0) > COALESCE(last_delay_s,0) AND COALESCE(peak_delay_s,0) > 0 THEN 1 ELSE 0 END) AS recovered,
            SUM(CASE WHEN COALESCE(last_cancelled,0) != 0 THEN 1 ELSE 0 END) AS canceled
        FROM trip_metrics
    """

    origins_sql = f"""
        SELECT COALESCE(st.standard_name, t.direction, '—') AS name, COUNT(*) AS cnt
        FROM trips t
        LEFT JOIN stations st ON st.station_id = t.origin_id
        WHERE {w}
        GROUP BY name ORDER BY cnt DESC LIMIT 8
    """
    dests_sql = f"""
        SELECT COALESCE(st.standard_name, t.direction, '—') AS name, COUNT(*) AS cnt
        FROM trips t
        LEFT JOIN stations st ON st.station_id = t.dest_id
        WHERE {w}
        GROUP BY name ORDER BY cnt DESC LIMIT 8
    """
    types_sql = f"""
        SELECT COALESCE(t.train_type,'IC') AS tt, COUNT(*) AS cnt
        FROM trips t WHERE {w}
        GROUP BY tt ORDER BY cnt DESC
    """

    with db._conn() as conn:
        agg = conn.execute(agg_sql, params).fetchone()
        origins = conn.execute(origins_sql, params).fetchall()
        dests = conn.execute(dests_sql, params).fetchall()
        types = conn.execute(types_sql, params).fetchall()

    total = agg[0] or 0
    delayed = agg[1] or 0
    avg_delay_all = round((agg[2] or 0) / 60, 1)
    avg_delay_delayed = round((agg[3] or 0) / 60, 1)
    avg_peak = round((agg[4] or 0) / 60, 1)
    max_peak = round((agg[5] or 0) / 60)
    recovered = agg[6] or 0
    canceled = agg[7] or 0

    on_time_cnt = max(0, total - delayed - canceled)
    return {
        "total": total,
        "delayed": delayed,
        "on_time": on_time_cnt,
        "pct_on_time": round((on_time_cnt / total) * 100, 1) if total else 0,
        # Frontend chart aliases
        "avg_delay":              avg_delay_all,
        "avg_delay_min":          avg_delay_all,
        "avg_delay_min_all":      avg_delay_all,
        "avg_delay_min_delayed":  avg_delay_delayed,
        "avg_arrival_delay_min":  avg_delay_all,
        "avg_peak_delay_min":     avg_peak,
        "max_peak_delay_min":     max_peak,
        "canceled_count":         canceled,
        "recovered_count": recovered,
        "top_origins": [{"station": r[0], "count": r[1]} for r in origins if r[0] and r[0] != "—"],
        "top_destinations": [{"station": r[0], "count": r[1]} for r in dests if r[0] and r[0] != "—"],
        "types": [{"type": r[0], "count": r[1]} for r in types],
    }


def get_station_intelligence(db, station_name: str, days: int = 60) -> dict:
    since = (datetime.now() - timedelta(days=max(1, int(days)))).date().isoformat()
    with db._conn() as conn:
        rows = conn.execute(
            """
            SELECT
                t.trip_date,
                t.train_type,
                MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0) AS delay_s,
                ts.platform_normal,
                ts.platform_current,
                ts.dep_canceled,
                ts.arr_canceled,
                t.trip_id,
                t.direction
            FROM trip_stops ts
            JOIN trips t ON t.trip_id = ts.trip_id
            WHERE ts.standard_name = ?
              AND t.trip_date >= ?
            ORDER BY t.trip_date DESC
            """,
            (station_name, since),
        ).fetchall()

    total = len(rows)
    if total == 0:
        return {
            "station": station_name,
            "sample_size": 0,
            "on_time_pct": None,
            "avg_delay_min": None,
            "cancel_pct": None,
            "platform_change_pct": None,
            "top_directions": [],
            "by_type": [],
            "reliability_score": None,
        }

    on_time = sum(1 for r in rows if (r[2] or 0) <= 0)
    avg_delay_min = round(sum((r[2] or 0) for r in rows) / total / 60, 1)
    cancels = sum(1 for r in rows if r[5] or r[6])
    plat_changes = sum(1 for r in rows if (r[3] and r[4] and r[3] != r[4]))

    direction_counts = {}
    type_stats = {}
    for r in rows:
        direction_counts[r[8] or "?"] = direction_counts.get(r[8] or "?", 0) + 1
        tt = r[1] or "IC"
        stat = type_stats.setdefault(tt, {"count": 0, "delay_sum": 0, "on_time": 0})
        stat["count"] += 1
        stat["delay_sum"] += (r[2] or 0)
        if (r[2] or 0) <= 0:
            stat["on_time"] += 1

    top_dirs = sorted(direction_counts.items(), key=lambda kv: kv[1], reverse=True)[:8]
    by_type = []
    for tt, st in sorted(type_stats.items(), key=lambda kv: kv[1]["count"], reverse=True):
        by_type.append({
            "type": tt,
            "count": st["count"],
            "on_time_pct": round(st["on_time"] * 100 / st["count"]) if st["count"] else None,
            "avg_delay_min": round((st["delay_sum"] / st["count"]) / 60, 1) if st["count"] else None,
        })

    reliability_score = round(
        (on_time / total) * 70
        + (1 - min(max(avg_delay_min, 0), 15) / 15) * 20
        + (1 - (plat_changes / total)) * 5
        + (1 - (cancels / total)) * 5,
        1,
    )

    return {
        "station": station_name,
        "sample_size": total,
        "on_time_pct": round(on_time * 100 / total),
        "avg_delay_min": avg_delay_min,
        "cancel_pct": round(cancels * 100 / total, 1),
        "platform_change_pct": round(plat_changes * 100 / total, 1),
        "top_directions": [{"direction": k, "count": v} for k, v in top_dirs],
        "by_type": by_type,
        "reliability_score": reliability_score,
    }
