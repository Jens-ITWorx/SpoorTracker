"""Service layer for trip and history endpoints."""
from __future__ import annotations

import csv
import concurrent.futures
import io
import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import BackgroundTasks, HTTPException
from fastapi.responses import StreamingResponse

from ..config import EXPORT_MAX_ROWS, now_bel
from ..helpers import _compute_history_summary
from ..repositories import trips as trips_repository
from ..triplogic import build_trip_alerts, compute_connection_risk, enrich_trip, valid_trip_id
from ..services.external_service import get_trip_alternatives as build_trip_alternatives, refresh_trip_delay
from ..services.stats.delay_policy import first_present, trip_destination_delay_expr

log = logging.getLogger("spoortrack")


def _fmt_month(ym: str) -> str:
    months = ["jan","feb","mrt","apr","mei","jun","jul","aug","sep","okt","nov","dec"]
    try:
        y, m = ym.split("-")
        return f"{months[int(m)-1]} '{y[2:]}"
    except Exception:
        return ym


async def trigger_backfill(days: int = 3, background_tasks: BackgroundTasks | None = None):
    traindb = trips_repository.require_traindb()
    from app.poller import backfill_missing_vehicles
    from app.irail import fetch_vehicle_raw as _fvr

    async def _do():
        count = await backfill_missing_vehicles(_fvr, traindb, days_back=days)
        log.info("Manuele backfill: %s trips bijgewerkt", count)

    if background_tasks:
        background_tasks.add_task(_do)
        return {"status": "started", "days": days}
    return {"status": "not_run", "reason": "geen background_tasks"}


def get_history(
    from_dt: Optional[str] = None,
    to_dt: Optional[str] = None,
    station: Optional[str] = None,
    train_id: Optional[str] = None,
    train_type: Optional[str] = None,
    origin: Optional[str] = None,
    destination: Optional[str] = None,
    time_from: Optional[str] = None,
    time_to: Optional[str] = None,
    weekday: Optional[int] = None,
    min_delay: Optional[int] = None,
    max_delay: Optional[int] = None,
    delayed_only: bool = False,
    include_recovered: bool = False,
    sort_by: str = 'date_desc',
    limit: int = 200,
    offset: int = 0,
    recovered_only: bool = False,
    has_composition: bool | None = None,
    min_stop_count: int | None = None,
    section: str = "full",
    canceled_only: bool = False,
):
    min_s = int(min_delay * 60) if min_delay is not None else None
    max_s = int(max_delay * 60) if max_delay is not None else None
    filters = dict(
        from_date=from_dt, to_date=to_dt, station_name=station,
        vehicle_id=train_id, train_type=train_type,
        origin=origin, destination=destination,
        time_from=time_from, time_to=time_to,
        weekday=weekday, min_delay_s=min_s, max_delay_s=max_s,
        delayed_only=delayed_only, include_recovered=include_recovered,
        recovered_only=recovered_only, has_composition=has_composition,
        min_stop_count=min_stop_count,
        canceled_only=canceled_only,
    )
    if section == "summary":
        return {"summary": trips_repository.summary_full_filtered(**filters, include_train_search=True)}

    # Count, page rows and KPI summary are independent read-only queries. Run
    # them concurrently so a large history page waits for the slowest scan,
    # rather than stacking three database scans before anything can render.
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        total_future = executor.submit(trips_repository.count_trips_full, **filters)
        rows_future = executor.submit(
            trips_repository.query_trips,
            **filters,
            sort_order=sort_by,
            limit=limit,
            offset=offset,
        )
        summary_future = executor.submit(
            trips_repository.summary_full_filtered, **filters, include_train_search=True,
        ) if section == "full" else None
        total_count = total_future.result()
        rows = rows_future.result()
        summary = summary_future.result() if summary_future else None
    has_more = (offset + len(rows)) < total_count
    canonical_routes = trips_repository.canonical_origin_dest_bulk([
        str(row.get("trip_id") or "") for row in rows if row.get("trip_id")
    ])
    for r in rows:
        canonical = canonical_routes.get(str(r.get("trip_id") or ""), {})
        canonical_origin = canonical.get("origin_name") or ""
        canonical_dest = canonical.get("dest_name") or r.get("direction", "") or ""
        # Older rows may expose t.direction as both origin and destination when
        # the origin station join fails. Prefer ordered stop endpoints for route
        # labels so boards/history never show the destination as departure.
        if (not r.get("origin_name")) or (r.get("origin_name") == r.get("dest_name")) or (r.get("origin_name") == r.get("direction")):
            r["origin_name"] = canonical_origin
        if (not r.get("dest_name")) or (r.get("dest_name") == r.get("origin_name")):
            r["dest_name"] = canonical_dest
        # Ritten met maar één gekende halte krijgen anders "X -> X" als route;
        # laat de herkomst dan leeg zodat de UI "richting X" kan tonen.
        if r.get("origin_name") and r.get("origin_name") == r.get("dest_name"):
            r["origin_name"] = ""
    return {
        "total": total_count,
        "offset": offset,
        "limit": limit,
        "has_more": has_more,
        "rows": rows,
        **({"summary": summary, "db_stats": trips_repository.traindb_stats()} if section == "full" else {}),
    }


