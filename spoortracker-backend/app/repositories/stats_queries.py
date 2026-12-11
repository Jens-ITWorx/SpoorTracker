"""Stats-specific query helpers extracted from the stats router."""
from __future__ import annotations

from typing import Any, Optional

from ..deps import traindb
from ..services.stats.delay_policy import stop_delay_sql, stop_cancelled_sql, trip_last_delay_subquery, trip_peak_delay_subquery, trip_last_cancelled_subquery, trip_destination_delay_expr, trip_peak_delay_expr


def require_traindb():
    if not traindb:
        raise RuntimeError("traindb niet beschikbaar")
    return traindb


def get_network_stats_rows(since: str) -> dict[str, Any]:
    """Network-level stats computed directly from trips.

    Do not sum station-level daily_aggregates here: those rows are per station
    stop/call aggregates and would double-count trips that stop at multiple
    stations.  Reports and dashboard KPIs must be trip-level unless explicitly
    labelled as station calls.
    """
    db = require_traindb()
    last_delay = trip_last_delay_subquery("t", "s")
    peak_delay = trip_peak_delay_subquery("t", "s")
    dest_delay = trip_destination_delay_expr("t", "s")
    peak_delay_effective = trip_peak_delay_expr("t", "s")
    last_cancelled = trip_last_cancelled_subquery("t", "s")
    with db._conn() as conn:
        daily = conn.execute(
            f"""
            SELECT trip_date AS date,
                   COUNT(*) AS total_trips,
                   SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND {dest_delay} <= 0 THEN 1 ELSE 0 END) AS on_time_trips,
                   SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND {dest_delay} > 0 THEN 1 ELSE 0 END) AS delayed_trips,
                   SUM(CASE WHEN COALESCE({last_cancelled},0)!=0 THEN 1 ELSE 0 END) AS cancelled_trips,
                   ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN {dest_delay} END)/60.0, 1) AS avg_delay_min,
                   ROUND(MAX({peak_delay_effective})/60.0, 0) AS max_delay_min,
                   CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END)>0
                        THEN ROUND(100.0*SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND {dest_delay}<=0 THEN 1 ELSE 0 END)/SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END), 1)
                        ELSE NULL END AS pct_on_time
            FROM trips t
            WHERE t.trip_date >= ?
            GROUP BY trip_date
            ORDER BY trip_date ASC
            """,
            (since,),
        ).fetchall()
        by_type = conn.execute(
            f"""
            SELECT COALESCE(t.train_type, 'UNKNOWN') AS train_type,
                   COUNT(*) AS total_trips,
                   SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND {dest_delay}>0 THEN 1 ELSE 0 END) AS delayed_trips,
                   ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN {dest_delay} END)/60.0,1) AS avg_delay_min,
                   CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END)>0
                        THEN ROUND(100.0*SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND {dest_delay}<=0 THEN 1 ELSE 0 END)/SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END), 1)
                        ELSE NULL END AS pct_on_time
            FROM trips t
            WHERE t.trip_date >= ?
            GROUP BY COALESCE(t.train_type, 'UNKNOWN')
            ORDER BY total_trips DESC
            LIMIT 10
            """,
            (since,),
        ).fetchall()
        stop_delay = stop_delay_sql("ts")
        stop_cancelled = stop_cancelled_sql("ts")
        worst = conn.execute(
            f"""
            SELECT ts.standard_name AS station_name,
                   COUNT(*) AS total_trips,
                   SUM(CASE WHEN {stop_cancelled}=0 AND {stop_delay}>0 THEN 1 ELSE 0 END) AS delayed_trips,
                   ROUND(AVG(CASE WHEN {stop_cancelled}=0 THEN {stop_delay} END)/60.0,1) AS avg_delay_min,
                   CASE WHEN SUM(CASE WHEN {stop_cancelled}=0 THEN 1 ELSE 0 END)>0
                        THEN ROUND(100.0*SUM(CASE WHEN {stop_cancelled}=0 AND {stop_delay}<=0 THEN 1 ELSE 0 END)/SUM(CASE WHEN {stop_cancelled}=0 THEN 1 ELSE 0 END), 1)
                        ELSE NULL END AS pct_on_time
            FROM trip_stops ts
            JOIN trips t ON t.trip_id=ts.trip_id
            WHERE t.trip_date >= ? AND ts.standard_name IS NOT NULL
            GROUP BY ts.station_id, ts.standard_name
            HAVING total_trips >= 5
            ORDER BY pct_on_time ASC, avg_delay_min DESC
            LIMIT 10
            """,
            (since,),
        ).fetchall()
        total_row = conn.execute(
            f"""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND {dest_delay}<=0 THEN 1 ELSE 0 END) AS on_time,
                   SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND {dest_delay}>0 THEN 1 ELSE 0 END) AS delayed,
                   SUM(CASE WHEN COALESCE({last_cancelled},0)!=0 THEN 1 ELSE 0 END) AS cancelled,
                   ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN {dest_delay} END)/60.0,1) AS avg_delay_min,
                   ROUND(MAX({peak_delay_effective})/60.0,0) AS max_delay_min,
                   CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END)>0
                        THEN ROUND(100.0*SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND {dest_delay}<=0 THEN 1 ELSE 0 END)/SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END), 1)
                        ELSE NULL END AS pct_on_time
            FROM trips t
            WHERE t.trip_date >= ?
            """,
            (since,),
        ).fetchone()
    return {"daily": daily, "by_type": by_type, "worst": worst, "total_row": total_row}


