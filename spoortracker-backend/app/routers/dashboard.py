from __future__ import annotations

import json
import logging
import threading
from datetime import timedelta, datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from ..cache.cache import cache as _api_cache
from ..config import now_bel
from ..deps import traindb
from ..map_service import MapFeedService
from ..services.board import NationalBoardService
from ..repositories import stats_queries
from ..services.stats.delay_policy import stop_cancelled_sql, stop_delay_sql, trip_destination_delay_expr, trip_peak_delay_expr, trip_last_cancelled_subquery

log = logging.getLogger("spoortrack")
router = APIRouter()

# Single-flight guard for national board builds. A board build takes ~1s of
# DB + map work; without this, a burst of dashboard clients each rebuilds the
# same payload and the sync endpoint queue collapses under its own weight.
_national_board_lock = threading.Lock()
_NATIONAL_BOARD_TTL_S = 5


def _bucket_kpis(items: list[dict]) -> dict:
    # Compatibility helper retained for older direct imports/tests.  The active
    # national board endpoint now uses NationalBoardService for departure-event
    # semantics instead of deriving board rows directly from the map feed.
    delayed = sum(1 for t in items if int(t.get("delay") or 0) > 0)
    severe = sum(1 for t in items if (t.get("delay_bucket") or "") == "severe_delay")
    moving = sum(1 for t in items if t.get("status") == "moving")
    at_station = sum(1 for t in items if t.get("status") == "at_station")
    on_time = sum(1 for t in items if (t.get("delay_bucket") or "") == "on_time")
    return {
        "active_trains": len(items),
        "moving": moving,
        "at_station": at_station,
        "delayed": delayed,
        "on_time": on_time,
        "severe_delay": severe,
    }


@router.get("/api/board/national")
def get_national_board(
    limit: int = Query(150, ge=1, le=1000),
    sort_by: str = Query("delay_desc"),
    train_type: Optional[str] = Query(None),
    active_only: bool = Query(True),
):
    """Nationaal vertrekbord met eigen departure-event service.

    De kaartfeed blijft beschikbaar als live context/fallback, maar is niet meer
    de primaire bordlogica.  Dit endpoint presenteert een tijdgericht bord: welke
    trein vertrekt/passiert wanneer, van welk station en met welke status.
    """
    # Direct unit tests may call this function without FastAPI resolving Query
    # defaults.  Normalize those marker objects so the service only receives
    # plain primitives.
    normalized_sort = sort_by if isinstance(sort_by, str) else "delay_desc"
    normalized_type = train_type if isinstance(train_type, str) and train_type.strip() else None
    normalized_active = active_only if isinstance(active_only, bool) else True
    normalized_limit = int(limit) if isinstance(limit, int) else 150

    cache_key = f"national_board:{normalized_limit}:{normalized_sort}:{normalized_type}:{normalized_active}"
    cached = _api_cache.get(cache_key)
    if cached is not None:
        return cached
    with _national_board_lock:
        cached = _api_cache.get(cache_key)
        if cached is not None:
            return cached
        result = NationalBoardService(traindb, map_service_factory=MapFeedService).build_board(
            limit=normalized_limit,
            sort_by=normalized_sort,
            train_type=normalized_type,
            active_only=normalized_active,
        )
        _api_cache.set(cache_key, result, ttl=_NATIONAL_BOARD_TTL_S)
        return result


