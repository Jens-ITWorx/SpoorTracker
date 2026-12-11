"""Gedenormaliseerde naam van de eerste/laatste halte per rit.

Het routefilter (origin/destination) vergeleek per rit de naam van de eerste
en laatste halte via gecorreleerde subqueries: op productie ~1,6 miljoen
indexprobes per route-aanvraag. ``trips.first_stop_name``/``last_stop_name``
bewaren die namen; NULL betekent "nog niet berekend" en valt in het filter
terug op dezelfde subquery, zodat het resultaat ook tijdens de backfill klopt.
Een rit zonder haltes krijgt ``''``.

De volgorde (stop_seq, daarna geplande tijd) is dezelfde als in
``TripsWriteDB.repair_origin_ids``.
"""
from __future__ import annotations

import logging

log = logging.getLogger("spoortrack.traindb")


def first_stop_name_sql(trip_ref: str) -> str:
    return (
        "(SELECT _fs.standard_name FROM trip_stops _fs"
        f" WHERE _fs.trip_id={trip_ref}"
        " ORDER BY _fs.stop_seq ASC, COALESCE(_fs.sched_dep_ts, _fs.sched_arr_ts) ASC NULLS LAST"
        " LIMIT 1)"
    )


def last_stop_name_sql(trip_ref: str) -> str:
    return (
        "(SELECT _ls.standard_name FROM trip_stops _ls"
        f" WHERE _ls.trip_id={trip_ref}"
        " ORDER BY _ls.stop_seq DESC, COALESCE(_ls.sched_arr_ts, _ls.sched_dep_ts) DESC NULLS LAST"
        " LIMIT 1)"
    )


def first_stop_name_expr(alias: str = "t") -> str:
    """Filterexpressie: kolom, of de subquery zolang de kolom nog NULL is."""
    return f"COALESCE({alias}.first_stop_name, {first_stop_name_sql(f'{alias}.trip_id')})"


def last_stop_name_expr(alias: str = "t") -> str:
    return f"COALESCE({alias}.last_stop_name, {last_stop_name_sql(f'{alias}.trip_id')})"


_REFRESH_SET = (
    f"first_stop_name=COALESCE({first_stop_name_sql('trips.trip_id')}, ''),"
    f" last_stop_name=COALESCE({last_stop_name_sql('trips.trip_id')}, '')"
)


def refresh_trip_endpoint_names(conn, trip_id: int) -> None:
    """Herbereken beide namen voor één rit (binnen de lopende transactie)."""
    conn.execute(f"UPDATE trips SET {_REFRESH_SET} WHERE trip_id=?", (trip_id,))


def backfill_trip_endpoint_names_batch(conn, after_trip_id: int, batch_size: int = 2000) -> int | None:
    """Vul de NULL-namen van de volgende ``batch_size`` ritten na ``after_trip_id``.

    Keyset-paginering op de primaire sleutel: elke batch leest alleen zijn eigen
    bereik. Geeft de hoogste behandelde trip_id terug, of None als alles klaar is.
    """
    row = conn.execute(
        "SELECT MAX(trip_id) FROM (SELECT trip_id FROM trips WHERE trip_id > ? ORDER BY trip_id LIMIT ?)",
        (after_trip_id, batch_size),
    ).fetchone()
    upper = row[0] if row else None
    if upper is None:
        return None
    conn.execute(
        f"UPDATE trips SET {_REFRESH_SET}"
        " WHERE trip_id > ? AND trip_id <= ? AND (first_stop_name IS NULL OR last_stop_name IS NULL)",
        (after_trip_id, upper),
    )
    return int(upper)
