from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from threading import RLock
from typing import Any, Iterable

from ..live_map_stats import compute_live_map_stats
from .events import runtime_event_store
from .models import RuntimeLifecycle, RuntimeTrain, normalize_train_id, utc_now


@dataclass(frozen=True)
class RegistryMetrics:
    total_count: int
    active_count: int
    delayed_count: int
    stale_count: int
    cancelled_count: int
    min_freshness_s: int
    max_freshness_s: int
    avg_freshness_s: int
    latest_seen_at: str | None
    oldest_seen_at: str | None
    last_ingest_at: str | None
    last_cleanup_at: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_count": self.total_count,
            "active_count": self.active_count,
            "delayed_count": self.delayed_count,
            "stale_count": self.stale_count,
            "cancelled_count": self.cancelled_count,
            "min_freshness_s": self.min_freshness_s,
            "max_freshness_s": self.max_freshness_s,
            "avg_freshness_s": self.avg_freshness_s,
            "latest_seen_at": self.latest_seen_at,
            "oldest_seen_at": self.oldest_seen_at,
            "last_ingest_at": self.last_ingest_at,
            "last_cleanup_at": self.last_cleanup_at,
        }


class RealtimeTrainRegistry:
    def __init__(self, *, stale_after_seconds: int = 180) -> None:
        self.stale_after_seconds = stale_after_seconds
        self._lock = RLock()
        self._trains: dict[str, RuntimeTrain] = {}
        self._last_ingest_at: datetime | None = None
        self._last_cleanup_at: datetime | None = None

    def get(self, train_id: str) -> RuntimeTrain | None:
        """Return the mutable registry object; callers must not mutate it outside controlled tests/internal use."""
        normalized = normalize_train_id(train_id)
        with self._lock:
            return self._trains.get(normalized)

    def ingest_many(self, payloads: Iterable[dict[str, Any]], *, source: str) -> None:
        now = utc_now()
        with self._lock:
            for payload in payloads:
                if not isinstance(payload, dict):
                    continue
                train_id = normalize_train_id(
                    payload.get("id")
                    or payload.get("train_id")
                    or payload.get("vehicle_id")
                    or payload.get("trainNum")
                    or payload.get("shortname")
                    or ""
                )
                if not train_id:
                    continue
                existing = self._trains.get(train_id)
                if existing is None:
                    train = RuntimeTrain.from_payload(payload, source=source)
                    self._trains[train_id] = train
                    runtime_event_store.record(
                        "train_created",
                        train_id=train_id,
                        details={"source": source, "lifecycle": train.lifecycle.value},
                    )
                else:
                    before = existing.to_map_payload(now)
                    existing.merge(payload, source=source)
                    after = existing.to_map_payload(now)
                    if _eventful_change(before, after):
                        runtime_event_store.record(
                            "train_updated",
                            train_id=train_id,
                            details={
                                "source": source,
                                "delay_seconds": after.get("delay_seconds"),
                                "lifecycle": after.get("lifecycle"),
                            },
                        )
            self._last_ingest_at = now

    def cleanup_stale(self, now: datetime | None = None) -> None:
        current = now or utc_now()
        with self._lock:
            for train in self._trains.values():
                if train.lifecycle is RuntimeLifecycle.CANCELLED:
                    continue
                age = (current - train.last_seen).total_seconds()
                if age > self.stale_after_seconds:
                    was_stale = train.lifecycle is RuntimeLifecycle.STALE
                    train.mark_stale(current)
                    if not was_stale:
                        runtime_event_store.record(
                            "train_stale",
                            train_id=train.train_id,
                            details={"freshness_s": int(age)},
                        )
            self._last_cleanup_at = current

    def map_snapshot(
        self,
        *,
        limit: Any = 500,
        train_type: str | None = None,
        active_only: bool = True,
    ) -> dict[str, Any]:
        current = utc_now()
        requested_type = (train_type or "").upper().strip()
        normalized_limit = normalize_snapshot_limit(limit)
        with self._lock:
            trains = list(self._trains.values())
            stats_rows = []
            rows = []
            for train in trains:
                if requested_type and train.category != requested_type:
                    continue
                row = train.to_map_payload(current)
                stats_rows.append(row)
                if active_only and train.lifecycle not in {RuntimeLifecycle.ACTIVE, RuntimeLifecycle.DELAYED}:
                    continue
                if not _has_drawable_coordinates(row):
                    continue
                rows.append(row)
            rows.sort(key=lambda item: (item.get("type") or "", item.get("shortname") or "", item.get("id") or ""))
            bounded = rows[:normalized_limit]
            metrics = self._metrics_from_trains(trains)
            live_stats = compute_live_map_stats(
                stats_rows,
                source="runtime_registry",
                generated_at=current,
                ttl_seconds=self.stale_after_seconds,
                registry_metrics=metrics,
            )
        return {
            "timestamp": current.isoformat(),
            "count": len(bounded),
            "trains": bounded,
            "stats": {
                "source": "runtime_registry",
                "registry": metrics,
                **live_stats,
            },
        }

    def station_context(
        self,
        station: str,
        *,
        limit: Any = 50,
        active_only: bool = True,
    ) -> dict[str, Any]:
        current = utc_now()
        normalized_station = normalize_station_key(station)
        normalized_limit = normalize_snapshot_limit(limit)
        if not normalized_station:
            rows: list[dict[str, Any]] = []
            all_trains: list[RuntimeTrain] = []
        else:
            with self._lock:
                all_trains = list(self._trains.values())
                rows = []
                for train in all_trains:
                    if active_only and train.lifecycle not in {RuntimeLifecycle.ACTIVE, RuntimeLifecycle.DELAYED}:
                        continue
                    row = train.to_map_payload(current)
                    match = _station_match(row, normalized_station)
                    if not match:
                        continue
                    row["station_match"] = match
                    rows.append(row)

        match_order = {"next_stop": 0, "previous_stop": 1, "destination": 2, "origin": 3}
        rows.sort(
            key=lambda item: (
                match_order.get(str(item.get("station_match") or ""), 99),
                item.get("type") or "",
                item.get("shortname") or "",
                item.get("id") or "",
            )
        )
        bounded = rows[:normalized_limit]
        return {
            "timestamp": current.isoformat(),
            "station": station,
            "normalized_station": normalized_station,
            "count": len(bounded),
            "trains": bounded,
            "insights": _station_insights(rows),
            "stats": {
                "source": "runtime_registry",
                "registry": self._metrics_from_trains(all_trains),
            },
        }

    def train_context(
        self,
        train_id: str,
        *,
        event_store: Any | None = None,
        event_limit: Any = 20,
    ) -> dict[str, Any]:
        current = utc_now()
        normalized_train_id = normalize_train_id(train_id)
        with self._lock:
            train = self._trains.get(normalized_train_id)
            train_payload = train.to_map_payload(current) if train else None
            registry_metrics = self._metrics_from_trains(list(self._trains.values()))

        events = []
        if event_store is not None and hasattr(event_store, "list_events_for_train"):
            events = event_store.list_events_for_train(normalized_train_id, limit=event_limit)

        return {
            "timestamp": current.isoformat(),
            "requested_train_id": train_id,
            "normalized_train_id": normalized_train_id,
            "found": train_payload is not None,
            "train": train_payload,
            "lifecycle_events": events,
            "stats": {
                "source": "runtime_registry",
                "registry": registry_metrics,
            },
        }

    def metrics(self, now: datetime | None = None) -> dict[str, Any]:
        with self._lock:
            return self._metrics_from_trains(list(self._trains.values()), now=now)

    def reset(self) -> None:
        with self._lock:
            self._trains.clear()
            self._last_ingest_at = None
            self._last_cleanup_at = None

    def _metrics_from_trains(self, trains: list[RuntimeTrain], now: datetime | None = None) -> dict[str, Any]:
        current = now or utc_now()
        freshness_values = [max(0, int((current - item.last_seen).total_seconds())) for item in trains]
        active_trains = [item for item in trains if item.lifecycle in {RuntimeLifecycle.ACTIVE, RuntimeLifecycle.DELAYED}]
        active_freshness_values = [max(0, int((current - item.last_seen).total_seconds())) for item in active_trains]
        seen_values = [item.last_seen for item in trains]
        latest_seen = max(seen_values).isoformat() if seen_values else None
        oldest_seen = min(seen_values).isoformat() if seen_values else None
        metrics = RegistryMetrics(
            total_count=len(trains),
            active_count=sum(
                1 for item in trains if item.lifecycle in {RuntimeLifecycle.ACTIVE, RuntimeLifecycle.DELAYED}
            ),
            delayed_count=sum(1 for item in trains if item.lifecycle is RuntimeLifecycle.DELAYED),
            stale_count=sum(1 for item in trains if item.lifecycle is RuntimeLifecycle.STALE),
            cancelled_count=sum(1 for item in trains if item.lifecycle is RuntimeLifecycle.CANCELLED),
            min_freshness_s=min(freshness_values) if freshness_values else 0,
            max_freshness_s=max(freshness_values) if freshness_values else 0,
            avg_freshness_s=round(sum(freshness_values) / len(freshness_values)) if freshness_values else 0,
            latest_seen_at=latest_seen,
            oldest_seen_at=oldest_seen,
            last_ingest_at=self._last_ingest_at.isoformat() if self._last_ingest_at else None,
            last_cleanup_at=self._last_cleanup_at.isoformat() if self._last_cleanup_at else None,
        )
        result = metrics.to_dict()
        result["active_min_freshness_s"] = min(active_freshness_values) if active_freshness_values else 0
        result["active_max_freshness_s"] = max(active_freshness_values) if active_freshness_values else 0
        result["active_avg_freshness_s"] = round(sum(active_freshness_values) / len(active_freshness_values)) if active_freshness_values else 0
        return result


