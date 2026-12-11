from __future__ import annotations

from ...services.stats.delay_policy import trip_last_cancelled_subquery, trip_destination_delay_expr, trip_peak_delay_expr


def build_summary_filters(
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
    include_train_search: bool = False,
):
    where, params = ["1=1"], []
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
        if station_name_exact:
            where.append("""(
                t.trip_id IN (SELECT s.trip_id FROM trip_stops s WHERE s.standard_name = ?)
                OR t.direction = ?
            )""")
            params.extend([station_name, station_name])
        else:
            train_match = "OR t.shortname LIKE ? OR t.vehicle_id LIKE ?" if include_train_search else ""
            where.append(f"""(
                EXISTS(SELECT 1 FROM trip_stops s WHERE s.trip_id=t.trip_id AND s.standard_name LIKE ?)
                OR t.direction LIKE ?
                {train_match}
            )""")
            params.extend([f"%{station_name}%"] * (4 if include_train_search else 2))
    if origin:
        o = f"%{origin}%"
        where.append("""(
            EXISTS(SELECT 1 FROM stations _os WHERE _os.station_id=t.origin_id AND _os.standard_name LIKE ?)
            OR EXISTS(SELECT 1 FROM trip_stops _s WHERE _s.trip_id=t.trip_id AND _s.stop_seq=(
                SELECT MIN(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id) AND _s.standard_name LIKE ?)
        )""")
        params.extend([o, o])
    if destination:
        d = f"%{destination}%"
        where.append("""(
            EXISTS(SELECT 1 FROM stations _ds WHERE _ds.station_id=t.dest_id AND _ds.standard_name LIKE ?)
            OR t.direction LIKE ?
            OR EXISTS(SELECT 1 FROM trip_stops _s WHERE _s.trip_id=t.trip_id AND _s.stop_seq=(
                SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id) AND _s.standard_name LIKE ?)
        )""")
        params.extend([d, d, d])
    if weekday is not None:
        sqlite_wd = (weekday + 1) % 7
        where.append("CAST(strftime('%w', t.trip_date) AS INTEGER) = ?")
        params.append(sqlite_wd)
    if time_from or time_to:
        time_subq = """(SELECT strftime('%H:%M', datetime(
                           COALESCE(s.sched_dep_ts, s.sched_arr_ts), 'unixepoch', 'localtime'))
                       FROM trip_stops s WHERE s.trip_id=t.trip_id
                       ORDER BY COALESCE(s.sched_dep_ts,s.sched_arr_ts) ASC LIMIT 1)"""
        if time_from:
            where.append(f"{time_subq} >= ?"); params.append(time_from[:5])
        if time_to:
            where.append(f"{time_subq} <= ?"); params.append(time_to[:5])
    if delayed_only:
        if include_recovered:
            where.append(trip_peak_delay_expr("t", "s") + " > 0")
        else:
            where.append(trip_destination_delay_expr("t", "s") + " > 0")
    if min_delay_s is not None:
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
    return " AND ".join(where), params