def get_station_reliability_row(name: str, since: str):
    db = require_traindb()
    stop_delay = stop_delay_sql("ts")
    stop_cancelled = stop_cancelled_sql("ts")
    with db._conn() as conn:
        return conn.execute(
            f"""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN {stop_cancelled}=0 AND {stop_delay} <= 0 THEN 1 ELSE 0 END) AS on_time,
                   SUM(CASE WHEN {stop_cancelled}=0 THEN 1 ELSE 0 END) AS operational_total,
                   ROUND(AVG(CASE WHEN {stop_cancelled}=0 THEN {stop_delay} END)/60.0,1) AS avg_min,
                   ROUND(MAX(CASE WHEN {stop_cancelled}=0 THEN {stop_delay} ELSE 0 END)/60.0,0) AS max_min
            FROM trip_stops ts JOIN trips t ON t.trip_id=ts.trip_id
            WHERE ts.standard_name LIKE ? AND t.trip_date >= ?
            """,
            (f"%{name}%", since),
        ).fetchone()


def get_route_db_summary(from_station: str, to_station: str, since: str):
    db = require_traindb()
    dest_delay = trip_destination_delay_expr("t", "s")
    peak_delay = trip_peak_delay_expr("t", "s")
    last_cancelled = trip_last_cancelled_subquery("t", "s")
    with db._conn() as conn:
        return conn.execute(
            f"""
            SELECT
                COUNT(DISTINCT t.trip_id) AS total,
                SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({dest_delay},0)<=0 THEN 1 ELSE 0 END) AS on_time,
                SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END) AS operational_total,
                ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({dest_delay},0) END)/60.0,1) AS avg_delay_min,
                ROUND(MAX(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({peak_delay},0) ELSE 0 END)/60.0,0) AS max_delay_min
            FROM trips t
            LEFT JOIN stations os ON os.station_id=t.origin_id
            LEFT JOIN stations ds ON ds.station_id=t.dest_id
            WHERE t.trip_date >= ?
              AND LOWER(COALESCE(os.standard_name,'')) LIKE ?
              AND (LOWER(COALESCE(ds.standard_name,'')) LIKE ?
                   OR LOWER(COALESCE(t.direction,'')) LIKE ?)
            """,
            (since, f"%{from_station.lower()}%", f"%{to_station.lower()}%", f"%{to_station.lower()}%"),
        ).fetchone()


