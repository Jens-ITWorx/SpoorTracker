from __future__ import annotations

from ..realtime import realtime_manager


async def start_realtime_manager() -> None:
    """Start de realtime manager tijdens FastAPI lifespan startup."""
    await realtime_manager.start()
