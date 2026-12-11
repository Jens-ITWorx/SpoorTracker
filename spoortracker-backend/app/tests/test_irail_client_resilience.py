"""iRail-client: request-coalescing, begrensde Retry-After, retry op transportfouten (audit P7)."""
from __future__ import annotations

import asyncio
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.integrations import irail_client


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    irail_client._JSON_CACHE.clear()
    irail_client._INFLIGHT.clear()
    sleeps: list[float] = []
    real_sleep = asyncio.sleep

    async def fake_sleep(seconds):
        # Backoff-wachttijden registreren; sleep(0) blijft een echte yield.
        if seconds:
            sleeps.append(seconds)
        await real_sleep(0)

    monkeypatch.setattr(irail_client._asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(irail_client, "_IRAIL_SEMAPHORE", asyncio.Semaphore(4), raising=True)
    yield sleeps
    irail_client._JSON_CACHE.clear()
    irail_client._INFLIGHT.clear()


class _Client:
    """Minimale httpx.AsyncClient-vervanger met een script van antwoorden."""

    def __init__(self, script, gate: asyncio.Event | None = None):
        self.script = list(script)
        self.calls = 0
        self.gate = gate

    async def get(self, url, params=None, timeout=None):
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        status, headers, body = item
        return httpx.Response(status, headers=headers, json=body, request=httpx.Request("GET", url))


def test_concurrent_cache_misses_share_one_upstream_call():
    async def scenario():
        gate = asyncio.Event()
        client = _Client([(200, {}, {"station": [{"id": 1}]})], gate=gate)
        calls = [irail_client._json_get_cached(client, "https://x/stations", {"a": 1}) for _ in range(5)]
        pending = asyncio.gather(*calls)
        for _ in range(3):  # laat alle aanvragers de inflight-taak vinden
            await asyncio.sleep(0)
        gate.set()
        results = await pending
        return client.calls, results

    calls, results = asyncio.run(scenario())
    assert calls == 1
    assert all(r == {"station": [{"id": 1}]} for r in results)
    results[0]["station"].append("mutatie")
    assert results[1] == {"station": [{"id": 1}]}  # ieder krijgt een eigen kopie
    assert irail_client._INFLIGHT == {}


def test_cancelled_waiter_does_not_abort_shared_fetch():
    async def scenario():
        gate = asyncio.Event()
        client = _Client([(200, {}, {"ok": True})], gate=gate)
        first = asyncio.ensure_future(irail_client._json_get_cached(client, "https://x/v", {}))
        second = asyncio.ensure_future(irail_client._json_get_cached(client, "https://x/v", {}))
        for _ in range(3):
            await asyncio.sleep(0)
        first.cancel()
        gate.set()
        result = await second
        return client.calls, result, first.cancelled()

    calls, result, cancelled = asyncio.run(scenario())
    assert (calls, result, cancelled) == (1, {"ok": True}, True)


def test_transport_errors_are_retried(_clean_state):
    client = _Client([httpx.ConnectError("reset"), (200, {}, {"ok": 1})])
    r = asyncio.run(irail_client._irail_get(client, "https://x/liveboard", {}, max_retries=2))
    assert r.json() == {"ok": 1}
    assert client.calls == 2
    assert _clean_state == [2.0]


def test_retry_after_is_capped_and_accepts_http_dates(_clean_state):
    client = _Client([(429, {"Retry-After": "120"}, {}), (200, {}, {"ok": 1})])
    asyncio.run(irail_client._irail_get(client, "https://x/vehicle", {}, max_retries=2))
    assert _clean_state == [irail_client.RETRY_AFTER_CAP_S]

    soon = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=3), usegmt=True)
    assert 0 <= irail_client._retry_after_seconds(soon, 2.0) <= 3.5
    assert irail_client._retry_after_seconds("garbage", 2.0) == 2.0


def test_last_attempt_429_fails_fast_and_falls_back_to_stale_cache(_clean_state):
    key = irail_client._cache_key("https://x/trains", {})
    irail_client._put_cached_json(key, {"train": ["oud"]}, ttl_seconds=0, stale_seconds=600)
    client = _Client([(429, {"Retry-After": "30"}, {})])
    data = asyncio.run(irail_client._json_get_cached(client, "https://x/trains", {}, max_retries=1))
    assert data == {"train": ["oud"]}
    assert _clean_state == []  # geen nutteloze wachttijd op de laatste poging
