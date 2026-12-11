from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import json

from fastapi import HTTPException

from ..config import now_bel
from ..deps import profile_store, store
from ..triplogic import enrich_trip
from .stats.delay_policy import first_present


USER_TRIP_STATUS_LABELS = {
    "planned": "Gepland",
    "upcoming": "Gepland",
    "active": "Actief",
    "boarding": "Instappen",
    "completed": "Voltooid",
    "cancelled": "Geannuleerd",
    "canceled": "Geannuleerd",
    "incomplete": "Onvolledig",
}


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _first_text(*values: Any) -> str:
    for value in values:
        text = _clean_text(value)
        if text:
            return text
    return ""


def _time_display(value: Any) -> str:
    text = _clean_text(value)
    if not text:
        return ""
    if "T" in text and len(text) >= 16:
        return text[11:16]
    if len(text) >= 5 and text[2:3] == ":":
        return text[:5]
    return text[:16]


def _json_dumps(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return None


def _json_loads(value: Any, fallback: Any) -> Any:
    if value in (None, ""):
        return fallback
    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str):
        return fallback
    try:
        parsed = json.loads(value)
        return parsed if parsed is not None else fallback
    except Exception:
        return fallback


def _normalise_trip_segments(value: Any) -> list[dict[str, Any]]:
    raw = _json_loads(value, [])
    if not isinstance(raw, list):
        return []
    segments: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        runtime = item.get("runtime_train") if isinstance(item.get("runtime_train"), dict) else {}
        segment = {
            "segment_index": item.get("segment_index") or item.get("index") or index + 1,
            "from": _first_text(item.get("from"), item.get("origin"), item.get("origin_name")),
            "to": _first_text(item.get("to"), item.get("destination"), item.get("destination_name")),
            "departure_time": _first_text(item.get("departure_time"), item.get("departureTime"), item.get("departure")),
            "arrival_time": _first_text(item.get("arrival_time"), item.get("arrivalTime"), item.get("arrival")),
            "train_id": _first_text(item.get("train_id"), item.get("vehicle_id"), runtime.get("id")),
            "train_number": _first_text(item.get("train_number"), item.get("trainNumber"), item.get("id"), runtime.get("shortname")),
            "train_type": _first_text(item.get("train_type"), item.get("trainType"), item.get("type")),
            "platform": _first_text(item.get("platform"), item.get("platform_origin"), item.get("departure_platform")),
            "delay_minutes": first_present(item.get("delay_minutes"), item.get("departure_delay_min"), item.get("delayMinutes"), runtime.get("delay_minutes"), default=0),
            "wait_min": item.get("wait_min"),
            "connection_risk": item.get("connection_risk") or item.get("risk"),
            "transfer_score": item.get("transfer_score"),
            "runtime_matched": bool(runtime or item.get("runtime_matched")),
        }
        segment = {key: val for key, val in segment.items() if val not in (None, "", [])}
        segments.append(segment)
    return segments


def _normalise_planner_score(value: Any) -> dict[str, Any]:
    score = _json_loads(value, {})
    if not isinstance(score, dict):
        return {}
    components = score.get("components") if isinstance(score.get("components"), dict) else {}
    overall = score.get("overall", score.get("score", score.get("reliability_score")))
    try:
        overall_num = max(0, min(100, round(float(overall))))
    except Exception:
        overall_num = None
    result = dict(score)
    if overall_num is not None:
        result["overall"] = overall_num
    if components:
        result["components"] = components
    return result


