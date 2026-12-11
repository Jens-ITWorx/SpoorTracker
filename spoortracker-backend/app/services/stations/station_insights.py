from .station_core import (
    get_station_info,
    get_station_page,
)
from ...realtime_runtime import runtime_registry


def get_station_runtime(station: str, *, limit: int = 50) -> dict:
    context = runtime_registry.station_context(station, limit=limit)
    context["warnings"] = build_station_runtime_warnings(context)
    return context


def build_station_runtime_warnings(runtime_context: dict) -> list[dict]:
    insights = runtime_context.get("insights") if isinstance(runtime_context, dict) else {}
    if not isinstance(insights, dict):
        return []
    warnings = []
    delay_density = float(insights.get("delay_density") or 0)
    delayed_count = int(insights.get("delayed_count") or 0)
    if delayed_count > 0 and delay_density >= 0.5:
        warnings.append(
            {
                "type": "station_delay_density",
                "severity": "warning",
                "message": f"{delayed_count} actieve trein(en) met vertraging rond dit station",
                "delay_density": delay_density,
                "delayed_count": delayed_count,
            }
        )
    stale_count = int(insights.get("stale_count") or 0)
    if stale_count > 0:
        warnings.append(
            {
                "type": "station_stale_runtime",
                "severity": "info",
                "message": f"{stale_count} trein(en) hebben verouderde runtime data",
                "stale_count": stale_count,
            }
        )
    return warnings
