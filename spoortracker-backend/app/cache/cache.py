"""De enige in-memory TTL-cache van de backend.

Thread-safe (stats- en planner-endpoints draaien in de threadpool) en begrensd:
cachekeys bevatten stationparen, uren en voertuigen, dus zonder plafond groeit
de store zolang het proces leeft. Verlopen entries worden hoogstens eens per
minuut opgeruimd; boven ``max_entries`` gaan de eerst verlopende eruit.
"""
from __future__ import annotations

import threading
import time
from typing import Any

DEFAULT_MAX_ENTRIES = 4096


class TTLCache:
    _PRUNE_INTERVAL_S = 60.0

    def __init__(self, *, default_ttl_s: float = 300, max_entries: int = DEFAULT_MAX_ENTRIES):
        self._store: dict[str, tuple[float, Any]] = {}  # key -> (expires_at, value)
        self._lock = threading.Lock()
        self._last_prune = 0.0
        self._default_ttl_s = default_ttl_s
        self._max_entries = max(1, int(max_entries))

    def get(self, key: str):
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            if entry[0] <= time.time():
                del self._store[key]
                return None
            return entry[1]

    def set(self, key: str, value, ttl_s: float | None = None, ttl: float | None = None) -> None:
        # Historische aanroepen gebruiken zowel ttl_s=... als ttl=...
        effective = ttl_s if ttl_s is not None else ttl if ttl is not None else self._default_ttl_s
        now = time.time()
        with self._lock:
            self._store[key] = (now + effective, value)
            self._prune_locked(now)

    def _prune_locked(self, now: float) -> None:
        over_cap = len(self._store) > self._max_entries
        if not over_cap and now - self._last_prune < self._PRUNE_INTERVAL_S:
            return
        self._last_prune = now
        for key, (expires, _) in list(self._store.items()):
            if expires <= now:
                del self._store[key]
        excess = len(self._store) - self._max_entries
        if excess > 0:
            for key, _ in sorted(self._store.items(), key=lambda item: item[1][0])[:excess]:
                del self._store[key]

    def invalidate(self, prefix: str | None = None) -> None:
        with self._lock:
            if not prefix:
                self._store.clear()
                return
            for key in [k for k in self._store if k.startswith(prefix)]:
                del self._store[key]

    def clear(self) -> None:
        self.invalidate()

    def stats(self) -> dict:
        with self._lock:
            now = time.time()
            live = sum(1 for expires, _ in self._store.values() if expires > now)
            return {"total_keys": len(self._store), "live_keys": live, "max_entries": self._max_entries}


cache = TTLCache(default_ttl_s=5)
