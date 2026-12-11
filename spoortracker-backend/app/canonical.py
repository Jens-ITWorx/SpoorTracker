"""SpoorTrack traindb — Canonicale rit helpers."""
import sqlite3, logging, json
from datetime import datetime, timezone, timedelta
from typing import Optional
from .config import now_bel, ts_to_bel, ts_to_bel_hhmm, BEL_TZ
from .schema import _to_int, _extract_number, _detect_type, operational_day

log = logging.getLogger("spoortrack.traindb")


class CanonicalDB:
    """Mixin: canonicale rit-informatie opvragen."""
    # Verwacht self._conn() van TrainDB core

    # Centrale SQL-fragmenten zodat alle canonical helpers dezelfde semantiek delen.
    # Deze expressies zijn bewust defensief opgebouwd op basis van de huidige SQLite-schema's.
    # Valt terug op de eerste/laatste halte uit trip_stops: op veel ritten is
    # origin_id/dest_id niet gevuld terwijl de volledige stoplijst er wel is.
    _SQL_CANONICAL_ORIGIN_NAME = (
        "COALESCE(NULLIF(os.standard_name, ''), "
        "(SELECT ts.standard_name FROM trip_stops ts WHERE ts.trip_id = t.trip_id "
        "AND ts.standard_name IS NOT NULL AND ts.standard_name != '' ORDER BY ts.stop_seq ASC LIMIT 1), "
        "NULLIF(t.direction, ''), '')"
    )
    _SQL_CANONICAL_DEST_NAME = (
        "COALESCE(NULLIF(ds.standard_name, ''), "
        "(SELECT ts.standard_name FROM trip_stops ts WHERE ts.trip_id = t.trip_id "
        "AND ts.standard_name IS NOT NULL AND ts.standard_name != '' ORDER BY ts.stop_seq DESC LIMIT 1), "
        "NULLIF(t.direction, ''), '')"
    )
    _SQL_CANONICAL_FIRST_DEP_TS = "(SELECT MIN(COALESCE(ts.sched_dep_ts, ts.sched_arr_ts)) FROM trip_stops ts WHERE ts.trip_id = t.trip_id)"
    _SQL_CANONICAL_LAST_ARR_TS = "(SELECT MAX(COALESCE(ts.sched_arr_ts, ts.sched_dep_ts)) FROM trip_stops ts WHERE ts.trip_id = t.trip_id)"
    _SQL_CANONICAL_LAST_DELAY_S = "(SELECT COALESCE(MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0), 0) FROM trip_stops ts WHERE ts.trip_id = t.trip_id ORDER BY ts.stop_seq DESC LIMIT 1)"
    _SQL_CANONICAL_MAX_DELAY_S = "(SELECT COALESCE(MAX(MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0)), 0) FROM trip_stops ts WHERE ts.trip_id = t.trip_id)"
    _SQL_CANONICAL_CURRENT_DELAY_S = "(SELECT COALESCE(MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0), 0) FROM trip_stops ts WHERE ts.trip_id = t.trip_id ORDER BY ts.stop_seq DESC LIMIT 1)"
    _SQL_CANONICAL_CURRENT_STOP = "(SELECT ts.standard_name FROM trip_stops ts WHERE ts.trip_id = t.trip_id ORDER BY ts.stop_seq DESC LIMIT 1)"
    _SQL_CANONICAL_NEXT_STOP = "(SELECT ts.standard_name FROM trip_stops ts WHERE ts.trip_id = t.trip_id AND COALESCE(ts.left_station, 0) = 0 ORDER BY ts.stop_seq ASC LIMIT 1)"
    _SQL_CANONICAL_PLATFORM = "(SELECT COALESCE(NULLIF(ts.platform_current, ''), ts.platform_normal, '') FROM trip_stops ts WHERE ts.trip_id = t.trip_id ORDER BY ts.stop_seq ASC LIMIT 1)"

    def canonical_trip_origin(self, trip_id: str) -> str | None:
        """Geeft de canonieke herkomstnaam voor een trip, of None als niet bekend."""
        with self._conn() as conn:
            row = conn.execute(f"""
                SELECT {self._SQL_CANONICAL_ORIGIN_NAME} AS origin_name
                FROM trips t
                LEFT JOIN stations os ON os.station_id = t.origin_id
                WHERE t.trip_id = ?
            """, (trip_id,)).fetchone()
        return row["origin_name"] if row else None

    def canonical_trip_destination(self, trip_id: str) -> str | None:
        """Geeft de canonieke bestemmingsnaam voor een trip, of None als niet bekend."""
        with self._conn() as conn:
            row = conn.execute(f"""
                SELECT {self._SQL_CANONICAL_DEST_NAME} AS dest_name
                FROM trips t
                LEFT JOIN stations ds ON ds.station_id = t.dest_id
                WHERE t.trip_id = ?
            """, (trip_id,)).fetchone()
        return row["dest_name"] if row else None

    def canonical_origin_dest_bulk(self, trip_ids: list[str]) -> dict[str, dict]:
        """Geeft dict trip_id → {origin_name, dest_name} voor meerdere trips tegelijk."""
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT t.trip_id,
                       {self._SQL_CANONICAL_ORIGIN_NAME} AS origin_name,
                       {self._SQL_CANONICAL_DEST_NAME}   AS dest_name
                FROM trips t
                LEFT JOIN stations os ON os.station_id = t.origin_id
                LEFT JOIN stations ds ON ds.station_id = t.dest_id
                WHERE t.trip_id IN ({placeholders})
            """, trip_ids).fetchall()
        return {r["trip_id"]: {"origin_name": r["origin_name"], "dest_name": r["dest_name"]}
                for r in rows}

    def canonical_trip_timing(self, trip_id: str) -> dict:
        """
        Geeft alle canonical timing info voor een trip in één DB-call.
        Returns: {first_dep_ts, last_arr_ts, origin_name, dest_name,
                  origin_platform, service_id, last_delay_s, max_delay_s}
        """
        with self._conn() as conn:
            row = conn.execute(f"""
                SELECT
                    {self._SQL_CANONICAL_FIRST_DEP_TS}   AS first_dep_ts,
                    {self._SQL_CANONICAL_LAST_DELAY_S}   AS last_delay_s,
                    {self._SQL_CANONICAL_MAX_DELAY_S}    AS max_delay_s,
                    {self._SQL_CANONICAL_ORIGIN_NAME}    AS origin_name,
                    {self._SQL_CANONICAL_DEST_NAME}      AS dest_name,
                    {self._SQL_CANONICAL_PLATFORM}       AS origin_platform,
                    COALESCE(t.shortname,
                        REPLACE(t.vehicle_id,'BE.NMBS.','')) AS service_id,
                    t.trip_date
                FROM trips t
                LEFT JOIN stations os ON os.station_id = t.origin_id
                LEFT JOIN stations ds ON ds.station_id = t.dest_id
                WHERE t.trip_id = ?
            """, (trip_id,)).fetchone()
        if not row:
            return {}
        return dict(row)

    def stop_role_for_station(self, trip_id: str, station_name: str) -> str:
        """
        Bepaal de rol van dit station in de trip:
          'origin'       – eerste stop (vertrekt hier)
          'destination'  – laatste stop (eindigt hier)
          'halt'         – tussenstop met deur-open
          'passage'      – doortocht zonder reizigers
        """
        name_norm = (station_name or "").strip().casefold()
        with self._conn() as conn:
            stops = conn.execute("""
                SELECT stop_seq,
                       LOWER(TRIM(standard_name)) AS name,
                       dep_canceled, arr_canceled,
                       platform_current
                FROM trip_stops
                WHERE trip_id = ?
                ORDER BY stop_seq ASC
            """, (trip_id,)).fetchall()
        if not stops:
            return "passage"
        match = [s for s in stops if s["name"] and name_norm in s["name"]]
        if not match:
            return "passage"
        s = match[0]
        seq = s["stop_seq"]
        min_seq = stops[0]["stop_seq"]
        max_seq = stops[-1]["stop_seq"]
        if seq == min_seq:
            return "origin"
        if seq == max_seq:
            return "destination"
        # Tussenstop: passage als beide cancelled, anders halt
        if s["dep_canceled"] and s["arr_canceled"]:
            return "passage"
        return "halt"

    def canonical_service_id(self, trip_id: str) -> str | None:
        """Geeft shortname (bijv. 'IC 832') of vehicle_id zonder prefix."""
        with self._conn() as conn:
            row = conn.execute("""
                SELECT COALESCE(shortname, REPLACE(vehicle_id,'BE.NMBS.','')) AS sid
                FROM trips WHERE trip_id = ?
            """, (trip_id,)).fetchone()
        return row["sid"] if row else None

    def canonical_trip_full(self, trip_id: str) -> dict:
        """
        Volledig canoniek trip-object in één DB-call.
        Geeft: origin_name, dest_name, first_dep_ts, last_arr_ts,
               last_delay_s, max_delay_s, current_delay_s,
               current_stop, next_stop, origin_platform,
               service_id, train_type, trip_date, shortname
        Dit is de enige methode die alle downstream code zou moeten aanroepen.
        """
        with self._conn() as conn:
            row = conn.execute(f"""
                SELECT
                    {self._SQL_CANONICAL_ORIGIN_NAME}      AS origin_name,
                    {self._SQL_CANONICAL_DEST_NAME}        AS dest_name,
                    {self._SQL_CANONICAL_FIRST_DEP_TS}     AS first_dep_ts,
                    {self._SQL_CANONICAL_LAST_ARR_TS}      AS last_arr_ts,
                    {self._SQL_CANONICAL_LAST_DELAY_S}     AS last_delay_s,
                    {self._SQL_CANONICAL_MAX_DELAY_S}      AS max_delay_s,
                    {self._SQL_CANONICAL_CURRENT_DELAY_S}  AS current_delay_s,
                    {self._SQL_CANONICAL_CURRENT_STOP}     AS current_stop,
                    {self._SQL_CANONICAL_NEXT_STOP}        AS next_stop,
                    {self._SQL_CANONICAL_PLATFORM}         AS origin_platform,
                    COALESCE(t.shortname,
                        REPLACE(t.vehicle_id,'BE.NMBS.','')) AS service_id,
                    t.train_type,
                    t.trip_date,
                    t.shortname,
                    t.vehicle_id,
                    t.trip_id
                FROM trips t
                LEFT JOIN stations os ON os.station_id = t.origin_id
                LEFT JOIN stations ds ON ds.station_id = t.dest_id
                WHERE t.trip_id = ?
            """, (trip_id,)).fetchone()
        if not row:
            return {}
        result = dict(row)
        # Derived fields
        result["last_delay_min"]    = round((result.get("last_delay_s")    or 0) / 60, 1)
        result["max_delay_min"]     = round((result.get("max_delay_s")     or 0) / 60, 1)
        result["current_delay_min"] = round((result.get("current_delay_s") or 0) / 60, 1)
        return result

    def canonical_trip_full_bulk(self, trip_ids: list[str]) -> dict[str, dict]:
        """
        Meerdere canonical_trip_full in één DB-call.
        Geeft dict: trip_id → canonical dict.
        """
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT
                    t.trip_id,
                    {self._SQL_CANONICAL_ORIGIN_NAME}      AS origin_name,
                    {self._SQL_CANONICAL_DEST_NAME}        AS dest_name,
                    {self._SQL_CANONICAL_FIRST_DEP_TS}     AS first_dep_ts,
                    {self._SQL_CANONICAL_LAST_ARR_TS}      AS last_arr_ts,
                    {self._SQL_CANONICAL_LAST_DELAY_S}     AS last_delay_s,
                    {self._SQL_CANONICAL_MAX_DELAY_S}      AS max_delay_s,
                    {self._SQL_CANONICAL_PLATFORM}         AS origin_platform,
                    COALESCE(t.shortname,
                        REPLACE(t.vehicle_id,'BE.NMBS.','')) AS service_id,
                    t.train_type,
                    t.trip_date
                FROM trips t
                LEFT JOIN stations os ON os.station_id = t.origin_id
                LEFT JOIN stations ds ON ds.station_id = t.dest_id
                WHERE t.trip_id IN ({placeholders})
            """, trip_ids).fetchall()
        result = {}
        for row in rows:
            d = dict(row)
            d["last_delay_min"] = round((d.get("last_delay_s") or 0) / 60, 1)
            d["max_delay_min"]  = round((d.get("max_delay_s")  or 0) / 60, 1)
            result[d["trip_id"]] = d
        return result