def normalize_snapshot_limit(limit: Any) -> int:
    if limit in (None, ""):
        return 500
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return 500
    if value == 0:
        return 500
    if value < 0:
        return 1
    return min(value, 1000)


def _has_drawable_coordinates(row: dict[str, Any]) -> bool:
    try:
        lat = float(row.get("lat"))
        lon = float(row.get("lon"))
    except Exception:
        return False
    return 49.0 <= lat <= 52.3 and 2.0 <= lon <= 6.8


def normalize_station_key(value: Any) -> str:
    return "".join(char for char in str(value or "").casefold() if char.isalnum())


runtime_registry = RealtimeTrainRegistry()


def _eventful_change(before: dict[str, Any], after: dict[str, Any]) -> bool:
    keys = ("lat", "lon", "delay_seconds", "lifecycle", "next_stop", "destination")
    return any(before.get(key) != after.get(key) for key in keys)


def _station_match(row: dict[str, Any], normalized_station: str) -> str | None:
    for field in ("next_stop", "previous_stop", "destination", "origin"):
        if normalize_station_key(row.get(field)) == normalized_station:
            return field
    return None


def _station_insights(rows: list[dict[str, Any]]) -> dict[str, Any]:
    match_counts = {"next_stop": 0, "previous_stop": 0, "destination": 0, "origin": 0}
    delay_buckets: dict[str, int] = {}
    active_rows = []
    delayed_rows = []
    stale_count = 0
    cancelled_count = 0
    for row in rows:
        match = row.get("station_match")
        if match in match_counts:
            match_counts[str(match)] += 1
        bucket = str(row.get("delay_bucket") or "on_time")
        delay_buckets[bucket] = delay_buckets.get(bucket, 0) + 1
        lifecycle = row.get("lifecycle")
        if row.get("active"):
            active_rows.append(row)
        if lifecycle == RuntimeLifecycle.DELAYED.value or int(row.get("delay_seconds") or 0) >= 300:
            delayed_rows.append(row)
        if lifecycle == RuntimeLifecycle.STALE.value:
            stale_count += 1
        if lifecycle == RuntimeLifecycle.CANCELLED.value:
            cancelled_count += 1

    delay_seconds = [int(row.get("delay_seconds") or 0) for row in rows]
    total_delay_seconds = sum(delay_seconds)
    active_count = len(active_rows)
    delayed_count = len(delayed_rows)
    return {
        "total_matched": len(rows),
        "active_count": active_count,
        "delayed_count": delayed_count,
        "stale_count": stale_count,
        "cancelled_count": cancelled_count,
        "delay_density": round(delayed_count / active_count, 3) if active_count else 0,
        "avg_delay_minutes": round((total_delay_seconds / len(delay_seconds)) / 60) if delay_seconds else 0,
        "max_delay_minutes": round((max(delay_seconds) / 60)) if delay_seconds else 0,
        "match_counts": match_counts,
        "delay_buckets": delay_buckets,
    }
