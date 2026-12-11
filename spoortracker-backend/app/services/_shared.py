from __future__ import annotations

from datetime import datetime
from typing import Optional

from ..cache import TTLCache  # noqa: F401  (re-export voor services)
from ..config import BEL_TZ
from ..helpers import _compute_history_summary, _norm_station_name


# Eén begrensde cache-implementatie voor de hele backend (app/cache).


def weekday_label(idx: int) -> str:
    return ["ma", "di", "wo", "do", "vr", "za", "zo"][idx] if 0 <= idx <= 6 else "—"


def normalize_service_lookup(service_id: str) -> tuple[str, str]:
    raw = (service_id or "").strip()
    collapsed = raw.upper().replace(" ", "")
    spaced = raw.upper()
    if collapsed.startswith("BE.NMBS."):
        collapsed = collapsed.replace("BE.NMBS.", "")
    if not spaced:
        spaced = collapsed
    if " " not in spaced:
        import re

        match = re.match(r"([A-Z]+)(\d+)$", collapsed)
        spaced = f"{match.group(1)} {match.group(2)}" if match else collapsed
    return collapsed, spaced


def build_distribution(
    items: list[dict],
    key_field: str,
    value_field: str = "delay_min",
    label_field: str | None = None,
    top_n: int = 8,
) -> list[dict]:
    buckets: dict[str, dict] = {}
    for item in items:
        key = item.get(key_field)
        if key in (None, ""):
            continue
        label = item.get(label_field or key_field, key)
        bucket = buckets.setdefault(str(key), {"key": key, "label": label, "count": 0, "delay_sum": 0})
        bucket["count"] += 1
        bucket["delay_sum"] += float(item.get(value_field) or 0)
    result = []
    for bucket in buckets.values():
        count = bucket["count"]
        result.append(
            {
                "key": bucket["key"],
                "label": bucket["label"],
                "count": count,
                "avg_delay_min": round(bucket["delay_sum"] / count, 1) if count else 0,
            }
        )
    result.sort(key=lambda item: (-item["count"], item["avg_delay_min"], str(item["label"])))
    return result[:top_n]


def score_reliability(summary: dict, avg_delay_min: float, peak_delay_min: float) -> int:
    total = int(summary.get("total") or 0)
    on_time = float(summary.get("pct_on_time") or 0)
    score = on_time
    score -= min(avg_delay_min * 2.2, 20)
    score -= min(peak_delay_min * 0.35, 20)
    if total < 8:
        score -= 12
    elif total < 20:
        score -= 6
    return max(0, min(100, round(score)))


def prediction_cache_key(from_station: str, to_station: str, when_dt: datetime) -> str:
    return (
        f"route_pred:{_norm_station_name(from_station)}:{_norm_station_name(to_station)}:"
        f"{when_dt.weekday()}:{when_dt.hour}"
    )


def empty_prediction(from_station: str, to_station: str, message: str) -> dict:
    return {
        "from": from_station,
        "to": to_station,
        "confidence": "low",
        "sample_size": 0,
        "predicted_delay_min": 0,
        "predicted_peak_delay_min": 0,
        "on_time_probability_pct": 0,
        "risky": False,
        "message": message,
    }


def build_route_prediction_payload(from_station: str, to_station: str, rows: list[dict], when_dt: datetime) -> dict:
    sqlite_wd = (when_dt.weekday() + 1) % 7
    hour = when_dt.hour
    total_w = 0.0
    weighted_delay = 0.0
    weighted_peak = 0.0
    weighted_ontime = 0.0
    top_types: dict[str, int] = {}

    for row in rows:
        # De repositories leveren sqlite3.Row (geen .get()); normaliseer hier
        # zodat stats-, planner- en treinvoorspelling allemaal werken.
        row = dict(row)
        delay_min = round((row["last_delay_s"] or 0) / 60, 1)
        peak_min = round((row["max_delay_s"] or 0) / 60, 1)
        weight = 1.0
        if row.get("sqlite_wd") == sqlite_wd:
            weight += 1.5
        dep_hour = row.get("dep_hour")
        if dep_hour is not None:
            delta = abs(int(dep_hour) - hour)
            if delta <= 1:
                weight += 2.0
            elif delta <= 2:
                weight += 1.2
            elif delta <= 3:
                weight += 0.6
        total_w += weight
        weighted_delay += delay_min * weight
        weighted_peak += peak_min * weight
        weighted_ontime += (1.0 if delay_min <= 3 else 0.0) * weight
        train_type = row.get("train_type") or "IC"
        top_types[train_type] = top_types.get(train_type, 0) + 1

    if total_w <= 0:
        pred = peak = 0.0
        on_time = 100
    else:
        pred = round(weighted_delay / total_w, 1)
        peak = round(weighted_peak / total_w, 1)
        on_time = round(weighted_ontime / total_w * 100)

    sample_size = len(rows)
    risky = pred >= 6 or peak >= 12 or on_time < 65
    confidence = "hoog" if sample_size >= 25 else "gemiddeld" if sample_size >= 10 else "laag"
    return {
        "from": from_station,
        "to": to_station,
        "confidence": confidence,
        "sample_size": sample_size,
        "predicted_delay_min": pred,
        "predicted_peak_delay_min": peak,
        "on_time_probability_pct": on_time,
        "risky": risky,
        "dominant_types": sorted(
            [{"type": key, "count": value} for key, value in top_types.items()],
            key=lambda item: item["count"],
            reverse=True,
        )[:3],
        "message": (
            "Route historisch vaak vertraagd in dit tijdsvenster."
            if risky
            else "Route historisch relatief betrouwbaar in dit tijdsvenster."
        ),
    }