def _normalise_trip_input(trip: dict[str, Any]) -> dict[str, Any]:
    """Accept UI aliases and persist canonical user_trip columns.

    Older frontend forms used origin/destination/departure_time/note while the
    current Trips page posts origin_name/destination_name/planned_departure/notes.
    Keeping this mapping server-side prevents silent data loss when a client sends
    one of the accepted shapes.
    """
    normalised = dict(trip or {})
    alias_map = {
        "origin": "origin_name",
        "from": "origin_name",
        "from_station": "origin_name",
        "destination": "destination_name",
        "dest_name": "destination_name",
        "to": "destination_name",
        "to_station": "destination_name",
        "departure_time": "planned_departure",
        "departure": "planned_departure",
        "arrival_time": "planned_arrival",
        "arrival": "planned_arrival",
        "date": "trip_date",
        "note": "notes",
        "train_id": "vehicle_id",
        "legs": "segments",
        "connection_segments": "segments",
        "score": "planner_score",
        "scorecard": "planner_score",
        "search_context": "planner_context",
    }
    for src, dst in alias_map.items():
        if src in normalised and dst not in normalised:
            normalised[dst] = normalised[src]
    if normalised.get("status") in (None, ""):
        normalised["status"] = "planned"
    if normalised.get("source") in (None, ""):
        normalised["source"] = "manual"
    if "segments" in normalised and "segments_json" not in normalised:
        normalised["segments_json"] = _json_dumps(_normalise_trip_segments(normalised.get("segments")))
    if "planner_score" in normalised and "score_json" not in normalised:
        normalised["score_json"] = _json_dumps(_normalise_planner_score(normalised.get("planner_score")))
    if "score" in normalised and "score_json" not in normalised:
        normalised["score_json"] = _json_dumps(_normalise_planner_score(normalised.get("score")))
    if "planner_context" in normalised and "planner_context_json" not in normalised:
        normalised["planner_context_json"] = _json_dumps(normalised.get("planner_context"))
    return normalised


def present_user_trip(row: dict[str, Any]) -> dict[str, Any]:
    item = dict(row or {})
    origin = _first_text(item.get("origin_name"), item.get("origin"), item.get("from_station"), item.get("from"))
    destination = _first_text(item.get("destination_name"), item.get("destination"), item.get("dest_name"), item.get("to"), item.get("direction"))
    vehicle_id = _first_text(item.get("vehicle_id"), item.get("train_id"), item.get("train_number"))
    train_number = _first_text(item.get("train_number"), vehicle_id.replace("BE.NMBS.", "") if vehicle_id else "")
    trip_date = _first_text(item.get("trip_date"), item.get("date"))
    departure = _first_text(item.get("planned_departure"), item.get("departure_time"), item.get("actual_departure"))
    arrival = _first_text(item.get("planned_arrival"), item.get("arrival_time"), item.get("actual_arrival"))
    status = _first_text(item.get("status"), "completed").lower()
    if status == "canceled":
        status = "cancelled"
    segments = _normalise_trip_segments(item.get("segments_json") or item.get("segments"))
    score = _normalise_planner_score(item.get("score_json") or item.get("planner_score") or item.get("score"))
    planner_context = _json_loads(item.get("planner_context_json") or item.get("planner_context"), {})
    if not isinstance(planner_context, dict):
        planner_context = {}

    missing: dict[str, str] = {}
    if not origin:
        missing["origin"] = "Geen vertrekstation opgeslagen voor deze persoonlijke rit."
    if not destination:
        missing["destination"] = "Geen bestemming opgeslagen voor deze persoonlijke rit."
    if not trip_date and not departure and not arrival:
        missing["timing"] = "Geen datum of tijd opgeslagen voor deze rit."
    if not vehicle_id and not train_number:
        missing["train_reference"] = "Geen gekoppeld treinnummer of voertuig-ID beschikbaar."
    if item.get("source") == "planner" and not segments:
        missing["segments"] = "Deze opgeslagen plannerit bevat nog geen volledige segmenttimeline."

    route_complete = bool(origin and destination)
    timing_complete = bool(trip_date or departure or arrival)
    train_linked = bool(vehicle_id or train_number)
    is_complete = route_complete and timing_complete
    has_any_trip_context = bool(origin or destination or timing_complete or train_linked)
    completeness = "complete" if is_complete else ("partial" if has_any_trip_context else "minimal")
    if not is_complete and status not in {"cancelled", "active", "planned"}:
        status = "incomplete"

    messages = [
        {"section": key, "severity": "info", "message": value}
        for key, value in missing.items()
    ]
    item.update({
        "domain_type": "user_trip",
        "domain_label": "Persoonlijke rit",
        "origin_name": origin,
        "destination_name": destination,
        "vehicle_id": vehicle_id,
        "train_number": train_number,
        "trip_date": trip_date,
        "planned_departure": departure,
        "planned_arrival": arrival,
        "departure_display": _time_display(departure),
        "arrival_display": _time_display(arrival),
        "route_label": f"{origin} → {destination}" if origin and destination else (origin or destination or "Onvolledige rit"),
        "train_label": train_number or (vehicle_id.replace("BE.NMBS.", "") if vehicle_id else "Geen trein gekoppeld"),
        "status": status,
        "status_label": USER_TRIP_STATUS_LABELS.get(status, status.title()),
        "lifecycle": status,
        "completeness": completeness,
        "availability": {
            "route": route_complete,
            "timing": timing_complete,
            "train_reference": train_linked,
            "notes": bool(_clean_text(item.get("notes"))),
            "live_match": train_linked,
            "segments": bool(segments),
            "planner_score": bool(score),
        },
        "missing_reasons": missing,
        "messages": messages,
        "can_open_train_detail": bool(vehicle_id),
        "segments": segments,
        "segment_count": len(segments),
        "planner_score": score,
        "score": score,
        "planner_context": planner_context,
        "display_summary": {
            "primary": f"{origin or 'Onbekend'} → {destination or 'Onbekend'}",
            "secondary": " · ".join(part for part in [trip_date, _time_display(departure), train_number or vehicle_id] if part),
        },
    })
    return item


