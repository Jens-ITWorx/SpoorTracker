"""iRail parsing and normalization helpers."""
from __future__ import annotations

from datetime import datetime
from typing import Optional
import re


def _irail_date(dt: datetime) -> str:
    return dt.strftime("%d%m%y")


def _ts_hhmm(ts) -> Optional[str]:
    if not ts or str(ts) == "0":
        return None
    try:
        from zoneinfo import ZoneInfo
        _bel = ZoneInfo("Europe/Brussels")
        return datetime.fromtimestamp(int(ts), tz=_bel).strftime("%H:%M")
    except Exception:
        return None


def _hafas_id(url: str) -> str:
    """Extraheer de Hafas station-ID uit een iRail URL."""
    m = re.search(r"/(\d{7,})", url)
    return m.group(1) if m else ""


def _service_id(vehicle: str) -> str:
    """Normaliseer vehicle string naar leesbaar dienstnummer."""
    s = vehicle.replace("BE.NMBS.", "").replace(".", " ").strip()
    m = re.match(r"([A-Z]+)(\d+)", s)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return s


_INT_PREFIXES = ("INT", "TH", "EC", "ICE", "TGV", "EUR", "NL", "EST", "AMZ", "P90", "P86")


def _normalize_vehicle_id(service_id: str) -> str:
    raw = (service_id or "").strip().replace(" ", "").upper()
    while raw.startswith("BE.NMBS.BE.NMBS."):
        raw = raw.replace("BE.NMBS.BE.NMBS.", "BE.NMBS.", 1)
    if raw.startswith("BE.NMBS."):
        return raw
    return "BE.NMBS." + raw


def _detect_type(service_id: str, fallback: str = "IC") -> str:
    sid = service_id.upper().removeprefix("BE.NMBS.").replace(" ", "")
    if any(sid.startswith(p) for p in _INT_PREFIXES):
        return "INT"
    if sid.startswith("IC"):
        return "IC"
    if sid.startswith("S"):
        return "S"
    if sid.startswith("L"):
        return "L"
    if sid.startswith("P"):
        return "P"
    return fallback


def vehicle_train_type(info: dict, service_id: str) -> str:
    explicit = str(info.get("type") or "").strip().upper()
    if explicit:
        return explicit
    return _detect_type(str(info.get("shortname") or info.get("name") or service_id), fallback="")


def parse_station_board_items(payload: dict, arrdep: str = "DEP") -> list[dict]:
    if arrdep == "ARR":
        raw = payload.get("arrivals", {}).get("arrival", [])
    else:
        raw = payload.get("departures", {}).get("departure", [])
    return [raw] if isinstance(raw, dict) else (raw or [])


def parse_station_board_entry(dep: dict, station: str, board_type: str = "departure") -> dict:
    delay_s = int(dep.get("delay", 0) or 0)
    vehicle = dep.get("vehicle", "")
    service = _service_id(vehicle)
    pi = dep.get("platforminfo", {})
    station_info = dep.get("stationinfo", {})

    alerts = dep.get("alerts", {}).get("alert", [])
    if isinstance(alerts, dict):
        alerts = [alerts]

    sched_ts = int(dep.get("time", 0) or 0)
    station_name = station_info.get("standardname", dep.get("station", ""))
    if board_type == "arrival":
        origin = station_name
        destination = station
        kind_label = "arrival"
    else:
        origin = station
        destination = station_name
        kind_label = "departure"

    return {
        "irail_id": dep.get("id", ""),
        "id": dep.get("id", ""),
        "service_id": service,
        "train_type": _detect_type(service),
        "type": _detect_type(service),
        "sched_dep": _ts_hhmm(dep.get("time")),
        "delay_min": round(delay_s / 60),
        "origin": origin,
        "destination": destination,
        "platform_sched": pi.get("normal", dep.get("platform", "?")),
        "platform_actual": pi.get("current", dep.get("platform", "?")),
        "platform_changed": bool(pi.get("normal") and pi.get("current") and pi.get("normal") != pi.get("current")),
        "canceled": dep.get("canceled", "0") == "1",
        "left": dep.get("left", "0") == "1",
        "is_extra": dep.get("isExtra", "0") == "1",
        "alerts": [a.get("header", "") for a in alerts],
        "occupancy": (dep.get("occupancy") or {}).get("name", "unknown") if isinstance(dep.get("occupancy"), dict) else str(dep.get("occupancy") or "unknown"),
        "trainNum": service,
        "from": origin,
        "to": destination,
        "time": _ts_hhmm(dep.get("time")),
        "sched_dep_ts": sched_ts,
        "delay": round(delay_s / 60),
        "platform": pi.get("current", dep.get("platform", "?")),
        "platformChanged": bool(pi.get("normal") and pi.get("current") and pi.get("normal") != pi.get("current")),
        "line": destination,
        "via": "",
        "board_type": kind_label,
        "station": station,
        "station_name": station_name,
        "vehicle_uri": vehicle,
    }


