from .services.stats.delay_policy import effective_delay_seconds
"""
SpoorTrack — Gedeelde helper functies.
Gebruikt door meerdere routers.
"""
import re as _re
import logging
import time as _time_mod
from typing import Optional
from datetime import datetime, timezone

from .config import now_bel, ts_to_bel, ts_to_bel_hhmm, BEL_TZ

log = logging.getLogger("spoortrack")

def _norm_station_name(name: Optional[str]) -> str:
    return (name or "").strip().casefold()


def _time_to_minutes(value: Optional[str]) -> Optional[int]:
    value = (value or '').strip()
    if not value:
        return None
    try:
        h, m = value.split(':', 1)
        return int(h) * 60 + int(m)
    except Exception:
        return None


def _row_time_minutes(row: dict) -> Optional[int]:
    ts = row.get('first_dep_ts')
    if ts:
        try:
            from zoneinfo import ZoneInfo
            bel = ZoneInfo('Europe/Brussels')
            dt = datetime.fromtimestamp(int(ts), tz=bel)
            return dt.hour * 60 + dt.minute
        except Exception:
            pass
    return None


def _row_weekday(row: dict) -> Optional[int]:
    ds = (row.get('trip_date') or '')[:10]
    try:
        return datetime.fromisoformat(ds).weekday()
    except Exception:
        return None


def _apply_history_filters(rows: list[dict], *, search: Optional[str] = None, origin: Optional[str] = None, destination: Optional[str] = None, time_from: Optional[str] = None, time_to: Optional[str] = None, weekday: Optional[int] = None, min_delay: Optional[int] = None, max_delay: Optional[int] = None, train_type: Optional[str] = None, delayed_only: bool = False, include_recovered: bool = False):
    q = _norm_station_name(search)
    o = _norm_station_name(origin)
    d = _norm_station_name(destination)
    tf = _time_to_minutes(time_from)
    tt = _time_to_minutes(time_to)
    filtered = []
    for row in rows:
        origin_name = row.get('origin_name') or ''
        dest_name = row.get('dest_name') or row.get('direction') or ''
        vehicle = row.get('shortname') or row.get('vehicle_id') or ''
        if train_type and (row.get('train_type') or '') != train_type:
            continue
        if q:
            hay = ' '.join([origin_name, dest_name, row.get('direction') or '', vehicle]).casefold()
            if q not in hay:
                continue
        if o and o not in origin_name.casefold():
            continue
        if d and d not in dest_name.casefold():
            continue
        mins = _row_time_minutes(row)
        if tf is not None and (mins is None or mins < tf):
            continue
        if tt is not None and (mins is None or mins > tt):
            continue
        wd = _row_weekday(row)
        if weekday is not None and wd != weekday:
            continue
        arr_delay = round((row.get('last_delay_s') or 0) / 60)
        peak_delay = round((row.get('max_delay_s') or 0) / 60)
        if min_delay is not None and arr_delay < min_delay:
            continue
        if max_delay is not None and arr_delay > max_delay:
            continue
        if delayed_only:
            if include_recovered:
                if peak_delay <= 0:
                    continue
            elif arr_delay <= 0:
                continue
        filtered.append(row)
    return filtered