def present_user_favorite(row: dict[str, Any]) -> dict[str, Any]:
    item = dict(row or {})
    origin = _first_text(item.get("origin_name"), item.get("origin"))
    destination = _first_text(item.get("destination_name"), item.get("destination"))
    label = _first_text(item.get("label"), item.get("station_name"), f"{origin} → {destination}" if origin and destination else "Favoriet")
    item.update({
        "domain_type": "favorite",
        "domain_label": "Favoriet",
        "label": label,
        "origin": origin,
        "destination": destination,
        "value": item.get("value") or item.get("station_name") or item.get("vehicle_id") or label,
        "availability": {
            "route": bool(origin and destination),
            "station": bool(item.get("station_name") or item.get("station_id")),
            "train_reference": bool(item.get("vehicle_id") or item.get("train_number")),
        },
    })
    return item


def get_user_trips(*, from_date: Optional[str] = None, to_date: Optional[str] = None) -> dict[str, Any]:
    trips = store.get_trips(limit=1000, from_date=from_date, to_date=to_date)
    enriched = [enrich_trip(t) for t in trips if t]
    active = [t for t in enriched if t.get("status") in ("upcoming", "boarding", "active")]
    past = [t for t in enriched if t.get("status") not in ("upcoming", "boarding", "active")]
    return {
        "trips": enriched,
        "count": len(enriched),
        "active_count": len(active),
        "past_count": len(past),
        "from_date": from_date,
        "to_date": to_date,
    }



def get_user_stats(*, client_id: str) -> dict[str, Any]:
    profile = profile_store.load(client_id)
    summary = profile_store.get_sqlite_summary(client_id)
    trip_stats = store.get_stats()
    recent_searches = profile_store.get_section(client_id, "planner_recent", [])[:8]
    favorites = profile_store.get_section(client_id, "favorites", [])
    routines = profile_store.get_section(client_id, "routines", [])
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "client_id": client_id,
            "storage": "sqlite",
            "summary": summary,
            "favorites": len(favorites),
            "routines": len(routines),
            "recent_searches": len(recent_searches),
        },
        "trip_stats": trip_stats,
        "recent_searches": recent_searches,
        "favorites": favorites[:12],
        "routines": routines[:12],
        "meta": profile.get("meta") or {},
    }



def get_recent_searches(*, client_id: str, limit: int = 8) -> dict[str, Any]:
    searches = profile_store.get_section(client_id, "planner_recent", [])
    trimmed = searches[:limit]
    return {"searches": trimmed, "count": len(trimmed)}



def get_favorites(*, client_id: str) -> dict[str, Any]:
    items = profile_store.get_section(client_id, "favorites", [])
    return {"favorites": items, "count": len(items)}



def add_favorite(*, client_id: str, item: dict[str, Any]) -> dict[str, Any]:
    favs = profile_store.get_section(client_id, "favorites", [])
    route = f"{(item.get('from') or '').strip()} → {(item.get('to') or '').strip()}"
    favorite = {
        "route": route,
        "from": item.get("from"),
        "to": item.get("to"),
        "addedAt": datetime.now(timezone.utc).isoformat(),
        "type": item.get("type") or "route",
        "label": item.get("label") or route,
    }
    favs = [f for f in favs if f.get("route") != route]
    favs.append(favorite)
    profile_store.set_section(client_id, "favorites", favs)
    return {"status": "ok", "favorite": favorite, "count": len(favs)}



