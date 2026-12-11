from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from ..config import now_bel
from ..deps import traindb
from ..helpers import _row_time_minutes, _row_weekday

log = logging.getLogger("spoortrack")


def get_route_prediction_rows(from_station: str, to_station: str) -> list:
    if not traindb:
        return []

    o = (from_station or "").strip().casefold()
    d = (to_station or "").strip().casefold()

    try:
        with traindb._conn() as conn:
            return conn.execute(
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
                LIMIT 500
                """,
                (f"%{o}%", f"%{d}%", f"%{d}%"),
            ).fetchall()
    except Exception as exc:
        log.warning(f"route_prediction query fout: {exc}")
        return []



def get_route_trip_rows(from_station: str, to_station: str, history_limit: int = 2000) -> list[dict]:
    if not traindb:
        return []
    return traindb.query_trips(
        origin=from_station,
        destination=to_station,
        limit=history_limit,
        offset=0,
    ) or []



def build_matched_route_rows(rows: list[dict], from_station: str, to_station: str) -> list[dict]:
    matched = []
    for row in rows:
        delay_min = round((row.get("last_delay_s") or 0) / 60)
        peak_min = round((row.get("max_delay_s") or 0) / 60)
        wd = _row_weekday(row)
        time_minutes = _row_time_minutes(row)
        first_dep_ts = row.get("first_dep_ts")
        matched.append({
            "trip_date": row.get("trip_date"),
            "origin_name": row.get("origin_name") or from_station,
            "dest_name": row.get("dest_name") or row.get("direction") or to_station,
            "delay_min": delay_min,
            "peak_delay_min": peak_min,
            "train_type": row.get("train_type") or "IC",
            "shortname": row.get("shortname") or row.get("vehicle_id") or "",
            "weekday": wd,
            "hour": datetime.fromtimestamp(int(first_dep_ts), tz=timezone.utc).astimezone().hour if first_dep_ts else None,
            "time_minutes": time_minutes,
        })
    return matched
