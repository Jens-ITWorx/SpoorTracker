from __future__ import annotations

from ._shared import passthrough

"""Response shaping helpers for stats endpoints.

Most service methods already return API-compatible payloads; these presenter
functions keep the router thin and make the response boundary explicit.
"""



def present_network_stats(data: dict) -> dict: return passthrough(data)

def present_daily_aggregates(data: dict) -> dict: return passthrough(data)

def present_rebuild_daily_aggregates(data: dict) -> dict: return passthrough(data)

def present_reliability(data: dict) -> dict: return passthrough(data)

def present_route_insights(data: dict) -> dict: return passthrough(data)

def present_dashboard(data: dict) -> dict: return passthrough(data)

def present_daily_stats(data: dict) -> dict: return passthrough(data)

def present_route_stats(data: dict) -> dict: return passthrough(data)

def present_platform_changes(data: dict) -> dict: return passthrough(data)

def present_service_alerts(data: dict) -> dict: return passthrough(data)

def present_occupancy(data: dict) -> dict: return passthrough(data)

def present_analytics(data: dict) -> dict: return passthrough(data)

def present_compute_stats(data: dict) -> dict: return passthrough(data)

def present_couplings(data: dict) -> dict: return passthrough(data)

def present_disturbances(data: dict) -> dict: return passthrough(data)

def present_typed_report(data: dict) -> dict: return passthrough(data)

def present_report(data: dict) -> dict: return passthrough(data)