def delete_favorite(*, client_id: str, route: str) -> dict[str, Any]:
    favs = profile_store.get_section(client_id, "favorites", [])
    new_items = [f for f in favs if f.get("route") != route]
    profile_store.set_section(client_id, "favorites", new_items)
    return {"status": "deleted", "count": len(new_items)}


# ── Personal DB backed methods (user_id based, uses profile.db) ──────────────

import app.personal_db as _personal_db
from datetime import datetime, timezone as _tz


def _now_iso() -> str:
    return datetime.now(_tz.utc).isoformat()


def list_user_trips(user_id: str, *, limit: int = 50, offset: int = 0,
                    from_date: str | None = None, to_date: str | None = None,
                    status: str | None = None) -> dict:
    where, params = ["user_id = ?"], [str(user_id)]
    if from_date:
        where.append("trip_date >= ?"); params.append(from_date)
    if to_date:
        where.append("trip_date <= ?"); params.append(to_date)
    if status:
        where.append("status = ?"); params.append(status)
    sql = f"""SELECT * FROM user_trips WHERE {' AND '.join(where)}
              ORDER BY COALESCE(trip_date,'') DESC, created_at DESC
              LIMIT ? OFFSET ?"""
    params += [limit, offset]
    with _personal_db.get_conn() as conn:
        raw_rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        total = conn.execute(
            f"SELECT COUNT(*) FROM user_trips WHERE {' AND '.join(where[:-2] if len(where)>2 else where)}",
            params[:-2]
        ).fetchone()[0] if False else conn.execute(
            f"SELECT COUNT(*) FROM user_trips WHERE {' AND '.join(where)}",
            params[:-2]
        ).fetchone()[0]
    rows = [present_user_trip(row) for row in raw_rows]
    complete = sum(1 for row in rows if row.get("completeness") == "complete")
    partial = sum(1 for row in rows if row.get("completeness") == "partial")
    minimal = sum(1 for row in rows if row.get("completeness") == "minimal")
    return {"data": rows, "meta": {"count": total, "limit": limit, "offset": offset, "entity": "user_trip", "complete_count": complete, "partial_count": partial, "minimal_count": minimal}}


def create_user_trip(user_id: str, trip: dict) -> dict:
    trip = _normalise_trip_input(trip)
    now = _now_iso()
    fields = ["user_id", "created_at", "updated_at"]
    values = [str(user_id), now, now]
    allowed = ["origin_id","origin_name","destination_id","destination_name",
                "trip_date","planned_departure","planned_arrival","actual_departure","actual_arrival",
                "vehicle_id","train_number","train_type","platform_origin","platform_destination",
                "delay_minutes","status","notes","source",
                "segments_json","score_json","planner_context_json"]
    for f in allowed:
        if f in trip:
            fields.append(f); values.append(trip[f])
    placeholders = ",".join("?" * len(fields))
    col_str = ",".join(fields)
    with _personal_db.get_conn() as conn:
        cur = conn.execute(f"INSERT INTO user_trips ({col_str}) VALUES ({placeholders})", values)
        row = dict(conn.execute("SELECT * FROM user_trips WHERE trip_id=?", (cur.lastrowid,)).fetchone())
    return present_user_trip(row)



def get_user_trip(user_id: str, trip_id: int) -> dict | None:
    """Return one presented personal trip for a user.

    This powers the frontend trip-detail drawer and keeps detail rendering on the
    same domain contract as list_user_trips: availability, missing_reasons,
    display_summary and action flags are always present.
    """
    with _personal_db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM user_trips WHERE user_id=? AND trip_id=?",
            (str(user_id), int(trip_id)),
        ).fetchone()
    return present_user_trip(dict(row)) if row else None

