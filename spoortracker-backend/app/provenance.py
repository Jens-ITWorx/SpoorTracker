from __future__ import annotations

"""Small helpers for API data provenance and frontend trust hints.

The app intentionally combines live iRail/runtime data, local TrainDB rows,
static station reference data, personal trip stores and placeholder GTFS data.
These helpers standardise how endpoints describe where data came from, how fresh
it is and how complete it is.  They are deliberately dependency-light so every
router/service can use them without creating import cycles.
"""

from datetime import datetime, timezone
from typing import Any, Iterable


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _first_text(*values: Any, default: str = "unknown") -> str:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return default


def _age_seconds(value: Any) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        # Treat small numbers as an already computed age, large numbers as epoch.
        raw = float(value)
        if raw < 10_000_000:
            return max(0, int(raw))
        return max(0, int(datetime.now(timezone.utc).timestamp() - raw))
    text = str(value).replace("Z", "+00:00").strip()
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0, int((datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds()))
    except Exception:
        return None


def freshness_from_status(data_status: str | None = None, *, stale: bool = False, age_s: int | None = None) -> str:
    status = (data_status or "").strip().lower()
    if stale or status in {"stale", "snapshot_stale", "db_stale"}:
        return "stale"
    if status in {"live", "healthy"}:
        return "live"
    if status in {"recent", "warming"}:
        return "recent"
    if status in {"snapshot"}:
        return "snapshot"
    if status in {"static", "static_fallback"}:
        return "static"
    if status in {"empty"}:
        return "empty"
    if status in {"error", "unavailable"}:
        return "unavailable"
    if age_s is not None:
        if age_s <= 120:
            return "live"
        if age_s <= 900:
            return "recent"
        return "stale"
    return "unknown"


def quality_from_counts(count: int | None = None, *, stale: bool = False, error: Any = None, warnings: Iterable[Any] | None = None) -> str:
    if error:
        return "unavailable"
    warning_count = len([w for w in (warnings or []) if w])
    if count is None:
        return "partial" if warning_count or stale else "unknown"
    if count <= 0:
        return "empty"
    if warning_count or stale:
        return "partial"
    return "complete"


def build_provenance(
    *,
    source: str,
    freshness: str | None = None,
    quality: str | None = None,
    generated_at: str | None = None,
    last_updated: Any = None,
    data_age_s: int | None = None,
    upstream_status: str | None = None,
    data_status: str | None = None,
    stale: bool = False,
    count: int | None = None,
    warnings: list[Any] | None = None,
    confidence: str | None = None,
    contract: str | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    age = data_age_s if data_age_s is not None else _age_seconds(last_updated)
    warnings_clean = [w for w in (warnings or []) if w]
    return {
        "source": _first_text(source),
        "freshness": freshness or freshness_from_status(data_status, stale=stale, age_s=age),
        "quality": quality or quality_from_counts(count, stale=stale, warnings=warnings_clean),
        "generated_at": generated_at or utc_now_iso(),
        "last_updated": last_updated,
        "data_age_s": age,
        "upstream_status": _first_text(upstream_status, default="unknown"),
        "data_status": _first_text(data_status, default="unknown"),
        "stale": bool(stale),
        "count": count,
        "warnings": warnings_clean,
        "confidence": confidence or ("low" if stale else "medium" if warnings_clean else "high"),
        "contract": contract or "api_payload",
        "notes": notes or [],
    }


def merge_provenance(meta: dict[str, Any] | None, provenance: dict[str, Any]) -> dict[str, Any]:
    merged = dict(meta or {})
    merged["provenance"] = provenance
    merged.setdefault("source", provenance.get("source"))
    merged.setdefault("freshness", provenance.get("freshness"))
    merged.setdefault("quality", provenance.get("quality"))
    merged.setdefault("generated_at", provenance.get("generated_at"))
    merged.setdefault("data_age_s", provenance.get("data_age_s"))
    return merged
