from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


POSITION_FIELDS = ("lat", "lon")
ROUTE_FIELDS = ("origin", "destination", "next_stop", "previous_stop")
CRITICAL_FIELDS = ("id", "shortname", "type")


def build_runtime_observability(
    status: dict[str, Any],
    *,
    snapshot: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build deterministic realtime data-quality and source observability.

    This layer is intentionally read-only: it does not call iRail and does not
    mutate the registry. It converts runtime registry/snapshot/poller state into
    metrics the frontend/admin UI can use to explain *why* live data is strong,
    stale, sparse, or source-degraded.
    """
    current = now or datetime.now(timezone.utc)
    registry = status.get("registry") or {}
    snapshots = status.get("snapshots") or {}
    intelligence = status.get("intelligence") or {}
    poller = status.get("poller") or {}
    trains = _extract_trains(snapshot) if snapshot is not None else []

    registry_total = _safe_int(registry.get("total_count")) or len(trains)
    active = _safe_int(registry.get("active_count"))
    live_total = len(trains) if trains else active
    stale = max(0, live_total - active) if trains else 0
    delayed = _safe_int(registry.get("delayed_count"))
    cancelled = _safe_int(registry.get("cancelled_count"))

    position = _coverage_from_trains(trains, predicate=_has_position, total_hint=live_total)
    destination = _coverage_from_trains(trains, predicate=lambda row: bool(_text(row.get("destination") or row.get("direction"))), total_hint=live_total)
    next_stop = _coverage_from_trains(trains, predicate=lambda row: bool(_text(row.get("next_stop") or row.get("next_station"))), total_hint=live_total)
    origin = _coverage_from_trains(trains, predicate=lambda row: bool(_text(row.get("origin") or row.get("from"))), total_hint=live_total)
    route_context = _coverage_from_trains(trains, predicate=_has_route_context, total_hint=live_total)
    train_identity = _coverage_from_trains(trains, predicate=_has_train_identity, total_hint=live_total)
    delay = _coverage_from_trains(trains, predicate=_has_delay_value, total_hint=live_total)

    registry_freshness_s = _safe_int(
        registry.get("active_max_freshness_s", registry.get("max_freshness_s"))
        if active > 0
        else registry.get("max_freshness_s")
    )
    snapshot_age_s = _age_seconds(snapshots.get("latest_recorded_at"), current)
    stale_ratio = _ratio(stale, live_total)
    active_ratio = _ratio(min(active, live_total), live_total)
    delayed_ratio = _ratio(delayed, max(active, 1)) if active else 0.0
    position_ratio = position["ratio"]
    route_ratio = _average_ratio(destination["ratio"], next_stop["ratio"], route_context["ratio"])

    source = _source_freshness(poller)
    quality_score = _quality_score(
        total=live_total,
        active_ratio=active_ratio,
        position_ratio=position_ratio,
        route_ratio=route_ratio,
        stale_ratio=stale_ratio,
        registry_freshness_s=registry_freshness_s,
        snapshot_age_s=snapshot_age_s,
        poller_status=source["status"],
    )
    quality_label = _quality_label(quality_score, total=live_total, source_status=source["status"])
    warnings = _warnings(
        total=live_total,
        position=position,
        route_context=route_context,
        stale_ratio=stale_ratio,
        registry_freshness_s=registry_freshness_s,
        snapshot_age_s=snapshot_age_s,
        source=source,
    )

    return {
        "version": "runtime_observability_v1",
        "generated_at": current.isoformat(),
        "summary": {
            "quality_score": quality_score,
            "quality_label": quality_label,
            "visible_train_count": position["known"],
            "active_train_count": active,
            "active_ratio": active_ratio,
            "stale_train_count": stale,
            "stale_ratio": stale_ratio,
            "delayed_train_count": delayed,
            "delayed_ratio": delayed_ratio,
            "cancelled_train_count": cancelled,
            "registry_total_count": registry_total,
            "snapshot_count": _safe_int(snapshots.get("count")),
            "message": _message(quality_label, warnings),
        },
        "coverage": {
            "position": position,
            "destination": destination,
            "next_stop": next_stop,
            "origin": origin,
            "route_context": route_context,
            "train_identity": train_identity,
            "delay": delay,
        },
        "freshness": {
            "registry_max_freshness_s": registry_freshness_s,
            "registry_avg_freshness_s": _safe_int(
                registry.get("active_avg_freshness_s", registry.get("avg_freshness_s"))
                if active > 0
                else registry.get("avg_freshness_s")
            ),
            "latest_seen_at": registry.get("latest_seen_at"),
            "oldest_seen_at": registry.get("oldest_seen_at"),
            "snapshot_age_s": snapshot_age_s,
            "latest_snapshot_at": snapshots.get("latest_recorded_at"),
            "snapshot_count": _safe_int(snapshots.get("count")),
        },
        "source_freshness": source,
        "registry": registry,
        "intelligence": {
            "delay_density": intelligence.get("delay_density", 0),
            "avg_delay_minutes": intelligence.get("avg_delay_minutes", 0),
            "max_delay_minutes": intelligence.get("max_delay_minutes", 0),
            "delay_buckets": intelligence.get("delay_buckets") or {},
        },
        "warnings": warnings,
    }


def overlay_live_map_observability(observability: dict[str, Any], map_payload: dict[str, Any] | None) -> dict[str, Any]:
    """Align runtime observability with the canonical live-map contract.

    Runtime registry rows are intentionally lightweight and may not carry
    drawable coordinates. The live-map endpoint enriches those rows with
    station/segment context and rail snapping, so UI-facing position coverage
    must use its visible/live semantics when available.
    """
    if not isinstance(observability, dict) or not isinstance(map_payload, dict):
        return observability

    stats = map_payload.get("stats") if isinstance(map_payload.get("stats"), dict) else {}
    trains = [row for row in (map_payload.get("trains") or []) if isinstance(row, dict)]
    visible = _safe_int(stats.get("visible_train_count") or map_payload.get("count") or len(trains))
    active = _safe_int(stats.get("active_train_count") or visible)
    raw = _safe_int(stats.get("raw_source_count") or active or visible)
    if visible <= 0 and active <= 0 and raw <= 0:
        return observability

    updated = {**observability}
    coverage = {**(updated.get("coverage") or {})}
    summary = {**(updated.get("summary") or {})}
    total_for_positions = max(active, visible)
    position = _coverage_from_counts(total_for_positions, visible)
    coverage["position"] = position

    if trains:
        total_hint = max(visible, len(trains))
        coverage["destination"] = _coverage_from_trains(
            trains,
            predicate=lambda row: bool(_text(row.get("destination") or row.get("direction"))),
            total_hint=total_hint,
        )
        coverage["next_stop"] = _coverage_from_trains(
            trains,
            predicate=lambda row: bool(_text(row.get("next_stop") or row.get("next_station"))),
            total_hint=total_hint,
        )
        coverage["origin"] = _coverage_from_trains(
            trains,
            predicate=lambda row: bool(_text(row.get("origin") or row.get("from"))),
            total_hint=total_hint,
        )
        coverage["route_context"] = _coverage_from_trains(
            trains,
            predicate=_has_route_context,
            total_hint=total_hint,
        )
        coverage["train_identity"] = _coverage_from_trains(
            trains,
            predicate=_has_train_identity,
            total_hint=total_hint,
        )
        coverage["delay"] = _coverage_from_trains(
            trains,
            predicate=_has_delay_value,
            total_hint=total_hint,
        )

    route_context = coverage.get("route_context") or {"ratio": 0.0}
    warnings = _filter_map_covered_warnings(
        updated.get("warnings") if isinstance(updated.get("warnings"), list) else [],
        position_ratio=float(position.get("ratio") or 0),
        route_ratio=float(route_context.get("ratio") or 0),
        map_data_status=str(stats.get("data_status") or map_payload.get("data_status") or ""),
    )

    summary["visible_train_count"] = visible
    summary["active_train_count"] = active
    summary["registry_total_count"] = max(_safe_int(summary.get("registry_total_count")), raw, active)
    current_score = _safe_int(summary.get("quality_score"))
    score_floor = 0
    if position["ratio"] >= 0.75:
        score_floor = 75
    if position["ratio"] >= 0.9 and float(route_context.get("ratio") or 0) >= 0.55:
        score_floor = 82
    if position["ratio"] >= 0.9 and float(route_context.get("ratio") or 0) >= 0.9:
        score_floor = 88
    if score_floor:
        summary["quality_score"] = max(current_score, score_floor)
        summary["quality_label"] = _quality_label(
            _safe_int(summary.get("quality_score")),
            total=max(active, raw, visible),
            source_status=str((updated.get("source_freshness") or {}).get("status") or "fresh"),
        )
    summary["message"] = _message(str(summary.get("quality_label") or "beperkt"), warnings)

    updated["coverage"] = coverage
    updated["summary"] = summary
    updated["warnings"] = warnings
    updated["map_contract"] = {
        "source": "live_map",
        "visible_train_count": visible,
        "active_train_count": active,
        "raw_source_count": raw,
        "data_status": stats.get("data_status") or map_payload.get("data_status"),
    }
    return updated


def classify_upstream_error(error: Any) -> str:
    message = str(error or "").lower()
    if not message:
        return "none"
    if "name resolution" in message or "dns" in message or "getaddrinfo" in message:
        return "dns_error"
    if "timeout" in message or "timed out" in message:
        return "timeout"
    if "429" in message or "rate" in message:
        return "rate_limited"
    if "500" in message or "502" in message or "503" in message or "504" in message:
        return "http_server_error"
    if "json" in message or "parse" in message or "schema" in message:
        return "parse_error"
    if "sqlite" in message or "database" in message or "db" in message:
        return "db_write_error"
    if "connect" in message or "network" in message:
        return "network_error"
    return "unknown_error"


def _source_freshness(poller: dict[str, Any]) -> dict[str, Any]:
    status = str(poller.get("status") or "unknown").strip().lower() or "unknown"
    lag_s = _safe_optional_float(poller.get("lag_s"))
    error_count = _safe_int(poller.get("last_poll_errors"))
    last_error = poller.get("last_error")
    error_kind = str(poller.get("last_error_kind") or poller.get("error_kind") or "").strip()
    if not error_kind:
        error_kind = classify_upstream_error(last_error)
    if status in {"ok", "healthy"}:
        source_status = "fresh"
    elif status in {"warning", "stale"}:
        source_status = "stale"
    elif status in {"degraded", "unavailable", "error"}:
        source_status = "degraded"
    elif error_count > 0 or error_kind not in {"", "none"}:
        source_status = "degraded"
    else:
        source_status = "unknown"
    return {
        "status": source_status,
        "poller_status": status,
        "source": "irail_poller",
        "last_poll_ts": poller.get("last_poll_ts"),
        "lag_s": lag_s,
        "last_poll_errors": error_count,
        "last_error_kind": error_kind or "none",
        "last_error": last_error,
        "taxonomy": {
            "kind": error_kind or "none",
            "retryable": error_kind in {"dns_error", "timeout", "rate_limited", "http_server_error", "network_error", "unknown_error"},
        },
    }


def _quality_score(
    *,
    total: int,
    active_ratio: float,
    position_ratio: float,
    route_ratio: float,
    stale_ratio: float,
    registry_freshness_s: int,
    snapshot_age_s: int | None,
    poller_status: str,
) -> int:
    if total <= 0:
        return 0
    score = 0.0
    score += 28 * min(1.0, active_ratio)
    score += 24 * min(1.0, position_ratio)
    score += 22 * min(1.0, route_ratio)
    freshness_score = 1.0
    if registry_freshness_s > 300:
        freshness_score = 0.4
    elif registry_freshness_s > 180:
        freshness_score = 0.65
    elif registry_freshness_s > 90:
        freshness_score = 0.8
    if snapshot_age_s is not None and snapshot_age_s > 600:
        freshness_score = min(freshness_score, 0.45)
    score += 16 * freshness_score
    source_score = {"fresh": 1.0, "unknown": 0.75, "stale": 0.55, "degraded": 0.35}.get(poller_status, 0.6)
    score += 10 * source_score
    score -= 18 * min(1.0, stale_ratio)
    return max(0, min(100, round(score)))


def _quality_label(score: int, *, total: int, source_status: str) -> str:
    if total <= 0:
        return "opwarmend"
    if source_status == "degraded" and score < 75:
        return "bronprobleem"
    if score >= 85:
        return "sterk"
    if score >= 65:
        return "bruikbaar"
    if score >= 35:
        return "beperkt"
    return "zwak"


def _warnings(*, total: int, position: dict[str, Any], route_context: dict[str, Any], stale_ratio: float, registry_freshness_s: int, snapshot_age_s: int | None, source: dict[str, Any]) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    if total <= 0:
        warnings.append(_warning("runtime_empty", "info", "Nog geen live treinen in de runtime registry."))
    if total > 0 and position["ratio"] < 0.75:
        warnings.append(_warning("low_position_coverage", "warning", "Veel treinen missen een actuele kaartpositie.", coverage=position))
    if total > 0 and route_context["ratio"] < 0.55:
        warnings.append(_warning("low_route_coverage", "warning", "Veel treinen missen halte- of routecontext.", coverage=route_context))
    if stale_ratio >= 0.35:
        warnings.append(_warning("high_stale_ratio", "warning", "Een groot deel van de live treinen is verouderd.", stale_ratio=stale_ratio))
    if registry_freshness_s > 300:
        warnings.append(_warning("registry_stale", "warning", "De meest verouderde registry-entry is ouder dan vijf minuten.", freshness_s=registry_freshness_s))
    if snapshot_age_s is not None and snapshot_age_s > 600:
        warnings.append(_warning("snapshot_stale", "warning", "De laatste runtime snapshot is ouder dan tien minuten.", snapshot_age_s=snapshot_age_s))
    if source["status"] == "degraded":
        warnings.append(_warning("source_degraded", "warning", "De externe livebron of poller meldt problemen.", source=source))
    return warnings


def _warning(code: str, severity: str, message: str, **context: Any) -> dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, "context": context}


def _message(label: str, warnings: list[dict[str, Any]]) -> str:
    if label == "opwarmend":
        return "Realtime wordt opgebouwd; er zijn nog geen live treinen beschikbaar."
    if label == "bronprobleem":
        return "Realtime werkt, maar de externe livebron of poller meldt problemen."
    if warnings:
        return warnings[0]["message"]
    if label == "sterk":
        return "Live data heeft sterke dekking en recente posities."
    if label == "bruikbaar":
        return "Live data is bruikbaar, met beperkte gaten in dekking of versheid."
    if label == "beperkt":
        return "Live data is beperkt; controleer posities, routecontext en bronversheid."
    return "Live data heeft lage dekking of ontbrekende broncontext."


def _coverage_from_trains(trains: list[dict[str, Any]], *, predicate, total_hint: int) -> dict[str, Any]:
    total = max(total_hint, len(trains))
    if total <= 0:
        return {"total": 0, "known": 0, "missing": 0, "ratio": 0.0, "label": "geen data"}
    known = sum(1 for train in trains if predicate(train)) if trains else 0
    missing = max(0, total - known)
    ratio = round(known / total, 3) if total else 0.0
    return {"total": total, "known": known, "missing": missing, "ratio": ratio, "label": _coverage_label(ratio)}


def _coverage_from_counts(total: int, known: int) -> dict[str, Any]:
    total = max(0, int(total or 0))
    known = max(0, min(total, int(known or 0)))
    missing = max(0, total - known)
    ratio = round(known / total, 3) if total else 0.0
    return {"total": total, "known": known, "missing": missing, "ratio": ratio, "label": _coverage_label(ratio)}


def _filter_map_covered_warnings(
    warnings: list[dict[str, Any]],
    *,
    position_ratio: float,
    route_ratio: float,
    map_data_status: str,
) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    map_is_live = map_data_status.strip().lower() == "live"
    for warning in warnings:
        code = str(warning.get("code") or "")
        if code == "low_position_coverage" and position_ratio >= 0.75:
            continue
        if code == "low_route_coverage" and route_ratio >= 0.55:
            continue
        if code == "registry_stale" and map_is_live and position_ratio >= 0.75:
            continue
        filtered.append(warning)
    return filtered


def _coverage_label(ratio: float) -> str:
    if ratio >= 0.9:
        return "sterk"
    if ratio >= 0.65:
        return "bruikbaar"
    if ratio > 0:
        return "beperkt"
    return "ontbreekt"


def _has_position(row: dict[str, Any]) -> bool:
    return row.get("lat") not in (None, "") and row.get("lon") not in (None, "")


def _has_route_context(row: dict[str, Any]) -> bool:
    if _text(row.get("trip_id")):
        return True
    try:
        if int(row.get("stop_count") or 0) >= 2:
            return True
    except Exception:
        pass
    return bool(_text(row.get("next_stop") or row.get("next_station")) and _text(row.get("destination") or row.get("direction")))


def _has_train_identity(row: dict[str, Any]) -> bool:
    return any(_text(row.get(key)) for key in CRITICAL_FIELDS)


def _has_delay_value(row: dict[str, Any]) -> bool:
    return any(row.get(key) not in (None, "") for key in ("delay_seconds", "delay_sec", "delay", "delay_minutes", "delay_min", "current_delay_min"))


def _extract_trains(snapshot: Any) -> list[dict[str, Any]]:
    if not isinstance(snapshot, dict):
        return []
    trains = snapshot.get("trains")
    if isinstance(trains, list):
        return [train for train in trains if isinstance(train, dict)]
    features = snapshot.get("features")
    if isinstance(features, list):
        rows = []
        for feature in features:
            if not isinstance(feature, dict):
                continue
            properties = feature.get("properties")
            if isinstance(properties, dict):
                geometry = feature.get("geometry") or {}
                coords = geometry.get("coordinates") or []
                row = dict(properties)
                if len(coords) >= 2:
                    row.setdefault("lon", coords[0])
                    row.setdefault("lat", coords[1])
                rows.append(row)
        return rows
    return []


def _average_ratio(*values: float) -> float:
    cleaned = [max(0.0, min(1.0, float(value or 0))) for value in values]
    return round(sum(cleaned) / len(cleaned), 3) if cleaned else 0.0


def _ratio(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(max(0, numerator) / denominator, 3)


def _safe_int(value: Any) -> int:
    try:
        return max(0, int(float(value or 0)))
    except Exception:
        return 0


def _safe_optional_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        result = float(value)
        if result >= 0:
            return round(result, 1)
    except Exception:
        return None
    return None


def _text(value: Any) -> str:
    if isinstance(value, (str, int, float)):
        return str(value).strip()
    return ""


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


__all__ = ["build_runtime_observability", "classify_upstream_error", "overlay_live_map_observability"]
