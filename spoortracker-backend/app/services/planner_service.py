"""Planner service orchestrator.

This module preserves the original public interface while delegating the actual
implementation to smaller focused planner service submodules.
"""
from __future__ import annotations

from .planner.planner_core import get_route_prediction_payload
from .planner.planner_connections import get_connections_payload
from .planner.planner_guide import get_planner_guide_payload
from .planner.planner_insights import get_route_insights, _build_smart_alerts

__all__ = [
    "get_route_prediction_payload",
    "get_connections_payload",
    "get_planner_guide_payload",
    "get_route_insights",
    "_build_smart_alerts",
]