def parse_vehicle_raw_payload(data: dict, service_id: str) -> dict:
    raw_stops = data.get("stops", {}).get("stop", [])
    if isinstance(raw_stops, dict):
        raw_stops = [raw_stops]
    alerts = data.get("alerts", {}).get("alert", [])
    if isinstance(alerts, dict):
        alerts = [alerts]
    vinfo = data.get("vehicleinfo", {})
    return {
        "service_id": service_id,
        "train_type": vehicle_train_type(vinfo or {}, service_id),
        "direction": (
            (raw_stops[-1].get("stationinfo") or {}).get("standardname")
            or raw_stops[-1].get("station", "")
        ) if raw_stops else "",
        "stops": raw_stops,
        "alerts": [{"header": a.get("header", ""), "body": a.get("description", "")} for a in alerts],
    }


def parse_vehicle_payload(data: dict, service_id: str) -> dict:
    raw_stops = data.get("stops", {}).get("stop", [])
    if isinstance(raw_stops, dict):
        raw_stops = [raw_stops]

    alerts = data.get("alerts", {}).get("alert", [])
    if isinstance(alerts, dict):
        alerts = [alerts]

    stops = []
    for s in raw_stops:
        pi = s.get("platforminfo", {})
        si = s.get("stationinfo", {})
        irail_id = s.get("id", "")
        stops.append({
            "irail_id": irail_id,
            "station": si.get("standardname") or s.get("station", ""),
            "hafas_id": _hafas_id(si.get("@id", si.get("id", ""))),
            "lat": float(si.get("locationY", 0) or 0),
            "lon": float(si.get("locationX", 0) or 0),
            "sched_arrival": _ts_hhmm(s.get("scheduledArrivalTime")),
            "sched_departure": _ts_hhmm(s.get("scheduledDepartureTime")),
            "arrival_delay_min": round(int(s.get("arrivalDelay", 0) or 0) / 60),
            "departure_delay_min": round(int(s.get("departureDelay", 0) or 0) / 60),
            "platform_sched": pi.get("normal", s.get("platform", "?")),
            "platform_actual": pi.get("current", s.get("platform", "?")),
            "platform_changed": bool(pi.get("normal") and pi.get("current") and pi.get("normal") != pi.get("current")),
            "left": int(s.get("left", 0) or 0) == 1,
            "dep_canceled": int(s.get("departureCanceled", 0) or 0) == 1,
            "arr_canceled": int(s.get("arrivalCanceled", 0) or 0) == 1,
        })

    vinfo = data.get("vehicleinfo", {})
    return {
        "service_id": service_id,
        "train_type": vehicle_train_type(vinfo or {}, service_id),
        "direction": stops[-1].get("station", "") if stops else "",
        "stops": stops,
        "alerts": [{"header": a.get("header", ""), "body": a.get("description", "")} for a in alerts],
    }


