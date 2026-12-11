from __future__ import annotations

"""Report contract helpers for SpoorTracker analytics endpoints.

This module deliberately sits between the low-level query functions and the
routers.  The older report code already computed useful rows, but the API did
not consistently explain which report type was returned, how much data was
considered, and how trustworthy that data was.  These helpers add a stable
contract layer without forcing a full database redesign yet.
"""

from dataclasses import dataclass
from typing import Any, Iterable

from ...provenance import build_provenance, merge_provenance
from .report_calculations import coverage_score

REPORT_TYPES: dict[str, dict[str, str]] = {
    "netwerk": {
        "canonical": "network",
        "contract": "report_network",
        "source": "traindb_network_history",
        "label": "Netwerkrapport",
        "description": "Netwerkbrede ritten, punctualiteit, probleemroutes en treintypes.",
    },
    "station": {
        "canonical": "station",
        "contract": "report_station",
        "source": "traindb_station_history",
        "label": "Stationrapport",
        "description": "Stationgerichte haltes, punctualiteit, drukte en uur-/weekdagprofielen.",
    },
    "route": {
        "canonical": "route",
        "contract": "report_route",
        "source": "traindb_route_history+prediction",
        "label": "Routerapport",
        "description": "Trajectgerichte historiek, trend en voorspelling.",
    },
    "persoonlijk": {
        "canonical": "personal",
        "contract": "report_personal",
        "source": "personal_trip_store",
        "label": "Persoonlijk rapport",
        "description": "Persoonlijke ritten, verloren tijd en veelgebruikte routes.",
    },
    "vertraging": {
        "canonical": "delay",
        "contract": "report_delay",
        "source": "traindb_delay_history",
        "label": "Vertragingsrapport",
        "description": "Vertragingen, buckets, probleemroutes en impact.",
    },
    "materieel": {
        "canonical": "train_type",
        "contract": "report_train_type",
        "source": "traindb_train_type_history",
        "label": "Trein- & typeanalyse",
        "description": "Prestaties per treintype en typeverdeling.",
    },
}

ALIASES = {
    "network": "netwerk",
    "netwerk": "netwerk",
    "station": "station",
    "route": "route",
    "personal": "persoonlijk",
    "persoonlijk": "persoonlijk",
    "delay": "vertraging",
    "delays": "vertraging",
    "vertraging": "vertraging",
    "train_type": "materieel",
    "train-types": "materieel",
    "materieel": "materieel",
}


def normalize_report_type(value: str | None) -> str:
    key = (value or "netwerk").strip().lower().replace(" ", "_")
    return ALIASES.get(key, key)


def report_definition(report_type: str) -> dict[str, str]:
    return REPORT_TYPES.get(normalize_report_type(report_type), REPORT_TYPES["netwerk"])


def _as_number(value: Any) -> float:
    try:
        if value in (None, ""):
            return 0.0
        if isinstance(value, str) and value.endswith("%"):
            return float(value[:-1].strip() or 0)
        return float(value)
    except Exception:
        return 0.0


def _kpi_value(kpis: Iterable[dict[str, Any]], *ids: str) -> float:
    wanted = {i.lower() for i in ids}
    for item in kpis or []:
        ident = str(item.get("id") or item.get("key") or item.get("label") or "").lower()
        if ident in wanted:
            return _as_number(item.get("value"))
    return 0.0


def record_count(payload: dict[str, Any]) -> int:
    summary = payload.get("summary") or {}
    if isinstance(summary, dict):
        for key in ("total", "total_trips", "trips", "count"):
            val = int(_as_number(summary.get(key)))
            if val:
                return val
    for key in ("total_trips", "count", "records_considered"):
        val = int(_as_number(payload.get(key)))
        if val:
            return val
    kpi_total = int(_kpi_value(payload.get("kpis") or [], "total", "ritten", "trips"))
    if kpi_total:
        return kpi_total
    table = payload.get("table") or []
    if isinstance(table, list) and table:
        return len(table)
    charts = payload.get("charts") or {}
    if isinstance(charts, dict):
        return max((len(v) for v in charts.values() if isinstance(v, list)), default=0)
    return 0


def chart_coverage(payload: dict[str, Any]) -> dict[str, Any]:
    charts = payload.get("charts") or {}
    if not isinstance(charts, dict):
        return {"chart_count": 0, "populated_charts": 0, "charts": {}}
    sizes = {key: len(value) for key, value in charts.items() if isinstance(value, list)}
    return {
        "chart_count": len(sizes),
        "populated_charts": sum(1 for size in sizes.values() if size > 0),
        "charts": sizes,
    }


def _first_present_number(mapping: dict[str, Any], *keys: str) -> float:
    for key in keys:
        if key in mapping and mapping.get(key) not in (None, ""):
            return _as_number(mapping.get(key))
    return 0.0


