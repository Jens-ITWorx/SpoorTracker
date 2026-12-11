import hashlib
import re
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from .services.stats.delay_policy import effective_delay_minutes, first_present

BEL = ZoneInfo('Europe/Brussels')
SAFE_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,80}$')


# ── Trip Segment Model ────────────────────────────────────────────
def build_trip_segments(connection: dict) -> list[dict]:
    """
    Bouw een rijke segmentstructuur uit een iRail verbinding.
    Elk segment bevat:
      train_id, from, to, dep_time, arr_time,
      planned_dep, planned_arr,
      actual_dep_delay_min, actual_arr_delay_min,
      platform_out, platform_in,
      transfer_buffer_min (naar volgend segment),
      connection_risk (dit segment → volgende)
    """
    vias   = connection.get("vias") or []
    segs_raw = connection.get("segments") or []

    # Als backend al segmenten aanlevert, enrich ze alleen
    if segs_raw:
        return [_enrich_segment(s, i, segs_raw) for i, s in enumerate(segs_raw)]

    # Bouw vanuit vias
    origin   = connection.get("from") or connection.get("departure_station", "")
    dest     = connection.get("to")   or connection.get("arrival_station", "")
    train_id = connection.get("train_id") or connection.get("trainNum", "")
    dep_time = connection.get("departure_time", "--:--")
    arr_time = connection.get("arrival_time", "--:--")
    dep_delay = first_present(connection.get("departure_delay_minutes"), connection.get("delay_minutes"), default=0)
    arr_delay = connection.get("arrival_delay_minutes") or 0
    platform  = connection.get("platform", "?")

    if not vias:
        return [{
            "train_id":              train_id,
            "from":                  origin,
            "to":                    dest,
            "dep_time":              dep_time,
            "arr_time":              arr_time,
            "dep_delay_min":         dep_delay,
            "arr_delay_min":         arr_delay,
            "platform_out":          platform,
            "platform_in":           connection.get("arrival_platform", "?"),
            "transfer_buffer_min":   None,
            "connection_risk":       "none",
            "index":                 0,
            "is_last":               True,
        }]

    segments = []
    stops = [{"station": origin, "dep_time": dep_time, "dep_delay": dep_delay,
              "platform_dep": platform, "train_out": train_id}]
    for v in vias:
        stops.append({
            "station":     v.get("station", "?"),
            "arr_time":    v.get("arr_time"),
            "dep_time":    v.get("dep_time"),
            "arr_delay":   first_present(v.get("arr_delay_min"), default=0),
            "dep_delay":   first_present(v.get("dep_delay_min"), default=0),
            "wait_min":    v.get("wait_min"),
            "platform_arr": v.get("arr_platform", "?"),
            "platform_dep": v.get("dep_platform", "?"),
            "train_in":    v.get("train_in"),
            "train_out":   v.get("train_out"),
        })
    stops.append({"station": dest, "arr_time": arr_time, "arr_delay": arr_delay,
                  "platform_arr": connection.get("arrival_platform", "?"), "train_in": train_id})

    for i in range(len(stops) - 1):
        s_from = stops[i]
        s_to   = stops[i + 1]
        is_last = (i == len(stops) - 2)
        transfer_buf = s_to.get("wait_min") if not is_last else None
        risk = _segment_risk(s_from.get("dep_delay", 0), transfer_buf)
        segments.append({
            "train_id":            s_from.get("train_out", train_id),
            "from":                s_from["station"],
            "to":                  s_to["station"],
            "dep_time":            s_from.get("dep_time", "--:--"),
            "arr_time":            s_to.get("arr_time", "--:--"),
            "dep_delay_min":       s_from.get("dep_delay", 0),
            "arr_delay_min":       s_to.get("arr_delay", 0),
            "platform_out":        s_from.get("platform_dep", "?"),
            "platform_in":         s_to.get("platform_arr", "?"),
            "transfer_buffer_min": transfer_buf,
            "connection_risk":     risk,
            "index":               i,
            "is_last":             is_last,
        })
    return segments


def _enrich_segment(seg: dict, idx: int, all_segs: list) -> dict:
    """Enrich een bestaand segment met transfer buffer en risk."""
    seg = dict(seg)
    seg["index"]   = idx
    seg["is_last"] = (idx == len(all_segs) - 1)
    if not seg["is_last"]:
        seg.setdefault("connection_risk",
                       _segment_risk(seg.get("dep_delay_min", 0),
                                     seg.get("transfer_buffer_min")))
    else:
        seg.setdefault("connection_risk", "none")
    return seg


def _segment_risk(dep_delay_min: int, buffer_min: int | None) -> str:
    """
    Bereken risico voor overstap na dit segment.
      buffer_min: geplande wachttijd
      dep_delay_min: verwachte vertraging op aankomst
    """
    if buffer_min is None:
        return "none"
    # Effectieve buffer = geplande buffer minus verwachte aankomstvertraging
    effective = buffer_min - (dep_delay_min or 0)
    if effective >= 12:
        return "low"
    if effective >= 6:
        return "medium"
    if effective >= 2:
        return "high"
    return "very_high"


def segment_risk_label(risk: str) -> str:
    return {
        "none":      "Direct",
        "low":       "Ruime buffer",
        "medium":    "Krappe buffer",
        "high":      "Riskante overstap",
        "very_high": "Bijna zeker gemist",
    }.get(risk, "Onbekend")



def valid_trip_id(value: str) -> bool:
    return bool(value and SAFE_ID_RE.fullmatch(value))


def safe_trip_id(value: str | None = None) -> str:
    if value and valid_trip_id(value):
        return value
    return str(uuid.uuid4())


def normalize_text(s: str | None) -> str:
    return (s or '').strip()


