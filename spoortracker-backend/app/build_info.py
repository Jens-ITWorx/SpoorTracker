"""Single source of truth for SpoorTracker build identity."""
from __future__ import annotations

import os

DEFAULT_VERSION = "4.0.0"


def _clean_env(name: str, fallback: str, *, max_length: int = 64) -> str:
    value = str(os.getenv(name, "") or "").strip()
    return (value or fallback)[:max_length]


VERSION = _clean_env("SPOORTRACK_VERSION", DEFAULT_VERSION)
REVISION = _clean_env("SPOORTRACK_REVISION", "unknown")
IRAIL_USER_AGENT = f"SpoorTrack/{VERSION} (local; contact@spoortrack.local)"


def build_identity() -> dict[str, str]:
    """Return the immutable process build identity exposed by health endpoints."""
    return {"version": VERSION, "revision": REVISION}
