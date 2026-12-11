from __future__ import annotations

"""Canonical delay policy for historical/reporting data.

Database delay columns are stored in seconds.  The reporting layer must never
mix seconds/minutes implicitly and must not use SQL COALESCE(arrival, departure)
for delay comparisons because both fields default to 0.  COALESCE would pick a
0 arrival delay and hide a non-zero departure delay at the same stop.

Operational definitions used by RC reports:
- stop_delay_s: the highest observed non-negative arrival/departure delay at a stop.
- trip_dest_delay_s: stop_delay_s at the last stop, used for trip punctuality.
- trip_peak_delay_s: highest stop_delay_s on the trip, used for impact/recovered trips.
- on-time: trip_dest_delay_s <= 0 and not cancelled.
- delayed: trip_dest_delay_s > 0 and not cancelled.
"""

from typing import Any


def stop_delay_sql(alias: str) -> str:
    """SQLite expression for the effective delay at a stop, in seconds."""
    return f"MAX(COALESCE({alias}.arrival_delay, 0), COALESCE({alias}.departure_delay, 0), 0)"


def stop_cancelled_sql(alias: str) -> str:
    return f"(COALESCE({alias}.arr_canceled, 0) != 0 OR COALESCE({alias}.dep_canceled, 0) != 0)"


def trip_last_delay_subquery(trip_alias: str = "t", stop_alias: str = "s") -> str:
    delay = stop_delay_sql(stop_alias)
    return (
        f"(SELECT {delay} FROM trip_stops {stop_alias} "
        f"WHERE {stop_alias}.trip_id={trip_alias}.trip_id "
        f"ORDER BY {stop_alias}.stop_seq DESC LIMIT 1)"
    )


def trip_peak_delay_subquery(trip_alias: str = "t", stop_alias: str = "s") -> str:
    delay = stop_delay_sql(stop_alias)
    return (
        f"(SELECT MAX({delay}) FROM trip_stops {stop_alias} "
        f"WHERE {stop_alias}.trip_id={trip_alias}.trip_id)"
    )


def trip_last_cancelled_subquery(trip_alias: str = "t", stop_alias: str = "s") -> str:
    cancelled = stop_cancelled_sql(stop_alias)
    return (
        f"(SELECT CASE WHEN {cancelled} THEN 1 ELSE 0 END FROM trip_stops {stop_alias} "
        f"WHERE {stop_alias}.trip_id={trip_alias}.trip_id "
        f"ORDER BY {stop_alias}.stop_seq DESC LIMIT 1)"
    )



def trip_destination_delay_expr(trip_alias: str = "t", stop_alias: str = "s", cached_col: str = "delay_at_dest_s") -> str:
    """Canonical SQL expression for destination delay in seconds.

    Prefer the recomputed last-stop delay when trip_stops are available.  Cached
    trip columns are allowed only as a fallback for legacy rows without stops.
    Never use MAX(cached, recomputed): a recovered trip with stale cached +delay
    but a zero last stop must be counted as on time.
    """
    return f"COALESCE({trip_last_delay_subquery(trip_alias, stop_alias)}, {trip_alias}.{cached_col}, 0)"


def trip_peak_delay_expr(trip_alias: str = "t", stop_alias: str = "s", cached_col: str = "peak_delay_s") -> str:
    """Canonical SQL expression for peak delay in seconds.

    Prefer recomputed stop data when available; fallback to cached legacy column
    only when the trip has no stop rows.
    """
    return f"COALESCE({trip_peak_delay_subquery(trip_alias, stop_alias)}, {trip_alias}.{cached_col}, 0)"

def seconds_to_minutes(value: Any, *, ndigits: int = 1) -> float:
    try:
        return round(float(value or 0) / 60.0, ndigits)
    except Exception:
        return 0.0


def clamp_delay_seconds(value: Any) -> int:
    try:
        return max(0, int(round(float(value or 0))))
    except Exception:
        return 0


def effective_delay_seconds(*values: Any) -> int:
    """Return the canonical non-negative effective delay in seconds.

    Use this whenever a row can contain both arrival and departure delay values.
    Do not use ``a or b`` here: a real 0 arrival delay must not hide a non-zero
    departure delay, and ``None``/missing values must be handled explicitly.
    """
    best = 0
    for value in values:
        try:
            if value is None or value == "":
                continue
            best = max(best, int(round(float(value))))
        except Exception:
            continue
    return best


def effective_delay_minutes(*values: Any, ndigits: int = 0) -> int | float:
    minutes = effective_delay_seconds(*values) / 60.0
    return int(round(minutes)) if ndigits == 0 else round(minutes, ndigits)


def first_present(*values: Any, default: Any = 0) -> Any:
    """Return first explicitly present value; unlike ``or`` it preserves 0."""
    for value in values:
        if value is not None and value != "":
            return value
    return default


def effective_delay_minute_values(*values: Any, ndigits: int = 0) -> int | float:
    """Return canonical non-negative effective delay when inputs are minutes.

    Use this for personal-trip fields and frontend/API stop aliases ending in
    `_min`/`_minutes`.  It deliberately preserves explicit zero and never
    divides by 60.
    """
    best = 0.0
    for value in values:
        try:
            if value is None or value == "":
                continue
            best = max(best, float(value))
        except Exception:
            continue
    best = max(0.0, best)
    return int(round(best)) if ndigits == 0 else round(best, ndigits)
