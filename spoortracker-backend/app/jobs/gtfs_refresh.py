from __future__ import annotations

import asyncio
import logging

from ..config import DATA_DIR
from ..gtfs import GTFSFeed

log = logging.getLogger("spoortrack")


async def _gtfs_refresh_loop(*, initial_delay_seconds: int, interval_seconds: int) -> None:
    await asyncio.sleep(initial_delay_seconds)
    while True:
        try:
            gtfs = GTFSFeed(data_dir=DATA_DIR)
            if gtfs.needs_refresh():
                log.info("GTFS refresh starten...")
                result = gtfs.download_and_import()
                log.info("GTFS klaar: %s", result)
        except Exception as exc:
            log.warning("GTFS refresh fout: %s", exc)
        await asyncio.sleep(interval_seconds)


def start_gtfs_refresh(*, initial_delay_seconds: int = 90, interval_seconds: int = 7 * 24 * 3600):
    """Start wekelijkse GTFS-refresh als lifespan-managed taak."""
    return asyncio.create_task(
        _gtfs_refresh_loop(
            initial_delay_seconds=initial_delay_seconds,
            interval_seconds=interval_seconds,
        )
    )