def update_user_trip(user_id: str, trip_id: int, updates: dict) -> dict | None:
    updates = _normalise_trip_input(updates)
    allowed = ["origin_name","destination_name","trip_date","planned_departure","planned_arrival",
               "actual_departure","actual_arrival","vehicle_id","train_number","train_type",
               "platform_origin","platform_destination","delay_minutes","status","notes",
               "segments_json","score_json","planner_context_json"]
    sets, params = [], []
    for f in allowed:
        if f in updates:
            sets.append(f"{f}=?"); params.append(updates[f])
    if not sets:
        return None
    sets.append("updated_at=?"); params.append(_now_iso())
    params += [str(user_id), int(trip_id)]
    with _personal_db.get_conn() as conn:
        conn.execute(f"UPDATE user_trips SET {','.join(sets)} WHERE user_id=? AND trip_id=?", params)
        row = conn.execute("SELECT * FROM user_trips WHERE trip_id=?", (trip_id,)).fetchone()
    return present_user_trip(dict(row)) if row else None


def delete_user_trip(user_id: str, trip_id: int) -> bool:
    with _personal_db.get_conn() as conn:
        cur = conn.execute("DELETE FROM user_trips WHERE user_id=? AND trip_id=?",
                           (str(user_id), int(trip_id)))
    return cur.rowcount > 0


def add_user_favorite(user_id: str, fav: dict) -> dict:
    now = _now_iso()
    with _personal_db.get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO user_trip_favorites
            (user_id, favorite_type, label, station_id, station_name, origin_id, origin_name,
             destination_id, destination_name, vehicle_id, train_number, metadata_json, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (str(user_id),
              fav.get("favorite_type","station"),
              fav.get("label"),
              fav.get("station_id"), fav.get("station_name"),
              fav.get("origin_id"), fav.get("origin_name"),
              fav.get("destination_id"), fav.get("destination_name"),
              fav.get("vehicle_id"), fav.get("train_number"),
              __import__("json").dumps(fav.get("meta",{})),
              now))
        row = dict(conn.execute("SELECT * FROM user_trip_favorites WHERE favorite_id=?",
                                (cur.lastrowid,)).fetchone())
    return row


def list_user_favorites(user_id: str, *, favorite_type: str | None = None, limit: int = 100) -> list:
    where, params = ["user_id=?"], [str(user_id)]
    if favorite_type:
        where.append("favorite_type=?"); params.append(favorite_type)
    with _personal_db.get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM user_trip_favorites WHERE {' AND '.join(where)} ORDER BY created_at DESC LIMIT ?",
            params + [limit]
        ).fetchall()
    return [present_user_favorite(dict(r)) for r in rows]


def delete_user_favorite(user_id: str, favorite_id: int) -> bool:
    with _personal_db.get_conn() as conn:
        cur = conn.execute("DELETE FROM user_trip_favorites WHERE user_id=? AND favorite_id=?",
                           (str(user_id), int(favorite_id)))
    return cur.rowcount > 0


def create_routine(user_id: str, routine: dict) -> dict:
    now = _now_iso()
    allowed = ["name","origin_id","origin_name","destination_id","destination_name",
               "weekday_mask","preferred_departure_time","preferred_arrival_time","is_enabled","metadata_json"]
    fields = ["user_id","created_at","updated_at"]
    values = [str(user_id), now, now]
    for f in allowed:
        if f in routine:
            fields.append(f); values.append(routine[f])
    with _personal_db.get_conn() as conn:
        cur = conn.execute(
            f"INSERT INTO user_trip_routines ({','.join(fields)}) VALUES ({','.join('?'*len(fields))})",
            values)
        row = dict(conn.execute("SELECT * FROM user_trip_routines WHERE routine_id=?",
                                (cur.lastrowid,)).fetchone())
    return row


def list_routines(user_id: str) -> list:
    with _personal_db.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM user_trip_routines WHERE user_id=? ORDER BY created_at DESC",
            (str(user_id),)
        ).fetchall()
    return [dict(r) for r in rows]


def build_user_dashboard(user_id: str) -> dict:
    trips = list_user_trips(user_id, limit=5)
    favs  = list_user_favorites(user_id, limit=20)
    routs = list_routines(user_id)
    return {
        "ok": True,
        "data": {
            "trip_count":     trips["meta"]["count"],
            "favorite_count": len(favs),
            "routine_count":  len(routs),
            "recent_trips":   trips["data"],
            "favorites":      favs,
            "routines":       routs,
        }
    }

