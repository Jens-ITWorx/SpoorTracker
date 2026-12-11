"""Unified trips repository package."""
from __future__ import annotations

from .trips_aggregations import TripsAggregationsDB
from .trips_read import TripsReadDB
from .trips_write import TripsWriteDB


class TripQueriesDB(TripsReadDB, TripsWriteDB, TripsAggregationsDB):
    """Composed trip query mixin for TrainDB backwards compatibility."""


def require_traindb():
    from ...deps import traindb
    if not traindb:
        raise RuntimeError("traindb niet beschikbaar")
    return traindb


def _store():
    from ...deps import store
    return store


def count_trips_full(**filters):
    return require_traindb().count_trips_full(**filters)


def query_trips(**filters):
    return require_traindb().query_trips(**filters)


def summary_full_filtered(**filters):
    return require_traindb().summary_full_filtered(**filters)


def traindb_stats():
    return require_traindb().stats()


def canonical_trip_origin(trip_id: str):
    return require_traindb().canonical_trip_origin(trip_id)


def canonical_trip_destination(trip_id: str):
    return require_traindb().canonical_trip_destination(trip_id)


def canonical_origin_dest_bulk(trip_ids: list[str]):
    return require_traindb().canonical_origin_dest_bulk(trip_ids)


def get_trip_stops(trip_id: str):
    return require_traindb().get_trip_stops(trip_id)


def get_monthly_routes(from_date: str, to_date: str):
    return require_traindb().get_monthly_routes(from_date, to_date)


def summary_agg(from_date: str, to_date: str):
    return require_traindb().summary_agg(from_date, to_date)


def get_trips(limit: int = 100, from_date: str | None = None, to_date: str | None = None):
    return _store().get_trips(limit=limit, from_date=from_date, to_date=to_date)


def get_trip(trip_id: str):
    return _store().get_trip(trip_id)


def save_trip(trip: dict):
    return _store().save_trip(trip)


def delete_trip(trip_id: str):
    return _store().delete_trip(trip_id)


def find_by_signature(signature: str):
    return _store().find_by_signature(signature)
