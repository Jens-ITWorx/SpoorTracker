"""Shared SQL filter builders for trip repository queries."""
from __future__ import annotations

from typing import Any

from .trip_endpoints import first_stop_name_expr, last_stop_name_expr
from ...services.stats.delay_policy import trip_last_cancelled_subquery, trip_destination_delay_expr, trip_peak_delay_expr

FIRST_DEPARTURE_TIME_SUBQUERY = """(SELECT strftime('%H:%M', datetime(
                           COALESCE(s.sched_dep_ts, s.sched_arr_ts), 'unixepoch', 'localtime'))
                       FROM trip_stops s WHERE s.trip_id=t.trip_id
                       ORDER BY COALESCE(s.sched_dep_ts,s.sched_arr_ts) ASC LIMIT 1)"""


def build_trip_filters(
    from_date=None, to_date=None,
    station_id=None, station_name=None,
    vehicle_id=None, train_type=None,
    delayed_only: bool = False, include_recovered: bool = False,
    origin=None, destination=None,
    time_from: str | None = None, time_to: str | None = None,
    weekday: int | None = None,
    min_delay_s: int | None = None,
    max_delay_s: int | None = None,
    recovered_only: bool = False,
    has_composition: bool | None = None,
    min_stop_count: int | None = None,
    canceled_only: bool = False,
):
    """Build the SQL WHERE fragments and parameters used across trip queries."""
    where: list[str] = ["1=1"]
    params: list[Any] = []
    if from_date:
        where.append("t.trip_date >= ?"); params.append(from_date[:10])
    if to_date:
        where.append("t.trip_date <= ?"); params.append(to_date[:10])
    if vehicle_id:
        where.append("t.vehicle_id LIKE ?"); params.append(f"%{vehicle_id}%")
    if train_type:
        where.append("(t.train_type = ? OR t.shortname LIKE ?)")
        params.append(train_type); params.append(f"{train_type} %")
    if station_id:
        where.append("EXISTS(SELECT 1 FROM trip_stops s WHERE s.trip_id=t.trip_id AND s.station_id=?)")
        params.append(station_id)
    elif station_name:
        where.append("""(
            EXISTS(
                SELECT 1 FROM trip_stops s
                WHERE s.trip_id=t.trip_id
                  AND s.standard_name LIKE ?
            )
            OR t.direction LIKE ?
            OR t.shortname LIKE ?
            OR t.vehicle_id LIKE ?
        )""")
        params.append(f"%{station_name}%")
        params.append(f"%{station_name}%")
        params.append(f"%{station_name}%")
        params.append(f"%{station_name}%")

    # Eerste/laatste-haltenaam komt uit trips.first_stop_name/last_stop_name
    # (subquery-fallback zolang de backfill een rit nog niet gehad heeft).
    if origin:
        o_norm = f"%{origin}%"
        where.append(f"""(
            {first_stop_name_expr("t")} LIKE ?
            OR EXISTS(SELECT 1 FROM stations _os
                      WHERE _os.station_id=t.origin_id AND _os.standard_name LIKE ?)
        )""")
        params.extend([o_norm, o_norm])

    if destination:
        d_norm = f"%{destination}%"
        where.append(f"""(
            t.direction LIKE ?
            OR {last_stop_name_expr("t")} LIKE ?
            OR EXISTS(SELECT 1 FROM stations _ds
                      WHERE _ds.station_id=t.dest_id AND _ds.standard_name LIKE ?)
        )""")
        params.extend([d_norm, d_norm, d_norm])

    if weekday is not None:
        sqlite_wd = (weekday + 1) % 7
        where.append("CAST(strftime('%w', t.trip_date) AS INTEGER) = ?")
        params.append(sqlite_wd)

    if time_from or time_to:
        if time_from:
            where.append(f"{FIRST_DEPARTURE_TIME_SUBQUERY} >= ?"); params.append(time_from[:5])
        if time_to:
            where.append(f"{FIRST_DEPARTURE_TIME_SUBQUERY} <= ?"); params.append(time_to[:5])

    if delayed_only:
        if include_recovered:
            # Gebruik peak_delay_s indien beschikbaar (sneller), anders subquery
            where.append(trip_peak_delay_expr("t", "s") + " > 0")
        else:
            # Alleen ritten die OOK bij de eindbestemming te laat waren
            where.append(trip_destination_delay_expr("t", "s") + " > 0")

    if min_delay_s is not None:
        # Gebruik peak_delay_s (piekvertraging onderweg) i.p.v. eindvertraging
        where.append(trip_peak_delay_expr("t", "s") + " >= ?")
        params.append(min_delay_s)
    if max_delay_s is not None:
        where.append(trip_peak_delay_expr("t", "s") + " <= ?")
        params.append(max_delay_s)
    if recovered_only:
        where.append("COALESCE(t.recovered, 0) = 1")
    if canceled_only:
        where.append(f"{trip_last_cancelled_subquery()} = 1")
    if has_composition is True:
        where.append("COALESCE(t.has_composition, 0) = 1")
    elif has_composition is False:
        where.append("COALESCE(t.has_composition, 0) = 0")
    if min_stop_count is not None:
        where.append("COALESCE(t.stop_count, 0) >= ?")
        params.append(min_stop_count)
    return where, params


FIRST_DEP_TS_SORT_EXPR = """
(
    SELECT COALESCE(s.sched_dep_ts, s.sched_arr_ts)
    FROM trip_stops s
    WHERE s.trip_id = t.trip_id
    ORDER BY CASE WHEN s.sched_dep_ts IS NULL THEN 1 ELSE 0 END,
             COALESCE(s.sched_dep_ts, s.sched_arr_ts) ASC,
             s.stop_seq ASC
    LIMIT 1
)
""".strip()

MAX_DELAY_SORT_EXPR = trip_peak_delay_expr("t", "s")


def trip_sort_clause(sort_order: str) -> str:
    # Gebruik geen SELECT-aliasen zoals first_dep_ts/max_delay_s in expressies.
    # SQLite kan aliasen niet betrouwbaar oplossen binnen samengestelde ORDER BY-expressies,
    # waardoor de poller crashte met: no such column: first_dep_ts.
    first_dep = FIRST_DEP_TS_SORT_EXPR
    max_delay = MAX_DELAY_SORT_EXPR
    return {
        'delay_desc':     f'{max_delay} DESC, t.trip_date DESC, {first_dep} ASC',
        'delay_asc':      f'{max_delay} ASC,  t.trip_date DESC, {first_dep} ASC',
        'dest_delay_desc':f'{trip_destination_delay_expr("t", "s")} DESC, t.trip_date DESC',
        'date_asc':       f't.trip_date ASC, {first_dep} ASC',
        'stops_desc':     'COALESCE(t.stop_count, 0) DESC, t.trip_date DESC',
        'date_desc':      f't.trip_date DESC, {first_dep} DESC',
    }.get(sort_order, f't.trip_date DESC, {first_dep} DESC')
