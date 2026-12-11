from __future__ import annotations

from datetime import datetime, timedelta

from ...config import BEL_TZ


def get_station_board_events(db, station_name: str, trip_date: str,
                               now_ts: int | None = None, limit: int = 120,
                               station_id: str | None = None) -> list[dict]:
    now_ts = int(now_ts or 0)
    station_norm = station_name.lower().strip()

    try:
        dt_main = datetime.strptime(trip_date, "%Y-%m-%d")
        dt_prev = (dt_main - timedelta(days=1)).strftime("%Y-%m-%d")
    except Exception:
        dt_prev = trip_date

    if station_id:
        sta_filter = "ts.station_id = ?"
        sta_params = [station_id]
    else:
        sta_filter = "LOWER(ts.standard_name) LIKE ?"
        sta_params = [f"%{station_norm}%"]

    canonical_origin = """
        COALESCE(
            os.standard_name,
            (SELECT s2.standard_name FROM trip_stops s2
             WHERE s2.trip_id=t.trip_id AND s2.stop_seq > 0
             ORDER BY CASE WHEN s2.sched_dep_ts IS NULL THEN 1 ELSE 0 END,
                      COALESCE(s2.sched_dep_ts, s2.sched_arr_ts) ASC,
                      s2.stop_seq ASC LIMIT 1),
            (SELECT s2.standard_name FROM trip_stops s2
             WHERE s2.trip_id=t.trip_id
             ORDER BY COALESCE(s2.sched_dep_ts, s2.sched_arr_ts) ASC,
                      s2.stop_seq ASC LIMIT 1)
        ) AS origin_name"""

    canonical_dest = """
        COALESCE(
            ds.standard_name,
            (SELECT s2.standard_name FROM trip_stops s2
             WHERE s2.trip_id=t.trip_id
             ORDER BY COALESCE(s2.sched_arr_ts, s2.sched_dep_ts) DESC,
                      s2.stop_seq DESC LIMIT 1),
            t.direction
        ) AS dest_name"""

    query = f"""
        SELECT
            t.trip_id, t.vehicle_id, t.shortname, t.train_type,
            t.direction, t.trip_date,
            ts.stop_seq, ts.station_id AS stop_station_id,
            ts.standard_name AS station_name,
            ts.sched_arr_ts, ts.sched_dep_ts,
            ts.arrival_delay, ts.departure_delay,
            ts.platform_normal, ts.platform_current,
            ts.left_station, ts.arr_canceled, ts.dep_canceled, ts.is_extra_stop,
            {canonical_origin},
            {canonical_dest},
            (SELECT MIN(s2.stop_seq) FROM trip_stops s2 WHERE s2.trip_id=t.trip_id) AS min_seq,
            (SELECT MAX(s2.stop_seq) FROM trip_stops s2 WHERE s2.trip_id=t.trip_id) AS max_seq,
            (SELECT COUNT(*) FROM trip_stops s2 WHERE s2.trip_id=t.trip_id) AS stop_count,
            (SELECT s2.station_id FROM trip_stops s2 WHERE s2.trip_id=t.trip_id
             ORDER BY COALESCE(s2.sched_arr_ts, s2.sched_dep_ts) DESC,
                      s2.stop_seq DESC LIMIT 1) AS dest_station_id
        FROM trip_stops ts
        JOIN trips t ON t.trip_id = ts.trip_id
        LEFT JOIN stations os ON os.station_id = t.origin_id
        LEFT JOIN stations ds ON ds.station_id = t.dest_id
        WHERE t.trip_date IN (?, ?)
          AND {sta_filter}
          AND COALESCE(ts.sched_dep_ts, ts.sched_arr_ts) IS NOT NULL
        ORDER BY COALESCE(ts.sched_dep_ts, ts.sched_arr_ts) ASC
        LIMIT ?
    """

    with db._conn() as conn:
        rows = conn.execute(query, [trip_date, dt_prev] + sta_params + [limit]).fetchall()

    items = []
    seen_trips = set()
    for r in rows:
        trip_id = r[0]
        if trip_id in seen_trips:
            continue

        sched_ts = r[10] or r[9]
        if not sched_ts:
            continue
        try:
            sched_ts = int(sched_ts)
        except Exception:
            continue

        min_seq = r[20] if len(r) > 20 else None
        max_seq = r[21] if len(r) > 21 else None
        dest_station_id = r[23] if len(r) > 23 else None
        stop_seq = r[6]
        arr_ts = r[9]
        dep_ts = r[10]
        arr_delay = r[11] or 0
        dep_delay = r[12] or 0
        station_id_here = r[7]

        is_first = (min_seq is not None and stop_seq == min_seq)
        is_last = (max_seq is not None and stop_seq == max_seq)
        same_as_dest = bool(dest_station_id and station_id_here and str(dest_station_id) == str(station_id_here))

        if is_last or same_as_dest:
            continue

        if is_first and dep_ts:
            role = "departure"
            delay_s = dep_delay
            canceled = bool(r[16])
        elif (not is_first) and dep_ts:
            role = "stop"
            delay_s = dep_delay if dep_delay else arr_delay
            canceled = bool(r[16] or r[15])
        elif arr_ts:
            role = "arrival"
            delay_s = arr_delay
            canceled = bool(r[15])
        else:
            role = "passage"
            delay_s = 0
            canceled = False

        eff_ts = sched_ts + int(delay_s or 0)
        items.append({
            "trip_id": trip_id,
            "vehicle_id": r[1],
            "shortname": r[2],
            "train_type": r[3] or "IC",
            "direction": r[4],
            "trip_date": r[5],
            "station_id": station_id_here,
            "station_name": r[8],
            "origin_name": r[18],
            "dest_name": r[19],
            "sched_ts": sched_ts,
            "sched_time": datetime.fromtimestamp(sched_ts, tz=BEL_TZ).strftime("%H:%M") if sched_ts else None,
            "delay_s": int(delay_s or 0),
            "delay_min": round((delay_s or 0) / 60),
            "effective_ts": eff_ts,
            "effective_time": datetime.fromtimestamp(eff_ts, tz=BEL_TZ).strftime("%H:%M"),
            "platform": r[14] or r[13],
            "planned_platform": r[13],
            "changed_platform": bool((r[14] or r[13]) and r[13] and (r[14] or r[13]) != r[13]),
            "canceled": canceled,
            "left_station": bool(r[15]),
            "is_extra_stop": bool(r[17]),
            "role": role,
            "passed": eff_ts < now_ts if now_ts else False,
            "is_departure": role == "departure",
            "is_arrival": role == "arrival",
            "is_stop": role == "stop",
        })
        seen_trips.add(trip_id)

    items.sort(key=lambda x: (x["effective_ts"], x["trip_id"]))
    return items


