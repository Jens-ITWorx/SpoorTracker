from __future__ import annotations

from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
from threading import RLock
from typing import Any

from .models import normalize_train_id


class RuntimeEventStore:
    """Bounded in-memory lifecycle event log for realtime trains."""

    def __init__(self, *, max_items: int = 500) -> None:
        self.max_items = max(1, int(max_items or 500))
        self._events: deque[dict[str, Any]] = deque(maxlen=self.max_items)
        self._lock = RLock()

    def record(self, event_type: str, *, train_id: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
        event = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "event_type": str(event_type or "runtime_event"),
            "train_id": train_id,
            "details": deepcopy(details or {}),
        }
        with self._lock:
            self._events.append(event)
        return deepcopy(event)

    def list_events(self, *, limit: int | None = None) -> list[dict[str, Any]]:
        with self._lock:
            events = list(self._events)
        if limit is not None:
            try:
                limit_value = max(0, int(limit))
            except (TypeError, ValueError):
                limit_value = len(events)
            events = events[-limit_value:] if limit_value else []
        return deepcopy(events)

    def list_events_for_train(self, train_id: str, *, limit: int | None = None) -> list[dict[str, Any]]:
        normalized = normalize_train_id(train_id)
        with self._lock:
            events = [event for event in self._events if event.get("train_id") == normalized]
        if limit is not None:
            try:
                limit_value = max(0, int(limit))
            except (TypeError, ValueError):
                limit_value = len(events)
            events = events[-limit_value:] if limit_value else []
        return deepcopy(events)

    def summary(self) -> dict[str, Any]:
        with self._lock:
            count = len(self._events)
            latest = self._events[-1] if self._events else None
        return {
            "count": count,
            "max_items": self.max_items,
            "latest_event_type": latest.get("event_type") if latest else None,
            "latest_recorded_at": latest.get("recorded_at") if latest else None,
        }

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


runtime_event_store = RuntimeEventStore()