def lookup_train_history(collapsed: str, spaced: str, history_limit: int):
    db = require_traindb()
    with db._conn() as conn:
        like_values = [collapsed, spaced, collapsed.replace(' ', ''), spaced.replace(' ', '')]
        placeholders = ','.join('?' for _ in like_values)
        query = f"""
            SELECT t.vehicle_id, t.shortname, t.train_type, t.trip_date, t.direction, t.poll_count,
                   fs.standard_name AS origin_name, ls.standard_name AS dest_name,
                   COALESCE(fs.sched_dep_ts, fs.sched_arr_ts) AS first_dep_ts,
                   MAX(COALESCE(ls.arrival_delay,0), COALESCE(ls.departure_delay,0), 0) AS last_delay_s,
                   COALESCE((SELECT MAX(MAX(COALESCE(arrival_delay,0), COALESCE(departure_delay,0), 0))
                             FROM trip_stops WHERE trip_id = t.trip_id), 0) AS max_delay_s
            FROM trips t
            LEFT JOIN trip_stops fs ON fs.trip_id = t.trip_id AND fs.stop_seq = (SELECT MIN(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
            LEFT JOIN trip_stops ls ON ls.trip_id = t.trip_id AND ls.stop_seq = (SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
            WHERE REPLACE(UPPER(t.shortname), ' ', '') IN ({placeholders}) OR REPLACE(UPPER(t.vehicle_id), ' ', '') IN ({placeholders})
            ORDER BY t.trip_date DESC
            LIMIT ?
        """
        vals = [v.upper() for v in like_values]
        return [dict(r) for r in conn.execute(query, vals + vals + [history_limit]).fetchall()]


def get_route_prediction_rows(origin: str, destination: str):
    db = require_traindb()
    with db._conn() as conn:
        return conn.execute(
            """
            SELECT
                COALESCE(os.standard_name,'') AS origin_name,
                COALESCE(ds.standard_name, t.direction,'') AS dest_name,
                MAX(COALESCE(ls.arrival_delay,0), COALESCE(ls.departure_delay,0), 0) AS last_delay_s,
                -- Gecorreleerd per rit (index idx_stops_trip) i.p.v. een afgeleide
                -- tabel die bij elke aanroep heel trip_stops aggregeerde.
                COALESCE((SELECT MAX(MAX(COALESCE(arrival_delay,0), COALESCE(departure_delay,0), 0))
                          FROM trip_stops WHERE trip_id = t.trip_id), 0) AS max_delay_s,
                CAST(strftime('%w', t.trip_date) AS INTEGER) AS sqlite_wd,
                CAST(strftime('%H', datetime(
                    COALESCE(fs.sched_dep_ts, fs.sched_arr_ts),
                    'unixepoch', 'localtime')) AS INTEGER) AS dep_hour,
                t.train_type
            FROM trips t
            LEFT JOIN stations os ON os.station_id = t.origin_id
            LEFT JOIN stations ds ON ds.station_id = t.dest_id
            LEFT JOIN trip_stops fs ON fs.trip_id = t.trip_id
                AND fs.stop_seq = (SELECT MIN(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
            LEFT JOIN trip_stops ls ON ls.trip_id = t.trip_id
                AND ls.stop_seq = (SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
            WHERE LOWER(COALESCE(os.standard_name,'')) LIKE ?
              AND (LOWER(COALESCE(ds.standard_name,'')) LIKE ?
                   OR LOWER(COALESCE(t.direction,'')) LIKE ?)
            ORDER BY t.trip_date DESC
            LIMIT 500
            """,
            (f"%{origin}%", f"%{destination}%", f"%{destination}%"),
        ).fetchall()


def get_platform_changes_rows(from_date: Optional[str], to_date: Optional[str], station: Optional[str]):
    db = require_traindb()
    with db._conn() as conn:
        where, params = ["1=1"], []
        if from_date:
            where.append("trip_date >= ?")
            params.append(from_date)
        if to_date:
            where.append("trip_date <= ?")
            params.append(to_date)
        if station:
            where.append("station_name LIKE ?")
            params.append(f"%{station}%")
        return conn.execute(
            f"""
            SELECT station_name, COUNT(*) AS changes,
                   COUNT(DISTINCT trip_date) AS days,
                   platform_sched, platform_actual
            FROM platform_changes
            WHERE {' AND '.join(where)}
            GROUP BY station_name
            ORDER BY changes DESC LIMIT 50
            """,
            params,
        ).fetchall()


def get_service_alerts_rows(from_date: Optional[str], limit: int):
    db = require_traindb()
    with db._conn() as conn:
        where, params = ["1=1"], []
        if from_date:
            where.append("alert_date >= ?")
            params.append(from_date)
        return conn.execute(
            f"""
            SELECT * FROM service_alerts
            WHERE {' AND '.join(where)}
            ORDER BY last_seen DESC LIMIT ?
            """,
            params + [limit],
        ).fetchall()


