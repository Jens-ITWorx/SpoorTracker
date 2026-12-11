from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.realtime_runtime.maintenance import run_snapshot_maintenance
from fastapi.testclient import TestClient
from app.main import app


class FakeSnapshotRepository:
    def __init__(
        self,
        *,
        deleted_old: int = 0,
        deleted_over_limit: int = 0,
        summary: dict | None = None,
        fail_cleanup: Exception | None = None,
        fail_prune: Exception | None = None,
        fail_summary: Exception | None = None,
    ) -> None:
        self.deleted_old = deleted_old
        self.deleted_over_limit = deleted_over_limit
        self.summary_value = summary or {"count": 0}
        self.fail_cleanup = fail_cleanup
        self.fail_prune = fail_prune
        self.fail_summary = fail_summary
        self.calls: list[tuple[str, dict]] = []

    def cleanup_older_than(self, *, days: int) -> int:
        self.calls.append(("cleanup_older_than", {"days": days}))
        if self.fail_cleanup:
            raise self.fail_cleanup
        return self.deleted_old

    def prune_to_limit(self, *, max_records: int) -> int:
        self.calls.append(("prune_to_limit", {"max_records": max_records}))
        if self.fail_prune:
            raise self.fail_prune
        return self.deleted_over_limit

    def summary(self) -> dict:
        self.calls.append(("summary", {}))
        if self.fail_summary:
            raise self.fail_summary
        return self.summary_value


class CleanupOnlyRepository:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def cleanup_older_than(self, *, days: int) -> int:
        self.calls.append(("cleanup_older_than", {"days": days}))
        return 4


def test_run_snapshot_maintenance_calls_cleanup_prune_and_summary_with_defaults():
    repository = FakeSnapshotRepository(
        deleted_old=3,
        deleted_over_limit=2,
        summary={"count": 5, "latest_recorded_at": "2026-05-15T00:00:00+00:00"},
    )

    result = run_snapshot_maintenance(repository)

    assert repository.calls == [
        ("cleanup_older_than", {"days": 7}),
        ("prune_to_limit", {"max_records": 5000}),
        ("summary", {}),
    ]
    assert result == {
        "deleted_old": 3,
        "deleted_over_limit": 2,
        "summary": {"count": 5, "latest_recorded_at": "2026-05-15T00:00:00+00:00"},
        "errors": [],
    }


def test_run_snapshot_maintenance_uses_custom_bounds():
    repository = FakeSnapshotRepository(deleted_old=1, deleted_over_limit=0)

    result = run_snapshot_maintenance(repository, max_age_days=2, max_records=50)

    assert repository.calls[:2] == [
        ("cleanup_older_than", {"days": 2}),
        ("prune_to_limit", {"max_records": 50}),
    ]
    assert result["deleted_old"] == 1
    assert result["deleted_over_limit"] == 0
    assert result["errors"] == []


def test_run_snapshot_maintenance_skips_missing_optional_repository_methods():
    repository = CleanupOnlyRepository()

    result = run_snapshot_maintenance(repository)

    assert repository.calls == [("cleanup_older_than", {"days": 7})]
    assert result == {
        "deleted_old": 4,
        "deleted_over_limit": 0,
        "summary": {},
        "errors": [],
    }


def test_run_snapshot_maintenance_collects_repository_failures_without_raising():
    repository = FakeSnapshotRepository(
        fail_cleanup=RuntimeError("cleanup failed"),
        fail_prune=ValueError("prune failed"),
        fail_summary=LookupError("summary failed"),
    )

    result = run_snapshot_maintenance(repository)

    assert result["deleted_old"] == 0
    assert result["deleted_over_limit"] == 0
    assert result["summary"] == {}
    assert result["errors"] == [
        "cleanup_older_than failed: cleanup failed",
        "prune_to_limit failed: prune failed",
        "summary failed: summary failed",
    ]


def test_realtime_maintenance_requires_admin(admin_api_client):
    with TestClient(app) as anonymous:
        assert anonymous.post("/api/realtime/snapshots/maintenance").status_code == 401
        assert anonymous.post("/api/realtime/cleanup-stale").status_code == 401
    assert admin_api_client.post("/api/realtime/snapshots/maintenance?max_age_days=0").status_code == 422


if __name__ == "__main__":
    for name, value in list(globals().items()):
        if name.startswith("test_") and callable(value):
            value()