def _compute_history_summary(rows: list[dict]) -> dict:
    total = len(rows)
    delayed = [r for r in rows if (r.get('last_delay_s') or 0) > 0]
    recovered = [r for r in rows if (r.get('max_delay_s') or 0) > (r.get('last_delay_s') or 0) and (r.get('max_delay_s') or 0) > 0]
    avg_arr_delay = round(sum((r.get('last_delay_s') or 0) for r in delayed) / 60 / len(delayed), 1) if delayed else 0
    avg_peak_delay = round(sum((r.get('max_delay_s') or 0) for r in rows) / 60 / total, 1) if total else 0
    max_delay = round(max(((r.get('max_delay_s') or 0) for r in rows), default=0) / 60)
    by_origin, by_dest, by_type = {}, {}, {}
    earliest = latest = None
    for r in rows:
        by_origin[r.get('origin_name') or '—'] = by_origin.get(r.get('origin_name') or '—', 0) + 1
        dest = r.get('dest_name') or r.get('direction') or '—'
        by_dest[dest] = by_dest.get(dest, 0) + 1
        by_type[r.get('train_type') or 'IC'] = by_type.get(r.get('train_type') or 'IC', 0) + 1
        ts = r.get('first_dep_ts')
        if ts:
            earliest = ts if earliest is None or ts < earliest else earliest
            latest = ts if latest is None or ts > latest else latest
    return {
        'total': total,
        'delayed': len(delayed),
        'on_time': total - len(delayed),
        'pct_on_time': round(((total - len(delayed)) / total) * 100) if total else 0,
        'avg_arrival_delay_min': avg_arr_delay,
        'avg_peak_delay_min': avg_peak_delay,
        'max_peak_delay_min': max_delay,
        'recovered_count': len(recovered),
        'top_origins': sorted(([{'station': k, 'count': v} for k, v in by_origin.items() if k and k != '—']), key=lambda x: x['count'], reverse=True)[:5],
        'top_destinations': sorted(([{'station': k, 'count': v} for k, v in by_dest.items() if k and k != '—']), key=lambda x: x['count'], reverse=True)[:5],
        'types': sorted(([{'type': k, 'count': v} for k, v in by_type.items()]), key=lambda x: x['count'], reverse=True),
        'time_window': {'earliest_ts': earliest, 'latest_ts': latest},
    }


def _fmt_db_station_event(row: dict, station: str) -> dict:
    sched_ts = int(row.get('sched_dep_ts') or row.get('sched_arr_ts') or 0)
    delay_s = effective_delay_seconds(row.get('arrival_delay'), row.get('departure_delay'))
    role = row.get('role') or 'passage'
    label = {'origin': 'origin', 'destination': 'arrival', 'passage': 'passage'}.get(role, 'passage')
    return {
        'id': row.get('vehicle_id') or row.get('shortname') or '',
        'irail_id': row.get('vehicle_id') or row.get('shortname') or '',
        'service_id': row.get('shortname') or row.get('vehicle_id', '').replace('BE.NMBS.', ''),
        'trainNum': row.get('shortname') or row.get('vehicle_id', '').replace('BE.NMBS.', ''),
        'type': row.get('train_type') or 'IC',
        'train_type': row.get('train_type') or 'IC',
        'time': datetime.fromtimestamp(sched_ts, tz=timezone.utc).astimezone(BEL_TZ).strftime('%H:%M') if sched_ts else '--:--',
        'sched_dep_ts': sched_ts,
        'delay': round(delay_s / 60),
        'delay_min': round(delay_s / 60),
        'from': row.get('origin_name') or station,
        'to': row.get('dest_name') or row.get('direction') or '',
        'origin': row.get('origin_name') or station,
        'destination': row.get('dest_name') or row.get('direction') or '',
        'platform': row.get('platform_current') or row.get('platform_normal') or '?',
        'platform_sched': row.get('platform_normal') or '?',
        'platform_actual': row.get('platform_current') or row.get('platform_normal') or '?',
        'platformChanged': bool((row.get('platform_normal') or '') and (row.get('platform_current') or '') and row.get('platform_normal') != row.get('platform_current')),
        'platform_changed': bool((row.get('platform_normal') or '') and (row.get('platform_current') or '') and row.get('platform_normal') != row.get('platform_current')),
        'canceled': bool(row.get('dep_canceled') or row.get('arr_canceled')),
        'left': bool(row.get('left_station')),
        'line': row.get('dest_name') or row.get('direction') or '',
        'via': '',
        'station_role': role,
        'board_type': label,
    }


