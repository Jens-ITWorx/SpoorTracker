"""Backwards-compatible shim for the unified trips repository mixin."""
from __future__ import annotations

from .trips import TripQueriesDB

__all__ = ["TripQueriesDB"]
