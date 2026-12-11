from __future__ import annotations

from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any

from ..config import DATA_DIR
from .maintenance import run_snapshot_maintenance
from .persistence import RuntimeSnapshotRepository


class RuntimeSnapshotStore:
    """Bounded in-memory history for generated realtime snapshots."""

    def __init__(self, *, max_items: int = 120, repository: Any | None = None) -> None:
        self.max_items = max(1, int(max_items or 120))
        self.repository = repository
        self._repository_instance: Any | None = None
        self._records: deque[dict[str, Any]] = deque(maxlen=self.max_items)
        self._lock = RLock()
        self._last_persist_error: str | None = None

    def record(self, snapshot: dict[str, Any], *, source: str) -> dict[str, Any]:
        generated_at = snapshot.get("generated_at") if isinstance(snapshot, dict) else None
        count = snapshot.get("count") if isinstance(snapshot, dict) else None
        if count is None and isinstance(snapshot, dict):
            features = snapshot.get("features")
            count = len(features) if isinstance(features, list) else 0
        record = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "generated_at": generated_at,
            "source": source,
            "count": _safe_count(count),
            "snapshot": deepcopy(snapshot),
        }
        with self._lock:
            self._records.append(record)
        repository = self._repository(ensure=True)
        if repository is not None:
            try:
                repository.save(snapshot, source=source, recorded_at=record["recorded_at"])
                self._last_persist_error = None
            except Exception as exc:
                self._last_persist_error = str(exc)
        return deepcopy(record)

    def latest(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._records:
                return None
            return deepcopy(self._records[-1])

    def list_records(self, *, limit: int | None = None) -> list[dict[str, Any]]:
        with self._lock:
            records = list(self._records)
        if limit is not None:
            try:
                limit_value = max(0, int(limit))
            except (TypeError, ValueError):
                limit_value = len(records)
            records = records[-limit_value:] if limit_value else []
        return deepcopy(records)

    def list_persisted(self, *, limit: int = 50) -> list[dict[str, Any]]:
        repository = self._repository(ensure=True)
        if repository is None or not hasattr(repository, "list"):
            return []
        try:
            return repository.list(limit=limit)
        except Exception as exc:
            self._last_persist_error = str(exc)
            return []

    def list_persisted_index(self, *, limit: int = 50) -> list[dict[str, Any]]:
        repository = self._repository(ensure=True)
        if repository is None:
            return []
        try:
            if hasattr(repository, "list_index"):
                return repository.list_index(limit=limit)
            if hasattr(repository, "list"):
                return [
                    {key: value for key, value in record.items() if key != "snapshot"}
                    for record in repository.list(limit=limit)
                ]
        except Exception as exc:
            self._last_persist_error = str(exc)
            return []
        return []

    def latest_persisted(self) -> dict[str, Any] | None:
        repository = self._repository(ensure=True)
        if repository is None or not hasattr(repository, "latest"):
            return None
        try:
            return repository.latest()
        except Exception as exc:
            self._last_persist_error = str(exc)
            return None

    def get_persisted(self, snapshot_id: int) -> dict[str, Any] | None:
        repository = self._repository(ensure=True)
        if repository is None or not hasattr(repository, "get"):
            return None
        try:
            return repository.get(snapshot_id)
        except Exception as exc:
            self._last_persist_error = str(exc)
            return None

    def run_maintenance(self, *, max_age_days: int = 7, max_records: int = 5000) -> dict[str, Any]:
        repository = self._repository(ensure=True)
        return run_snapshot_maintenance(
            repository,
            max_age_days=max_age_days,
            max_records=max_records,
        )

    def summary(self) -> dict[str, Any]:
        with self._lock:
            count = len(self._records)
            latest = self._records[-1] if self._records else None
        return {
            "count": count,
            "max_items": self.max_items,
            "latest_generated_at": latest.get("generated_at") if latest else None,
            "latest_recorded_at": latest.get("recorded_at") if latest else None,
            "latest_count": latest.get("count") if latest else 0,
            "persisted": self._repository_summary(),
            "last_persist_error": self._last_persist_error,
        }

    def reset(self) -> None:
        with self._lock:
            self._records.clear()
            self._last_persist_error = None

    def _repository_summary(self) -> dict[str, Any] | None:
        repository = self._repository(ensure=False)
        if repository is None or not hasattr(repository, "summary"):
            return None
        try:
            return repository.summary()
        except Exception as exc:
            self._last_persist_error = str(exc)
            return None

    def _repository(self, *, ensure: bool) -> Any | None:
        if self.repository is None:
            return None
        if hasattr(self.repository, "save"):
            return self.repository
        if not callable(self.repository):
            return self.repository
        if self._repository_instance is not None:
            return self._repository_instance
        if not ensure:
            return None
        self._repository_instance = self.repository()
        return self._repository_instance


def default_snapshot_repository() -> RuntimeSnapshotRepository:
    return RuntimeSnapshotRepository(Path(DATA_DIR) / "runtime_snapshots.db")


runtime_snapshot_store = RuntimeSnapshotStore(repository=default_snapshot_repository)


def _safe_count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0
