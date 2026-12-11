from __future__ import annotations

from datetime import datetime
from typing import Optional

from ...config import BEL_TZ, now_bel
from ...deps import store, traindb
from .report_engine import build_legacy_report_meta
from .delay_policy import effective_delay_minute_values, seconds_to_minutes
from .stats_core import fmt_month


def _split_route_filter(route: Optional[str]) -> tuple[str, str] | None:
    if not route:
        return None
    normalized = route
    for delimiter in (" -> ", "\u2192", "=>"):
        normalized = normalized.replace(delimiter, "||")
    parts = [part.strip() for part in normalized.split("||") if part.strip()]
    if len(parts) != 2:
        return None
    return parts[0], parts[1]


def get_report(from_date: Optional[str], to_date: Optional[str], route: Optional[str], train_type: Optional[str]) -> dict:
    today = now_bel().strftime("%Y-%m-%d")
    personal = store.get_trips(limit=10000, from_date=from_date, to_date=to_date)
    trips = []
    if personal:
        for t in personal:
            trips.append({"departure_date": t.get("departure_date", ""), "dep_hour": int((t.get("departure_time", "08:00") or "08:00").split(":")[0]), "from_station": t.get("from_station", "?"), "to_station": t.get("to_station", "?"), "delay_minutes": effective_delay_minute_values(t.get("delay_arrival_minutes"), t.get("delay_departure_minutes"), t.get("delay_minutes")), "train_id": t.get("train_id", ""), "delay_reason": t.get("delay_reason"), "source": "personal"})
    else:
        fd = from_date or now_bel().replace(day=1).strftime("%Y-%m-%d")
        td = to_date or today
        for t in traindb.query_trips(from_date=fd, to_date=td, limit=5000):
            dep_ts = t.get("first_dep_ts")
            if dep_ts:
                dep_dt = datetime.fromtimestamp(dep_ts, tz=BEL_TZ)
                dep_date, dep_hour = dep_dt.strftime("%Y-%m-%d"), dep_dt.hour
            else:
                dep_date, dep_hour = t.get("trip_date", ""), 8
            trips.append({"departure_date": dep_date, "dep_hour": dep_hour, "from_station": t.get("origin_name") or "?", "to_station": t.get("dest_name") or t.get("direction") or "?", "delay_minutes": seconds_to_minutes(t.get("last_delay_s"), ndigits=0), "train_id": t.get("shortname") or t.get("vehicle_id", ""), "delay_reason": None, "source": "db"})
    if route:
        route_parts = _split_route_filter(route)
        if route_parts:
            origin, destination = route_parts
            trips = [t for t in trips if t.get("from_station") == origin and t.get("to_station") == destination]
    if train_type:
        trips = [t for t in trips if (t.get("train_id") or "").upper().startswith(train_type.upper())]
    monthly, routes_agg, reasons = {}, {}, {}
    for t in trips:
        ym = (t.get("departure_date") or "")[:7]
        d = int(t.get("delay_minutes") if t.get("delay_minutes") is not None else 0)
        if ym:
            monthly.setdefault(ym, {"month": ym, "label": fmt_month(ym), "total": 0, "delayed": 0, "total_delay": 0, "value": 0})
            monthly[ym]["total"] += 1
            if d > 0:
                monthly[ym]["delayed"] += 1
                monthly[ym]["total_delay"] += d
        key = f"{t.get('from_station','?')} → {t.get('to_station','?')}"
        routes_agg.setdefault(key, {"route": key, "label": key, "total": 0, "delayed": 0, "total_delay": 0, "value": 0})
        routes_agg[key]["total"] += 1
        if d > 0:
            routes_agg[key]["delayed"] += 1
            routes_agg[key]["total_delay"] += d
        r = t.get("delay_reason") or ("onbekend" if d > 0 else None)
        if r:
            reasons.setdefault(r, {"reason": r, "label": r, "value": 0})
            reasons[r]["value"] += 1
    for r in routes_agg.values():
        r["avg_delay"] = round(r["total_delay"] / r["total"], 1) if r["total"] else 0
        r["value"] = r["avg_delay"]
    for m in monthly.values():
        m["value"] = round(m["total_delay"] / m["total"], 1) if m["total"] else 0
    weekdays = [{"day": d, "label": d, "total": 0, "total_delay": 0, "value": 0} for d in ["zo", "ma", "di", "wo", "do", "vr", "za"]]
    for t in trips:
        dep = t.get("departure_date")
        if dep:
            try:
                idx = (datetime.strptime(dep, "%Y-%m-%d").weekday() + 1) % 7
                weekdays[idx]["total"] += 1
                weekdays[idx]["total_delay"] += int(t.get("delay_minutes") if t.get("delay_minutes") is not None else 0)
            except ValueError:
                pass
    for w in weekdays:
        w["value"] = round(w["total_delay"] / w["total"], 1) if w["total"] else 0
    on_time = sum(1 for t in trips if int(t.get("delay_minutes") if t.get("delay_minutes") is not None else 0) <= 0)
    light = sum(1 for t in trips if 0 < int(t.get("delay_minutes") if t.get("delay_minutes") is not None else 0) < 8)
    heavy = sum(1 for t in trips if int(t.get("delay_minutes") if t.get("delay_minutes") is not None else 0) >= 8)
    raw_trips = [{"dep_date": t.get("departure_date", ""), "dep_hour": t.get("dep_hour", 8), "delay": int(t.get("delay_minutes") if t.get("delay_minutes") is not None else 0), "from_station": t.get("from_station", "?"), "to_station": t.get("to_station", "?"), "train_id": t.get("train_id", "")} for t in trips]
    data_source = "personal" if personal else "national_db"
    source_note = "Persoonlijke ritten hebben voorrang wanneer ze binnen de gekozen periode bestaan." if personal else "Netwerkrapport gebruikt lokale TrainDB-historiek omdat er geen persoonlijke ritten in deze selectie zijn."
    return {
        "total_trips": len(trips),
        "data_source": data_source,
        "meta": build_legacy_report_meta(
            {"total_trips": len(trips)},
            source=data_source,
            report_type="personal" if personal else "network",
            from_date=from_date,
            to_date=to_date,
            route=route,
            train_type=train_type,
        ),
        "monthly": sorted(monthly.values(), key=lambda x: x["month"]),
        "routes": sorted(routes_agg.values(), key=lambda x: x["total_delay"], reverse=True)[:20],
        "reasons": sorted(reasons.values(), key=lambda x: -x["value"])[:15],
        "weekdays": weekdays,
        "status_counts": {"on_time": on_time, "light_delay": light, "heavy_delay": heavy},
        "raw_trips": raw_trips,
    }
