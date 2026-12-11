"""SpoorTrack traindb — Train query mixin."""
import sqlite3, logging, json
from datetime import datetime, timezone, timedelta
from typing import Optional

from ..config import now_bel, ts_to_bel, ts_to_bel_hhmm, BEL_TZ
from ..schema import _to_int, _extract_number, _detect_type, operational_day

log = logging.getLogger("spoortrack.traindb")


class TrainQueriesDB:
    """Mixin: train-specifieke intelligence- en mapqueries."""
    # Verwacht self._conn() van TrainDB core
    def get_train_intelligence_deep(self, vehicle_id: str, days: int = 60) -> dict:
        """
        Verdiepte train intelligence (Sprint 3):
        - Gemiddelde vertraging per stop
        - Probleemstops (meeste vertraging)
        - Recovery zones (waar vertraging herstelt)
        - Punctualiteit per weekdag
        - Punctualiteit per tijdsblok
        """
        since = (now_bel() - timedelta(days=min(days, 180))).strftime("%Y-%m-%d")

        with self._conn() as conn:
            # Per stop: gemiddelde vertraging + samples
            stop_delays = conn.execute("""
                SELECT
                    ts.standard_name AS stop_name,
                    ts.stop_seq,
                    st.lat, st.lon,
                    COUNT(*) AS samples,
                    ROUND(AVG(MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0))/60.0, 1)
                        AS avg_delay_min,
                    ROUND(MAX(MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0))/60.0, 0)
                        AS max_delay_min,
                    ROUND(100.0 * SUM(CASE WHEN MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0) <= 0
                                          THEN 1 ELSE 0 END) / COUNT(*))
                        AS pct_on_time,
                    ROUND(AVG(COALESCE(ts.delay_change_s, 0))/60.0, 2)
                        AS avg_delay_change_min,
                    ROUND(AVG(CASE WHEN ts.dwell_time_s IS NOT NULL THEN ts.dwell_time_s END)/60.0, 1)
                        AS avg_dwell_min,
                    SUM(CASE WHEN COALESCE(ts.delay_change_s,0) > 60 THEN 1 ELSE 0 END)
                        AS gain_events,
                    SUM(CASE WHEN COALESCE(ts.delay_change_s,0) < -60 THEN 1 ELSE 0 END)
                        AS recovery_events,
                    SUM(CASE WHEN ts.platform_normal IS NOT NULL AND ts.platform_current IS NOT NULL
                              AND ts.platform_normal != ts.platform_current THEN 1 ELSE 0 END)
                        AS platform_changes
                FROM trip_stops ts
                JOIN trips t ON t.trip_id = ts.trip_id
                LEFT JOIN stations st ON st.station_id = ts.station_id
                WHERE t.vehicle_id LIKE ? AND t.trip_date >= ?
                GROUP BY ts.standard_name, ts.stop_seq
                HAVING samples >= 3
                ORDER BY ts.stop_seq ASC
            """, (f"%{vehicle_id}%", since)).fetchall()

            # Punctualiteit per weekdag
            by_weekday = conn.execute("""
                SELECT
                    (CAST(strftime('%w', t.trip_date) AS INTEGER) + 6) % 7 AS weekday,
                    COUNT(DISTINCT t.trip_id) AS trips,
                    ROUND(100.0 * SUM(CASE WHEN MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0) <= 0
                                          THEN 1 ELSE 0 END) / COUNT(*))
                        AS pct_on_time
                FROM trips t
                JOIN trip_stops ls ON ls.trip_id = t.trip_id
                    AND ls.stop_seq = (SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
                WHERE t.vehicle_id LIKE ? AND t.trip_date >= ?
                GROUP BY weekday ORDER BY weekday ASC
            """, (f"%{vehicle_id}%", since)).fetchall()

            # Punctualiteit per uur-van-vertrek
            by_hour = conn.execute("""
                SELECT
                    CAST(strftime('%H', datetime(
                        COALESCE(fs.sched_dep_ts, fs.sched_arr_ts),
                        'unixepoch', 'localtime')) AS INTEGER) AS dep_hour,
                    COUNT(DISTINCT t.trip_id) AS trips,
                    ROUND(100.0 * SUM(CASE WHEN MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0) <= 0
                                          THEN 1 ELSE 0 END) / COUNT(*))
                        AS pct_on_time,
                    ROUND(AVG(MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0))/60.0, 1)
                        AS avg_delay_min
                FROM trips t
                JOIN trip_stops fs ON fs.trip_id = t.trip_id
                    AND fs.stop_seq = (SELECT MIN(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
                JOIN trip_stops ls ON ls.trip_id = t.trip_id
                    AND ls.stop_seq = (SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
                WHERE t.vehicle_id LIKE ? AND t.trip_date >= ?
                GROUP BY dep_hour ORDER BY dep_hour ASC
            """, (f"%{vehicle_id}%", since)).fetchall()

        stop_rows = [dict(r) for r in stop_delays]

        # Probleemstops: top 3 hoogste gemiddelde vertraging
        problem_stops = sorted(stop_rows, key=lambda s: -(s.get('avg_delay_min') or 0))[:3]
        problem_stops = [s for s in problem_stops if (s.get('avg_delay_min') or 0) > 1.0]

        # Recovery zones: stops waar vertraging significant daalt
        recovery_stops = []
        if len(stop_rows) >= 3:
            for i in range(1, len(stop_rows)):
                prev = stop_rows[i-1].get('avg_delay_min') or 0
                curr = stop_rows[i].get('avg_delay_min') or 0
                if prev > 3 and curr < prev - 2:
                    recovery_stops.append({
                        'stop_name':    stop_rows[i]['stop_name'],
                        'recovery_min': round(prev - curr, 1),
                        'from_delay':   prev,
                        'to_delay':     curr,
                    })
            recovery_stops = recovery_stops[:2]

        day_labels = ['Ma','Di','Wo','Do','Vr','Za','Zo']

        # Recovered trips telling
        recovered_count = 0
        try:
            with self._conn() as conn:
                rc = conn.execute("""
                    SELECT COUNT(*) FROM trips
                    WHERE vehicle_id LIKE ? AND trip_date >= ?
                      AND COALESCE(recovered, 0) = 1
                """, (f"%{vehicle_id}%", since)).fetchone()
            recovered_count = rc[0] if rc else 0
        except Exception:
            pass

        # Delay-generator vs absorber stations
        delay_generators = [s for s in stop_rows if (s.get('avg_delay_change_min') or 0) > 0.5]
        delay_absorbers  = [s for s in stop_rows if (s.get('avg_delay_change_min') or 0) < -0.5]
        delay_generators = sorted(delay_generators, key=lambda s: -(s.get('avg_delay_change_min') or 0))[:3]
        delay_absorbers  = sorted(delay_absorbers,  key=lambda s:  (s.get('avg_delay_change_min') or 0))[:3]

        sample_size = sum(s.get('samples', 0) for s in stop_rows[:1])

        return {
            'vehicle_id':       vehicle_id,
            'stops':            [dict(s) for s in stop_rows],
            'problem_stops':    problem_stops,
            'recovery_stops':   recovery_stops,
            'delay_generators': delay_generators,
            'delay_absorbers':  delay_absorbers,
            'by_weekday':       [
                {'weekday': r['weekday'], 'label': day_labels[r['weekday'] % 7],
                 'trips': r['trips'], 'pct_on_time': int(r['pct_on_time'] or 0)}
                for r in by_weekday
            ],
            'by_hour': [
                {'dep_hour': r['dep_hour'], 'trips': r['trips'],
                 'pct_on_time': int(r['pct_on_time'] or 0),
                 'avg_delay_min': r['avg_delay_min']}
                for r in by_hour
            ],
            'sample_size':      sample_size,
            'recovered_count':  recovered_count,
            'recovered_pct':    round(recovered_count / sample_size * 100, 1) if sample_size else 0,
        }

    def get_map_data(self, from_date: str = None, to_date: str = None,
                     station_name: str = None, vehicle_id: str = None) -> list[dict]:
        """
        Geeft per station: naam, lat, lon, aantal ritten, gemiddelde vertraging, max vertraging.
        Gebruikt om heatmap te tekenen op de kaart.
        """
        where, params = ["ts.lat != 0", "ts.lon != 0"], []
        if from_date:
            where.append("t.trip_date >= ?"); params.append(from_date)
        if to_date:
            where.append("t.trip_date <= ?"); params.append(to_date)
        if station_name:
            where.append("ts.standard_name LIKE ?"); params.append(f"%{station_name}%")
        if vehicle_id:
            where.append("t.vehicle_id LIKE ?"); params.append(f"%{vehicle_id}%")

        clause = " AND ".join(where)
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT ts.standard_name AS station,
                       ts.station_id,
                       st.lat, st.lon,
                       COUNT(DISTINCT t.trip_id) AS trip_count,
                       AVG(MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0)) AS avg_delay_s,
                       MAX(MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0)) AS max_delay_s,
                       SUM(CASE WHEN MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0) > 0 THEN 1 ELSE 0 END) AS delayed_count
                FROM trip_stops ts
                JOIN trips t ON t.trip_id = ts.trip_id
                LEFT JOIN stations st ON st.station_id = ts.station_id
                WHERE {clause} AND st.lat IS NOT NULL AND st.lat != 0
                GROUP BY ts.station_id
                ORDER BY trip_count DESC
                LIMIT 300
            """, params).fetchall()
        return [dict(r) for r in rows]

    def last_poll_trips(self) -> list[dict]:
        """Trips van vandaag voor de live fallback display."""
        today = now_bel().strftime("%Y-%m-%d")
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT
                    t.trip_id, t.vehicle_id, t.shortname, t.train_type,
                    t.trip_date, t.direction,
                    os.standard_name AS origin_name,
                    ds.standard_name AS dest_name,
                    -- Eerste stop: vertrektijd + vertraging
                    fs.sched_dep_ts      AS sched_dep_ts,
                    fs.departure_delay   AS dep_delay_s,
                    fs.platform_current  AS platform,
                    fs.dep_canceled      AS canceled,
                    fs.left_station      AS left_st
                FROM trips t
                LEFT JOIN stations os ON os.station_id = t.origin_id
                LEFT JOIN stations ds ON ds.station_id = t.dest_id
                LEFT JOIN trip_stops fs ON fs.trip_id = t.trip_id
                    AND fs.stop_seq = (
                        SELECT MIN(stop_seq) FROM trip_stops
                        WHERE trip_id = t.trip_id
                    )
                WHERE t.trip_date = ?
                ORDER BY fs.sched_dep_ts ASC
                LIMIT 500
            """, (today,)).fetchall()
        return [dict(r) for r in rows]
