from __future__ import annotations

from typing import Optional

from .stations import stations_aggregations, stations_read


class StationQueriesDB:
    """Mixin: station board/intelligence/summary queries."""

    def summary_full_filtered(self,
                              from_date=None, to_date=None,
                              station_id=None, station_name=None, station_name_exact: bool = False,
                              vehicle_id=None, train_type=None,
                              delayed_only=False, include_recovered=False,
                              origin=None, destination=None,
                              time_from=None, time_to=None,
                              weekday=None,
                              min_delay_s=None, max_delay_s=None,
                              recovered_only: bool = False,
                              has_composition: bool | None = None,
                              min_stop_count: int | None = None,
                              canceled_only: bool = False,
                              include_train_search: bool = False) -> dict:
        return stations_aggregations.summary_full_filtered(
            self,
            from_date=from_date,
            to_date=to_date,
            station_id=station_id,
            station_name=station_name,
            station_name_exact=station_name_exact,
            vehicle_id=vehicle_id,
            train_type=train_type,
            delayed_only=delayed_only,
            include_recovered=include_recovered,
            origin=origin,
            destination=destination,
            time_from=time_from,
            time_to=time_to,
            weekday=weekday,
            min_delay_s=min_delay_s,
            max_delay_s=max_delay_s,
            recovered_only=recovered_only,
            has_composition=has_composition,
            min_stop_count=min_stop_count,
            canceled_only=canceled_only,
            include_train_search=include_train_search,
        )

    def get_station_board_events(self, station_name: str, trip_date: str,
                                   now_ts: int | None = None, limit: int = 120,
                                   station_id: str | None = None) -> list[dict]:
        return stations_read.get_station_board_events(
            self,
            station_name,
            trip_date,
            now_ts=now_ts,
            limit=limit,
            station_id=station_id,
        )

    def get_station_intelligence(self, station_name: str, days: int = 60) -> dict:
        return stations_aggregations.get_station_intelligence(self, station_name, days=days)


def get_station_board_events(traindb, station: str, today_str: str, now_ts: int, limit: int = 220):
    if not traindb:
        return []
    return traindb.get_station_board_events(station, today_str, now_ts=now_ts, limit=limit)


def query_trips(traindb, station_name: Optional[str] = None, limit: int = 5000):
    if not traindb:
        return []
    return traindb.query_trips(station_name=station_name, limit=limit)


def summary_full_filtered(traindb, station_name: str, *, exact: bool = False):
    if not traindb:
        return {}
    return traindb.summary_full_filtered(station_name=station_name, station_name_exact=exact)


def get_platform_changes(traindb, station_name: str, limit: int = 20, *, station_id: str | None = None):
    if not traindb:
        return []
    if station_id:
        return traindb.get_platform_changes(station_id=station_id, limit=limit)
    return traindb.get_platform_changes(station_name=station_name, limit=limit)


def get_occupancy(traindb, station_name: str, limit: int = 20):
    if not traindb:
        return []
    return traindb.get_occupancy(station_name=station_name, limit=limit)


def get_station_intelligence(traindb, station: str, days: Optional[int] = None):
    if not traindb:
        return {}
    if days is None:
        return traindb.get_station_intelligence(station)
    return traindb.get_station_intelligence(station, days=days)


def get_platform_intelligence(traindb, station: str, days: int):
    if not traindb:
        return {}
    return traindb.get_platform_intelligence(station, days=days)


def get_service_alerts(traindb, limit: int = 20):
    if not traindb:
        return []
    return traindb.get_service_alerts(limit=limit)


def last_poll_trips(traindb):
    if not traindb:
        return []
    return traindb.last_poll_trips()


def get_trending_routes(traindb, station: str, since: str, limit: int = 10) -> list[dict]:
    return stations_read.get_trending_routes(traindb, station, since, limit=limit)


def get_train_insight_rows(traindb, like_values: list[str], history_limit: int = 180) -> list[dict]:
    return stations_read.get_train_insight_rows(traindb, like_values, history_limit=history_limit)


def get_route_prediction_rows(traindb, origin: str, destination: str, limit: int = 500):
    return stations_read.get_route_prediction_rows(traindb, origin, destination, limit=limit)