def get_occupancy_rows(from_date: Optional[str], station: Optional[str]):
    db = require_traindb()
    with db._conn() as conn:
        where, params = ["occupancy != 'unknown'"], []
        if from_date:
            where.append("trip_date >= ?")
            params.append(from_date)
        if station:
            where.append("station_name LIKE ?")
            params.append(f"%{station}%")
        return conn.execute(
            f"""
            SELECT station_name,
                   COUNT(CASE WHEN occupancy='low'    THEN 1 END) AS low,
                   COUNT(CASE WHEN occupancy='medium' THEN 1 END) AS medium,
                   COUNT(CASE WHEN occupancy='high'   THEN 1 END) AS high,
                   COUNT(*) AS total
            FROM occupancy_log
            WHERE {' AND '.join(where)}
            GROUP BY station_name ORDER BY total DESC LIMIT 30
            """,
            params,
        ).fetchall()


def get_analytics_rows(view: str, from_d: str, to_d: str, train_type: Optional[str], station: Optional[str]):
    db = require_traindb()
    stop_delay = stop_delay_sql("ts")
    stop_cancelled = stop_cancelled_sql("ts")
    dest_delay = trip_destination_delay_expr("t", "s")
    peak_delay = trip_peak_delay_expr("t", "s")
    last_cancelled = trip_last_cancelled_subquery("t", "s")
    with db._conn() as conn:
        if view == "delay_by_date":
            return conn.execute(
                f"""
                SELECT
                    t.trip_date AS date,
                    COUNT(DISTINCT t.trip_id) AS trips,
                    ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({dest_delay},0) END)/60.0,1) AS avg_delay_min,
                    CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END)>0
                         THEN ROUND(100.0 * SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({dest_delay},0)<=0 THEN 1 ELSE 0 END) / SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END))
                         ELSE NULL END AS pct_on_time
                FROM trips t
                WHERE t.trip_date BETWEEN ? AND ?
                  AND (? IS NULL OR t.train_type = ?)
                GROUP BY t.trip_date ORDER BY t.trip_date ASC
                """,
                (from_d, to_d, train_type, train_type),
            ).fetchall()
        if view == "delay_by_hour":
            return conn.execute(
                f"""
                SELECT
                    CAST(strftime('%H', datetime(
                        COALESCE(ts.sched_dep_ts, ts.sched_arr_ts),
                        'unixepoch', 'localtime')) AS INTEGER) AS hour,
                    COUNT(*) AS trips,
                    ROUND(AVG(CASE WHEN {stop_cancelled}=0 THEN {stop_delay} END)/60.0,1) AS avg_delay_min,
                    CASE WHEN SUM(CASE WHEN {stop_cancelled}=0 THEN 1 ELSE 0 END)>0
                         THEN ROUND(100.0 * SUM(CASE WHEN {stop_cancelled}=0 AND {stop_delay}<=0 THEN 1 ELSE 0 END) / SUM(CASE WHEN {stop_cancelled}=0 THEN 1 ELSE 0 END))
                         ELSE NULL END AS pct_on_time
                FROM trip_stops ts
                JOIN trips t ON t.trip_id = ts.trip_id
                WHERE t.trip_date BETWEEN :from_d AND :to_d
                  AND COALESCE(ts.sched_dep_ts, ts.sched_arr_ts) IS NOT NULL
                  AND (:tt IS NULL OR t.train_type = :tt)
                  AND (:st IS NULL OR ts.standard_name LIKE :stlike)
                GROUP BY hour ORDER BY hour ASC
                """,
                {"from_d": from_d, "to_d": to_d, "tt": train_type, "st": station, "stlike": f"%{station}%" if station else None},
            ).fetchall()
        if view == "delay_by_weekday":
            return conn.execute(
                f"""
                SELECT
                    (CAST(strftime('%w', t.trip_date) AS INTEGER) + 6) % 7 AS weekday,
                    COUNT(DISTINCT t.trip_id) AS trips,
                    ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({dest_delay},0) END)/60.0,1) AS avg_delay_min,
                    CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END)>0
                         THEN ROUND(100.0 * SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({dest_delay},0)<=0 THEN 1 ELSE 0 END) / SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END))
                         ELSE NULL END AS pct_on_time
                FROM trips t
                WHERE t.trip_date BETWEEN ? AND ?
                  AND (? IS NULL OR t.train_type = ?)
                GROUP BY weekday ORDER BY weekday ASC
                """,
                (from_d, to_d, train_type, train_type),
            ).fetchall()
        if view == "delay_by_type":
            return conn.execute(
                f"""
                SELECT
                    COALESCE(t.train_type,'IC') AS type,
                    COUNT(DISTINCT t.trip_id) AS trips,
                    ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({dest_delay},0) END)/60.0,1) AS avg_delay_min,
                    ROUND(MAX(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({peak_delay},0) ELSE 0 END)/60.0,0) AS max_delay_min,
                    CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END)>0
                         THEN ROUND(100.0 * SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({dest_delay},0)<=0 THEN 1 ELSE 0 END) / SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END))
                         ELSE NULL END AS pct_on_time
                FROM trips t
                WHERE t.trip_date BETWEEN ? AND ?
                  AND (? IS NULL OR t.train_type = ?)
                GROUP BY type ORDER BY avg_delay_min DESC
                """,
                (from_d, to_d, train_type, train_type),
            ).fetchall()
        if view == "route_reliability":
            return conn.execute(
                f"""
                SELECT
                    COALESCE(os.standard_name,'?') AS origin,
                    COALESCE(ds.standard_name, t.direction,'?') AS dest,
                    COUNT(DISTINCT t.trip_id) AS trips,
                    ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({dest_delay},0) END)/60.0,1) AS avg_delay_min,
                    CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END)>0
                         THEN ROUND(100.0 * SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({dest_delay},0)<=0 THEN 1 ELSE 0 END) / SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END))
                         ELSE NULL END AS pct_on_time
                FROM trips t
                LEFT JOIN stations os ON os.station_id=t.origin_id
                LEFT JOIN stations ds ON ds.station_id=t.dest_id
                WHERE t.trip_date BETWEEN ? AND ?
                  AND (? IS NULL OR t.train_type=?)
                  AND COALESCE(t.origin_id, '') <> COALESCE(t.dest_id, '')
                  AND LOWER(TRIM(COALESCE(os.standard_name, ''))) <> LOWER(TRIM(COALESCE(ds.standard_name, t.direction, '')))
                GROUP BY origin, dest
                HAVING trips >= 3
                ORDER BY avg_delay_min DESC LIMIT 20
                """,
                (from_d, to_d, train_type, train_type),
            ).fetchall()
        if view == "station_trend":
            return conn.execute(
                f"""
                SELECT strftime('%Y-W%W', t.trip_date) AS week,
                       COUNT(DISTINCT t.trip_id) AS trips,
                       ROUND(AVG(CASE WHEN {stop_cancelled}=0 THEN {stop_delay} END)/60.0,1) AS avg_delay_min,
                       CASE WHEN SUM(CASE WHEN {stop_cancelled}=0 THEN 1 ELSE 0 END)>0
                            THEN ROUND(100.0 * SUM(CASE WHEN {stop_cancelled}=0 AND {stop_delay}<=0 THEN 1 ELSE 0 END) / SUM(CASE WHEN {stop_cancelled}=0 THEN 1 ELSE 0 END))
                            ELSE NULL END AS pct_on_time
                FROM trip_stops ts
                JOIN trips t ON t.trip_id=ts.trip_id
                WHERE ts.standard_name LIKE ? AND t.trip_date BETWEEN ? AND ?
                GROUP BY week ORDER BY week ASC
                """,
                (f"%{station}%", from_d, to_d),
            ).fetchall()
        if view == "platform_trend":
            return conn.execute(
                """
                SELECT trip_date AS date,
                       COUNT(*) AS changes,
                       COUNT(DISTINCT station_name) AS stations_affected
                FROM platform_changes
                WHERE trip_date BETWEEN ? AND ?
                  AND (? IS NULL OR station_name LIKE ?)
                GROUP BY date ORDER BY date ASC
                """,
                (from_d, to_d, station, f"%{station}%" if station else None),
            ).fetchall()
        if view == "occupancy_by_hour":
            return conn.execute(
                """
                -- recorded_at is ISO-tekst met tijdzone (oudere rijen mogelijk epoch).
                SELECT CAST(strftime('%H', CASE WHEN instr(recorded_at, '-') > 0 THEN recorded_at
                                                ELSE datetime(recorded_at, 'unixepoch') END,
                                     'localtime') AS INTEGER) AS hour,
                       COUNT(CASE WHEN occupancy='low'    THEN 1 END) AS low,
                       COUNT(CASE WHEN occupancy='medium' THEN 1 END) AS medium,
                       COUNT(CASE WHEN occupancy='high'   THEN 1 END) AS high,
                       COUNT(*) AS total
                FROM occupancy_log
                WHERE trip_date BETWEEN ? AND ?
                  AND (? IS NULL OR station_name LIKE ?)
                  AND occupancy != 'unknown'
                GROUP BY hour ORDER BY hour ASC
                """,
                (from_d, to_d, station, f"%{station}%" if station else None),
            ).fetchall()
        if view == "network_heatmap":
            return conn.execute(
                f"""
                SELECT ts.standard_name AS station,
                       (CAST(strftime('%w', t.trip_date) AS INTEGER) + 6) % 7 AS weekday,
                       COUNT(*) AS trips,
                       SUM(CASE WHEN {stop_cancelled}=0 THEN 1 ELSE 0 END) AS operational_stops,
                       SUM(CASE WHEN {stop_cancelled}!=0 THEN 1 ELSE 0 END) AS cancelled_stops,
                       ROUND(AVG(CASE WHEN {stop_cancelled}=0 THEN {stop_delay} END)/60.0,1) AS avg_delay_min
                FROM trip_stops ts
                JOIN trips t ON t.trip_id = ts.trip_id
                WHERE t.trip_date BETWEEN ? AND ?
                  AND (? IS NULL OR t.train_type=?)
                GROUP BY station, weekday
                HAVING trips >= 5
                ORDER BY avg_delay_min DESC
                """,
                (from_d, to_d, train_type, train_type),
            ).fetchall()
    raise ValueError(f"Onbekend view: {view}")


