from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Iterable


BELGIUM_LAT_RANGE = (49.0, 52.3)
BELGIUM_LON_RANGE = (2.0, 6.8)


def compute_live_map_stats(
    rows: Iterable[dict[str, Any]] | None,
    *,
    source: str,
    generated_at: datetime | str | None = None,
    ttl_seconds: int = 180,
    registry_metrics: dict[str, Any] | None = None,
    snapshot_count: int = 0,
    station_call_count: int = 0,
) -> dict[str, Any]:
    """Compute the canonical live-train count contract for map-like payloads.

    User-facing train counts must come from active, unique, drawable trains.
    Registry size, snapshots and station calls are diagnostics only.
    """
    current = _as_datetime(generated_at) or datetime.now(timezone.utc)
    materialized = [row for row in (rows or []) if isinstance(row, dict)]
    raw_source_count = len(materialized)
    registry = registry_metrics or {}
    registry_total_count = _safe_int(registry.get("total_count"))

    by_id: dict[str, dict[str, Any]] = {}
    duplicate_count = 0
    detected_station_calls = 0
    detected_snapshots = 0
    for row in materialized:
        if _looks_like_snapshot(row):
            detected_snapshots += 1
            continue
        if _looks_like_station_call(row):
            detected_station_calls += 1
            continue
        key = _train_key(row)
        if not key:
            continue
        if key in by_id:
            duplicate_count += 1
            by_id[key] = _prefer_newer(by_id[key], row, now=current)
        else:
            by_id[key] = row

    active_train_count = 0
    visible_train_count = 0
    stale_train_count = 0
    positionless_count = 0
    for row in by_id.values():
        stale = _is_stale(row, now=current, ttl_seconds=ttl_seconds)
        active = _is_active(row) and not stale
        drawable = _has_realistic_belgian_position(row)
        if stale:
            stale_train_count += 1
            continue
        if active:
            active_train_count += 1
            if drawable:
                visible_train_count += 1
            else:
                positionless_count += 1

    if registry:
        stale_train_count = max(stale_train_count, _safe_int(registry.get("stale_count")))

    explicit_station_calls = max(0, _safe_int(station_call_count))
    explicit_snapshots = max(0, _safe_int(snapshot_count))
    station_calls = max(explicit_station_calls, detected_station_calls)
    snapshots = max(explicit_snapshots, detected_snapshots)
    warnings = _warnings(
        raw_source_count=raw_source_count,
        visible_train_count=visible_train_count,
        active_train_count=active_train_count,
        positionless_count=positionless_count,
        registry_total_count=registry_total_count,
        source=source,
    )

    return {
        "raw_source_count": raw_source_count,
        "active_train_count": active_train_count,
        "visible_train_count": visible_train_count,
        "stale_train_count": stale_train_count,
        "positionless_count": positionless_count,
        "duplicate_count": duplicate_count,
        "registry_total_count": registry_total_count,
        "snapshot_count": snapshots,
        "station_call_count": station_calls,
        "source": source,
        "context_quality": _context_quality(source, visible_train_count, active_train_count, positionless_count),
        "generated_at": current.isoformat(),
        "warnings": warnings,
    }


def visible_live_train_rows(
    rows: Iterable[dict[str, Any]] | None,
    *,
    generated_at: datetime | str | None = None,
    ttl_seconds: int = 180,
) -> list[dict[str, Any]]:
    """Return the rows that are allowed to be drawn as current live trains."""
    current = _as_datetime(generated_at) or datetime.now(timezone.utc)
    by_id: dict[str, dict[str, Any]] = {}
    for row in (rows or []):
        if not isinstance(row, dict) or _looks_like_snapshot(row) or _looks_like_station_call(row):
            continue
        key = _train_key(row)
        if not key:
            continue
        if key in by_id:
            by_id[key] = _prefer_newer(by_id[key], row, now=current)
        else:
            by_id[key] = row
    return [
        row
        for row in by_id.values()
        if _is_active(row)
        and not _is_stale(row, now=current, ttl_seconds=ttl_seconds)
        and _has_realistic_belgian_position(row)
    ]