def _merge_station_trains(primary: list[dict], extra: list[dict]) -> list[dict]:
    merged = []
    seen = set()
    def key(t):
        return ((t.get('trainNum') or t.get('service_id') or ''), int(t.get('sched_dep_ts') or 0), t.get('station_role') or t.get('board_type') or '')
    for item in list(primary) + list(extra):
        k = key(item)
        if k in seen:
            continue
        seen.add(k)
        merged.append(item)
    merged.sort(key=lambda t: (t.get('sched_dep_ts') or 0, t.get('trainNum') or ''))
    return merged


def compute_reliability_score(
    total: int,
    on_time: int,
    avg_delay_min: float,
    max_delay_min: float,
    recovered_count: int = 0,
) -> dict | None:
    """
    Berekent een genormaliseerde betrouwbaarheidsscore (0–100).
    Hogere score = betrouwbaarder.
    Returns dict met score, label, color, pct_on_time, etc.
    of None als te weinig data.
    """
    if total < 5:
        return None
    pct = round(on_time / total * 100)
    score = float(pct)
    # Straf voor hoge gemiddelde vertraging (max -15 punten)
    score -= min(avg_delay_min * 2.0, 15.0)
    # Straf voor extreme uitschieters (max -10 punten)
    score -= min(max_delay_min / 10.0, 10.0)
    # Bonus voor ingehaalde vertragingen
    if total > 0:
        recovery_rate = recovered_count / total
        score += min(recovery_rate * 5.0, 4.0)
    score = max(5, min(100, round(score)))
    if score >= 90:
        label, color = "Uitstekend", "#3caf69"
    elif score >= 80:
        label, color = "Goed",       "#6ab84a"
    elif score >= 65:
        label, color = "Matig",      "#e5a317"
    elif score >= 50:
        label, color = "Zwak",       "#e07a20"
    else:
        label, color = "Slecht",     "#e84545"
    return {
        "score":          score,
        "label":          label,
        "color":          color,
        "pct_on_time":    pct,
        "avg_delay_min":  round(avg_delay_min, 1),
        "max_delay_min":  round(max_delay_min),
        "total":          total,
        "on_time":        on_time,
    }


def compute_reliability_from_summary(summary: dict) -> dict | None:
    """Wrapper voor summary dicts (output van summary_full_filtered of _compute_history_summary)."""
    total     = summary.get("total", 0)
    on_time   = summary.get("on_time") or (total - summary.get("delayed", 0))
    avg_delay = float(summary.get("avg_arrival_delay_min") or 0)
    max_delay = float(summary.get("max_peak_delay_min") or 0)
    recovered = summary.get("recovered_count", 0)
    return compute_reliability_score(total, on_time, avg_delay, max_delay, recovered)


def _score_summary(summary: dict) -> dict | None:
    return compute_reliability_from_summary(summary)


def reliability_for_prediction(pred: dict) -> dict | None:
    """
    Zet een route-prediction dict om naar een reliability dict.
    Consistent met compute_reliability_score zodat alle UI
    hetzelfde reliability-object ontvangt.
    """
    sample = pred.get("sample_size", 0)
    if sample < 5:
        return None
    pct   = pred.get("on_time_probability_pct") or 50
    avg   = float(pred.get("predicted_delay_min") or 0)
    peak  = float(pred.get("predicted_peak_delay_min") or 0)
    total = sample
    on_time = round(pct * total / 100)
    result = compute_reliability_score(total, on_time, avg, peak)
    if result:
        result["confidence"]   = pred.get("confidence", "laag")
        result["sample_size"]  = sample
        result["source"]       = "prediction"
    return result