def get_network_report_rows(from_d: str, to_d: str, train_type: Optional[str], top_n: int):
    db = require_traindb()
    dest_delay = "COALESCE(sm.dest_delay_s, t.delay_at_dest_s, 0)"
    peak_delay = "COALESCE(sm.peak_delay_s, t.peak_delay_s, 0)"
    last_cancelled = "COALESCE(sm.cancelled, 0)"
    with db._conn() as conn:
        conn.execute("DROP TABLE IF EXISTS temp.report_stop_metrics")
        conn.execute(
            """
            CREATE TEMP TABLE report_stop_metrics AS
            WITH selected_trips AS (
                SELECT trip_id
                FROM trips
                WHERE trip_date BETWEEN ? AND ?
                  AND (? IS NULL OR train_type=?)
            ),
            last_sequences AS (
                SELECT ts.trip_id, MAX(ts.stop_seq) AS last_seq
                FROM trip_stops ts
                JOIN selected_trips st ON st.trip_id=ts.trip_id
                GROUP BY ts.trip_id
            )
            SELECT
                ts.trip_id,
                MAX(MAX(COALESCE(ts.arrival_delay,0), COALESCE(ts.departure_delay,0), 0)) AS peak_delay_s,
                MAX(CASE WHEN ts.stop_seq=ls.last_seq THEN MAX(COALESCE(ts.arrival_delay,0), COALESCE(ts.departure_delay,0), 0) END) AS dest_delay_s,
                MAX(CASE WHEN ts.stop_seq=ls.last_seq AND (COALESCE(ts.arr_canceled,0)<>0 OR COALESCE(ts.dep_canceled,0)<>0) THEN 1 ELSE 0 END) AS cancelled
            FROM trip_stops ts
            JOIN selected_trips st ON st.trip_id=ts.trip_id
            JOIN last_sequences ls ON ls.trip_id=ts.trip_id
            GROUP BY ts.trip_id
            """,
            (from_d, to_d, train_type, train_type),
        )
        conn.execute("CREATE INDEX temp.idx_report_stop_metrics_trip ON report_stop_metrics(trip_id)")
        routes = conn.execute(
            f"""
            SELECT COALESCE(os.standard_name,'?') AS origin,
                   COALESCE(ds.standard_name,t.direction,'?') AS dest,
                   COUNT(DISTINCT t.trip_id) AS trips,
                   ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({dest_delay},0) END)/60.0,1) AS avg_delay_min,
                   CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END)>0
                        THEN ROUND(100.0*SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({dest_delay},0)<=0 THEN 1 ELSE 0 END)/SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END))
                        ELSE NULL END AS pct_on_time
            FROM trips t
            LEFT JOIN stations os ON os.station_id=t.origin_id
            LEFT JOIN stations ds ON ds.station_id=t.dest_id
            LEFT JOIN report_stop_metrics sm ON sm.trip_id=t.trip_id
            WHERE t.trip_date BETWEEN ? AND ?
              AND (? IS NULL OR t.train_type=?)
              AND COALESCE(t.origin_id, '') <> COALESCE(t.dest_id, '')
              AND LOWER(TRIM(COALESCE(os.standard_name, ''))) <> LOWER(TRIM(COALESCE(ds.standard_name, t.direction, '')))
            GROUP BY origin, dest HAVING trips>=3
            ORDER BY avg_delay_min DESC LIMIT ?
            """,
            (from_d, to_d, train_type, train_type, top_n),
        ).fetchall()
        by_type = conn.execute(
            f"""
            SELECT COALESCE(t.train_type,'IC') AS type,
                   COUNT(DISTINCT t.trip_id) AS trips,
                   ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({dest_delay},0) END)/60.0,1) AS avg_delay_min,
                   CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END)>0
                        THEN ROUND(100.0*SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({dest_delay},0)<=0 THEN 1 ELSE 0 END)/SUM(CASE WHEN COALESCE({last_cancelled},0)=0 THEN 1 ELSE 0 END))
                        ELSE NULL END AS pct_on_time
            FROM trips t
            LEFT JOIN report_stop_metrics sm ON sm.trip_id=t.trip_id
            WHERE t.trip_date BETWEEN ? AND ?
                  AND (? IS NULL OR t.train_type=?)
            GROUP BY type ORDER BY trips DESC
            """,
            (from_d, to_d, train_type, train_type),
        ).fetchall()
        delay_distribution = conn.execute(
            f"""
            SELECT
                SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({peak_delay},0)<=0 THEN 1 ELSE 0 END) AS on_time,
                SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({peak_delay},0)>0 AND COALESCE({peak_delay},0)<300 THEN 1 ELSE 0 END) AS minor,
                SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({peak_delay},0)>=300 AND COALESCE({peak_delay},0)<900 THEN 1 ELSE 0 END) AS moderate,
                SUM(CASE WHEN COALESCE({last_cancelled},0)=0 AND COALESCE({peak_delay},0)>=900 THEN 1 ELSE 0 END) AS major,
                SUM(CASE WHEN COALESCE({last_cancelled},0)<>0 THEN 1 ELSE 0 END) AS cancelled
            FROM trips t
            LEFT JOIN report_stop_metrics sm ON sm.trip_id=t.trip_id
            WHERE t.trip_date BETWEEN ? AND ?
              AND (? IS NULL OR t.train_type=?)
            """,
            (from_d, to_d, train_type, train_type),
        ).fetchone()
    return {"routes": routes, "by_type": by_type, "delay_distribution": dict(delay_distribution) if delay_distribution else {}}