def _warnings(
    *,
    raw_source_count: int,
    visible_train_count: int,
    active_train_count: int,
    positionless_count: int,
    registry_total_count: int,
    source: str,
) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    if raw_source_count > max(visible_train_count * 5, visible_train_count + 50):
        warnings.append(
            {
                "code": "raw_visible_gap",
                "severity": "warning",
                "message": "Ruwe bronrecords liggen veel hoger dan zichtbare live treinen.",
                "raw_source_count": raw_source_count,
                "visible_train_count": visible_train_count,
            }
        )
    if positionless_count > max(10, int(max(active_train_count, 1) * 0.2)):
        warnings.append(
            {
                "code": "positionless_live_records",
                "severity": "warning",
                "message": "Veel actieve live records hebben geen bruikbare coordinaten.",
                "positionless_count": positionless_count,
            }
        )
    if registry_total_count > max(100, active_train_count * 3, visible_train_count * 5):
        warnings.append(
            {
                "code": "registry_total_diagnostic_only",
                "severity": "info",
                "message": "Registry entries zijn diagnostisch en geen zichtbaar live treinenaantal.",
                "registry_total_count": registry_total_count,
                "visible_train_count": visible_train_count,
                "active_train_count": active_train_count,
            }
        )
    source_text = str(source or "").lower()
    if any(token in source_text for token in ("fallback", "snapshot", "stale")):
        warnings.append(
            {
                "code": "source_fallback_used",
                "severity": "warning",
                "message": "Live kaart gebruikt fallback- of snapshotdata.",
                "source": source,
            }
        )
    return warnings


def _train_key(row: dict[str, Any]) -> str:
    raw = (
        row.get("id")
        or row.get("train_id")
        or row.get("vehicle_id")
        or row.get("service_id")
        or row.get("trainNum")
        or row.get("train_number")
        or row.get("shortname")
        or row.get("trip_id")
        or ""
    )
    text = str(raw).strip().upper()
    if not text:
        return ""
    text = text.replace("HTTP://IRAIL.BE/VEHICLE/", "").replace("HTTPS://IRAIL.BE/VEHICLE/", "")
    text = text.replace("BE.NMBS.", "BE.NMBS.")
    text = ".".join(text.replace("-", " ").replace("_", " ").split())
    return text


def _has_realistic_belgian_position(row: dict[str, Any]) -> bool:
    lat = _safe_float(row.get("lat") if row.get("lat") is not None else row.get("latitude"))
    lon = _safe_float(row.get("lon") if row.get("lon") is not None else row.get("longitude"))
    if lat is None or lon is None:
        return False
    return BELGIUM_LAT_RANGE[0] <= lat <= BELGIUM_LAT_RANGE[1] and BELGIUM_LON_RANGE[0] <= lon <= BELGIUM_LON_RANGE[1]


def _is_active(row: dict[str, Any]) -> bool:
    status = str(row.get("status") or row.get("lifecycle") or "").strip().lower()
    freshness = str(row.get("freshness") or "").strip().lower()
    cancelled = row.get("cancelled") or row.get("canceled")
    if cancelled in (True, 1, "1", "true", "True"):
        return False
    if status in {"cancelled", "canceled"}:
        return False
    if freshness == "stale" or status == "stale":
        return False
    active = row.get("active")
    if active in (False, 0, "0", "false", "False"):
        return False
    return True


def _is_stale(row: dict[str, Any], *, now: datetime, ttl_seconds: int) -> bool:
    status = str(row.get("status") or row.get("lifecycle") or "").strip().lower()
    freshness = str(row.get("freshness") or "").strip().lower()
    if status == "stale" or freshness == "stale":
        return True
    freshness_s = row.get("freshness_s")
    if freshness_s not in (None, "") and _safe_int(freshness_s) > ttl_seconds:
        return True
    last_seen = _as_datetime(row.get("last_seen") or row.get("updated_at") or row.get("timestamp"))
    if last_seen is not None:
        return (now - last_seen).total_seconds() > ttl_seconds
    return False


def _prefer_newer(current: dict[str, Any], incoming: dict[str, Any], *, now: datetime) -> dict[str, Any]:
    current_seen = _as_datetime(current.get("last_seen") or current.get("timestamp")) or now
    incoming_seen = _as_datetime(incoming.get("last_seen") or incoming.get("timestamp")) or now
    if incoming_seen >= current_seen:
        return incoming
    return current


def _looks_like_station_call(row: dict[str, Any]) -> bool:
    if _train_key(row):
        return False
    return any(key in row for key in ("departure_time", "arrival_time", "station", "station_name", "platform"))


def _looks_like_snapshot(row: dict[str, Any]) -> bool:
    if _train_key(row):
        return False
    return any(key in row for key in ("snapshot_id", "recorded_at", "snapshot", "features"))


def _context_quality(source: str, visible: int, active: int, positionless: int) -> str:
    source_text = str(source or "").lower()
    if any(token in source_text for token in ("snapshot", "stale")):
        return "stale_snapshot"
    if visible and positionless == 0:
        return "complete"
    if visible:
        return "partial_positions"
    if active:
        return "positionless"
    return "empty"


def _as_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        text = str(value).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _safe_int(value: Any) -> int:
    try:
        if value in (None, ""):
            return 0
        result = int(float(value))
        return result if result >= 0 else 0
    except Exception:
        return 0


def _safe_float(value: Any) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except Exception:
        return None