def delay_buckets_from_summary(summary: dict[str, Any] | None) -> dict[str, int]:
    summary = summary or {}
    total = int(_first_present_number(summary, "total", "total_trips"))
    on_time = int(_first_present_number(summary, "on_time", "on_time_trips"))
    delayed = int(_first_present_number(summary, "delayed", "delayed_trips"))
    cancelled = int(_first_present_number(summary, "cancelled", "canceled", "canceled_count"))
    unknown = max(0, total - on_time - delayed - cancelled)
    return {"on_time": on_time, "delayed": delayed, "cancelled": cancelled, "unknown": unknown}


def quality_from_payload(payload: dict[str, Any], warnings: list[str] | None = None) -> str:
    count = record_count(payload)
    warnings = warnings or []
    if count <= 0:
        return "empty"
    coverage = chart_coverage(payload)
    if warnings or coverage.get("chart_count", 0) > coverage.get("populated_charts", 0):
        return "partial"
    return "complete"


def build_report_meta(
    payload: dict[str, Any],
    *,
    report_type: str,
    from_date: str | None,
    to_date: str | None,
    filters: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    normalized = normalize_report_type(report_type)
    definition = report_definition(normalized)
    count = record_count(payload)
    coverage = chart_coverage(payload)
    warnings = [w for w in (warnings or []) if w]
    filters_clean = {k: v for k, v in (filters or {}).items() if v not in (None, "", "all")}
    quality = quality_from_payload(payload, warnings)
    provenance = build_provenance(
        source=definition["source"],
        freshness="historical" if count else "empty",
        quality=quality,
        count=count,
        contract=definition["contract"],
        warnings=warnings,
        notes=notes or [definition["description"]],
    )
    coverage_detail = coverage_score(records=count, chart_coverage=coverage)
    calculations = payload.get("calculations") if isinstance(payload.get("calculations"), dict) else {}
    meta = {
        "report_type": normalized,
        "canonical_report_type": definition["canonical"],
        "label": definition["label"],
        "description": definition["description"],
        "source": definition["source"],
        "from_date": from_date,
        "to_date": to_date,
        "filters": filters_clean,
        "records_considered": count,
        "records_excluded": 0,
        "coverage": coverage,
        "coverage_score": coverage_detail,
        "data_quality": quality,
        "delay_buckets": calculations.get("delay_buckets") or delay_buckets_from_summary(payload.get("summary") if isinstance(payload.get("summary"), dict) else None),
        "contract": definition["contract"],
        "explicit_report_type": True,
    }
    return merge_provenance(meta, provenance)


def enrich_report_payload(
    payload: dict[str, Any],
    *,
    report_type: str,
    from_date: str | None,
    to_date: str | None,
    filters: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    payload = dict(payload or {})
    normalized = normalize_report_type(report_type)
    definition = report_definition(normalized)
    payload.setdefault("rapport_type", normalized)
    payload.setdefault("report_type", normalized)
    payload.setdefault("report_label", definition["label"])
    payload.setdefault("report_description", definition["description"])
    payload["meta"] = build_report_meta(
        payload,
        report_type=normalized,
        from_date=from_date or payload.get("from_date"),
        to_date=to_date or payload.get("to_date"),
        filters=filters,
        warnings=warnings,
        notes=notes,
    )
    payload.setdefault("source_stats", {})
    payload["source_stats"].update({
        "primary_source": definition["source"],
        "records_considered": payload["meta"].get("records_considered", 0),
        "chart_coverage": payload["meta"].get("coverage", {}),
        "coverage_score": payload["meta"].get("coverage_score", {}),
        "data_quality": payload["meta"].get("data_quality"),
    })
    return payload


def build_legacy_report_meta(payload: dict[str, Any], *, source: str, report_type: str, from_date: str | None, to_date: str | None, route: str | None = None, train_type: str | None = None) -> dict[str, Any]:
    count = int(payload.get("total_trips") or 0)
    notes = [
        "Legacy rapportendpoint blijft beschikbaar voor compatibiliteit.",
        "Gebruik /api/reports/{type} of /api/rapport/typed voor expliciete rapporttypes.",
    ]
    if source == "personal":
        notes.append("Persoonlijke ritten hebben voorrang wanneer ze binnen de gekozen periode bestaan.")
    else:
        notes.append("Netwerkrapport gebruikt lokale TrainDB-historiek omdat er geen persoonlijke ritten in deze selectie zijn.")
    provenance = build_provenance(
        source=source,
        freshness="historical" if count else "empty",
        quality="complete" if count else "empty",
        count=count,
        contract="rapport_legacy",
        notes=notes,
    )
    return merge_provenance({
        "source": source,
        "report_type": report_type,
        "from_date": from_date,
        "to_date": to_date,
        "route": route,
        "train_type": train_type,
        "records_considered": count,
        "records_excluded": 0,
        "contract": "rapport_legacy",
        "legacy": True,
        "explicit_report_type": False,
        "source_note": notes[-1],
        "recommended_endpoint": "/api/rapport/typed",
    }, provenance)
