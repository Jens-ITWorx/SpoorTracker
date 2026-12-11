from __future__ import annotations

"""National operational departure board service.

This service intentionally separates the national board from the map feed.  The
map feed is position-oriented; this board is departure/event-oriented and uses
local TrainDB stop rows as its primary source, with map feed rows only as
context/fallback.  Keeping this distinction explicit prevents the frontend from
showing a map-derived train list as if it were a real departure board.
"""

from datetime import datetime, timezone
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from ...provenance import build_provenance, merge_provenance
from ...config import ts_to_bel_hhmm
from ...map_service import MapFeedService
from ...realtime_runtime.models import delay_bucket_from_seconds

BEL_TZ = ZoneInfo("Europe/Brussels")
BOARD_PAST_GRACE_S = 10 * 60
BOARD_FUTURE_WINDOW_S = 4 * 60 * 60


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value or default))
    except Exception:
        return default


def _clean_label(*values: Any, default: str = "") -> str:
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        if text.lower() in {"unknown", "onbekend", "null", "undefined", "-", "—"}:
            continue
        return text
    return default


def _same_station_label(left: Any, right: Any) -> bool:
    left_text = str(left or "").strip().casefold()
    right_text = str(right or "").strip().casefold()
    return bool(left_text and right_text and left_text == right_text)


def _vehicle_number(*values: Any) -> str:
    import re

    for value in values:
        text = str(value or "")
        match = re.search(r"(\d{3,6})", text)
        if match:
            return match.group(1)
    return ""


def _canonical_vehicle_id(*values: Any) -> str:
    number = _vehicle_number(*values)
    if number:
        return f"BE.NMBS.{number}"
    for value in values:
        text = str(value or "").strip()
        if text:
            return text if text.startswith("BE.NMBS.") else f"BE.NMBS.{text}"
    return ""


def _normalize_type(train_type: Any, shortname: Any = None, vehicle_id: Any = None) -> str:
    value = str(train_type or "").strip().upper()
    if value:
        return value
    probe = str(shortname or vehicle_id or "").upper()
    for prefix in ("EUROSTAR", "EUR", "THA", "THALYS", "ICE", "TGV", "EC", "INT", "IC", "S", "L", "P"):
        if probe.startswith(prefix) or f" {prefix}" in probe:
            return "INT" if prefix in {"EUROSTAR", "EUR", "THA", "THALYS", "ICE", "TGV", "EC", "INT"} else prefix
    return "IC"


def _delay_bucket(delay_s: int) -> str:
    return delay_bucket_from_seconds(delay_s)


def _departure_event_delay_seconds(row: dict[str, Any], map_item: dict | None) -> int:
    """Delay for a national-board departure row.

    The national board is a departure-event view.  A zero departure delay is a
    meaningful live value and must not be overwritten by an arrival delay or by
    broader map context from the same train.
    """
    if row.get("sched_dep_ts") is not None and row.get("departure_delay") is not None:
        return _to_int(row.get("departure_delay"))
    if row.get("arrival_delay") is not None:
        return _to_int(row.get("arrival_delay"))
    return _to_int((map_item or {}).get("delay") or (map_item or {}).get("delay_seconds"))


def _occupancy_from_context(map_item: dict | None, *, train_type: str, sched_dep_ts: int | None) -> tuple[str, str]:
    if map_item:
        value = str(map_item.get("occupancy") or "").strip().lower()
        if value and value not in {"unknown", "onbekend", "null", "undefined", "-", "—"}:
            return value, str(map_item.get("occupancy_source") or "live")
    # Conservative transparent estimate.  This mirrors map_service behaviour
    # without importing its private helper.
    try:
        hour = datetime.fromtimestamp(int(sched_dep_ts or datetime.now(timezone.utc).timestamp()), timezone.utc).astimezone(BEL_TZ).hour
    except Exception:
        hour = datetime.now(BEL_TZ).hour
    peak = 6 <= hour <= 9 or 16 <= hour <= 19
    if peak and train_type in {"IC", "S", "INT"}:
        return "high", "estimated"
    if peak:
        return "medium", "estimated"
    if 10 <= hour <= 15 or 20 <= hour <= 22:
        return ("medium" if train_type in {"IC", "INT"} else "low"), "estimated"
    return "low", "estimated"