def parse_connections_payload(conns: list[dict], from_station: str, to_station: str) -> list[dict]:
    def _score(conn: dict) -> dict:
        waits = [seg.get("wait_min", 0) for seg in conn.get("vias", [])]
        min_wait = min(waits) if waits else None
        robustness = 100
        if conn.get("changes", 0):
            robustness -= conn["changes"] * 12
        if min_wait is not None:
            if min_wait <= 4:
                robustness -= 35
            elif min_wait <= 7:
                robustness -= 20
            elif min_wait <= 10:
                robustness -= 8
        robustness -= min(int(conn.get("delay_minutes", 0)) * 1.5, 18)
        robustness = max(5, min(100, robustness))
        risk = "low"
        if min_wait is not None:
            if min_wait <= 4:
                risk = "very_high"
            elif min_wait <= 7:
                risk = "high"
            elif min_wait <= 10:
                risk = "medium"
        return {"robustness": robustness, "min_wait": min_wait, "connection_risk": risk}

    result = []
    for idx, conn in enumerate(conns[:8]):
        dep = conn.get("departure", {})
        arr = conn.get("arrival", {})
        vias = conn.get("vias", {}).get("via", [])
        if isinstance(vias, dict):
            vias = [vias]

        dep_ts = int(dep.get("time", 0) or 0)
        arr_ts = int(arr.get("time", 0) or 0)

        via_detail = []
        segments = []
        segment_from = from_station
        current_train = _service_id(dep.get("vehicle", ""))
        current_platform = dep.get("platform", "?")
        for v in vias:
            va = v.get("arrival", {})
            vd = v.get("departure", {})
            via_station = v.get("station", "")
            arr_time = _ts_hhmm(va.get("time"))
            dep_time = _ts_hhmm(vd.get("time"))
            wait_min = round(int(v.get("timeBetween", 0) or 0) / 60)
            via_entry = {
                "station": via_station,
                "train_in": _service_id(va.get("vehicle", "")),
                "train_out": _service_id(vd.get("vehicle", "")),
                "arr_time": arr_time,
                "dep_time": dep_time,
                "arr_delay_min": round(int(va.get("delay", 0) or 0) / 60),
                "dep_delay_min": round(int(vd.get("delay", 0) or 0) / 60),
                "wait_min": wait_min,
                "arr_platform": va.get("platform", "?"),
                "dep_platform": vd.get("platform", "?"),
            }
            via_detail.append(via_entry)
            segments.append({
                "from": segment_from,
                "to": via_station,
                "train_id": current_train,
                "departure_time": _ts_hhmm(dep.get("time")) if not segments else segments[-1].get("next_departure_time"),
                "arrival_time": arr_time,
                "departure_platform": current_platform,
                "arrival_platform": va.get("platform", "?"),
                "departure_delay_min": round(int(dep.get("delay", 0) or 0) / 60) if not segments else segments[-1].get("next_departure_delay_min", 0),
                "arrival_delay_min": round(int(va.get("delay", 0) or 0) / 60),
                "segment_index": len(segments) + 1,
            })
            segment_from = via_station
            current_train = _service_id(vd.get("vehicle", ""))
            current_platform = vd.get("platform", "?")
            if segments:
                segments[-1]["next_departure_time"] = dep_time
                segments[-1]["next_departure_delay_min"] = round(int(vd.get("delay", 0) or 0) / 60)
                segments[-1]["wait_min"] = wait_min

        segments.append({
            "from": segment_from,
            "to": to_station,
            "train_id": current_train,
            "departure_time": _ts_hhmm(dep.get("time")) if not vias else (via_detail[-1].get("dep_time") or _ts_hhmm(dep.get("time"))),
            "arrival_time": _ts_hhmm(arr.get("time")),
            "departure_platform": dep.get("platform", "?") if not vias else via_detail[-1].get("dep_platform", "?"),
            "arrival_platform": arr.get("platform", "?"),
            "departure_delay_min": round(int(dep.get("delay", 0) or 0) / 60) if not vias else via_detail[-1].get("dep_delay_min", 0),
            "arrival_delay_min": round(int(arr.get("delay", 0) or 0) / 60),
            "segment_index": len(segments) + 1,
        })

        record = {
            "train_id": _service_id(dep.get("vehicle", "")),
            "irail_id": dep.get("id", ""),
            "departure_time": _ts_hhmm(dep.get("time")),
            "arrival_time": _ts_hhmm(arr.get("time")),
            "duration_min": round((arr_ts - dep_ts) / 60) if arr_ts > dep_ts else 0,
            "platform": dep.get("platform", "?"),
            "arrival_platform": arr.get("platform", "?"),
            "changes": len(vias),
            "vias": via_detail,
            "segments": segments,
            "via_names": " · ".join(v["station"] for v in via_detail),
            "delay_minutes": round(int(dep.get("delay", 0) or 0) / 60),
            "arrival_delay_minutes": round(int(arr.get("delay", 0) or 0) / 60),
            "canceled": dep.get("canceled", "0") == "1" or arr.get("canceled", "0") == "1",
            "departure_station": from_station,
            "arrival_station": to_station,
            "index": idx,
        }
        record.update(_score(record))
        result.append(record)

    if result:
        fastest_idx = min(range(len(result)), key=lambda i: (result[i].get("duration_min", 99999), result[i].get("changes", 99)))
        least_changes_idx = min(range(len(result)), key=lambda i: (result[i].get("changes", 99), result[i].get("duration_min", 99999)))
        most_robust_idx = max(range(len(result)), key=lambda i: (result[i].get("robustness", 0), -result[i].get("duration_min", 99999)))
        for i, item in enumerate(result):
            item["badges"] = []
            if i == fastest_idx:
                item["badges"].append("Snelste")
            if i == least_changes_idx:
                item["badges"].append("Minst overstappen")
            if i == most_robust_idx:
                item["badges"].append("Veiligste buffer")
    return result


