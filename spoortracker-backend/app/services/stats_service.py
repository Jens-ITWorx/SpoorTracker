"""Business logic for stats endpoints extracted from the router."""
from __future__ import annotations

from .stats.stats_dashboard import get_personal_dashboard
from .stats.stats_metrics import (
    get_composition_stats_overview,
    get_network_delay_heatmap,
    get_analytics,
    get_couplings,
    get_daily_aggregates,
    get_daily_stats,
    get_network_stats,
    get_occupancy_stats,
    get_platform_changes,
    get_report_data_quality_audit,
    get_reliability,
    get_route_insights,
    get_route_stats,
    get_service_alerts,
    get_typed_report,
    rebuild_daily_aggregates,
    trigger_compute_stats,
)
from .stats.stats_reports import get_report

__all__ = [
    "get_network_stats",
    "get_network_delay_heatmap",
    "get_composition_stats_overview",
    "get_daily_aggregates",
    "rebuild_daily_aggregates",
    "get_reliability",
    "get_route_insights",
    "get_personal_dashboard",
    "get_daily_stats",
    "get_route_stats",
    "get_platform_changes",
    "get_report_data_quality_audit",
    "get_service_alerts",
    "get_occupancy_stats",
    "get_analytics",
    "trigger_compute_stats",
    "get_couplings",
    "get_typed_report",
    "get_report",
]
