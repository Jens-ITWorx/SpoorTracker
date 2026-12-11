from __future__ import annotations

import asyncio
import logging

from ..auth import cleanup_sessions

log = logging.getLogger("spoortrack")


async def _session_cleanup_loop(*, interval_seconds: int) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        removed = cleanup_sessions()
        if removed:
            log.info("Sessie-cleanup: %s verlopen sessies verwijderd", removed)


def start_session_cleanup(*, interval_seconds: int = 6 * 3600):
    """Start periodieke cleanup van verlopen sessies als lifespan-managed taak."""
    return asyncio.create_task(_session_cleanup_loop(interval_seconds=interval_seconds))
