"""SpoorTrack traindb — Statistieken & aggregaties."""
import os, sqlite3, logging, json
from datetime import datetime, timezone, timedelta
from typing import Optional
from .config import now_bel, ts_to_bel, ts_to_bel_hhmm, BEL_TZ

from .schema import _to_int, _extract_number, _detect_type, operational_day
from .services.stats.delay_policy import trip_destination_delay_expr, trip_peak_delay_expr, trip_last_cancelled_subquery, stop_delay_sql

log = logging.getLogger("spoortrack.traindb")


class AggStatsDB:
    """Mixin: dagelijkse statistieken, route-stats en aggregaties."""
    # Verwacht self._conn() van TrainDB core

    def compute_daily_stats(self, trip_date: str) -> int:
        """
        Bereken en bewaar dagelijkse statistieken voor een gegeven datum.
        Wordt aangeroepen door de nachtpoller voor gisteren.
        Retourneert het aantal verwerkte trips.
        """
        computed_at = datetime.now(timezone.utc).isoformat()
        with self._conn() as conn:
            # Bereken trip-level statistieken.  Destination-delay komt altijd
            # van de herberekende laatste stop wanneer stopdata bestaat; cached
            # tripkolommen zijn alleen legacy fallback.  Cancellations blijven
            # buiten punctualiteitspercentages.
            dest_delay_expr = trip_destination_delay_expr("t", "s")
            peak_delay_expr = trip_peak_delay_expr("t", "s")
            last_cancelled_expr = trip_last_cancelled_subquery("t", "s")
            rows = conn.execute(f"""
                SELECT
                    train_type,
                    COUNT(*) AS total_trips,
                    SUM(CASE WHEN last_canceled = 1 THEN 1 ELSE 0 END) AS canceled,
                    SUM(CASE WHEN last_canceled = 0 AND dest_delay_s <= 0 THEN 1 ELSE 0 END) AS on_time,
                    SUM(CASE WHEN last_canceled = 0 AND dest_delay_s > 0 AND dest_delay_s <= 900 THEN 1 ELSE 0 END) AS light_delay,
                    SUM(CASE WHEN last_canceled = 0 AND dest_delay_s > 900 THEN 1 ELSE 0 END) AS heavy_delay,
                    AVG(CASE WHEN last_canceled = 0 THEN dest_delay_s END) AS avg_delay_s,
                    MAX(CASE WHEN last_canceled = 0 THEN peak_delay_s ELSE 0 END) AS max_delay_s,
                    SUM(stop_count) AS total_stops
                FROM (
                    SELECT
                        COALESCE(t.train_type, 'UNKNOWN') AS train_type,
                        COALESCE({dest_delay_expr}, 0) AS dest_delay_s,
                        COALESCE({peak_delay_expr}, 0) AS peak_delay_s,
                        COALESCE({last_cancelled_expr}, 0) AS last_canceled,
                        (SELECT COUNT(*) FROM trip_stops sx WHERE sx.trip_id=t.trip_id) AS stop_count
                    FROM trips t
                    WHERE t.trip_date = ?
                ) trip_metrics
                GROUP BY train_type
            """, (trip_date,)).fetchall()
            n = 0
            for r in rows:
                conn.execute("""
                    INSERT INTO daily_stats
                        (stat_date, train_type, total_trips, canceled, on_time,
                         light_delay, heavy_delay, avg_delay_s, max_delay_s,
                         total_stops, computed_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(stat_date, train_type) DO UPDATE SET
                        total_trips=excluded.total_trips, canceled=excluded.canceled,
                        on_time=excluded.on_time, light_delay=excluded.light_delay,
                        heavy_delay=excluded.heavy_delay, avg_delay_s=excluded.avg_delay_s,
                        max_delay_s=excluded.max_delay_s, total_stops=excluded.total_stops,
                        computed_at=excluded.computed_at
                """, (trip_date, r["train_type"], r["total_trips"], r["canceled"] or 0,
                      r["on_time"] or 0, r["light_delay"] or 0, r["heavy_delay"] or 0,
                      round(r["avg_delay_s"] or 0, 1), r["max_delay_s"] or 0,
                      r["total_stops"] or 0, computed_at))
                n += r["total_trips"] or 0

            # Markeer ook recovered trips (piekvertraging onderweg maar op tijd op eindbestemming).
            dest_delay_expr = trip_destination_delay_expr("t", "s")
            peak_delay_expr = trip_peak_delay_expr("t", "s")
            last_cancelled_expr = trip_last_cancelled_subquery("t", "s")
            conn.execute(f"""
                UPDATE trips SET recovered = 1
                WHERE trip_date = ?
                  AND trip_id IN (
                      SELECT t.trip_id FROM trips t
                      WHERE t.trip_date = ?
                        AND COALESCE({last_cancelled_expr},0) = 0
                        AND COALESCE({peak_delay_expr},0) > 0
                        AND COALESCE({dest_delay_expr},0) = 0
                  )
            """, (trip_date, trip_date))

        log.info(f"daily_stats berekend voor {trip_date}: {n} trips")
        return n

    def compute_route_stats(self, month: str) -> int:
        """
        Bereken maandelijkse statistieken per traject (YYYY-MM).
        Aggregeert trips met bekende origin + dest.
        """
        computed_at = datetime.now(timezone.utc).isoformat()
        from_date = f"{month}-01"
        to_date   = f"{month}-31"
        with self._conn() as conn:
            dest_delay_expr = trip_destination_delay_expr("t", "s")
            peak_delay_expr = trip_peak_delay_expr("t", "s")
            last_cancelled_expr = trip_last_cancelled_subquery("t", "s")
            rows = conn.execute(f"""
                SELECT
                    t.train_type,
                    os.standard_name AS origin_name,
                    ds.standard_name AS dest_name,
                    COUNT(*) AS trips,
                    SUM(CASE WHEN COALESCE({last_cancelled_expr},0) = 0 AND COALESCE({dest_delay_expr},0) <= 0 THEN 1 ELSE 0 END) AS on_time,
                    SUM(CASE WHEN COALESCE({last_cancelled_expr},0) = 0 AND COALESCE({dest_delay_expr},0) > 0 THEN 1 ELSE 0 END) AS delayed,
                    AVG(CASE WHEN COALESCE({last_cancelled_expr},0) = 0 THEN COALESCE({dest_delay_expr},0) END) AS avg_delay_s,
                    MAX(CASE WHEN COALESCE({last_cancelled_expr},0) = 0 THEN COALESCE({peak_delay_expr},0) ELSE 0 END) AS max_delay_s
                FROM trips t
                JOIN stations os ON os.station_id = t.origin_id
                JOIN stations ds ON ds.station_id = t.dest_id
                WHERE t.trip_date BETWEEN ? AND ?
                  AND t.origin_id IS NOT NULL AND t.dest_id IS NOT NULL
                GROUP BY t.train_type, t.origin_id, t.dest_id
                HAVING trips >= 2
                ORDER BY trips DESC
                LIMIT 500
            """, (from_date, to_date)).fetchall()

            n = 0
            for r in rows:
                if not r["origin_name"] or not r["dest_name"]:
                    continue
                conn.execute("""
                    INSERT INTO route_stats
                        (route_month, origin_name, dest_name, train_type,
                         trips, on_time, delayed, avg_delay_s, max_delay_s, computed_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(route_month, origin_name, dest_name, train_type) DO UPDATE SET
                        trips=excluded.trips, on_time=excluded.on_time, delayed=excluded.delayed,
                        avg_delay_s=excluded.avg_delay_s, max_delay_s=excluded.max_delay_s,
                        computed_at=excluded.computed_at
                """, (month, r["origin_name"], r["dest_name"], r["train_type"],
                      r["trips"], r["on_time"] or 0, r["delayed"] or 0,
                      round(r["avg_delay_s"] or 0, 1), r["max_delay_s"] or 0, computed_at))
                n += r["trips"]

        log.info(f"route_stats berekend voor {month}: {n} ritten over {len(rows)} trajecten")
        return n

    def aggregate_day(self, agg_date: str) -> int:
        """Herbereken dagelijkse aggregaten voor agg_date. Retourneert aantal rijen."""
        with self._conn() as conn:
            conn.execute("DELETE FROM daily_aggregates WHERE agg_date = ?", (agg_date,))
            conn.execute("""
                INSERT INTO daily_aggregates
                    (agg_date, station_id, station_name, train_type,
                     total_trips, on_time_trips, delayed_trips,
                     avg_delay_s, max_delay_s, cancelled_trips)
                SELECT
                    t.trip_date                                        AS agg_date,
                    ts.station_id,
                    ts.standard_name                                   AS station_name,
                    t.train_type,
                    COUNT(*)                                           AS total_trips,
                    SUM(CASE WHEN NOT (ts.dep_canceled OR ts.arr_canceled) AND MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0) <= 0
                             THEN 1 ELSE 0 END)                        AS on_time_trips,
                    SUM(CASE WHEN NOT (ts.dep_canceled OR ts.arr_canceled) AND MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0) > 0
                             THEN 1 ELSE 0 END)                        AS delayed_trips,
                    AVG(CASE WHEN NOT (ts.dep_canceled OR ts.arr_canceled) THEN MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0) END) AS avg_delay_s,
                    MAX(CASE WHEN NOT (ts.dep_canceled OR ts.arr_canceled) THEN MAX(COALESCE(ts.arrival_delay, 0), COALESCE(ts.departure_delay, 0), 0) ELSE 0 END) AS max_delay_s,
                    SUM(CASE WHEN ts.dep_canceled OR ts.arr_canceled
                             THEN 1 ELSE 0 END)                        AS cancelled_trips
                FROM trip_stops ts
                JOIN trips t ON t.trip_id = ts.trip_id
                WHERE t.trip_date = ?
                  AND ts.station_id IS NOT NULL
                GROUP BY t.trip_date, ts.station_id, ts.standard_name, t.train_type
            """, (agg_date,))

            # Platform changes per station per dag
            conn.execute("""
                UPDATE daily_aggregates SET platform_changes = (
                    SELECT COUNT(*) FROM platform_changes pc
                    WHERE pc.station_id = daily_aggregates.station_id
                      AND pc.trip_date  = daily_aggregates.agg_date
                )
                WHERE agg_date = ?
            """, (agg_date,))

            count = conn.execute(
                "SELECT COUNT(*) FROM daily_aggregates WHERE agg_date=?", (agg_date,)
            ).fetchone()[0]
        return count

    def get_daily_aggregates(self, from_date: str, to_date: str,
                              station_id: str | None = None,
                              train_type: str | None = None) -> list[dict]:
        """Haal dagelijkse aggregaten op voor een periode."""
        params = [from_date, to_date]
        where  = "WHERE agg_date BETWEEN ? AND ?"
        if station_id:
            where += " AND station_id = ?"; params.append(station_id)
        if train_type:
            where += " AND train_type = ?"; params.append(train_type)
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT agg_date, station_id, station_name, train_type,
                       total_trips, on_time_trips, delayed_trips,
                       ROUND(avg_delay_s/60.0, 1) AS avg_delay_min,
                       ROUND(max_delay_s/60.0, 0) AS max_delay_min,
                       cancelled_trips, platform_changes,
                       CASE WHEN (on_time_trips + delayed_trips) > 0
                            THEN ROUND(100.0 * on_time_trips / (on_time_trips + delayed_trips))
                            ELSE NULL END AS pct_on_time
                FROM daily_aggregates
                {where}
                ORDER BY agg_date ASC, total_trips DESC
                LIMIT 5000
            """, params).fetchall()
        return [dict(r) for r in rows]

    def get_daily_stats(self, from_date: str = None, to_date: str = None,
                        train_type: str = None) -> list[dict]:
        """Dagelijkse statistieken voor grafieken en rapportage."""
        where, params = ["1=1"], []
        if from_date: where.append("stat_date >= ?"); params.append(from_date)
        if to_date:   where.append("stat_date <= ?"); params.append(to_date)
        if train_type: where.append("train_type = ?"); params.append(train_type)
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT stat_date, train_type,
                       SUM(total_trips) AS total_trips,
                       SUM(canceled)    AS canceled,
                       SUM(on_time)     AS on_time,
                       SUM(light_delay) AS light_delay,
                       SUM(heavy_delay) AS heavy_delay,
                       CASE WHEN SUM(total_trips - canceled) > 0
                            THEN SUM(avg_delay_s * (total_trips - canceled)) / SUM(total_trips - canceled)
                            ELSE 0 END AS avg_delay_s,
                       MAX(max_delay_s) AS max_delay_s,
                       SUM(total_stops) AS total_stops
                FROM daily_stats
                WHERE {' AND '.join(where)}
                GROUP BY stat_date
                ORDER BY stat_date
            """, params).fetchall()
        return [dict(r) for r in rows]

    def get_route_stats(self, month: str = None, top_n: int = 20) -> list[dict]:
        """Trajectstatistieken per maand — voor rapporten en heatmaps."""
        where, params = ["1=1"], []
        if month: where.append("route_month = ?"); params.append(month)
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT route_month, origin_name, dest_name, train_type,
                       SUM(trips) AS trips, SUM(on_time) AS on_time,
                       SUM(delayed) AS delayed,
                       CASE WHEN SUM(on_time + delayed) > 0
                            THEN SUM(avg_delay_s * (on_time + delayed)) / SUM(on_time + delayed)
                            ELSE 0 END AS avg_delay_s,
                       MAX(max_delay_s) AS max_delay_s
                FROM route_stats
                WHERE {' AND '.join(where)}
                GROUP BY origin_name, dest_name
                ORDER BY trips DESC
                LIMIT ?
            """, params + [top_n]).fetchall()
        return [dict(r) for r in rows]

    def get_coupling_hotspots(self, days: int = 30, min_events: int = 2) -> list[dict]:
        """Stations met de meeste koppelvertragingen (afgelopen N dagen)."""
        from datetime import timedelta
        since = (now_bel() - timedelta(days=days)).strftime("%Y-%m-%d")
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT
                    coupling_station AS station_id,
                    coupling_name    AS station_name,
                    COUNT(*)                              AS event_count,
                    AVG(gained_delay_s) / 60.0            AS avg_gained_min,
                    MAX(gained_delay_s) / 60.0            AS max_gained_min,
                    COUNT(DISTINCT outgoing_vehicle)      AS vehicles_affected,
                    COUNT(DISTINCT trip_date)             AS days_affected
                FROM coupling_detections
                WHERE trip_date >= ?
                GROUP BY coupling_station
                HAVING event_count >= ?
                ORDER BY event_count DESC
                LIMIT 20
            """, (since, min_events)).fetchall()
        return [dict(r) for r in rows]

    def get_platform_changes(self, station_name: str = None, limit: int = 50, *, station_id: str | None = None) -> list[dict]:
        where, params = ['1=1'], []
        if station_id:
            where.append('station_id = ?')
            params.append(station_id)
        elif station_name:
            where.append('station_name LIKE ?')
            params.append(f'%{station_name}%')
        params.append(limit)
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT trip_date, vehicle_id, station_id, station_name, platform_sched, platform_actual, recorded_at
                FROM platform_changes
                WHERE {' AND '.join(where)}
                ORDER BY recorded_at DESC
                LIMIT ?
            """, params).fetchall()
        return [dict(r) for r in rows]

    def get_occupancy(self, station_name: str = None, limit: int = 50) -> list[dict]:
        where, params = ['1=1'], []
        if station_name:
            where.append('station_name LIKE ?')
            params.append(f'%{station_name}%')
        params.append(limit)
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT trip_date, vehicle_id, station_id, station_name, occupancy, recorded_at
                FROM occupancy_log
                WHERE {' AND '.join(where)}
                ORDER BY recorded_at DESC
                LIMIT ?
            """, params).fetchall()
        return [dict(r) for r in rows]

    def get_service_alerts(self, limit: int = 50, since: str | None = None) -> list[dict]:
        """Recente service alerts, optioneel gefilterd op datum."""
        if not since:
            from datetime import timedelta
            since = (now_bel() - timedelta(days=3)).strftime("%Y-%m-%d")
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT id AS alert_id, header AS title, body AS description, alert_type,
                       NULL AS affected_line, station_id AS affected_station, vehicle_id,
                       alert_date, last_seen AS polled_at
                FROM service_alerts
                WHERE alert_date >= ?
                ORDER BY alert_date DESC, polled_at DESC
                LIMIT ?
            """, (since, limit)).fetchall()
        return [dict(r) for r in rows]

    def get_network_delay_heatmap(self, days: int = 30) -> list[dict]:
        """
        Netwerk-brede delay heatmap per station.
        Geeft per station aan of het structureel vertraging GENEREERT of ABSORBEERT,
        gebaseerd op het gemiddelde van delay_change_s over alle stops.

        delay_change_s > 0 → station voegt vertraging toe (wachten, koppeling, overbelasting)
        delay_change_s < 0 → station absorbeert vertraging (trein haalt tijd in)
        delay_change_s ≈ 0 → neutraal

        Ideaal voor een kaart-overlay of heatmap in de frontend.
        """
        from datetime import timedelta
        since = (now_bel() - timedelta(days=min(days, 365))).strftime("%Y-%m-%d")
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT
                    ts.station_id,
                    ts.standard_name                                        AS station_name,
                    st.lat,
                    st.lon,
                    COUNT(*)                                                AS sample_count,
                    ROUND(AVG(COALESCE(ts.delay_change_s, 0)) / 60.0, 2)   AS avg_change_min,
                    ROUND(AVG(COALESCE(ts.arrival_delay, 0)) / 60.0, 2)   AS avg_arr_delay_min,
                    ROUND(AVG(COALESCE(ts.departure_delay, 0)) / 60.0, 2)   AS avg_dep_delay_min,
                    ROUND(MAX(COALESCE(ts.delay_change_s, 0)) / 60.0, 1)   AS max_gain_min,
                    ROUND(MIN(COALESCE(ts.delay_change_s, 0)) / 60.0, 1)   AS max_recovery_min,
                    SUM(CASE WHEN COALESCE(ts.delay_change_s,0) > 60  THEN 1 ELSE 0 END)  AS gain_events,
                    SUM(CASE WHEN COALESCE(ts.delay_change_s,0) < -60 THEN 1 ELSE 0 END)  AS recovery_events,
                    SUM(CASE WHEN ts.platform_normal IS NOT NULL
                              AND ts.platform_current IS NOT NULL
                              AND ts.platform_normal != ts.platform_current
                              THEN 1 ELSE 0 END) AS platform_change_count
                FROM trip_stops ts
                JOIN trips t ON t.trip_id = ts.trip_id
                LEFT JOIN stations st ON st.station_id = ts.station_id
                WHERE t.trip_date >= ?
                  AND ts.station_id IS NOT NULL
                  AND ts.standard_name IS NOT NULL
                GROUP BY ts.station_id
                HAVING sample_count >= 10
                ORDER BY ABS(AVG(COALESCE(ts.delay_change_s, 0))) DESC
                LIMIT 200
            """, (since,)).fetchall()

        result = []
        for r in rows:
            avg = r["avg_change_min"] or 0
            role = "generator" if avg > 0.5 else "absorber" if avg < -0.5 else "neutral"
            result.append({
                "station_id":           r["station_id"],
                "station_name":         r["station_name"],
                "lat":                  r["lat"],
                "lon":                  r["lon"],
                "sample_count":         r["sample_count"],
                "avg_change_min":       round(avg, 2),
                "avg_arr_delay_min":    round(r["avg_arr_delay_min"] or 0, 2),
                "avg_dep_delay_min":    round(r["avg_dep_delay_min"] or 0, 2),
                "max_gain_min":         r["max_gain_min"],
                "max_recovery_min":     r["max_recovery_min"],
                "gain_events":          r["gain_events"],
                "recovery_events":      r["recovery_events"],
                "platform_change_count": r["platform_change_count"],
                "role":                 role,
            })
        return result


    def get_composition_history(self, vehicle_id: str, days: int = 90) -> list[dict]:
        """
        Historische samenstellingen voor één trein (vehicle_id).
        Nuttig om te zien of het aantal wagons varieert per dag/seizoen.
        """
        from datetime import timedelta
        since = (now_bel() - timedelta(days=min(days, 365))).strftime("%Y-%m-%d")
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT
                    trip_date, unit_count,
                    total_seats_1, total_seats_2, total_standing, total_capacity,
                    has_bike, has_toilet, has_ac, has_bar, has_prm, has_quiet_zone,
                    traction_type, material_summary, polled_at
                FROM composition_log
                WHERE vehicle_id LIKE ?
                  AND trip_date >= ?
                ORDER BY trip_date DESC
                LIMIT 60
            """, (f"%{vehicle_id}%", since)).fetchall()
        return [dict(r) for r in rows]


    def get_composition_for_trip(self, vehicle_id: str, trip_date: str) -> dict | None:
        """
        Haal de samenstelling op voor één specifieke rit.
        Geeft de volledige wagon-array terug inclusief per-wagon faciliteiten.
        """
        import json as _json
        with self._conn() as conn:
            row = conn.execute("""
                SELECT * FROM composition_log
                WHERE vehicle_id LIKE ? AND trip_date = ?
                LIMIT 1
            """, (f"%{vehicle_id}%", trip_date)).fetchone()
        if not row:
            return None
        result = dict(row)
        try:
            result["units"] = _json.loads(result.get("payload_json") or "[]")
        except Exception:
            result["units"] = []
        return result


    def get_composition_stats(self, days: int = 30) -> dict:
        """
        Statistieken over wagonsamenstellingen in het netwerk:
        - gemiddelde capaciteit per treintype
        - faciliteiten-dekking (% treinen met fiets, toilet, etc.)
        - meest voorkomende materiaaltypen
        """
        from datetime import timedelta
        since = (now_bel() - timedelta(days=min(days, 180))).strftime("%Y-%m-%d")
        with self._conn() as conn:
            by_type = conn.execute("""
                SELECT
                    t.train_type,
                    COUNT(DISTINCT c.vehicle_id)        AS unique_trains,
                    ROUND(AVG(c.unit_count), 1)         AS avg_wagons,
                    ROUND(AVG(c.total_capacity), 0)     AS avg_capacity,
                    ROUND(AVG(c.total_seats_1), 0)      AS avg_seats_1,
                    ROUND(AVG(c.total_seats_2), 0)      AS avg_seats_2,
                    SUM(c.has_bike)                     AS trains_with_bike,
                    SUM(c.has_toilet)                   AS trains_with_toilet,
                    SUM(c.has_ac)                       AS trains_with_ac,
                    SUM(c.has_bar)                      AS trains_with_bar,
                    SUM(c.has_prm)                      AS trains_with_prm,
                    COUNT(*)                            AS sample_count
                FROM composition_log c
                JOIN trips t ON t.vehicle_id = c.vehicle_id AND t.trip_date = c.trip_date
                WHERE c.trip_date >= ?
                GROUP BY t.train_type
                ORDER BY sample_count DESC
            """, (since,)).fetchall()

            material_dist = conn.execute("""
                SELECT
                    material_summary,
                    COUNT(*) AS count,
                    ROUND(AVG(total_capacity), 0) AS avg_capacity
                FROM composition_log
                WHERE trip_date >= ?
                  AND material_summary IS NOT NULL
                GROUP BY material_summary
                ORDER BY count DESC
                LIMIT 20
            """, (since,)).fetchall()

            coverage = conn.execute("""
                SELECT
                    COUNT(*) AS total,
                    SUM(has_bike)    AS has_bike,
                    SUM(has_toilet)  AS has_toilet,
                    SUM(has_ac)      AS has_ac,
                    SUM(has_bar)     AS has_bar,
                    SUM(has_prm)     AS has_prm
                FROM composition_log
                WHERE trip_date >= ?
            """, (since,)).fetchone()

        total = int((coverage["total"] or 0)) if coverage else 0

        def pct(n):
            return round(n / total * 100, 1) if total else 0

        return {
            "days": days,
            "total_compositions": total,
            "by_train_type": [dict(r) for r in by_type],
            "material_distribution": [dict(r) for r in material_dist],
            "facility_coverage": {
                "bike_pct":    pct(coverage["has_bike"]    if coverage else 0),
                "toilet_pct":  pct(coverage["has_toilet"]  if coverage else 0),
                "ac_pct":      pct(coverage["has_ac"]       if coverage else 0),
                "bar_pct":     pct(coverage["has_bar"]      if coverage else 0),
                "prm_pct":     pct(coverage["has_prm"]      if coverage else 0),
            } if coverage else {},
        }


    def get_vehicle_alerts_history(self, vehicle_id: str = None,
                                    trip_date: str = None, days: int = 7) -> list[dict]:
        """
        Historische vehicle-alerts (uit /vehicle responses).
        Aanvullend op service_alerts die van /disturbances komen.
        """
        from datetime import timedelta
        since = (now_bel() - timedelta(days=min(days, 90))).strftime("%Y-%m-%d")
        where, params = ["trip_date >= ?"], [since]
        if vehicle_id:
            where.append("vehicle_id LIKE ?")
            params.append(f"%{vehicle_id}%")
        if trip_date:
            where.append("trip_date = ?")
            params.append(trip_date)
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT vehicle_id, trip_date, header, body, first_seen, last_seen
                FROM vehicle_alerts_log
                WHERE {' AND '.join(where)}
                ORDER BY last_seen DESC
                LIMIT 100
            """, params).fetchall()
        return [dict(r) for r in rows]


    def stats(self) -> dict:
        with self._conn() as conn:
            trips    = conn.execute("SELECT COUNT(*) FROM trips").fetchone()[0]
            stops    = conn.execute("SELECT COUNT(*) FROM trip_stops").fetchone()[0]
            stations = conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0]
            polls    = conn.execute("SELECT COUNT(*) FROM poll_log WHERE error IS NULL").fetchone()[0]
            last_p   = conn.execute("SELECT MAX(polled_at) FROM poll_log").fetchone()[0]
            coupling = conn.execute("SELECT COUNT(*) FROM coupling_detections").fetchone()[0]
            delayed  = conn.execute("""
                SELECT COUNT(DISTINCT trip_id) FROM trip_stops
                WHERE MAX(COALESCE(arrival_delay, 0), COALESCE(departure_delay, 0), 0) > 0
            """).fetchone()[0]
            plat_chg = conn.execute("SELECT COUNT(*) FROM platform_changes").fetchone()[0]
            alerts   = conn.execute("SELECT COUNT(*) FROM service_alerts").fetchone()[0]
            occ      = conn.execute(
                "SELECT COUNT(*) FROM occupancy_log WHERE occupancy != 'unknown'"
            ).fetchone()[0]
            db_mb    = os.path.getsize(self.db_path)/1024/1024 if os.path.exists(self.db_path) else 0
        return {
            "trips": trips, "stops": stops, "stations": stations,
            "polls": polls, "last_poll": last_p,
            "coupling_detections": coupling, "delayed_trips": delayed,
            "platform_changes": plat_chg,
            "service_alerts": alerts,
            "occupancy_records": occ,
            "db_size_mb": round(db_mb, 2),
        }
