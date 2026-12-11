from __future__ import annotations

from typing import Any


VALID_SEVERITIES = {"info", "warning", "critical"}
DEGRADED_DENSITY_THRESHOLD = 0.65
SEVERE_DELAY_MINUTES = 15
MAX_SEVERE_DELAY_ALERTS = 5


def build_runtime_alerts(intelligence: dict[str, Any], health: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Build deterministic operational alerts from runtime intelligence."""
    intelligence_data = intelligence if isinstance(intelligence, dict) else {}
    health_data = health if isinstance(health, dict) else {}
    health_status = _safe_status(health_data.get("status"))
    delay_density = _safe_float(intelligence_data.get("delay_density"), default=0.0)

    alerts: list[dict[str, Any]] = []

    if health_status == "degraded" or delay_density >= DEGRADED_DENSITY_THRESHOLD:
        alerts.append(
            _alert(
                alert_id="network_degraded",
                alert_type="network_degraded",
                severity="warning",
                title="Network runtime degraded",
                description="Realtime train data indicates elevated delay pressure or degraded health.",
                action_hint="Inspect realtime ingestion health and delay concentration before promoting the feed.",
                context={
                    "health_status": health_status,
                    "delay_density": delay_density,
                    "snapshot_age_s": _safe_context_value(health_data.get("snapshot_age_s")),
                },
            )
        )

    for train in _severe_delay_trains(intelligence_data.get("top_delay_trains")):
        train_id = train["train_id"]
        alerts.append(
            _alert(
                alert_id=f"severe_delay_train:{train_id}",
                alert_type="severe_delay_train",
                severity="critical",
                title=f"Severe delay for {train_id}",
                description=f"{train_id} is delayed by {train['delay_minutes']} minutes.",
                action_hint="Prioritize this train in operational messaging and downstream passenger guidance.",
                context=train,
            )
        )

    if health_status == "stale":
        alerts.append(
            _alert(
                alert_id="stale_runtime",
                alert_type="stale_runtime",
                severity="warning",
                title="Realtime runtime stale",
                description="The latest runtime snapshot is older than the configured freshness window.",
                action_hint="Check polling, persistence, and realtime source connectivity.",
                context={
                    "health_status": health_status,
                    "snapshot_age_s": _safe_context_value(health_data.get("snapshot_age_s")),
                    "max_snapshot_age_s": _safe_context_value(health_data.get("max_snapshot_age_s")),
                },
            )
        )

    return alerts


def _alert(
    *,
    alert_id: str,
    alert_type: str,
    severity: str,
    title: str,
    description: str,
    action_hint: str,
    context: dict[str, Any],
) -> dict[str, Any]:
    return {
        "id": alert_id,
        "type": alert_type,
        "severity": severity if severity in VALID_SEVERITIES else "info",
        "title": title,
        "description": description,
        "action_hint": action_hint,
        "context": context,
    }


def _severe_delay_trains(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []

    severe_trains: list[dict[str, Any]] = []
    for index, train in enumerate(value):
        if not isinstance(train, dict):
            continue
        delay_minutes = _delay_minutes(train)
        if delay_minutes is None or delay_minutes < SEVERE_DELAY_MINUTES:
            continue
        train_id = _train_id(train, index)
        severe_trains.append(
            {
                "train_id": train_id,
                "shortname": _safe_text(train.get("shortname")),
                "delay_minutes": delay_minutes,
                "destination": _safe_text(train.get("destination")),
                "next_stop": _safe_text(train.get("next_stop")),
            }
        )
        if len(severe_trains) >= MAX_SEVERE_DELAY_ALERTS:
            break

    return severe_trains


def _delay_minutes(train: dict[str, Any]) -> int | None:
    delay_minutes = _safe_float(train.get("delay_minutes"))
    if delay_minutes is None:
        delay_seconds = _safe_float(train.get("delay_seconds"))
        if delay_seconds is None:
            return None
        delay_minutes = delay_seconds / 60
    if delay_minutes < 0:
        return None
    return int(round(delay_minutes))


def _train_id(train: dict[str, Any], index: int) -> str:
    for key in ("id", "train_id", "shortname"):
        value = _safe_text(train.get(key))
        if value:
            return value
    return f"train_{index + 1}"


def _safe_status(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    status = value.strip().lower()
    return status or None


def _safe_text(value: Any) -> str:
    if isinstance(value, (str, int, float)):
        return str(value).strip()
    return ""


def _safe_float(value: Any, *, default: float | None = None) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


def _safe_context_value(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return None


__all__ = ["build_runtime_alerts"]
