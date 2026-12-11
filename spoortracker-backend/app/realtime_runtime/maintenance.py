from __future__ import annotations

from typing import Any


def run_snapshot_maintenance(
    repository: Any,
    *,
    max_age_days: int = 7,
    max_records: int = 5000,
) -> dict[str, Any]:
    errors: list[str] = []
    deleted_old = 0
    deleted_over_limit = 0
    summary: dict[str, Any] = {}

    cleanup = getattr(repository, "cleanup_older_than", None)
    if callable(cleanup):
        try:
            deleted_old = int(cleanup(days=max_age_days) or 0)
        except Exception as exc:
            errors.append(f"cleanup_older_than failed: {exc}")

    prune = getattr(repository, "prune_to_limit", None)
    if callable(prune):
        try:
            deleted_over_limit = int(prune(max_records=max_records) or 0)
        except Exception as exc:
            errors.append(f"prune_to_limit failed: {exc}")

    # Ruimte teruggeven na verwijderen. Bewust geen extra veld in het resultaat:
    # de vorm is het contract van POST /api/realtime/snapshots/maintenance.
    vacuum = getattr(repository, "vacuum", None)
    if callable(vacuum) and (deleted_old or deleted_over_limit):
        try:
            vacuum()
        except Exception as exc:
            errors.append(f"vacuum failed: {exc}")

    summarize = getattr(repository, "summary", None)
    if callable(summarize):
        try:
            summary_result = summarize()
            if isinstance(summary_result, dict):
                summary = summary_result
        except Exception as exc:
            errors.append(f"summary failed: {exc}")

    return {
        "deleted_old": deleted_old,
        "deleted_over_limit": deleted_over_limit,
        "summary": summary,
        "errors": errors,
    }