def get_route_report_trend(origin: str, destination: str, from_d: str, to_d: str):
    db = require_traindb()
    dest_delay = trip_destination_delay_expr("t", "s")
    last_cancelled = trip_last_cancelled_subquery("t", "s")
    with db._conn() as conn:
        return conn.execute(
            f"""
            SELECT strftime('%Y-W%W', t.trip_date) AS week,
                   COUNT(DISTINCT t.trip_id) AS trips,
                   ROUND(AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({dest_delay},0) END)/60.0,1) AS avg_delay_min
            FROM trips t
            LEFT JOIN stations os ON os.station_id=t.origin_id
            LEFT JOIN stations ds ON ds.station_id=t.dest_id
            WHERE t.trip_date BETWEEN ? AND ?
              AND LOWER(COALESCE(os.standard_name,'')) LIKE ?
              AND (LOWER(COALESCE(ds.standard_name,'')) LIKE ? OR LOWER(COALESCE(t.direction,'')) LIKE ?)
            GROUP BY week ORDER BY week ASC
            """,
            (from_d, to_d, f"%{origin.lower()}%", f"%{destination.lower()}%", f"%{destination.lower()}%"),
        ).fetchall()

def get_report_data_quality_audit_rows(from_d: str | None = None, to_d: str | None = None) -> dict[str, Any]:
    """Run deterministic data-integrity checks for report-critical tables."""
    db = require_traindb()
    where = ["1=1"]
    params: list[Any] = []
    if from_d:
        where.append("t.trip_date >= ?")
        params.append(from_d[:10])
    if to_d:
        where.append("t.trip_date <= ?")
        params.append(to_d[:10])
    where_sql = " AND ".join(where)
    last_delay = trip_last_delay_subquery("t", "s")
    peak_delay = trip_peak_delay_subquery("t", "s")
    dest_delay = trip_destination_delay_expr("t", "s")
    peak_delay_effective = trip_peak_delay_expr("t", "s")
    with db._conn() as conn:
        totals = conn.execute(
            f"""
            SELECT COUNT(*) AS trips,
                   SUM(CASE WHEN t.trip_date IS NULL OR t.trip_date='' THEN 1 ELSE 0 END) AS trips_without_date,
                   SUM(CASE WHEN NOT EXISTS(SELECT 1 FROM trip_stops s WHERE s.trip_id=t.trip_id) THEN 1 ELSE 0 END) AS trips_without_stops,
                   SUM(CASE WHEN t.origin_id IS NULL OR t.dest_id IS NULL THEN 1 ELSE 0 END) AS trips_without_route,
                   SUM(CASE WHEN EXISTS(SELECT 1 FROM trip_stops ns WHERE ns.trip_id=t.trip_id AND (COALESCE(ns.arrival_delay, 0) < 0 OR COALESCE(ns.departure_delay, 0) < 0)) THEN 1 ELSE 0 END) AS negative_dest_delay_trips,
                   SUM(CASE WHEN {peak_delay_effective} > 21600 THEN 1 ELSE 0 END) AS extreme_peak_delay_trips,
                   SUM(CASE WHEN t.delay_at_dest_s IS NOT NULL AND ABS(t.delay_at_dest_s - COALESCE({last_delay},0)) > 60 THEN 1 ELSE 0 END) AS dest_delay_mismatch_trips,
                   SUM(CASE WHEN t.peak_delay_s IS NOT NULL AND ABS(t.peak_delay_s - COALESCE({peak_delay},0)) > 60 THEN 1 ELSE 0 END) AS peak_delay_mismatch_trips
            FROM trips t
            WHERE {where_sql}
            """,
            params,
        ).fetchone()
        stops = conn.execute(
            f"""
            SELECT COUNT(*) AS stops,
                   SUM(CASE WHEN ts.station_id IS NULL OR ts.standard_name IS NULL THEN 1 ELSE 0 END) AS stops_without_station,
                   SUM(CASE WHEN ts.sched_arr_ts IS NULL AND ts.sched_dep_ts IS NULL THEN 1 ELSE 0 END) AS stops_without_schedule,
                   SUM(CASE WHEN COALESCE(ts.arrival_delay,0) < 0 OR COALESCE(ts.departure_delay,0) < 0 THEN 1 ELSE 0 END) AS negative_stop_delays,
                   SUM(CASE WHEN MAX(COALESCE(ts.arrival_delay,0), COALESCE(ts.departure_delay,0),0) > 21600 THEN 1 ELSE 0 END) AS extreme_stop_delays
            FROM trip_stops ts
            JOIN trips t ON t.trip_id=ts.trip_id
            WHERE {where_sql}
            """,
            params,
        ).fetchone()
    totals_d = dict(totals or {})
    stops_d = dict(stops or {})
    checks = {**totals_d, **stops_d}
    hard_fail_keys = [
        "trips_without_date",
        "trips_without_stops",
        "negative_dest_delay_trips",
        "negative_stop_delays",
        "extreme_peak_delay_trips",
        "extreme_stop_delays",
    ]
    warning_keys = [
        "trips_without_route",
        "stops_without_station",
        "stops_without_schedule",
        "dest_delay_mismatch_trips",
        "peak_delay_mismatch_trips",
    ]
    hard_fail = sum(int(checks.get(k) or 0) for k in hard_fail_keys)
    warnings = sum(int(checks.get(k) or 0) for k in warning_keys)
    status = "ok" if hard_fail == 0 and warnings == 0 else "warning" if hard_fail == 0 else "error"
    return {
        "status": status,
        "checks": checks,
        "hard_fail_count": hard_fail,
        "warning_count": warnings,
        "policy": {
            "delay_unit": "seconds_in_db_minutes_in_api",
            "stop_delay": "max(arrival_delay, departure_delay, 0)",
            "trip_destination_delay": "effective delay at last stop",
            "trip_peak_delay": "highest effective stop delay on trip",
            "on_time_rule": "destination_delay <= 0 and not cancelled",
        },
    }
