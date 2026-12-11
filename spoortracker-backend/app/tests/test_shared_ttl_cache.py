"""Eén begrensde TTL-cache voor de hele backend (audit P6)."""
from __future__ import annotations

import time

from app.cache import TTLCache, cache
from app.services import _shared, admin_service
from app.services.planner import planner_core
from app.services.stations import station_core
from app.services.stats import stats_core
from app.services import train_service


def test_all_service_caches_use_the_shared_bounded_implementation():
    for instance in (
        cache, admin_service.api_cache, planner_core._api_cache, station_core._api_cache,
        stats_core._api_cache, train_service._api_cache,
    ):
        assert isinstance(instance, TTLCache)
    assert _shared.TTLCache is TTLCache
    assert station_core._TTLCache is TTLCache


def test_route_style_keys_cannot_grow_without_bound():
    # Vroeger: services/_shared.TTLCache ruimde nooit op; elke stationpaar+uur-
    # key bleef voor altijd in het geheugen.
    c = TTLCache(max_entries=50)
    for i in range(500):
        c.set(f"route_pred:a{i}:b:{i % 7}:{i % 24}", {"i": i}, ttl_s=3600)
    assert len(c._store) <= 50
    assert c.get("route_pred:a499:b:2:19") == {"i": 499}  # nieuwste blijft


def test_expired_entries_are_pruned_on_set(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    c = TTLCache()
    c.set("old", 1, ttl_s=10)
    now[0] += 120
    c.set("new", 2, ttl_s=10)
    assert "old" not in c._store
    assert c.get("new") == 2


def test_ttl_call_styles_defaults_invalidate_and_stats():
    c = TTLCache(default_ttl_s=60)
    c.set("a:1", 1, ttl_s=60)
    c.set("a:2", 2, ttl=60)
    c.set("b:1", 3)
    assert (c.get("a:1"), c.get("a:2"), c.get("b:1")) == (1, 2, 3)
    assert c.stats() == {"total_keys": 3, "live_keys": 3, "max_entries": c._max_entries}
    c.invalidate("a:")
    assert (c.get("a:1"), c.get("b:1")) == (None, 3)
    c.invalidate("")
    assert c.get("b:1") is None
    assert cache._default_ttl_s == 5  # dashboard-cache behoudt zijn korte standaard
