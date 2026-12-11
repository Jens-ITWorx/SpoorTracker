"""Write/update trip query mixins."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from .trip_endpoints import backfill_trip_endpoint_names_batch

log = logging.getLogger("spoortrack.traindb")


class TripsWriteDB:
    """Mixin: write/update helpers for trips."""

    def repair_origin_ids(self) -> int:
        fixed = 0
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT t.trip_id,
                       (SELECT s.station_id FROM trip_stops s
                        WHERE s.trip_id=t.trip_id
                        ORDER BY s.stop_seq ASC,
                                 COALESCE(s.sched_dep_ts, s.sched_arr_ts) ASC NULLS LAST
                        LIMIT 1) AS first_station_id,
                       (SELECT s.standard_name FROM trip_stops s
                        WHERE s.trip_id=t.trip_id
                        ORDER BY s.stop_seq ASC,
                                 COALESCE(s.sched_dep_ts, s.sched_arr_ts) ASC NULLS LAST
                        LIMIT 1) AS first_station_name,
                       (SELECT s.station_id FROM trip_stops s
                        WHERE s.trip_id=t.trip_id
                        ORDER BY s.stop_seq DESC,
                                 COALESCE(s.sched_arr_ts, s.sched_dep_ts) DESC NULLS LAST
                        LIMIT 1) AS last_station_id
                FROM trips t
                WHERE t.origin_id IS NULL
                  AND EXISTS (SELECT 1 FROM trip_stops s WHERE s.trip_id=t.trip_id)
                LIMIT 500
            """).fetchall()

            now_str = datetime.now(timezone.utc).isoformat()
            for row in rows:
                fid = row["first_station_id"]
                fname = row["first_station_name"]
                lid = row["last_station_id"]
                if not fid:
                    continue
                uic = fid.replace("BE.NMBS.00","").replace("BE.NMBS.","")
                conn.execute("""
                    INSERT INTO stations (station_id, uic, standard_name, lon, lat, updated_at)
                    VALUES (?,?,?,0.0,0.0,?)
                    ON CONFLICT(station_id) DO UPDATE SET
                        standard_name=COALESCE(NULLIF(excluded.standard_name,''), standard_name),
                        updated_at=excluded.updated_at
                """, (fid, uic, fname or "", now_str))
                conn.execute("""
                    UPDATE trips SET origin_id=?, dest_id=COALESCE(dest_id, ?)
                    WHERE trip_id=?
                """, (fid, lid, row["trip_id"]))
                fixed += 1

        if fixed:
            log.info(f"repair_origin_ids: {fixed} trips gerepareerd")
        return fixed

    def backfill_trip_endpoint_names(self, after_trip_id: int = 0, batch_size: int = 2000) -> int | None:
        """Eén korte schrijftransactie van de endpoint-namen-backfill (zie trip_endpoints)."""
        with self._conn() as conn:
            return backfill_trip_endpoint_names_batch(conn, after_trip_id, batch_size)