@router.get("/api/reports/dashboard")
def get_reports_dashboard(
    days: int = Query(30, ge=1, le=365),
    top_n: int = Query(10, ge=3, le=50),
):
    """Frontend-klare rapportpayload in één call."""
    if not traindb:
        raise HTTPException(503, "traindb niet beschikbaar")

    cached = traindb.get_dashboard_cached(max_age_s=300)
    if cached and cached.get("days") == days and cached.get("top_n") == top_n:
        cached["cache"] = {"hit": True, "max_age_s": 300}
        return cached

    since = (now_bel() - timedelta(days=days)).strftime("%Y-%m-%d")
    current_month = now_bel().strftime("%Y-%m")
    # Network overview/trend must be trip-level.  daily_aggregates is per
    # station-call and would double-count one train that stops in multiple
    # stations, so it is only used below for station-specific rankings.
    network_rows = stats_queries.get_network_stats_rows(since)
    overview_row = network_rows.get("total_row")
    daily_trend = [dict(r) for r in (network_rows.get("daily") or [])]
    station_count_from_aggregates = 0

    with traindb._conn() as conn:
        station_count_from_aggregates = int((conn.execute(
            "SELECT COUNT(DISTINCT station_id) FROM daily_aggregates WHERE agg_date >= ?",
            (since,),
        ).fetchone()[0]) or 0)

        top_stations = [dict(r) for r in conn.execute(
            """
            SELECT station_name,
                   SUM(total_trips) AS total_trips,
                   SUM(delayed_trips) AS delayed_trips,
                   CASE WHEN SUM(on_time_trips + delayed_trips) > 0
                        THEN ROUND(SUM(avg_delay_s * (on_time_trips + delayed_trips)) / SUM(on_time_trips + delayed_trips) / 60.0, 1)
                        ELSE 0 END AS avg_delay_min,
                   CASE WHEN SUM(on_time_trips + delayed_trips) > 0
                        THEN ROUND(100.0 * SUM(on_time_trips) / SUM(on_time_trips + delayed_trips), 1)
                        ELSE 0 END AS pct_on_time,
                   SUM(platform_changes) AS platform_changes
            FROM daily_aggregates
            WHERE agg_date >= ? AND station_name IS NOT NULL
            GROUP BY station_name
            HAVING SUM(total_trips) >= 3
            ORDER BY delayed_trips DESC, avg_delay_min DESC
            LIMIT ?
            """,
            (since, top_n),
        ).fetchall()]

        route_rows = [dict(r) for r in conn.execute(
            """
            SELECT origin_name,
                   dest_name,
                   trips AS trip_count,
                   ROUND(avg_delay_s / 60.0, 1) AS avg_delay_min,
                   CASE WHEN (on_time + delayed) > 0 THEN ROUND(100.0 * on_time / (on_time + delayed), 1) ELSE 0 END AS pct_on_time,
                   train_type
            FROM route_stats
            WHERE route_month = ?
            ORDER BY trips DESC, avg_delay_s DESC
            LIMIT ?
            """,
            (current_month, top_n),
        ).fetchall()]

        if not route_rows:
            dest_delay_expr = trip_destination_delay_expr("t", "s")
            peak_delay_expr = trip_peak_delay_expr("t", "s")
            last_cancelled_expr = trip_last_cancelled_subquery("t", "s")
            route_rows = [dict(r) for r in conn.execute(
                f"""
                SELECT COALESCE(os.standard_name,'?') AS origin_name,
                       COALESCE(ds.standard_name, t.direction, '?') AS dest_name,
                       COUNT(*) AS trip_count,
                       ROUND(AVG(CASE WHEN COALESCE({last_cancelled_expr},0)=0 THEN COALESCE({dest_delay_expr},0) END) / 60.0, 1) AS avg_delay_min,
                       CASE WHEN SUM(CASE WHEN COALESCE({last_cancelled_expr},0)=0 THEN 1 ELSE 0 END) > 0
                            THEN ROUND(100.0 * SUM(CASE WHEN COALESCE({last_cancelled_expr},0)=0 AND COALESCE({dest_delay_expr},0) <= 0 THEN 1 ELSE 0 END) / SUM(CASE WHEN COALESCE({last_cancelled_expr},0)=0 THEN 1 ELSE 0 END), 1)
                            ELSE 0 END AS pct_on_time,
                       COALESCE(t.train_type, 'IC') AS train_type
                FROM trips t
                LEFT JOIN stations os ON os.station_id = t.origin_id
                LEFT JOIN stations ds ON ds.station_id = t.dest_id
                LEFT JOIN trip_stops ls ON ls.trip_id = t.trip_id
                    AND ls.stop_seq = (SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id = t.trip_id)
                WHERE t.trip_date >= ?
                GROUP BY origin_name, dest_name, train_type
                ORDER BY trip_count DESC, avg_delay_min DESC
                LIMIT ?
                """,
                (since, top_n),
            ).fetchall()]

        stop_delay = stop_delay_sql("ts")
        stop_cancelled = stop_cancelled_sql("ts")
        heatmap = [dict(r) for r in conn.execute(
            f"""
            SELECT ts.standard_name AS station_name,
                   CAST(strftime('%H', datetime(COALESCE(ts.sched_dep_ts, ts.sched_arr_ts), 'unixepoch', 'localtime')) AS INTEGER) AS hour,
                   COUNT(*) AS events,
                   SUM(CASE WHEN {stop_cancelled}=0 THEN 1 ELSE 0 END) AS operational_events,
                   SUM(CASE WHEN {stop_cancelled}!=0 THEN 1 ELSE 0 END) AS cancelled_events,
                   ROUND(AVG(CASE WHEN {stop_cancelled}=0 THEN {stop_delay} END) / 60.0, 1) AS avg_delay_min
            FROM trip_stops ts
            JOIN trips t ON t.trip_id = ts.trip_id
            WHERE t.trip_date >= ?
              AND COALESCE(ts.sched_dep_ts, ts.sched_arr_ts) IS NOT NULL
              AND ts.standard_name IS NOT NULL
            GROUP BY ts.standard_name, hour
            ORDER BY events DESC, avg_delay_min DESC
            LIMIT 48
            """,
            (since,),
        ).fetchall()]

        occupancy = [dict(r) for r in conn.execute(
            """
            SELECT station_name,
                   COUNT(CASE WHEN occupancy='low' THEN 1 END) AS low,
                   COUNT(CASE WHEN occupancy='medium' THEN 1 END) AS medium,
                   COUNT(CASE WHEN occupancy='high' THEN 1 END) AS high,
                   COUNT(*) AS total
            FROM occupancy_log
            WHERE trip_date >= ?
              AND occupancy != 'unknown'
            GROUP BY station_name
            ORDER BY total DESC
            LIMIT ?
            """,
            (since, top_n),
        ).fetchall()]

        platform_changes = [dict(r) for r in conn.execute(
            """
            SELECT station_name,
                   COUNT(*) AS changes,
                   COUNT(DISTINCT trip_date) AS impacted_days,
                   MAX(trip_date) AS latest_date
            FROM platform_changes
            WHERE trip_date >= ?
            GROUP BY station_name
            ORDER BY changes DESC
            LIMIT ?
            """,
            (since, top_n),
        ).fetchall()]

        alerts = [dict(r) for r in conn.execute(
            """
            SELECT header AS title,
                   body AS description,
                   alert_type AS severity,
                   first_seen,
                   last_seen
            FROM service_alerts
            WHERE substr(COALESCE(last_seen, first_seen, alert_date), 1, 10) >= ?
            ORDER BY COALESCE(last_seen, first_seen, alert_date) DESC
            LIMIT ?
            """,
            (since, top_n),
        ).fetchall()]

    total_trips = int((overview_row["total"] if overview_row else 0) or 0)
    on_time_trips = int((overview_row["on_time"] if overview_row else 0) or 0)
    delayed_trips = int((overview_row["delayed"] if overview_row else 0) or 0)
    operational_trips = on_time_trips + delayed_trips
    pct_on_time = round((on_time_trips / operational_trips) * 100, 1) if operational_trips else 0.0

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "days": days,
        "top_n": top_n,
        "overview": {
            "total_trips": total_trips,
            "on_time_trips": on_time_trips,
            "delayed_trips": delayed_trips,
            "pct_on_time": pct_on_time,
            "avg_delay_min": float((overview_row["avg_delay_min"] if overview_row else 0) or 0),
            "max_delay_min": float((overview_row["max_delay_min"] if overview_row else 0) or 0),
            "days_covered": len(daily_trend),
            "station_count": station_count_from_aggregates,
            "active_incidents": len(alerts),
        },
        "trend": daily_trend,
        "top_routes": route_rows,
        "top_stations": top_stations,
        "heatmap": heatmap,
        "occupancy": occupancy,
        "platform_changes": platform_changes,
        "incidents": alerts,
        "cache": {"hit": False, "max_age_s": 300},
    }
    try:
        traindb.set_dashboard_cache(payload)
    except Exception as e:
        log.debug(f"dashboard cache write fout: {e}")
    return payload
