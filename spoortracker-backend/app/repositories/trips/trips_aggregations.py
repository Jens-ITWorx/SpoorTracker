"""Trip aggregation and analytics query mixins."""
from __future__ import annotations


class TripsAggregationsDB:
    """Mixin: trip aggregation queries and analytical summaries."""

    def get_delay_propagation(self, vehicle_id: str, trip_date: str | None = None,
                               limit_trips: int = 10) -> dict:
        where, params = ["t.vehicle_id LIKE ?"], [f"%{vehicle_id}%"]
        if trip_date:
            where.append("t.trip_date = ?"); params.append(trip_date)

        with self._conn() as conn:
            trip_rows = conn.execute(f"""
                SELECT DISTINCT t.trip_id, t.trip_date, t.vehicle_id
                FROM trips t
                WHERE {' AND '.join(where)}
                ORDER BY t.trip_date DESC
                LIMIT {limit_trips}
            """, params).fetchall()

            if not trip_rows:
                return {"vehicle_id": vehicle_id, "trips": [], "avg_by_stop": []}

            trip_ids = [r["trip_id"] for r in trip_rows]
            placeholders = ",".join("?" * len(trip_ids))
            stops = conn.execute(f"""
                SELECT s.trip_id, s.standard_name, s.stop_seq,
                       MAX(COALESCE(s.arrival_delay, 0), COALESCE(s.departure_delay, 0), 0) AS delay_s,
                       s.sched_dep_ts, s.sched_arr_ts,
                       s.platform_current, s.platform_planned
                FROM trip_stops s
                WHERE s.trip_id IN ({placeholders})
                ORDER BY s.trip_id, s.stop_seq
            """, trip_ids).fetchall()

        trips_map: dict = {}
        for trip_row in trip_rows:
            trips_map[trip_row["trip_id"]] = {
                "trip_id":   trip_row["trip_id"],
                "trip_date": trip_row["trip_date"],
                "stops":     [],
            }
        for s in stops:
            trips_map[s["trip_id"]]["stops"].append({
                "name": s["standard_name"] or "?",
                "seq": s["stop_seq"],
                "delay_min": round((s["delay_s"] or 0) / 60, 1),
                "platform": s["platform_current"] or s["platform_planned"],
            })
        trips_list = list(trips_map.values())
        trips_list.sort(key=lambda t: (len(t["stops"]), t["trip_date"]))
        stop_names: list[str] = []
        if trips_list:
            stop_names = [s["name"] for s in trips_list[0]["stops"]]
        delay_by_stop: dict[str, list[float]] = {}
        for trip in trips_list:
            for s in trip["stops"]:
                nm = s["name"]
                delay_by_stop.setdefault(nm, []).append(s["delay_min"])
        avg_by_stop = []
        for nm in stop_names:
            vals = delay_by_stop.get(nm, [])
            avg_by_stop.append({
                "name":      nm,
                "avg_delay": round(sum(vals) / len(vals), 1) if vals else 0,
                "samples":   len(vals),
            })
        delays = [s["avg_delay"] for s in avg_by_stop if s["avg_delay"] is not None]
        if len(delays) >= 3:
            mid = len(delays) // 2
            first_half = sum(delays[:mid]) / mid
            second_half = sum(delays[mid:]) / (len(delays) - mid)
            diff = second_half - first_half
            if diff > 2:
                trend = "stijgend"
            elif diff < -2:
                trend = "herstellend"
            else:
                trend = "stabiel"
        else:
            trend = "onbekend"
        return {
            "vehicle_id":  vehicle_id,
            "trips":       trips_list[:5],
            "avg_by_stop": avg_by_stop,
            "trend":       trend,
            "sample_size": len(trips_list),
        }

    def get_occupancy_stats(self, days: int = 30) -> dict:
        from ...config import now_bel
        from datetime import timedelta
        from_ts = int((now_bel() - timedelta(days=days)).timestamp())
        with self._conn() as conn:
            by_hour = conn.execute("""
                SELECT
                    CAST(strftime('%H', datetime(
                        (SELECT MIN(COALESCE(s.sched_dep_ts, s.sched_arr_ts))
                         FROM trip_stops s WHERE s.trip_id=t.trip_id),
                        'unixepoch', 'localtime'
                    )) AS INTEGER) AS hour,
                    COUNT(*) AS trip_count,
                    AVG(COALESCE((
                        SELECT MAX(MAX(COALESCE(s.arrival_delay, 0), COALESCE(s.departure_delay, 0), 0)) FROM trip_stops s WHERE s.trip_id=t.trip_id
                    ), 0)) / 60.0 AS avg_peak_delay_min
                FROM trips t
                WHERE (SELECT MIN(COALESCE(s.sched_dep_ts, s.sched_arr_ts))
                       FROM trip_stops s WHERE s.trip_id=t.trip_id) >= ?
                GROUP BY hour
                ORDER BY hour
            """, (from_ts,)).fetchall()
            by_line = conn.execute("""
                SELECT
                    t.train_type,
                    COUNT(*) AS trip_count,
                    AVG(COALESCE((
                        SELECT MAX(MAX(COALESCE(s.arrival_delay, 0), COALESCE(s.departure_delay, 0), 0)) FROM trip_stops s WHERE s.trip_id=t.trip_id
                    ), 0)) / 60.0 AS avg_peak_delay_min,
                    COUNT(DISTINCT t.trip_date) AS active_days
                FROM trips t
                WHERE (SELECT MIN(COALESCE(s.sched_dep_ts, s.sched_arr_ts))
                       FROM trip_stops s WHERE s.trip_id=t.trip_id) >= ?
                GROUP BY t.train_type
                ORDER BY trip_count DESC
                LIMIT 12
            """, (from_ts,)).fetchall()
            by_station = conn.execute("""
                SELECT s.standard_name AS station,
                       COUNT(*) AS stop_count,
                       AVG(MAX(COALESCE(s.arrival_delay, 0), COALESCE(s.departure_delay, 0), 0)) / 60.0 AS avg_delay_min
                FROM trip_stops s
                JOIN trips t ON t.trip_id = s.trip_id
                WHERE COALESCE(s.sched_dep_ts, s.sched_arr_ts) >= ?
                  AND s.standard_name IS NOT NULL
                GROUP BY s.standard_name
                ORDER BY stop_count DESC
                LIMIT 15
            """, (from_ts,)).fetchall()
        return {
            "days": days,
            "by_hour": [{
                "hour":           r["hour"],
                "label":          f"{r['hour']:02d}:00",
                "trip_count":     r["trip_count"],
                "avg_peak_delay": round(r["avg_peak_delay_min"] or 0, 1),
            } for r in by_hour if r["hour"] is not None],
            "by_line": [{
                "train_type":     r["train_type"] or "?",
                "trip_count":     r["trip_count"],
                "avg_peak_delay": round(r["avg_peak_delay_min"] or 0, 1),
                "active_days":    r["active_days"],
            } for r in by_line],
            "by_station": [{
                "station":    r["station"],
                "stop_count": r["stop_count"],
                "avg_delay":  round(r["avg_delay_min"] or 0, 1),
            } for r in by_station],
        }

    def get_platform_intelligence(self, station_name: str, days: int = 60) -> dict:
        from ...config import now_bel
        from datetime import timedelta
        from_ts = int((now_bel() - timedelta(days=days)).timestamp())
        with self._conn() as conn:
            platforms = conn.execute("""
                SELECT
                    s.platform_normal AS platform_planned,
                    s.platform_current,
                    COUNT(*) AS total,
                    SUM(CASE WHEN s.platform_normal != s.platform_current
                             AND s.platform_normal IS NOT NULL
                             AND s.platform_current IS NOT NULL THEN 1 ELSE 0 END) AS changed
                FROM trip_stops s
                JOIN trips t ON t.trip_id = s.trip_id
                WHERE s.standard_name = ?
                  AND COALESCE(s.sched_dep_ts, s.sched_arr_ts) >= ?
                  AND s.platform_normal IS NOT NULL
                GROUP BY s.platform_normal
                ORDER BY total DESC
                LIMIT 12
            """, (station_name, from_ts)).fetchall()
            volatile_trains = conn.execute("""
                SELECT
                    t.vehicle_id, t.train_type,
                    COUNT(*) AS total_stops,
                    SUM(CASE WHEN s.platform_normal != s.platform_current
                             AND s.platform_normal IS NOT NULL
                             AND s.platform_current IS NOT NULL THEN 1 ELSE 0 END) AS changed
                FROM trip_stops s
                JOIN trips t ON t.trip_id = s.trip_id
                WHERE s.standard_name = ?
                  AND COALESCE(s.sched_dep_ts, s.sched_arr_ts) >= ?
                  AND s.platform_normal IS NOT NULL
                GROUP BY t.vehicle_id
                HAVING COUNT(*) > 0 AND changed > 0
                ORDER BY CAST(changed AS REAL) / total_stops DESC
                LIMIT 8
            """, (station_name, from_ts)).fetchall()
            totals = conn.execute("""
                SELECT
                    COUNT(*) AS total_stops,
                    SUM(CASE WHEN s.platform_normal != s.platform_current
                             AND s.platform_normal IS NOT NULL
                             AND s.platform_current IS NOT NULL THEN 1 ELSE 0 END) AS changed
                FROM trip_stops s
                JOIN trips t ON t.trip_id = s.trip_id
                WHERE s.standard_name = ?
                  AND COALESCE(s.sched_dep_ts, s.sched_arr_ts) >= ?
            """, (station_name, from_ts)).fetchone()
        total_stops = int(totals["total_stops"] or 0)
        total_changed = int(totals["changed"] or 0)
        change_rate = round(total_changed / total_stops * 100, 1) if total_stops else 0
        volatility_score = min(round(change_rate * 2), 100)
        return {
            "station":          station_name,
            "days":             days,
            "total_stops":      total_stops,
            "total_changed":    total_changed,
            "change_rate_pct":  change_rate,
            "volatility":       "hoog" if change_rate > 20 else "gemiddeld" if change_rate > 8 else "laag",
            "volatility_score": volatility_score,
            "volatility_label": (
                "Vaak spoorwijziging" if volatility_score >= 40
                else "Soms spoorwijziging" if volatility_score >= 16
                else "Zelden spoorwijziging"
            ),
            "by_platform": [{
                "platform":        r["platform_planned"],
                "total":           r["total"],
                "changed":         int(r["changed"] or 0),
                "change_rate_pct": round(int(r["changed"] or 0) / r["total"] * 100, 1) if r["total"] else 0,
            } for r in platforms],
            "volatile_trains": [{
                "vehicle_id":      r["vehicle_id"],
                "train_type":      r["train_type"],
                "total_stops":     r["total_stops"],
                "changed":         int(r["changed"] or 0),
                "change_rate_pct": round(int(r["changed"] or 0) / r["total_stops"] * 100, 1) if r["total_stops"] else 0,
            } for r in volatile_trains],
        }
