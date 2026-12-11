"""Read-only trip query mixins."""
from __future__ import annotations

from .trips_filters import build_trip_filters, trip_sort_clause
from ...services.stats.delay_policy import stop_delay_sql, trip_last_cancelled_subquery, trip_last_delay_subquery, trip_peak_delay_subquery, trip_destination_delay_expr, trip_peak_delay_expr


class TripsReadDB:
    """Mixin: read queries for trips and stop data."""

    def query_trips(self, from_date=None, to_date=None,
                    station_id=None, station_name=None,
                    vehicle_id=None, train_type=None,
                    delayed_only=False, include_recovered=False,
                    origin=None, destination=None,
                    time_from: str | None = None, time_to: str | None = None,
                    weekday: int | None = None,
                    min_delay_s: int | None = None,
                    max_delay_s: int | None = None,
                    recovered_only: bool = False,
                    has_composition: bool | None = None,
                    min_stop_count: int | None = None,
                    sort_order: str = 'date_desc',
                    limit=500, offset=0, canceled_only: bool = False) -> list[dict]:
        where, params = build_trip_filters(
            from_date=from_date, to_date=to_date,
            station_id=station_id, station_name=station_name,
            vehicle_id=vehicle_id, train_type=train_type,
            delayed_only=delayed_only, include_recovered=include_recovered,
            origin=origin, destination=destination,
            time_from=time_from, time_to=time_to,
            weekday=weekday, min_delay_s=min_delay_s, max_delay_s=max_delay_s,
            recovered_only=recovered_only, has_composition=has_composition,
            min_stop_count=min_stop_count,
            canceled_only=canceled_only,
        )
        _sort_clause = trip_sort_clause(sort_order)
        dest_delay_expr = trip_destination_delay_expr("t", "s")
        peak_delay_expr = trip_peak_delay_expr("t", "s")
        sql = f"""
            SELECT
                t.*,
                COALESCE(os.standard_name, t.direction) AS origin_name,
                COALESCE(ds.standard_name, t.direction)  AS dest_name,
                -- Gebruik pre-berekende trip-level kolommen indien beschikbaar,
                -- val terug op correlated subqueries voor historische ritten
                {peak_delay_expr} AS max_delay_s,
                (
                    SELECT s.standard_name
                    FROM trip_stops s WHERE s.trip_id=t.trip_id
                    ORDER BY MAX(COALESCE(s.arrival_delay, 0), COALESCE(s.departure_delay, 0), 0) DESC LIMIT 1
                ) AS worst_stop_name,
                (
                    SELECT COALESCE(s.sched_dep_ts, s.sched_arr_ts)
                    FROM trip_stops s WHERE s.trip_id=t.trip_id
                    ORDER BY CASE WHEN s.sched_dep_ts IS NULL THEN 1 ELSE 0 END,
                             COALESCE(s.sched_dep_ts, s.sched_arr_ts) ASC,
                             s.stop_seq ASC LIMIT 1
                ) AS first_dep_ts,
                {dest_delay_expr} AS last_delay_s,
                ROUND({peak_delay_expr} / 60.0, 1) AS peak_delay_min,
                ROUND({dest_delay_expr} / 60.0, 1) AS dest_delay_min,
                -- current_delay: alias expected by frontend (seconds, consistent with live data)
                {dest_delay_expr} AS current_delay,
                -- departure_time: HH:MM van de eerste geplande vertrekhalte.
                -- SQLite laat een SELECT-alias niet opnieuw gebruiken binnen dezelfde SELECT-lijst.
                -- Daarom wordt de first_dep_ts-expressie hier expliciet herhaald i.p.v. de alias te gebruiken.
                CASE WHEN (
                    SELECT COALESCE(s.sched_dep_ts, s.sched_arr_ts)
                    FROM trip_stops s WHERE s.trip_id=t.trip_id
                    ORDER BY CASE WHEN s.sched_dep_ts IS NULL THEN 1 ELSE 0 END,
                             COALESCE(s.sched_dep_ts, s.sched_arr_ts) ASC,
                             s.stop_seq ASC LIMIT 1
                ) IS NOT NULL AND (
                    SELECT COALESCE(s.sched_dep_ts, s.sched_arr_ts)
                    FROM trip_stops s WHERE s.trip_id=t.trip_id
                    ORDER BY CASE WHEN s.sched_dep_ts IS NULL THEN 1 ELSE 0 END,
                             COALESCE(s.sched_dep_ts, s.sched_arr_ts) ASC,
                             s.stop_seq ASC LIMIT 1
                ) > 0
                     THEN strftime('%H:%M', datetime((
                        SELECT COALESCE(s.sched_dep_ts, s.sched_arr_ts)
                        FROM trip_stops s WHERE s.trip_id=t.trip_id
                        ORDER BY CASE WHEN s.sched_dep_ts IS NULL THEN 1 ELSE 0 END,
                                 COALESCE(s.sched_dep_ts, s.sched_arr_ts) ASC,
                                 s.stop_seq ASC LIMIT 1
                     ), 'unixepoch', 'localtime'))
                     ELSE NULL END AS departure_time,
                COALESCE(t.stop_count, 0)  AS stop_count,
                COALESCE(t.recovered,  0)  AS recovered,
                COALESCE(t.has_composition, 0) AS has_composition,
                COALESCE(t.total_travel_time_s, 0) AS total_travel_time_s,
                (
                    SELECT s.platform_current
                    FROM trip_stops s WHERE s.trip_id=t.trip_id
                    ORDER BY CASE WHEN s.sched_dep_ts IS NULL THEN 1 ELSE 0 END,
                             COALESCE(s.sched_dep_ts, s.sched_arr_ts) ASC,
                             s.stop_seq ASC LIMIT 1
                ) AS platform,
                (
                    SELECT s.dep_canceled
                    FROM trip_stops s WHERE s.trip_id=t.trip_id
                    ORDER BY CASE WHEN s.sched_dep_ts IS NULL THEN 1 ELSE 0 END,
                             COALESCE(s.sched_dep_ts, s.sched_arr_ts) ASC,
                             s.stop_seq ASC LIMIT 1
                ) AS canceled,
                COALESCE({trip_last_cancelled_subquery()}, 0) AS destination_canceled
            FROM trips t
            LEFT JOIN stations os ON os.station_id = t.origin_id
            LEFT JOIN stations ds ON ds.station_id = t.dest_id
            WHERE {' AND '.join(where)}
            ORDER BY
                {_sort_clause}
            LIMIT ? OFFSET ?
        """
        params += [limit, offset]
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def count_trips_full(self, from_date=None, to_date=None,
                         station_id=None, station_name=None,
                         vehicle_id=None, train_type=None,
                         delayed_only=False, include_recovered=False,
                         origin=None, destination=None,
                         time_from=None, time_to=None,
                         weekday=None,
                         min_delay_s=None, max_delay_s=None,
                         recovered_only: bool = False,
                         has_composition: bool | None = None,
                         min_stop_count: int | None = None,
                         canceled_only: bool = False) -> int:
        """Count trips using the same filter contract as query_trips().

        The history endpoint passes the complete filter dict to both
        query_trips() and count_trips_full(). Keeping this signature in sync
        prevents runtime crashes when filters such as recovered_only are used.
        """
        where, params = build_trip_filters(
            from_date=from_date, to_date=to_date,
            station_id=station_id, station_name=station_name,
            vehicle_id=vehicle_id, train_type=train_type,
            delayed_only=delayed_only, include_recovered=include_recovered,
            origin=origin, destination=destination,
            time_from=time_from, time_to=time_to,
            weekday=weekday, min_delay_s=min_delay_s, max_delay_s=max_delay_s,
            recovered_only=recovered_only,
            has_composition=has_composition,
            min_stop_count=min_stop_count,
            canceled_only=canceled_only,
        )
        with self._conn() as conn:
            return conn.execute(
                f"SELECT COUNT(*) FROM trips t WHERE {' AND '.join(where)}", params
            ).fetchone()[0]

    def count_trips(self, from_date=None, to_date=None, station_id=None,
                    station_name=None, vehicle_id=None, train_type=None,
                    delayed_only=False, include_recovered=False) -> int:
        where, params = build_trip_filters(
            from_date=from_date, to_date=to_date,
            station_id=station_id, station_name=station_name,
            vehicle_id=vehicle_id, train_type=train_type,
            delayed_only=delayed_only, include_recovered=include_recovered,
        )
        with self._conn() as conn:
            return conn.execute(
                f"SELECT COUNT(*) FROM trips t WHERE {' AND '.join(where)}", params
            ).fetchone()[0]

    def get_trip_stops(self, trip_id: int) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT
                    ts.*,
                    st.lat, st.lon,
                    COALESCE(ts.sched_arr_ts, 0) + COALESCE(ts.arrival_delay, 0)   AS actual_arr_ts,
                    COALESCE(ts.sched_dep_ts, 0) + COALESCE(ts.departure_delay, 0) AS actual_dep_ts,
                    ROUND(COALESCE(ts.arrival_delay,   0) / 60.0, 1) AS arr_delay_min,
                    ROUND(COALESCE(ts.departure_delay, 0) / 60.0, 1) AS dep_delay_min,
                    ROUND(COALESCE(ts.delay_change_s,  0) / 60.0, 1) AS delay_change_min,
                    CASE WHEN ts.dwell_time_s IS NOT NULL
                         THEN ROUND(ts.dwell_time_s / 60.0, 1)
                         ELSE NULL END AS dwell_time_min
                FROM trip_stops ts
                LEFT JOIN stations st ON st.station_id = ts.station_id
                WHERE ts.trip_id = ?
                ORDER BY ts.stop_seq
            """, (trip_id,)).fetchall()
        return [dict(r) for r in rows]