def get_trending_routes(traindb, station: str, since: str, limit: int = 10) -> list[dict]:
    if not traindb:
        return []
    with traindb._conn() as conn:
        rows = conn.execute(
            """
            SELECT
                COALESCE(os.standard_name,'?') AS origin,
                COALESCE(ds.standard_name, t.direction, '?') AS dest,
                COUNT(*) AS cnt,
                ROUND(100.0 * SUM(CASE WHEN MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0)<=0
                                       THEN 1 ELSE 0 END) / COUNT(*)) AS pct_on_time
            FROM trip_stops ts
            JOIN trips t ON t.trip_id = ts.trip_id
            LEFT JOIN stations os ON os.station_id = t.origin_id
            LEFT JOIN stations ds ON ds.station_id = t.dest_id
            WHERE ts.standard_name LIKE ? AND t.trip_date >= ?
            GROUP BY origin, dest
            ORDER BY cnt DESC LIMIT ?
            """,
            (f"%{station}%", since, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def get_train_insight_rows(traindb, like_values: list[str], history_limit: int = 180) -> list[dict]:
    if not traindb or not like_values:
        return []
    placeholders = ",".join("?" * len(like_values))
    query = f"""
        SELECT t.trip_date, t.shortname, t.direction, t.train_type, t.poll_count,
               fs.standard_name AS origin_name, ls.standard_name AS dest_name,
               COALESCE(fs.sched_dep_ts, fs.sched_arr_ts) AS first_dep_ts,
               MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0) AS last_delay_s,
               COALESCE((SELECT MAX(MAX(COALESCE(arrival_delay,0), COALESCE(departure_delay,0), 0)) FROM trip_stops WHERE trip_id = t.trip_id), 0) AS max_delay_s
        FROM trips t
        LEFT JOIN trip_stops fs ON fs.trip_id = t.trip_id AND fs.stop_seq = (SELECT MIN(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
        LEFT JOIN trip_stops ls ON ls.trip_id = t.trip_id AND ls.stop_seq = (SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
        WHERE REPLACE(UPPER(t.shortname), ' ', '') IN ({placeholders}) OR REPLACE(UPPER(t.vehicle_id), ' ', '') IN ({placeholders})
        ORDER BY t.trip_date DESC
        LIMIT ?
    """
    vals = [v.upper() for v in like_values]
    with traindb._conn() as conn:
        return [dict(r) for r in conn.execute(query, vals + vals + [history_limit]).fetchall()]


def get_route_prediction_rows(traindb, origin: str, destination: str, limit: int = 500):
    if not traindb:
        return []
    with traindb._conn() as conn:
        rows = conn.execute(
            """
            SELECT
                COALESCE(os.standard_name,'') AS origin_name,
                COALESCE(ds.standard_name, t.direction,'') AS dest_name,
                MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0) AS last_delay_s,
                COALESCE((SELECT MAX(MAX(COALESCE(arrival_delay,0), COALESCE(departure_delay,0), 0)) FROM trip_stops WHERE trip_id = t.trip_id), 0) AS max_delay_s,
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
            WHERE
                LOWER(COALESCE(os.standard_name,'')) LIKE ?
                AND (LOWER(COALESCE(ds.standard_name,'')) LIKE ?
                     OR LOWER(COALESCE(t.direction,'')) LIKE ?)
            LIMIT ?
        """,
        (f"%{origin}%", f"%{destination}%", f"%{destination}%", limit),
        ).fetchall()
    return rows