class NationalBoardService:
    def __init__(self, db: Any, map_service_factory: Callable[[Any], Any] = MapFeedService):
        self.db = db
        self.map_service_factory = map_service_factory

    def build_board(
        self,
        *,
        limit: int = 150,
        sort_by: str = "delay_desc",
        train_type: Optional[str] = None,
        active_only: bool = True,
        include_map_context: bool = True,
    ) -> dict[str, Any]:
        limit = max(1, min(int(limit or 150), 1000))
        map_payload = self._map_context(limit=limit, train_type=train_type, active_only=active_only) if include_map_context else {}
        map_rows = list(map_payload.get("trains") or [])
        map_by_vehicle = {
            _canonical_vehicle_id(row.get("id"), row.get("shortname"), row.get("train_number")): row
            for row in map_rows
            if _canonical_vehicle_id(row.get("id"), row.get("shortname"), row.get("train_number"))
        }

        departure_rows = self._query_departures(limit=max(limit * 3, 300), train_type=train_type, active_only=active_only)
        board_rows = [self._present_departure(row, map_by_vehicle) for row in departure_rows]
        source = "traindb_departures+map_context" if board_rows else "mapfeed_fallback"
        notes = [
            "National board uses TrainDB stop departures as primary source and mapfeed only for live context/fallback."
        ]

        if not board_rows and map_rows:
            fallback_rows = self._fallback_board_window_rows(map_rows, limit)
            board_rows = [self._present_map_fallback(row) for row in fallback_rows]
            map_stats = dict(map_payload.get("stats") or {})
            source = str(map_stats.get("source") or "mapfeed_fallback")
            notes.append("No upcoming TrainDB departure rows were available; mapfeed rows were used as board fallback.")

        if train_type:
            filter_type = train_type.upper().strip()
            board_rows = [row for row in board_rows if str(row.get("type") or "").upper() == filter_type]
        board_rows = [
            row
            for row in board_rows
            if not _same_station_label(row.get("board_station") or row.get("station"), row.get("destination") or row.get("direction"))
        ]
        board_rows = self._sort(board_rows, sort_by)[:limit]

        meta, source_stats = self._meta(
            source=source,
            board_rows=board_rows,
            departure_count=len(departure_rows),
            map_payload=map_payload,
            map_count=len(map_rows),
            notes=notes,
        )
        top_delays = [
            {
                "id": row.get("id"),
                "shortname": row.get("shortname"),
                "delay_seconds": _to_int(row.get("delay")),
                "delay_minutes": round(_to_int(row.get("delay")) / 60),
                "origin": row.get("origin"),
                "destination": row.get("destination"),
                "board_station": row.get("board_station"),
                "departure_time": row.get("departure_time"),
            }
            for row in sorted(board_rows, key=lambda r: _to_int(r.get("delay")), reverse=True)[:8]
            if _to_int(row.get("delay")) > 0
        ]
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "meta": meta,
            "sort_by": sort_by,
            "filters": {"train_type": train_type, "active_only": active_only},
            "kpis": self._kpis(board_rows),
            "count": len(board_rows),
            "trains": board_rows,
            "boards": {"departures": board_rows},
            "departures": board_rows,
            "highlights": {"top_delays": top_delays},
            "source_stats": source_stats,
        }

    def _query_departures(self, *, limit: int, train_type: Optional[str], active_only: bool) -> list[dict[str, Any]]:
        now_ts = int(datetime.now(timezone.utc).timestamp())
        min_ts = now_ts - BOARD_PAST_GRACE_S
        max_ts = now_ts + BOARD_FUTURE_WINDOW_S
        params: list[Any] = [min_ts, max_ts]
        clauses = [
            "ts.sched_dep_ts BETWEEN ? AND ?",
            "EXISTS (SELECT 1 FROM trip_stops next_stop WHERE next_stop.trip_id = ts.trip_id AND next_stop.stop_seq > ts.stop_seq)",
            "NOT (ts.station_id IS NOT NULL AND t.dest_id IS NOT NULL AND ts.station_id = t.dest_id)",
        ]
        if active_only:
            clauses.append("COALESCE(ts.left_station, 0) = 0")
        if train_type:
            clauses.append("UPPER(COALESCE(t.train_type, '')) = ?")
            params.append(train_type.upper().strip())
        params.append(int(limit))
        query = f"""
            SELECT
                t.trip_id,
                t.vehicle_id,
                t.shortname,
                t.train_number,
                t.train_type,
                t.origin_id,
                t.dest_id,
                t.direction,
                t.first_seen,
                t.last_seen,
                t.poll_count,
                ts.stop_seq,
                ts.station_id,
                ts.standard_name AS board_station,
                ts.sched_arr_ts,
                ts.sched_dep_ts,
                ts.arrival_delay,
                ts.departure_delay,
                ts.platform_normal,
                ts.platform_current,
                ts.left_station,
                ts.arr_canceled,
                ts.dep_canceled,
                ts.occupancy,
                ts.occupancy_level,
                os.standard_name AS origin_name,
                ds.standard_name AS destination_name,
                COUNT(*) OVER () AS total_window_count
            FROM trip_stops ts
            JOIN trips t ON t.trip_id = ts.trip_id
            LEFT JOIN stations os ON os.station_id = t.origin_id
            LEFT JOIN stations ds ON ds.station_id = t.dest_id
            WHERE {' AND '.join(clauses)}
            ORDER BY ts.sched_dep_ts ASC, t.shortname ASC, ts.stop_seq ASC
            LIMIT ?
        """
        try:
            with self.db._conn() as conn:
                return [dict(row) for row in conn.execute(query, params).fetchall()]
        except Exception:
            return []

    def _map_context(self, *, limit: int, train_type: Optional[str], active_only: bool) -> dict[str, Any]:
        try:
            return self.map_service_factory(self.db).build_map_feed(
                limit=limit,
                train_type=train_type,
                active_only=active_only,
                include_route=False,
            )
        except Exception as exc:
            return {
                "count": 0,
                "trains": [],
                "stats": {
                    "source": "map_context_error",
                    "upstream_status": "degraded",
                    "data_status": "error",
                    "error": str(exc),
                },
            }

    def _present_departure(self, row: dict[str, Any], map_by_vehicle: dict[str, dict]) -> dict[str, Any]:
        vehicle_id = _canonical_vehicle_id(row.get("vehicle_id"), row.get("shortname"), row.get("train_number"))
        map_item = map_by_vehicle.get(vehicle_id) or {}
        train_type = _normalize_type(row.get("train_type"), row.get("shortname"), row.get("vehicle_id"))
        sched_dep_ts = row.get("sched_dep_ts") or row.get("sched_arr_ts")
        delay_s = _departure_event_delay_seconds(row, map_item)
        platform = _clean_label(row.get("platform_current"), row.get("platform_normal"), map_item.get("platform"), default="")
        origin = _clean_label(row.get("origin_name"), map_item.get("origin"), default="Vertrek onbekend")
        destination = _clean_label(row.get("destination_name"), row.get("direction"), map_item.get("destination"), map_item.get("direction"), default="Bestemming onbekend")
        board_station = _clean_label(row.get("board_station"), map_item.get("board_station"), map_item.get("station"), default="Station onbekend")
        occupancy, occupancy_source = _occupancy_from_context(map_item, train_type=train_type, sched_dep_ts=_to_int(sched_dep_ts))
        cancelled = bool(row.get("dep_canceled") or row.get("arr_canceled") or map_item.get("canceled") or map_item.get("cancelled"))
        status = "cancelled" if cancelled else "delayed" if delay_s > 60 else "on_time"
        return {
            "id": vehicle_id,
            "vehicle_id": vehicle_id,
            "trip_id": row.get("trip_id"),
            "shortname": _clean_label(row.get("shortname"), map_item.get("shortname"), vehicle_id),
            "train_number": _clean_label(row.get("train_number"), map_item.get("train_number"), _vehicle_number(row.get("shortname"), vehicle_id)),
            "type": train_type,
            "origin": origin,
            "from": origin,
            "destination": destination,
            "to": destination,
            "direction": destination,
            "board_station": board_station,
            "station": board_station,
            "departure_station": board_station,
            "platform": platform,
            "platform_current": row.get("platform_current"),
            "platform_normal": row.get("platform_normal"),
            "sched_dep_ts": sched_dep_ts,
            "sched_arr_ts": row.get("sched_arr_ts"),
            "time": ts_to_bel_hhmm(sched_dep_ts),
            "departure_time": ts_to_bel_hhmm(sched_dep_ts),
            "delay": delay_s,
            "delay_seconds": delay_s,
            "delay_minutes": round(delay_s / 60),
            "delay_bucket": _delay_bucket(delay_s),
            "status": status,
            "canceled": cancelled,
            "cancelled": cancelled,
            "occupancy": occupancy,
            "occupancy_source": occupancy_source,
            "left_station": bool(row.get("left_station")),
            "last_seen": row.get("last_seen") or map_item.get("last_seen"),
            "first_seen": row.get("first_seen"),
            "lat": map_item.get("lat"),
            "lon": map_item.get("lon"),
            "position_source": map_item.get("position_source"),
            "source": "traindb_departure",
            "board_source": "traindb_stop_departure",
            "map_context_available": bool(map_item),
            "raw": {"trip_id": row.get("trip_id"), "stop_seq": row.get("stop_seq"), "station_id": row.get("station_id")},
        }

    def _present_map_fallback(self, row: dict[str, Any]) -> dict[str, Any]:
        train_type = _normalize_type(row.get("type"), row.get("shortname"), row.get("id"))
        delay_s = _to_int(row.get("delay") or row.get("delay_seconds"))
        station = _clean_label(row.get("board_station"), row.get("station"), row.get("origin"), row.get("previous_stop"), default="Station onbekend")
        destination = _clean_label(row.get("destination"), row.get("direction"), row.get("next_stop"), default="Bestemming onbekend")
        return {
            **row,
            "id": _canonical_vehicle_id(row.get("id"), row.get("shortname"), row.get("train_number")),
            "type": train_type,
            "origin": _clean_label(row.get("origin"), default=station),
            "from": _clean_label(row.get("origin"), default=station),
            "destination": destination,
            "to": destination,
            "direction": destination,
            "board_station": station,
            "station": station,
            "departure_station": station,
            "delay": delay_s,
            "delay_seconds": delay_s,
            "delay_minutes": round(delay_s / 60),
            "delay_bucket": row.get("delay_bucket") or _delay_bucket(delay_s),
            "time": row.get("time") or ts_to_bel_hhmm(row.get("sched_dep_ts")),
            "departure_time": row.get("departure_time") or ts_to_bel_hhmm(row.get("sched_dep_ts")),
            "source": row.get("source") or "mapfeed_fallback",
            "board_source": "mapfeed_fallback",
        }

    def _fallback_board_window_rows(self, rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
        now_ts = int(datetime.now(timezone.utc).timestamp())
        min_ts = now_ts - BOARD_PAST_GRACE_S
        max_ts = now_ts + BOARD_FUTURE_WINDOW_S
        filtered: list[dict[str, Any]] = []
        for row in rows:
            sched_dep_ts = _to_int(row.get("sched_dep_ts"))
            if not (min_ts <= sched_dep_ts <= max_ts):
                continue
            station = _clean_label(row.get("board_station"), row.get("station"), row.get("origin"), row.get("previous_stop"))
            destination = _clean_label(row.get("destination"), row.get("direction"), row.get("next_stop"))
            if _same_station_label(station, destination):
                continue
            filtered.append(row)
            if len(filtered) >= limit:
                break
        return filtered

    def _sort(self, rows: list[dict[str, Any]], sort_by: str) -> list[dict[str, Any]]:
        if sort_by == "delay_desc":
            return sorted(rows, key=lambda r: (_to_int(r.get("delay")), r.get("departure_time") or "", r.get("shortname") or ""), reverse=True)
        if sort_by == "delay_asc":
            return sorted(rows, key=lambda r: (_to_int(r.get("delay")), r.get("departure_time") or "", r.get("shortname") or ""))
        if sort_by == "type":
            return sorted(rows, key=lambda r: (str(r.get("type") or "ZZZ"), _to_int(r.get("sched_dep_ts")), str(r.get("shortname") or "")))
        if sort_by == "destination":
            return sorted(rows, key=lambda r: (str(r.get("destination") or "ZZZ"), _to_int(r.get("sched_dep_ts")), str(r.get("shortname") or "")))
        return sorted(rows, key=lambda r: (_to_int(r.get("sched_dep_ts"), 9_999_999_999), str(r.get("shortname") or "")))

    def _kpis(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        delayed = sum(1 for row in rows if _to_int(row.get("delay")) > 60)
        severe = sum(1 for row in rows if row.get("delay_bucket") == "severe_delay")
        cancelled = sum(1 for row in rows if row.get("canceled") or row.get("cancelled"))
        on_time = max(0, len(rows) - delayed - cancelled)
        direct_board = sum(1 for row in rows if row.get("board_source") == "traindb_stop_departure")
        return {
            "active_trains": len(rows),
            "departures": len(rows),
            "board_rows": len(rows),
            "direct_board_rows": direct_board,
            "map_context_rows": sum(1 for row in rows if row.get("map_context_available")),
            "moving": sum(1 for row in rows if row.get("status") == "moving"),
            "at_station": sum(1 for row in rows if row.get("status") == "at_station"),
            "delayed": delayed,
            "on_time": on_time,
            "canceled": cancelled,
            "cancelled": cancelled,
            "severe_delay": severe,
        }

    def _meta(self, *, source: str, board_rows: list[dict[str, Any]], departure_count: int, map_payload: dict, map_count: int, notes: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
        map_stats = dict(map_payload.get("stats") or {})
        last_updated = max((str(row.get("last_seen") or "") for row in board_rows), default="") or map_payload.get("last_updated") or map_stats.get("last_updated")
        fallback_rows = sum(1 for row in board_rows if row.get("board_source") == "mapfeed_fallback")
        stale = bool(map_stats.get("stale")) and (not board_rows or fallback_rows == len(board_rows))
        data_status = str(map_stats.get("data_status") or "stale") if stale else ("live" if board_rows else str(map_stats.get("data_status") or "empty"))
        upstream_status = str(map_stats.get("upstream_status") or "ok")
        quality = "complete" if board_rows and departure_count >= len(board_rows) else "partial" if board_rows else "empty"
        source_coverage = {
            "traindb_departures": departure_count,
            "returned_board_rows": len(board_rows),
            "map_context": map_count,
            "map_context_matched": sum(1 for row in board_rows if row.get("map_context_available")),
            "fallback_rows": fallback_rows,
        }
        provenance = build_provenance(
            source=source,
            stale=stale,
            last_updated=last_updated,
            upstream_status=upstream_status,
            data_status=data_status,
            count=len(board_rows),
            quality=quality,
            contract="national_board",
            notes=notes,
        )
        meta = merge_provenance(
            {
                "source": source,
                "stale": stale,
                "upstream_status": upstream_status,
                "data_status": data_status,
                "last_updated": last_updated,
                "empty": len(board_rows) == 0,
                "contract": "national_board",
                "service": "national_board_service",
                "board_semantics": "departure_event_board",
                "primary_source": "traindb_departures",
                "secondary_source": "map_context",
                "source_coverage": source_coverage,
            },
            provenance,
        )
        source_stats = {
            **map_stats,
            "board_service": "national_board_service",
            "board_primary_source": "traindb_departures",
            "source_coverage": source_coverage,
        }
        return meta, source_stats