def parse_local_dt(dep_date: str | None, dep_time: str | None):
    if not dep_date:
        return None
    dep_time = (dep_time or '00:00').strip() or '00:00'
    try:
        return datetime.fromisoformat(f'{dep_date}T{dep_time}:00').replace(tzinfo=BEL)
    except Exception:
        return None


def compute_status(trip: dict) -> str:
    if trip.get('cancelled'):
        return 'cancelled'
    if trip.get('status') in {'completed', 'cancelled', 'stale', 'unknown'}:
        return trip['status']
    dep = parse_local_dt(trip.get('departure_date'), trip.get('departure_time'))
    arr = parse_local_dt(trip.get('arrival_date') or trip.get('departure_date'), trip.get('arrival_time'))
    now = datetime.now(BEL)
    if not dep:
        return 'unknown'
    if now < dep:
        mins = int((dep - now).total_seconds() // 60)
        return 'boarding' if mins <= 15 else 'upcoming'
    if arr and dep <= now <= arr:
        return 'active'
    if arr and now > arr:
        return 'completed'
    if now >= dep:
        return 'arrived'
    return 'unknown'


def enrich_trip(trip: dict) -> dict:
    trip = dict(trip)
    trip['id'] = safe_trip_id(trip.get('id'))
    trip['from_station'] = normalize_text(trip.get('from_station'))
    trip['to_station'] = normalize_text(trip.get('to_station'))
    trip['train_id'] = normalize_text(trip.get('train_id'))
    trip.setdefault('source', 'handmatig')
    trip.setdefault('created_at', datetime.now(timezone.utc).isoformat())
    trip['status'] = compute_status(trip)
    dep = parse_local_dt(trip.get('departure_date'), trip.get('departure_time'))
    arr = parse_local_dt(trip.get('arrival_date') or trip.get('departure_date'), trip.get('arrival_time'))
    trip['planned_departure_datetime'] = dep.isoformat() if dep else None
    trip['planned_arrival_datetime'] = arr.isoformat() if arr else None
    trip.setdefault('actual_departure_datetime', None)
    trip.setdefault('actual_arrival_datetime', None)
    trip.setdefault('delay_departure_minutes', trip.get('delay_minutes') or 0)
    trip.setdefault('delay_arrival_minutes', trip.get('delay_minutes') or 0)
    trip.setdefault('platform_planned', trip.get('platform'))
    trip.setdefault('platform_actual', trip.get('platform'))
    trip.setdefault('cancelled', False)
    trip.setdefault('partial_cancel', False)
    trip.setdefault('data_source', trip.get('source', ''))
    trip.setdefault('segments', [])
    trip.setdefault('alerts', [])
    trip.setdefault('missed_connection_risk', 'low')
    trip.setdefault('connection_buffer_minutes', None)
    trip.setdefault('travel_minutes_planned', _duration_minutes(dep, arr))
    trip.setdefault('travel_minutes_actual', _duration_minutes(dep, arr, trip.get('delay_arrival_minutes') or 0))
    trip['signature'] = trip_signature(trip)
    return trip


def _duration_minutes(dep, arr, arr_delay_minutes=0):
    if not dep or not arr:
        return None
    try:
        return max(0, int(((arr - dep).total_seconds() // 60) + int(arr_delay_minutes or 0)))
    except Exception:
        return None


def trip_signature(trip: dict) -> str:
    base = '|'.join([
        normalize_text(trip.get('train_id')).upper(),
        normalize_text(trip.get('from_station')).lower(),
        normalize_text(trip.get('to_station')).lower(),
        normalize_text(trip.get('departure_date')),
        normalize_text(trip.get('departure_time')),
    ])
    return hashlib.sha1(base.encode('utf-8')).hexdigest()[:16]


def compute_connection_risk(trip: dict) -> str:
    delay = int(first_present(trip.get('delay_arrival_minutes'), trip.get('delay_minutes'), default=0) or 0)
    buffer_m = trip.get('connection_buffer_minutes')
    if buffer_m is None:
        return 'high' if delay >= 20 else 'medium' if delay >= 10 else 'low'
    try:
        remaining = int(buffer_m) - delay
    except Exception:
        remaining = 99
    if remaining <= 2:
        return 'very_high'
    if remaining <= 5:
        return 'high'
    if remaining <= 10:
        return 'medium'
    return 'low'


def build_trip_alerts(trip: dict) -> list[dict]:
    alerts = []
    status = trip.get('status') or compute_status(trip)
    delay = int(first_present(trip.get('delay_arrival_minutes'), trip.get('delay_minutes'), default=0) or 0)
    if trip.get('cancelled'):
        alerts.append({'level': 'critical', 'code': 'cancelled', 'message': 'Deze rit is geannuleerd.'})
    if trip.get('platform_planned') and trip.get('platform_actual') and trip.get('platform_planned') != trip.get('platform_actual'):
        alerts.append({'level': 'warning', 'code': 'platform_change', 'message': f"Perron gewijzigd van {trip.get('platform_planned')} naar {trip.get('platform_actual')}."})
    if delay >= 10:
        alerts.append({'level': 'warning' if delay < 20 else 'critical', 'code': 'delay', 'message': f'Trein heeft momenteel +{delay} min vertraging.'})
    risk = compute_connection_risk(trip)
    if risk in {'medium', 'high', 'very_high'}:
        label = {'medium': 'krap', 'high': 'riskant', 'very_high': 'waarschijnlijk gemist'}[risk]
        alerts.append({'level': 'warning' if risk == 'medium' else 'critical', 'code': 'connection_risk', 'message': f'Overstaprisico: {label}.'})
    if status == 'boarding':
        alerts.append({'level': 'info', 'code': 'boarding', 'message': 'Vertrek nadert; boardingfase gestart.'})
    return alerts
