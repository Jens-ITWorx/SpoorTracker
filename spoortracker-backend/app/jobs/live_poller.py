from __future__ import annotations

from ..poller import create_poller_task, stop_poller_task


def start_live_poller(
    fetch_liveboard,
    fetch_vehicle,
    fetch_vehicle_raw,
    fetch_disturbances,
    fetch_stations_list,
    fetch_composition,
    traindb,
    interval: int,
):
    """Start de hoofdtreinpoller als lifespan-managed taak."""
    return create_poller_task(
        fetch_liveboard,
        fetch_vehicle,
        fetch_vehicle_raw,
        fetch_disturbances,
        fetch_stations_list,
        fetch_composition,
        traindb,
        interval=interval,
    )


async def stop_live_poller(task) -> None:
    await stop_poller_task(task)
