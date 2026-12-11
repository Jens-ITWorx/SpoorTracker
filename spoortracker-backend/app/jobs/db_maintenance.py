from __future__ import annotations

import asyncio
import logging

log = logging.getLogger("spoortrack")

# Daily check; traindb.maintenance() throttles the heavy VACUUM/ANALYZE work
# to once per week via kv_store, so this loop is cheap on most ticks.
_CHECK_INTERVAL_S = 24 * 3600
_STARTUP_DELAY_S = 15 * 60


async def _db_maintenance_loop(traindb, *, startup_delay_s: int, interval_s: int) -> None:
    await asyncio.sleep(startup_delay_s)
    while True:
        try:
            result = await asyncio.to_thread(traindb.maintenance)
            retention = result.get("retention") or {}
            pruned = retention.get("trips") or retention.get("trip_stops") or any((retention.get("logs") or {}).values())
            if not result.get("vacuum_skipped") or pruned or result.get("retention_error"):
                log.info("DB-onderhoud uitgevoerd: %s", result)
        except Exception as exc:
            log.warning("DB-onderhoud mislukt: %s", exc)
        try:
            snapshot_result = await asyncio.to_thread(_snapshot_maintenance)
            if snapshot_result.get("deleted_old") or snapshot_result.get("deleted_over_limit") or snapshot_result.get("errors"):
                log.info("Snapshot-onderhoud: %s", {k: v for k, v in snapshot_result.items() if k != "summary"})
        except Exception as exc:
            log.warning("Snapshot-onderhoud mislukt: %s", exc)
        await asyncio.sleep(interval_s)


def _snapshot_maintenance() -> dict:
    """Runtime-snapshots ouder dan SNAPSHOT_RETENTION_DAYS opruimen (+ VACUUM)."""
    from ..config import SNAPSHOT_RETENTION_DAYS
    from ..realtime_runtime import runtime_snapshot_store

    return runtime_snapshot_store.run_maintenance(
        max_age_days=SNAPSHOT_RETENTION_DAYS,
        max_records=20_000,
    )


def start_db_maintenance(traindb, *, startup_delay_s: int = _STARTUP_DELAY_S, interval_s: int = _CHECK_INTERVAL_S):
    """Start periodiek databaseonderhoud als lifespan-managed taak.

    Zonder deze taak draait VACUUM/ANALYZE alleen wanneer een beheerder de
    admin-endpoint aanroept; op een lang draaiende server verouderen de
    query-planner-statistieken en blijft verwijderde ruimte bezet.
    """
    return asyncio.create_task(
        _db_maintenance_loop(traindb, startup_delay_s=startup_delay_s, interval_s=interval_s)
    )