def build_train_insights_payload(rows: list[dict], service_label: str, vehicle_key: str) -> dict:
    empty_summary = {
        "total": 0,
        "delayed": 0,
        "pct_on_time": 0,
        "avg_arrival_delay_min": 0,
        "avg_peak_delay_min": 0,
        "max_peak_delay_min": 0,
        "top_origins": [],
        "top_destinations": [],
        "types": [],
    }
    summary = _compute_history_summary(rows) if rows else empty_summary
    weekday_buckets = {i: {"count": 0, "delay_sum": 0} for i in range(7)}
    hour_buckets = {i: {"count": 0, "delay_sum": 0} for i in range(24)}
    recent = []

    for row in rows:
        try:
            weekday = datetime.fromisoformat(row.get("trip_date") or "").weekday()
        except Exception:
            weekday = None
        delay_min = round((row.get("last_delay_s") or 0) / 60)
        if weekday is not None:
            weekday_buckets[weekday]["count"] += 1
            weekday_buckets[weekday]["delay_sum"] += delay_min
        timestamp = row.get("first_dep_ts")
        if timestamp:
            try:
                hour = datetime.fromtimestamp(int(timestamp), tz=BEL_TZ).hour
                hour_buckets[hour]["count"] += 1
                hour_buckets[hour]["delay_sum"] += delay_min
            except Exception:
                pass
        if len(recent) < 20:
            recent.append(
                {
                    "trip_date": row.get("trip_date"),
                    "origin_name": row.get("origin_name") or "",
                    "dest_name": row.get("dest_name") or row.get("direction") or "",
                    "delay_min": delay_min,
                    "peak_delay_min": round((row.get("max_delay_s") or 0) / 60),
                    "shortname": row.get("shortname") or service_label,
                }
            )

    weekday_profile = []
    weekday_on_time = {i: 0 for i in range(7)}
    for row in rows:
        try:
            weekday = datetime.fromisoformat(row.get("trip_date") or "").weekday()
        except Exception:
            continue
        if round((row.get("last_delay_s") or 0) / 60) <= 3:
            weekday_on_time[weekday] = weekday_on_time.get(weekday, 0) + 1
    for weekday in range(7):
        count = weekday_buckets[weekday]["count"]
        on_time_cnt = weekday_on_time.get(weekday, 0)
        weekday_profile.append(
            {
                "weekday": weekday,
                "label": weekday_label(weekday),
                "count": count,
                "avg_delay_min": round(weekday_buckets[weekday]["delay_sum"] / count, 1) if count else 0,
                "pct_on_time": round(on_time_cnt / count * 100) if count else 0,
            }
        )
    hour_profile = []
    for hour in range(24):
        count = hour_buckets[hour]["count"]
        if count:
            hour_profile.append(
                {
                    "hour": hour,
                    "label": f"{hour:02d}:00",
                    "count": count,
                    "avg_delay_min": round(hour_buckets[hour]["delay_sum"] / count, 1),
                }
            )
    best_hour = max(hour_profile, key=lambda item: (item["count"], -item["avg_delay_min"])) if hour_profile else None
    worst_hour = max(hour_profile, key=lambda item: (item["avg_delay_min"], item["count"])) if hour_profile else None
    return {
        "service_id": service_label,
        "vehicle_key": vehicle_key,
        "summary": summary,
        "recent_trips": recent[:12],
        "weekday_profile": weekday_profile,
        "hourly_profile": hour_profile,
        "hour_profile": hour_profile,
        "best_hour": best_hour,
        "worst_hour": worst_hour,
        "data_points": len(rows),
    }