def parse_composition_payload(data: dict, service_id: str) -> dict:
    segments = data.get("composition", {}).get("segments", {}).get("segment", [])
    if isinstance(segments, dict):
        segments = [segments]

    def _flag(unit: dict, *keys: str) -> bool:
        return any(int(unit.get(key, 0) or 0) == 1 for key in keys)

    all_units = []
    total_s1 = total_s2 = 0
    total_length = 0.0
    has_bike = has_toilet = has_ac = has_bar = has_outlets = has_prm = has_tables = False

    for seg in segments:
        units = seg.get("composition", {}).get("units", {}).get("unit", [])
        if isinstance(units, dict):
            units = [units]
        for u in units:
            mtype = u.get("materialType", {})
            seats_1 = int(u.get("seatsFirstClass", 0) or 0)
            seats_2 = int(u.get("seatsSecondClass", 0) or 0)
            total_s1 += seats_1
            total_s2 += seats_2
            bike = _flag(u, "hasBikeStand", "hasBikeSection")
            toil = _flag(u, "hasToilets")
            ac_ = _flag(u, "hasAirco")
            bar_ = _flag(u, "hasSnackBar")
            outlets = _flag(u, "hasSecondClassOutlets", "hasFirstClassOutlets", "hasPowerOutlets")
            prm = _flag(u, "hasPrmSection", "hasPriorityPlaces")
            tables = _flag(u, "hasTables")
            try:
                length_m = float(u.get("lengthInMeter", 0) or 0)
            except (TypeError, ValueError):
                length_m = 0.0
            total_length += max(0.0, length_m)
            has_bike = has_bike or bike
            has_toilet = has_toilet or toil
            has_ac = has_ac or ac_
            has_bar = has_bar or bar_
            has_outlets = has_outlets or outlets
            has_prm = has_prm or prm
            has_tables = has_tables or tables
            all_units.append({
                "order": int(u.get("position", len(all_units) + 1) or len(all_units) + 1),
                "material": mtype.get("parentType", mtype.get("typeName", "?")),
                "material_sub": mtype.get("typeName", ""),
                "material_number": str(u.get("materialNumber", "") or ""),
                "traction": str(u.get("tractionType", "") or ""),
                "seats_1": seats_1,
                "seats_2": seats_2,
                "has_bike": bike,
                "has_toilet": toil,
                "has_ac": ac_,
                "has_bar": bar_,
                "has_outlets": outlets,
                "has_prm": prm,
                "has_tables": tables,
                "length_m": round(length_m, 1),
                "standing": int(u.get("standingPlacesSecondClass", 0) or 0),
            })

    all_units.sort(key=lambda x: x["order"])
    return {
        "service_id": service_id,
        "units": all_units,
        "unit_count": len(all_units),
        "total_seats_1": total_s1,
        "total_seats_2": total_s2,
        "total_length_m": round(total_length, 1),
        "has_bike": has_bike,
        "has_toilet": has_toilet,
        "has_ac": has_ac,
        "has_bar": has_bar,
        "has_outlets": has_outlets,
        "has_prm": has_prm,
        "has_tables": has_tables,
    }


def parse_disturbances_payload(items: list[dict]) -> list[dict]:
    result = []
    for d in items:
        result.append({
            "id": d.get("id", ""),
            "title": d.get("title", ""),
            "description": d.get("description", ""),
            "type": d.get("type", "disturbance"),
            "timestamp": d.get("timestamp", ""),
            "url": d.get("url", ""),
            "active": True,
        })
    return result


