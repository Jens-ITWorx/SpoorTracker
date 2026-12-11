from __future__ import annotations

from datetime import datetime
from typing import Optional

from ...config import now_bel
from ...deps import traindb
from ...repositories import planner_queries
from .._shared import (
    TTLCache,
    build_distribution,
    build_route_prediction_payload,
    empty_prediction,
    prediction_cache_key,
    score_reliability,
    weekday_label,
)

_api_cache = TTLCache()
_weekday_label = weekday_label


def _normalize_date(raw_date: Optional[str]) -> Optional[str]:
    if not raw_date:
        return None
    raw_date = raw_date.strip()
    if len(raw_date) == 8 and raw_date.isdigit():
        return f"{raw_date[4:]}-{raw_date[2:4]}-{raw_date[:2]}"
    if len(raw_date) == 10 and len(raw_date) > 4 and raw_date[4] == "-":
        return raw_date
    if len(raw_date) == 6 and raw_date.isdigit():
        y = int(raw_date[4:]) + 2000
        return f"{y:04d}-{raw_date[2:4]}-{raw_date[:2]}"
    return None



def _prediction_cache_key(from_station: str, to_station: str, when_dt: datetime) -> str:
    return prediction_cache_key(from_station, to_station, when_dt)



def _get_route_prediction(from_station: str, to_station: str, when_dt: Optional[datetime] = None) -> dict:
    when_dt = when_dt or now_bel()
    cache_key = _prediction_cache_key(from_station, to_station, when_dt)
    cached = _api_cache.get(cache_key)
    if cached is not None:
        return cached

    if not traindb:
        return empty_prediction(from_station, to_station, "DB niet beschikbaar.")

    rows = planner_queries.get_route_prediction_rows(from_station, to_station)
    if not rows:
        result = empty_prediction(from_station, to_station, "Nog onvoldoende historiek voor deze route.")
        _api_cache.set(cache_key, result, ttl_s=300)
        return result

    result = build_route_prediction_payload(from_station, to_station, rows, when_dt)
    _api_cache.set(cache_key, result, ttl_s=600)
    return result



def get_route_prediction_payload(from_station: str, to_station: str, dt: Optional[str] = None) -> dict:
    when_dt = None
    if dt:
        try:
            when_dt = datetime.fromisoformat(dt)
        except Exception:
            when_dt = None
    return _get_route_prediction(from_station, to_station, when_dt)