def reliability_badge_dict(rel: dict | None) -> dict:
    """
    Geeft een badge-dict terug die door alle frontend templates gebruikt kan worden.
    Altijd een consistent object, ook als rel=None.
    """
    if not rel:
        return {"score": None, "label": "Geen data", "color": "var(--muted)",
                "css_class": "rel-badge moderate", "has_data": False}
    score = rel.get("score", 0)
    css   = ("rel-badge " +
             ("excellent" if score >= 90 else "good" if score >= 80 else
              "moderate" if score >= 65 else "poor" if score >= 50 else "bad"))
    return {**rel, "css_class": css, "has_data": True}


def _validate_limit(limit: int, max_val: int = 500, default: int = 100) -> int:
    return max(1, min(limit or default, max_val))


def _validate_days(days: int, max_val: int = 365, default: int = 60) -> int:
    return max(1, min(days or default, max_val))


def _sanitize_search(q: str | None, max_len: int = 80) -> str:
    """Strip en limiteer een vrije zoekterm; verwijder SQL-special chars."""
    if not q:
        return ""
    return q.strip()[:max_len].replace("%", "").replace("_", "")


def _fmt_departure(dep: dict, station: str) -> dict:
    delay_sec = int(dep.get("delay", 0))
    alerts    = dep.get("alerts", {}).get("alert", [])
    if isinstance(alerts, dict):
        alerts = [alerts]
    return {
        "id":              dep.get("id", ""),
        "trainNum":        dep.get("vehicle", "").replace("BE.NMBS.", ""),
        "type":            _train_type(dep.get("vehicle", "")),
        "time":            _ts_to_time(dep.get("time", 0)),
        "platform":        dep.get("platform", "?"),
        "platformChanged": (dep.get("platforminfo", {}).get("normal", "")
                            != dep.get("platforminfo", {}).get("current", "")),
        "delay":           round(delay_sec / 60),
        "to":              dep.get("stationinfo", {}).get("standardname", dep.get("station", "")),
        "from":            station,
        "via":             "",
        "line":            dep.get("vehicle", "").replace("BE.NMBS.", ""),
        "canceled":        dep.get("canceled", "0") == "1",
        "reasonCode":      alerts[0].get("header", "") if alerts else None,
    }


def _fmt_db_train(t: dict) -> dict:
    """Formatteer een last_poll_trips rij naar frontend liveboard-formaat."""
    dep_delay_s = int(t.get("dep_delay_s") or 0)
    sched_ts    = t.get("sched_dep_ts")
    return {
        "id":              t.get("vehicle_id", ""),
        "trainNum":        t.get("shortname", ""),
        "type":            t.get("train_type", "IC"),
        "time":            _ts_to_time(sched_ts) if sched_ts else "--:--",
        "platform":        t.get("platform") or "?",
        "platformChanged": False,
        "delay":           round(dep_delay_s / 60),
        "to":              t.get("dest_name") or t.get("direction") or "",
        "from":            t.get("origin_name") or "",
        "via":             "",
        "canceled":        bool(t.get("canceled", 0)),
        "reasonCode":      "",
        "line":            "",
        "occupancy":       "low",
    }


def _train_type(vehicle: str) -> str:
    v = vehicle.replace("BE.NMBS.", "").upper()
    for prefix, label in [("IC", "IC"), ("S", "S"), ("L", "L"), ("P", "P"),
                           ("THA", "INT"), ("TGV", "INT"), ("EUR", "INT")]:
        if v.startswith(prefix):
            return label
    return "IC"


def _ts_to_time(ts) -> str:
    try:
        import zoneinfo
        tz = BEL_TZ
        return datetime.fromtimestamp(int(ts), tz=tz).strftime("%H:%M")
    except Exception:
        return "--:--"


def _dedup_alerts(alerts: list[dict], seen_titles: set) -> list[dict]:
    """Dedupliceert op basis van title. Voeg nieuwe titles toe aan seen_titles (in-place)."""
    out = []
    for a in alerts:
        key = (a.get('title') or '').strip()[:80]
        if key and key not in seen_titles:
            seen_titles.add(key)
            out.append(a)
    return out


