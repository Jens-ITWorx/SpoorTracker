from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


DEFAULT_MAX_REGISTRY_FRESHNESS_SECONDS = 180


def evaluate_realtime_health(
    status: dict[str, Any],
    *,
    now: datetime | None = None,
    max_snapshot_age_seconds: int = 90,
    max_delay_density: float = 0.65,
    max_registry_freshness_seconds: int = DEFAULT_MAX_REGISTRY_FRESHNESS_SECONDS,
) -> dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    registry = status.get("registry") or {}
    snapshots = status.get("snapshots") or {}
    intelligence = status.get("intelligence") or {}
    last_error = status.get("last_error")
    snapshot_age_s = _age_seconds(snapshots.get("latest_recorded_at"), current)
    delay_density = _safe_float(intelligence.get("delay_density"))
    registry_freshness_s = _safe_int(
        registry.get("active_max_freshness_s", registry.get("max_freshness_s"))
        if _safe_int(registry.get("active_count")) > 0
        else registry.get("max_freshness_s")
    )

    checks = {
        "manager_started": bool(status.get("started")),
        "has_connections": int(status.get("connections") or 0) > 0,
        "has_registry_trains": int(registry.get("total_count") or 0) > 0,
        "has_active_trains": int(registry.get("active_count") or 0) > 0,
        "has_snapshots": int(snapshots.get("count") or 0) > 0,
        "snapshot_recent": snapshot_age_s is not None and snapshot_age_s <= max_snapshot_age_seconds,
        "last_error_clear": not bool(last_error),
        "delay_density_acceptable": delay_density <= max_delay_density,
        "registry_recent": registry_freshness_s <= max_registry_freshness_seconds,
    }

    if last_error:
        health = "error"
        severity = "critical"
    elif not checks["has_snapshots"]:
        health = "warming"
        severity = "warning"
    elif snapshot_age_s is not None and snapshot_age_s > max_snapshot_age_seconds:
        health = "stale"
        severity = "warning"
    elif not checks["registry_recent"]:
        health = "stale"
        severity = "warning"
    elif not checks["has_registry_trains"]:
        health = "empty"
        severity = "info"
    elif not checks["delay_density_acceptable"]:
        health = "degraded"
        severity = "warning"
    else:
        health = "healthy"
        severity = "ok"

    return {
        "status": health,
        "severity": severity,
        "user_message": _health_user_message(health, checks, last_error),
        "operator_message": _health_operator_message(health, checks, snapshot_age_s, registry_freshness_s),
        "timestamp": current.isoformat(),
        "snapshot_age_s": snapshot_age_s,
        "max_snapshot_age_s": max_snapshot_age_seconds,
        "registry_freshness_s": registry_freshness_s,
        "max_registry_freshness_s": max_registry_freshness_seconds,
        "checks": checks,
        "registry": registry,
        "snapshots": snapshots,
        "intelligence": intelligence,
        "last_error": last_error,
    }


