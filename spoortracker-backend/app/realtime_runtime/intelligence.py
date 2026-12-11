from __future__ import annotations

from typing import Any

from .models import build_delay_info


DELAY_BUCKETS = ("on_time", "minor_delay", "major_delay", "severe_delay")


def build_network_intelligence(snapshot: dict[str, Any], status: dict[str, Any] | None = None) -> dict[str, Any]:
    trains = _extract_trains(snapshot)
    total_count = len(trains)
    delay_buckets = {bucket: 0 for bucket in DELAY_BUCKETS}
    active_count = 0
    delayed_count = 0
    stale_count = 0
    cancelled_count = 0
    total_delay_seconds = 0
    max_delay_seconds = 0
    delayed_trains: list[dict[str, Any]] = []

    for train in trains:
        delay = build_delay_info(train)
        delay_buckets[delay.bucket] = delay_buckets.get(delay.bucket, 0) + 1
        total_delay_seconds += delay.seconds
        max_delay_seconds = max(max_delay_seconds, delay.seconds)

        lifecycle = str(train.get("lifecycle") or train.get("status") or "").strip().lower()
        is_cancelled = _is_cancelled(train, lifecycle)
        is_stale = lifecycle == "stale" or str(train.get("freshness") or "").strip().lower() == "stale"

        if is_cancelled:
            cancelled_count += 1
        elif is_stale:
            stale_count += 1
        else:
            active_count += 1

        if delay.seconds > 60:
            delayed_count += 1
            delayed_trains.append(_top_delay_entry(train, delay.seconds, delay.minutes))

    result = {
        "total_count": total_count,
        "active_count": active_count,
        "delayed_count": delayed_count,
        "stale_count": stale_count,
        "cancelled_count": cancelled_count,
        "delay_density": _round_ratio(delayed_count, total_count),
        "avg_delay_minutes": _round_minutes(total_delay_seconds / total_count if total_count else 0),
        "max_delay_minutes": round(max_delay_seconds / 60) if max_delay_seconds else 0,
        "delay_buckets": delay_buckets,
        "top_delay_trains": sorted(
            delayed_trains,
            key=lambda train: train["delay_seconds"],
            reverse=True,
        )[:10],
    }

    if isinstance(status, dict) and "registry" in status:
        result["registry"] = status["registry"]

    return result


def _extract_trains(snapshot: Any) -> list[dict[str, Any]]:
    if not isinstance(snapshot, dict):
        return []

    trains = snapshot.get("trains")
    if isinstance(trains, list):
        return [train for train in trains if isinstance(train, dict)]

    features = snapshot.get("features")
    if not isinstance(features, list):
        return []

    normalized: list[dict[str, Any]] = []
    for feature in features:
        if not isinstance(feature, dict):
            continue
        properties = feature.get("properties")
        if isinstance(properties, dict):
            normalized.append(properties)
    return normalized


def _is_cancelled(train: dict[str, Any], lifecycle: str) -> bool:
    if lifecycle in {"cancelled", "canceled"}:
        return True
    active = train.get("active")
    if active in (False, "0", 0, "false", "False"):
        return True
    cancelled = train.get("cancelled", train.get("canceled"))
    return cancelled in (True, "1", 1, "true", "True")


def _top_delay_entry(train: dict[str, Any], delay_seconds: int, delay_minutes: int) -> dict[str, Any]:
    destination = train.get("destination") or train.get("direction") or train.get("to") or ""
    next_stop = train.get("next_stop") or train.get("next_station") or ""
    return {
        "id": str(train.get("id") or train.get("train_id") or train.get("vehicle_id") or train.get("trainNum") or ""),
        "shortname": str(train.get("shortname") or train.get("train_no") or train.get("trainNum") or ""),
        "type": str(train.get("type") or train.get("category") or train.get("train_type") or ""),
        "delay_seconds": delay_seconds,
        "delay_minutes": delay_minutes,
        "destination": str(destination),
        "next_stop": str(next_stop),
    }


def _round_ratio(numerator: int, denominator: int) -> float | int:
    if denominator <= 0:
        return 0
    return round(numerator / denominator, 3)


def _round_minutes(seconds: float) -> float | int:
    if seconds <= 0:
        return 0
    minutes = round(seconds / 60, 1)
    return int(minutes) if minutes.is_integer() else minutes
