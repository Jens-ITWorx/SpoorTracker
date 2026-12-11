"""Gedeelde httpx-clients per doel, gebonden aan de event loop.

Een nieuwe ``httpx.AsyncClient`` per aanroep betaalt telkens een TCP- en
TLS-handshake en laat de connectiepool ongebruikt. Deze registry houdt per
naam één client per event loop bij; ``aclose_all`` sluit ze bij shutdown.
Tests die met ``asyncio.run`` of per-test loops werken krijgen vanzelf een
nieuwe client, omdat een client aan zijn loop gebonden is.
"""
from __future__ import annotations

import asyncio
import logging
import weakref
from typing import Any

import httpx

log = logging.getLogger("spoortrack.http_clients")

_clients: dict[str, tuple[weakref.ref[asyncio.AbstractEventLoop], Any]] = {}


def shared_client(name: str, **client_kwargs: Any) -> httpx.AsyncClient:
    """Geef de gedeelde client ``name`` voor de lopende loop (maak hem zo nodig)."""
    loop = asyncio.get_running_loop()
    entry = _clients.get(name)
    if entry is not None:
        loop_ref, client = entry
        if loop_ref() is loop and not getattr(client, "is_closed", False):
            return client
    client = httpx.AsyncClient(**client_kwargs)
    _clients[name] = (weakref.ref(loop), client)
    return client


async def aclose_all() -> None:
    """Sluit alle gedeelde clients; wordt vanuit de app-lifespan aangeroepen."""
    entries = list(_clients.values())
    _clients.clear()
    for _loop_ref, client in entries:
        aclose = getattr(client, "aclose", None)
        if aclose is None or getattr(client, "is_closed", False):
            continue
        try:
            await aclose()
        except Exception as exc:  # noqa: BLE001 - shutdown mag nooit falen
            log.debug("Sluiten van gedeelde httpx-client faalde: %s", exc)