def build_connectivity_model(status: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Build a user-facing connectivity model.

    This separates backend availability from realtime transport, data freshness
    and upstream iRail/poller health so the frontend does not present every
    degraded data source as "backend offline".
    """
    current = now or datetime.now(timezone.utc)
    registry = status.get("registry") or {}
    snapshots = status.get("snapshots") or {}
    poller = status.get("poller") or {}
    last_error = status.get("last_error")

    connections = _safe_int(status.get("connections"))
    started = bool(status.get("started"))
    registry_total = _safe_int(registry.get("total_count"))
    registry_active = _safe_int(registry.get("active_count"))
    registry_freshness_s = _safe_int(
        registry.get("active_max_freshness_s", registry.get("max_freshness_s"))
        if registry_active > 0
        else registry.get("max_freshness_s")
    )
    snapshot_age_s = _age_seconds(snapshots.get("latest_recorded_at"), current)
    poll_lag_s = _safe_optional_int(poller.get("lag_s"))
    poll_errors = _safe_int(poller.get("last_poll_errors"))

    if connections > 0:
        transport_status = "websocket"
        transport_label = "WebSocket live"
    elif started:
        transport_status = "polling_ready"
        transport_label = "Polling fallback beschikbaar"
    else:
        transport_status = "idle"
        transport_label = "Realtime start bij eerste client"

    if last_error:
        data_status = "error"
        data_label = "Realtime snapshot fout"
    elif registry_active > 0:
        data_status = "live" if registry_freshness_s <= DEFAULT_MAX_REGISTRY_FRESHNESS_SECONDS else "stale"
        data_label = "Live runtime" if data_status == "live" else "Runtime data is verouderd"
    elif registry_total > 0:
        data_status = "stale"
        data_label = "Alle runtimeposities zijn verouderd"
    elif _safe_int(snapshots.get("count")) > 0:
        data_status = "snapshot" if snapshot_age_s is not None and snapshot_age_s <= 300 else "snapshot_stale"
        data_label = "Laatste snapshot" if data_status == "snapshot" else "Laatste snapshot is verouderd"
    else:
        data_status = "empty"
        data_label = "Nog geen live posities"

    poller_status = str(poller.get("status") or "unknown")
    if poller_status in {"ok", "healthy"}:
        upstream_status = "ok"
        upstream_label = "iRail/poller ok"
    elif poller_status in {"warning", "stale", "degraded"}:
        upstream_status = "degraded"
        upstream_label = "iRail/poller vertraagd"
    elif poller_status in {"unavailable", "error"}:
        upstream_status = "unavailable"
        upstream_label = "iRail/poller niet beschikbaar"
    elif poll_errors > 0:
        upstream_status = "degraded"
        upstream_label = "iRail/poller meldde fouten"
    elif poll_lag_s is not None and poll_lag_s > 900:
        upstream_status = "degraded"
        upstream_label = "Poller loopt achter"
    else:
        upstream_status = "unknown"
        upstream_label = "Upstreamstatus onbekend"

    if last_error:
        overall = "error"
        severity = "critical"
    elif data_status in {"live", "snapshot"} and upstream_status in {"ok", "unknown"}:
        overall = "healthy"
        severity = "ok"
    elif data_status in {"stale", "snapshot_stale"} or upstream_status in {"degraded", "unavailable"}:
        overall = "degraded"
        severity = "warning"
    elif data_status == "empty":
        overall = "warming"
        severity = "info"
    else:
        overall = "degraded"
        severity = "warning"

    message = _connectivity_message(overall, transport_status, data_status, upstream_status)
    return {
        "status": overall,
        "severity": severity,
        "timestamp": current.isoformat(),
        "backend": {
            "status": "online",
            "label": "Backend bereikbaar",
        },
        "transport": {
            "status": transport_status,
            "label": transport_label,
            "started": started,
            "connections": connections,
            "interval_seconds": status.get("interval_seconds"),
        },
        "data": {
            "status": data_status,
            "label": data_label,
            "registry_total": registry_total,
            "registry_active": registry_active,
            "registry_freshness_s": registry_freshness_s,
            "snapshot_age_s": snapshot_age_s,
            "last_snapshot_at": status.get("last_snapshot_at"),
        },
        "upstream": {
            "status": upstream_status,
            "label": upstream_label,
            "source": "irail_poller",
            "last_poll_ts": poller.get("last_poll_ts"),
            "lag_s": poll_lag_s,
            "last_poll_errors": poll_errors,
            "last_error": poller.get("last_error"),
        },
        "last_error": last_error,
        "message": message,
        "user_message": message,
        "operator_message": _connectivity_operator_message(data_status, upstream_status, registry_active, registry_total, registry_freshness_s),
    }


def _health_user_message(health: str, checks: dict[str, bool], last_error: Any) -> str:
    if last_error:
        return "Realtime data is tijdelijk niet beschikbaar. Vertrekbord en storingen blijven bruikbaar."
    if health == "warming":
        return "Liveposities worden opgebouwd. Dat kan op rustige momenten betekenen dat er niets op de kaart staat."
    if health == "empty":
        return "Er zijn momenteel geen actieve liveposities. Dit kan kloppen buiten drukke diensturen."
    if health == "stale":
        return "De livekaart gebruikt oudere gegevens. Controleer het vertrekbord voor actuele vertrektijden."
    if health == "degraded":
        return "Livecontext is beperkt beschikbaar. De app toont alleen gegevens met voldoende zekerheid."
    if checks.get("has_active_trains"):
        return "Realtime data is beschikbaar."
    return "Realtime status is beschikbaar."


def _health_operator_message(
    health: str,
    checks: dict[str, bool],
    snapshot_age_s: int | None,
    registry_freshness_s: int,
) -> str:
    if health == "healthy":
        return "Runtime health OK."
    reasons: list[str] = []
    if not checks.get("has_snapshots"):
        reasons.append("geen snapshots")
    if not checks.get("has_active_trains"):
        reasons.append("geen actieve records")
    if snapshot_age_s is not None and not checks.get("snapshot_recent"):
        reasons.append(f"snapshot {snapshot_age_s}s oud")
    if not checks.get("registry_recent"):
        reasons.append(f"registry freshness {registry_freshness_s}s")
    return f"Runtime health {health}: {', '.join(reasons) or 'controle nodig'}."


def _connectivity_operator_message(
    data_status: str,
    upstream_status: str,
    registry_active: int,
    registry_total: int,
    registry_freshness_s: int,
) -> str:
    return (
        f"Data={data_status}; upstream={upstream_status}; "
        f"active_records={registry_active}; registry_total={registry_total}; freshness_s={registry_freshness_s}."
    )


def _connectivity_message(overall: str, transport: str, data: str, upstream: str) -> str:
    if overall == "error":
        return "Realtime backend is bereikbaar, maar de laatste snapshot gaf een fout."
    if upstream == "unavailable":
        return "Backend is bereikbaar, maar de externe iRail/poller-bron is tijdelijk niet beschikbaar."
    if data in {"stale", "snapshot_stale"}:
        return "Backend is bereikbaar; de kaart gebruikt tijdelijk oudere runtimegegevens."
    if data == "empty":
        return "Backend is bereikbaar; live treinposities worden nog opgebouwd."
    if transport == "polling_ready":
        return "Backend is bereikbaar; clients gebruiken polling zolang er geen WebSocket actief is."
    return "Realtimeketen is gezond."


def _safe_optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return max(0, int(float(value)))
    except Exception:
        return None


def _age_seconds(value: Any, now: datetime) -> int | None:
    parsed = _parse_datetime(value)
    if parsed is None:
        return None
    return max(0, int((now - parsed).total_seconds()))


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _safe_float(value: Any) -> float:
    try:
        result = float(value or 0)
        if result >= 0:
            return result
    except Exception:
        return 0.0
    return 0.0


def _safe_int(value: Any) -> int:
    try:
        result = int(value or 0)
        return max(0, result)
    except Exception:
        return 0
