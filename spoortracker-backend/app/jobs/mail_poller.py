from __future__ import annotations

from ..mailpoller import create_mailpoller_task, stop_mailpoller_task


def start_mail_poller(*, interval: int):
    """Start de mail poller als lifespan-managed taak."""
    return create_mailpoller_task(interval=interval)


async def stop_mail_poller(task) -> None:
    await stop_mailpoller_task(task)