def get_history_stats():
    return trips_repository.traindb_stats()


def _history_export_rows(filters, limit):
    min_delay = filters.get('min_delay')
    max_delay = filters.get('max_delay')
    min_s = int(min_delay * 60) if min_delay is not None else None
    max_s = int(max_delay * 60) if max_delay is not None else None
    return trips_repository.query_trips(
        from_date=filters.get('from_dt'), to_date=filters.get('to_dt'),
        station_name=filters.get('station'), train_type=filters.get('train_type'),
        vehicle_id=filters.get('train_id'),
        origin=filters.get('origin'), destination=filters.get('destination'),
        time_from=filters.get('time_from'), time_to=filters.get('time_to'),
        weekday=filters.get('weekday'), min_delay_s=min_s, max_delay_s=max_s,
        delayed_only=filters.get('delayed_only', False),
        include_recovered=filters.get('include_recovered', False),
        recovered_only=filters.get('recovered_only', False),
        canceled_only=filters.get('canceled_only', False),
        limit=limit,
    )


def export_history_csv(**kwargs):
    rows = _history_export_rows(kwargs, 50000)
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=[
        "vehicle_id", "shortname", "train_type", "trip_date",
        "origin_name", "dest_name", "direction",
        "max_delay_s", "last_delay_s", "worst_stop_name", "poll_count"
    ], extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return StreamingResponse(iter([out.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=spoortrack-historiek.csv"})


def export_history_xlsx(**kwargs):
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError:
        raise HTTPException(500, "openpyxl niet geïnstalleerd — voeg toe aan requirements.txt")
    rows = _history_export_rows(kwargs, EXPORT_MAX_ROWS)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Historiek"
    headers = [
        "Voertuig", "Kort", "Type", "Datum", "Van", "Naar", "Richting",
        "Piekvertraging (s)", "Eindvertraging (s)", "Slechtste halte", "Polls"
    ]
    keys = [
        "vehicle_id", "shortname", "train_type", "trip_date", "origin_name", "dest_name", "direction",
        "max_delay_s", "last_delay_s", "worst_stop_name", "poll_count"
    ]
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    thin = Side(style="thin", color="D9D9D9")
    for idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for row in rows:
        ws.append([row.get(k) for k in keys])
    for column_cells in ws.columns:
        length = max(len(str(cell.value or "")) for cell in column_cells)
        ws.column_dimensions[get_column_letter(column_cells[0].column)].width = min(max(length + 2, 12), 28)
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return StreamingResponse(out, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": 'attachment; filename="spoortrack-historiek.xlsx"'})


def get_trip_stops(trip_id: int):
    """Return haltegegevens for history details.

    Some older historical rows only have canonical origin/destination on the trip
    record while stop snapshots were not retained. In that case we return a small
    derived route instead of letting the frontend show an empty trajectory.
    """
    stops = trips_repository.get_trip_stops(trip_id)
    if stops:
        return stops
    canonical = {}
    try:
        canonical = trips_repository.require_traindb().canonical_trip_full(str(trip_id)) or {}
    except Exception:
        canonical = {}
    derived = []
    origin = canonical.get("origin_name")
    dest = canonical.get("dest_name")
    if origin:
        derived.append({
            "trip_id": trip_id,
            "stop_seq": 0,
            "standard_name": origin,
            "station": origin,
            "sched_dep_ts": canonical.get("first_dep_ts"),
            "departure_delay": first_present(canonical.get("current_delay_s"), canonical.get("last_delay_s"), default=0),
            "left_station": 1,
            "derived": True,
            "role": "origin",
        })
    if dest and dest != origin:
        derived.append({
            "trip_id": trip_id,
            "stop_seq": 9999,
            "standard_name": dest,
            "station": dest,
            "sched_arr_ts": canonical.get("last_arr_ts"),
            "arrival_delay": first_present(canonical.get("last_delay_s"), default=0),
            "left_station": 1,
            "derived": True,
            "role": "destination",
        })
    return derived


def get_history_map(from_date: Optional[str] = None, to_date: Optional[str] = None):
    rows = trips_repository.query_trips(from_date=from_date, to_date=to_date, limit=5000)
    features = []
    for r in rows:
        if r.get('last_lat') is None or r.get('last_lon') is None:
            continue
        features.append({
            'type': 'Feature',
            'geometry': {'type': 'Point', 'coordinates': [r['last_lon'], r['last_lat']]},
            'properties': r,
        })
    return {'type': 'FeatureCollection', 'features': features, 'count': len(features)}


def get_trips(from_date: Optional[str] = None, to_date: Optional[str] = None):
    trips = trips_repository.get_trips(limit=5000, from_date=from_date, to_date=to_date)
    items = [enrich_trip(t) for t in trips if t]
    return {'trips': items, 'count': len(items)}


def get_db_routes(from_date: Optional[str] = None, to_date: Optional[str] = None):
    now = now_bel()
    from_d = from_date or (now - timedelta(days=90)).strftime("%Y-%m-%d")
    to_d = to_date or now.strftime("%Y-%m-%d")
    rows = trips_repository.get_monthly_routes(from_d, to_d)
    return {
        'routes': [{
            'month': r['month'],
            'month_label': _fmt_month(r['month']),
            'origin': r['origin_name'] or 'Onbekend',
            'destination': r['dest_name'] or r['direction'] or 'Onbekend',
            'train_type': r['train_type'] or 'Onbekend',
            'trips': r['trips'],
            'avg_delay_min': round((r['avg_delay_s'] or 0) / 60, 1),
            'max_delay_min': round((r['max_delay_s'] or 0) / 60, 1),
            'operational_trips': (r['on_time'] or 0) + (r['delayed'] or 0),
            'pct_on_time': round((r['on_time'] or 0) / ((r['on_time'] or 0) + (r['delayed'] or 0)) * 100) if ((r['on_time'] or 0) + (r['delayed'] or 0)) else 0,
        } for r in rows],
        'count': len(rows),
        'from_date': from_d,
        'to_date': to_d,
    }


def get_stats():
    return trips_repository.summary_agg("2000-01-01", date.today().isoformat())


def get_daybook(from_date: Optional[str] = None, to_date: Optional[str] = None, train_type: Optional[str] = None, granularity: str = "month"):
    rows = trips_repository.query_trips(from_date=from_date, to_date=to_date, train_type=train_type, limit=50000)
    if granularity not in ("day", "week", "month", "year"):
        granularity = "month"
    by_period: dict[str, dict] = {}
    for r in rows:
        d = r.get("trip_date") or ""
        try:
            dt = datetime.strptime(d, "%Y-%m-%d")
        except Exception:
            continue
        if granularity == "day":
            key, label = d, d
        elif granularity == "week":
            y, w, _ = dt.isocalendar()
            key, label = f"{y}-W{w:02d}", f"week {w:02d} ({y})"
        elif granularity == "year":
            key = label = f"{dt.year}"
        else:
            key, label = f"{dt.year}-{dt.month:02d}", _fmt_month(f"{dt.year}-{dt.month:02d}")
        entry = by_period.setdefault(key, {
            "period": key, "label": label, "trips": 0, "operational_trips": 0,
            "canceled": 0, "on_time": 0, "delayed": 0, "delay_minutes": 0.0,
            "days_active": set(), "routes": {}, "train_types": {},
        })
        delay = round((r.get("last_delay_s") or 0) / 60)
        canceled = bool(r.get("canceled") or r.get("cancelled"))
        route = f"{r.get('origin_name') or 'Onbekend'} → {r.get('dest_name') or r.get('direction') or 'Onbekend'}"
        tt = r.get("train_type") or "?"
        entry["trips"] += 1
        entry["days_active"].add(d)
        entry["routes"][route] = entry["routes"].get(route, 0) + 1
        entry["train_types"][tt] = entry["train_types"].get(tt, 0) + 1
        if canceled:
            entry["canceled"] += 1
        else:
            entry["operational_trips"] += 1
            entry["delay_minutes"] += delay
            if delay > 0:
                entry["delayed"] += 1
            else:
                entry["on_time"] += 1
    periods = []
    total_delay = total_trips = total_operational = total_delayed = 0
    for key in sorted(by_period.keys()):
        e = by_period[key]
        total_delay += e["delay_minutes"]
        total_trips += e["trips"]
        total_operational += e["operational_trips"]
        total_delayed += e["delayed"]
        e["top_route"] = max(e["routes"].items(), key=lambda kv: kv[1])[0] if e["routes"] else None
        e["top_type"] = max(e["train_types"].items(), key=lambda kv: kv[1])[0] if e["train_types"] else None
        e["routes"] = sorted([{"route": k, "count": v} for k, v in e["routes"].items()], key=lambda x: -x["count"])[:5]
        e["pct_on_time"] = round(e["on_time"] / e["operational_trips"] * 100) if e["operational_trips"] else 0
        e["avg_delay"] = round(e["delay_minutes"] / e["operational_trips"], 1) if e["operational_trips"] else 0
        e["days_active"] = len(e["days_active"])
        periods.append(e)
    worst = max(periods, key=lambda p: p["avg_delay"], default=None)
    best = min((p for p in periods if p["trips"] >= 2), key=lambda p: p["avg_delay"], default=None)
    return {
        "periods": periods,
        "count": len(periods),
        "granularity": granularity,
        "total_delay_minutes": total_delay,
        "total_trips": total_trips,
        "operational_trips": total_operational,
        "total_delayed": total_delayed,
        "pct_on_time": round((total_operational - total_delayed) / total_operational * 100) if total_operational else 0,
        "worst_period": worst["period"] if worst else None,
        "best_period": best["period"] if best else None,
    }


def get_history_daybook(from_date: Optional[str] = None, to_date: Optional[str] = None, granularity: str = "week", train_type: Optional[str] = None):
    traindb = trips_repository.require_traindb()
    now = now_bel()
    from_d = from_date or (now - timedelta(days=90)).strftime("%Y-%m-%d")
    to_d = to_date or now.strftime("%Y-%m-%d")
    fmt_map = {"day": "%Y-%m-%d", "week": "%Y-W%W", "month": "%Y-%m", "year": "%Y"}
    fmt = fmt_map.get(granularity, "%Y-%m-%d")
    with traindb._conn() as conn:
        rows = conn.execute(f"""
            SELECT
                strftime('{fmt}', t.trip_date)              AS period,
                COUNT(DISTINCT t.trip_id)                   AS trips,
                SUM(CASE WHEN COALESCE(t.canceled, 0) = 0 AND NOT (COALESCE(ls.dep_canceled, 0) OR COALESCE(ls.arr_canceled, 0))
                         THEN 1 ELSE 0 END)                 AS operational_trips,
                SUM(CASE WHEN COALESCE(t.canceled, 0) = 0 AND NOT (COALESCE(ls.dep_canceled, 0) OR COALESCE(ls.arr_canceled, 0))
                              AND MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0) <= 0
                         THEN 1 ELSE 0 END)                 AS on_time,
                SUM(CASE WHEN COALESCE(t.canceled, 0) = 0 AND NOT (COALESCE(ls.dep_canceled, 0) OR COALESCE(ls.arr_canceled, 0))
                              AND MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0) > 0
                         THEN 1 ELSE 0 END)                 AS delayed,
                ROUND(AVG(CASE WHEN COALESCE(t.canceled, 0) = 0 AND NOT (COALESCE(ls.dep_canceled, 0) OR COALESCE(ls.arr_canceled, 0))
                         THEN MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0) END)/60.0,1)
                                                            AS avg_delay_min,
                ROUND(MAX(CASE WHEN COALESCE(t.canceled, 0) = 0 AND NOT (COALESCE(ls.dep_canceled, 0) OR COALESCE(ls.arr_canceled, 0))
                         THEN MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0) ELSE 0 END)/60.0,0)
                                                            AS max_delay_min,
                SUM(CASE WHEN COALESCE(t.canceled, 0) = 0 AND NOT (COALESCE(ls.dep_canceled, 0) OR COALESCE(ls.arr_canceled, 0))
                         THEN MAX(COALESCE(ls.arrival_delay, 0), COALESCE(ls.departure_delay, 0), 0)/60.0 ELSE 0 END)
                                                            AS total_delay_min
            FROM trips t
            JOIN trip_stops ls ON ls.trip_id = t.trip_id
                AND ls.stop_seq = (SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
            WHERE t.trip_date BETWEEN ? AND ?
              AND (? IS NULL OR t.train_type = ?)
            GROUP BY period
            ORDER BY period ASC
        """, (from_d, to_d, train_type, train_type)).fetchall()
    periods = []
    total_trips = total_operational = total_delayed = total_delay = 0
    for r in rows:
        row = dict(r)
        t = row["trips"] or 0
        operational = row["operational_trips"] or 0
        delayed = row["delayed"] or 0
        total_trips += t
        total_operational += operational
        total_delayed += delayed
        total_delay += row.get("total_delay_min") or 0
        row["pct_on_time"] = round((operational - delayed) / operational * 100) if operational else 0
        periods.append(row)
    worst = max(periods, key=lambda p: p.get("avg_delay_min") or 0, default=None)
    best = min((p for p in periods if (p.get("trips") or 0) >= 2), key=lambda p: p.get("avg_delay_min") or 0, default=None)
    return {
        "periods": periods,
        "count": len(periods),
        "granularity": granularity,
        "from_date": from_d,
        "to_date": to_d,
        "total_trips": total_trips,
        "operational_trips": total_operational,
        "total_delayed": total_delayed,
        "total_delay_min": round(total_delay, 1),
        "pct_on_time": round((total_operational - total_delayed) / total_operational * 100) if total_operational else 0,
        "worst_period": worst["period"] if worst else None,
        "best_period": best["period"] if best else None,
    }


def get_trip_alerts(limit: int = 50):
    trips = trips_repository.get_trips(limit=1000)
    trips = [t for t in trips if t and t.get('status') in ('upcoming', 'boarding', 'active')]
    items = []
    for t in trips:
        t['missed_connection_risk'] = compute_connection_risk(t)
        alerts = build_trip_alerts(t)
        if alerts:
            items.append({'trip_id': t['id'], 'train_id': t.get('train_id'), 'from_station': t.get('from_station'), 'to_station': t.get('to_station'), 'departure_date': t.get('departure_date'), 'departure_time': t.get('departure_time'), 'status': t.get('status'), 'alerts': alerts})
    items.sort(key=lambda x: {'critical': 0, 'warning': 1, 'info': 2}.get(x['alerts'][0]['level'], 3))
    return {'alerts': items[:limit], 'count': len(items)}


def export_json(from_date: Optional[str] = None, to_date: Optional[str] = None):
    trips = trips_repository.get_trips(limit=10000, from_date=from_date, to_date=to_date)
    valid = [t for t in trips if t]
    payload = json.dumps({'trips': valid, 'count': len(valid)}, ensure_ascii=False, indent=2)
    return StreamingResponse(iter([payload]), media_type='application/json', headers={'Content-Disposition': 'attachment; filename=spoortrack-ritten.json'})


def get_trip(trip_id: str):
    if not valid_trip_id(trip_id):
        raise HTTPException(400, "Ongeldige trip id")
    trip = trips_repository.get_trip(trip_id)
    if not trip:
        raise HTTPException(404, "Niet gevonden")
    return trip


def add_trip(trip: dict):
    trip.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    trip.setdefault("source", "handmatig")
    trip = enrich_trip(trip)
    existing = trips_repository.find_by_signature(trip.get('signature', ''))
    if existing:
        return {"status": "duplicate", "trip": existing}
    trips_repository.save_trip(trip)
    return {"status": "ok", "trip": trip}


def delete_trip(trip_id: str):
    if not valid_trip_id(trip_id):
        raise HTTPException(400, "Ongeldige trip id")
    if not trips_repository.delete_trip(trip_id):
        raise HTTPException(404, "Niet gevonden")
    return {"status": "deleted"}


async def refresh_delays():
    today = date.today().isoformat()
    candidates = trips_repository.get_trips(limit=500)
    candidates = [t for t in candidates if t and t.get('status') in ('upcoming', 'boarding', 'active', 'arrived')]
    updated = 0
    for trip in candidates:
        dep = trip.get("departure_date", "")
        if dep > today:
            continue
        trip, changed = await refresh_trip_delay(trip)
        if changed:
            trips_repository.save_trip(trip)
            updated += 1
    return {"status": "ok", "updated": updated}


async def get_trip_alternatives(trip_id: str, limit: int = 5):
    return await build_trip_alternatives(trip_id, limit)


def export_csv(from_date: Optional[str] = None, to_date: Optional[str] = None):
    trips = trips_repository.get_trips(limit=10000, from_date=from_date, to_date=to_date)
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=[
        "departure_date","departure_time","arrival_date","arrival_time","train_id","from_station","to_station",
        "platform","platform_planned","platform_actual","delay_minutes","delay_departure_minutes","delay_arrival_minutes",
        "delay_reason","status","source","note","missed_connection_risk","connection_buffer_minutes",
    ], extrasaction="ignore")
    writer.writeheader()
    writer.writerows(trips)
    return StreamingResponse(iter([out.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=spoortrack-ritten.csv"})


def get_rapport(from_date: str = None, to_date: str = None, granularity: str = "month") -> dict:
    """
    Rapport-data voor chart-componenten in de frontend.
    Geeft monthly[] en weekdays[] terug met label, trips, pct_on_time, avg_delay.
    """
    from datetime import timedelta
    from ..config import now_bel
    if not from_date:
        from_date = (now_bel() - timedelta(days=180)).strftime("%Y-%m-%d")
    if not to_date:
        to_date = now_bel().strftime("%Y-%m-%d")
    traindb = trips_repository.require_traindb()

    monthly = []
    weekdays_map = {0:"Maandag",1:"Dinsdag",2:"Woensdag",3:"Donderdag",4:"Vrijdag",5:"Zaterdag",6:"Zondag"}
    weekdays_agg = {i: {"trips":0,"operational_trips":0,"on_time":0,"total_delay":0} for i in range(7)}

    try:
        dest_delay_expr = trip_destination_delay_expr("t", "s")
        with traindb._conn() as conn:
            # Monthly aggregation
            rows = conn.execute(f"""
                SELECT
                    strftime('%Y-%m', t.trip_date) AS month,
                    COUNT(*) AS trips,
                    SUM(CASE WHEN COALESCE(t.canceled, 0) = 0 THEN 1 ELSE 0 END) AS operational_trips,
                    SUM(CASE WHEN COALESCE(t.canceled, 0) = 0 AND {dest_delay_expr} <= 0 THEN 1 ELSE 0 END) AS on_time,
                    ROUND(AVG(CASE WHEN COALESCE(t.canceled, 0) = 0 THEN {dest_delay_expr} END) / 60.0, 1) AS avg_delay,
                    SUM(CASE WHEN COALESCE(t.canceled, 0) = 1 THEN 1 ELSE 0 END) AS canceled_count
                FROM trips t
                WHERE t.trip_date >= ? AND t.trip_date <= ?
                GROUP BY month
                ORDER BY month ASC
            """, (from_date, to_date)).fetchall()

            months = ["jan","feb","mrt","apr","mei","jun","jul","aug","sep","okt","nov","dec"]
            for r in rows:
                ym = r["month"]
                try:
                    y, m = ym.split("-")
                    label = f"{months[int(m)-1]} '{y[2:]}"
                except Exception:
                    label = ym
                monthly.append({
                    "month": ym,
                    "label": label,
                    "trips": r["trips"],
                    "on_time": r["on_time"],
                    "operational_trips": r["operational_trips"],
                    "pct_on_time": round(r["on_time"] / r["operational_trips"] * 100, 1) if r["operational_trips"] else 0,
                    "avg_delay": float(r["avg_delay"] or 0),
                    "canceled_count": r["canceled_count"],
                    "value": float(r["avg_delay"] or 0),
                })

            # Weekday aggregation (SQLite: 0=Sunday, so we remap)
            wd_rows = conn.execute(f"""
                SELECT
                    CAST(strftime('%w', t.trip_date) AS INTEGER) AS sqlite_wd,
                    COUNT(*) AS trips,
                    SUM(CASE WHEN COALESCE(t.canceled, 0) = 0 THEN 1 ELSE 0 END) AS operational_trips,
                    SUM(CASE WHEN COALESCE(t.canceled, 0) = 0 AND {dest_delay_expr} <= 0 THEN 1 ELSE 0 END) AS on_time,
                    ROUND(AVG(CASE WHEN COALESCE(t.canceled, 0) = 0 THEN {dest_delay_expr} END) / 60.0, 1) AS avg_delay
                FROM trips t
                WHERE t.trip_date >= ? AND t.trip_date <= ?
                GROUP BY sqlite_wd
            """, (from_date, to_date)).fetchall()

            for r in wd_rows:
                # SQLite: 0=Sun, 1=Mon...6=Sat; remap to Mon=0
                iso_wd = (r["sqlite_wd"] - 1) % 7
                weekdays_agg[iso_wd]["trips"] += r["trips"]
                weekdays_agg[iso_wd]["operational_trips"] += r["operational_trips"]
                weekdays_agg[iso_wd]["on_time"] += r["on_time"]
                weekdays_agg[iso_wd]["total_delay"] += float(r["avg_delay"] or 0) * r["operational_trips"]

    except Exception as e:
        log.warning(f"get_rapport query error: {e}")

    weekdays = []
    for i in range(7):
        agg = weekdays_agg[i]
        t = agg["trips"]
        operational = agg["operational_trips"]
        weekdays.append({
            "day": str(i),
            "label": weekdays_map[i],
            "trips": t,
            "operational_trips": operational,
            "pct_on_time": round(agg["on_time"] / operational * 100, 1) if operational else 0,
            "avg_delay": round(agg["total_delay"] / operational, 1) if operational else 0,
            "value": round(agg["total_delay"] / operational, 1) if operational else 0,
        })

    # Summary stats
    all_trips = sum(r["trips"] for r in monthly)
    all_operational = sum(r["operational_trips"] for r in monthly)
    all_on_time = sum(r["on_time"] for r in monthly)
    all_canceled = sum(r["canceled_count"] for r in monthly)
    total_delay = sum(r["avg_delay"] * r["operational_trips"] for r in monthly)

    summary = {
        "total_trips": all_trips,
        "operational_trips": all_operational,
        "pct_on_time": round(all_on_time / all_operational * 100, 1) if all_operational else 0,
        "avg_delay": round(total_delay / all_operational, 1) if all_operational else 0,
        "canceled_count": all_canceled,
    }

    return {
        "monthly": monthly,
        "weekdays": weekdays,
        "summary": summary,
        "from_date": from_date,
        "to_date": to_date,
    }