def parse_stations_list_payload(stations: list[dict]) -> list[dict]:
    result = []
    for s in stations:
        sid = s.get("id", "")
        result.append({
            "station_id": sid,
            "uic": s.get("UICCode", ""),
            "standard_name": s.get("standardname", s.get("name", "")),
            "name_nl": s.get("name", ""),
            "lon": float(s.get("locationX", 0) or 0),
            "lat": float(s.get("locationY", 0) or 0),
        })
    return result


def _first_present(*values):
    for value in values:
        if value not in (None, ""):
            return value
    return None


def _coord_from_train_payload(t: dict) -> tuple[float, float]:
    """Return (lat, lon) from every iRail train-coordinate shape we know.

    iRail has historically exposed vehicle coordinates as locationY/locationX,
    but cached/proxy payloads and runtime snapshots can also use lat/lon,
    latitude/longitude, x/y, a location object or a coordinates array.  A live
    train feed must not collapse to zero simply because one representation was
    assumed too narrowly.
    """
    location = t.get("location") if isinstance(t.get("location"), dict) else {}
    coords = t.get("coordinates") or t.get("coord") or location.get("coordinates")
    lat_raw = _first_present(
        t.get("locationY"),
        t.get("lat"),
        t.get("latitude"),
        t.get("y"),
        location.get("lat"),
        location.get("latitude"),
        location.get("y"),
    )
    lon_raw = _first_present(
        t.get("locationX"),
        t.get("lon"),
        t.get("lng"),
        t.get("longitude"),
        t.get("x"),
        location.get("lon"),
        location.get("lng"),
        location.get("longitude"),
        location.get("x"),
    )
    if (lat_raw in (None, "") or lon_raw in (None, "")) and isinstance(coords, (list, tuple)) and len(coords) >= 2:
        # GeoJSON uses [lon, lat]. Some upstreams use [lat, lon]. Choose the
        # Belgian-looking orientation when possible.
        a, b = coords[0], coords[1]
        try:
            af, bf = float(a), float(b)
            if 48.0 <= bf <= 53.7 and -0.8 <= af <= 8.8:
                lat_raw, lon_raw = bf, af
            else:
                lat_raw, lon_raw = af, bf
        except (TypeError, ValueError):
            pass
    try:
        return float(lat_raw or 0), float(lon_raw or 0)
    except (TypeError, ValueError):
        return 0.0, 0.0


def parse_all_vehicles_payload(trains: list[dict]) -> list[dict]:
    result = []
    for t in trains:
        if not isinstance(t, dict):
            continue
        vinfo = t.get("vehicleinfo", {}) if isinstance(t.get("vehicleinfo", {}), dict) else {}
        sid = (
            t.get("vehicle")
            or t.get("id")
            or t.get("trainNum")
            or t.get("shortname")
            or vinfo.get("id")
            or vinfo.get("shortname")
            or vinfo.get("name")
            or ""
        )
        service = _service_id(str(sid)) if sid else ""
        if not service:
            continue
        lat, lon = _coord_from_train_payload(t)
        try:
            delay_s = int(float(t.get("delay", 0) or 0))
        except (TypeError, ValueError):
            delay_s = 0
        delay_min = round(delay_s / 60)
        result.append({
            "trainNum": service,
            "id": service,
            "shortname": service.replace("BE.NMBS.", "").replace(".", " "),
            "type": _detect_type(service),
            "lat": lat,
            "lon": lon,
            # iRail /trains exposes delay in seconds. Keep the generic
            # `delay` field seconds-aligned with the runtime/map contract and
            # expose explicit minute aliases for board/table contexts.
            "delay": delay_s,
            "delay_seconds": delay_s,
            "delay_sec": delay_s,
            "delay_minutes": delay_min,
            "delay_min": delay_min,
            "current_delay_min": delay_min,
            "direction": (t.get("direction") or {}).get("name", "") if isinstance(t.get("direction"), dict) else str(t.get("direction") or ""),
            "left": str(t.get("left", 0) or 0).lower() in {"1", "true"},
            "time": _ts_hhmm(t.get("time")),
            "sched_dep_ts": int(float(t.get("time", 0) or 0)),
            "position_source": "irail_trains_endpoint",
            "raw_position_keys": [key for key in ("locationX", "locationY", "lat", "lon", "latitude", "longitude", "location", "coordinates") if key in t],
        })
    return result
