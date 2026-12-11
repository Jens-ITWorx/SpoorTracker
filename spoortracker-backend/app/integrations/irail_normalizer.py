"""Station metadata and iRail response shaping helpers."""
from __future__ import annotations

import csv
import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent


def _norm_station_key(value: str) -> str:
    value = (value or "").strip().casefold()
    repl = {"-": " ", "'": "", "é": "e", "è": "e", "ê": "e", "à": "a", "á": "a", "ï": "i", "î": "i", "ö": "o", "ô": "o", "ü": "u", "û": "u"}
    for a, b in repl.items():
        value = value.replace(a, b)
    value = re.sub(r"\s+", " ", value)
    return value


def _load_csv_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _build_station_indexes() -> tuple[list[dict], dict, dict, dict]:
    stations = _load_csv_rows(APP_DIR / "stations.csv")
    facilities = _load_csv_rows(APP_DIR / "facilities.csv")
    embarkments = _load_csv_rows(APP_DIR / "embarkment_statistics.csv")

    fac_by_uri = {r.get("URI", ""): r for r in facilities}
    emb_by_uri = {r.get("URI", ""): r for r in embarkments}
    station_index = {}

    for row in stations:
        uri = row.get("URI", "")
        names = [row.get("name", ""), row.get("alternative-fr", ""), row.get("alternative-nl", ""), row.get("alternative-de", ""), row.get("alternative-en", "")]
        if uri:
            station_index[_norm_station_key(uri)] = row
        for name in names:
            key = _norm_station_key(name)
            if key:
                station_index[key] = row

    for mapping in (fac_by_uri, emb_by_uri):
        for uri, row in mapping.items():
            key = _norm_station_key(row.get("name", ""))
            if key and key not in station_index:
                station_index[key] = {"URI": uri, "name": row.get("name", "")}
            if uri and _norm_station_key(uri) not in station_index:
                station_index[_norm_station_key(uri)] = {"URI": uri, "name": row.get("name", "")}

    return stations, station_index, fac_by_uri, emb_by_uri


STATION_ROWS, STATION_INDEX, FACILITIES_BY_URI, EMBARKMENTS_BY_URI = _build_station_indexes()

STATION_NAME_MAP = {
    _norm_station_key(row.get("name", "")): row.get("URI", "")
    for row in STATION_ROWS
    if row.get("name") and row.get("URI")
}
for row in STATION_ROWS:
    uri = row.get("URI", "")
    if not uri:
        continue
    for alt_key in (
        row.get("alternative-fr", ""),
        row.get("alternative-nl", ""),
        row.get("alternative-de", ""),
        row.get("alternative-en", ""),
    ):
        key = _norm_station_key(alt_key)
        if key and key not in STATION_NAME_MAP:
            STATION_NAME_MAP[key] = uri


def station_to_id(station: str) -> str:
    resolved = resolve_station(station)
    if resolved and resolved.get("uri"):
        return resolved["uri"]
    return STATION_NAME_MAP.get(_norm_station_key(station), "")


def _normalize_fac(raw: dict) -> dict:
    BOOL_FIELDS = {
        'ticket_vending_machine', 'luggage_lockers', 'free_parking', 'taxi',
        'bicycle_spots', 'blue-bike', 'bus', 'tram', 'metro', 'wheelchair_available',
        'ramp', 'elevated_platform', 'escalator_up', 'escalator_down',
        'elevator_platform', 'audio_induction_loop',
    }
    INT_FIELDS = {'disabled_parking_spots'}
    result = dict(raw)

    for field in BOOL_FIELDS:
        v = result.get(field, '')
        result[field] = bool(v and str(v).strip() not in ('0', 'false', 'False', ''))

    for field in INT_FIELDS:
        v = result.get(field, '')
        try:
            result[field] = int(str(v).strip()) if str(v).strip() else 0
        except Exception:
            result[field] = 0

    hyphen_keys = [k for k in result if '-' in k]
    for k in hyphen_keys:
        result[k.replace('-', '_')] = result[k]

    DAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    sales_hours = {}
    for day in DAYS:
        open_v = (result.get(f'sales_open_{day}') or '').strip()
        close_v = (result.get(f'sales_close_{day}') or '').strip()
        sales_hours[day] = {'open': open_v or None, 'close': close_v or None, 'is_open': bool(open_v and open_v != '0')}
    result['sales_hours'] = sales_hours
    return result


def get_station_meta(station: str) -> dict:
    key = _norm_station_key(station)
    base = STATION_INDEX.get(key, {})
    uri = base.get("URI", "")
    fac_raw = FACILITIES_BY_URI.get(uri, {})
    fac = _normalize_fac(fac_raw)
    emb = EMBARKMENTS_BY_URI.get(uri, {})
    display_name = base.get("name") or fac.get("name") or emb.get("name") or station
    return {
        "uri": uri,
        "display_name": display_name,
        "station": {
            "uri": uri,
            "name": base.get("name", display_name),
            "alternative_fr": base.get("alternative-fr", ""),
            "alternative_nl": base.get("alternative-nl", ""),
            "alternative_de": base.get("alternative-de", ""),
            "alternative_en": base.get("alternative-en", ""),
            "taf_tap_code": base.get("taf-tap-code", ""),
            "telegraph_code": base.get("telegraph-code", ""),
            "country_code": base.get("country-code", ""),
            "longitude": base.get("longitude", ""),
            "latitude": base.get("latitude", ""),
            "avg_stop_times": base.get("avg_stop_times", ""),
            "official_transfer_time": base.get("official_transfer_time", ""),
        },
        "facilities": fac,
        "embarkment": emb,
    }


def station_search_enriched(query: str, limit: int = 15) -> list[dict]:
    q = _norm_station_key(query)
    if not q:
        return []
    seen = set()
    results = []
    for row in STATION_ROWS:
        meta = get_station_meta(row.get("name", ""))
        names = [row.get("name", ""), row.get("alternative-fr", ""), row.get("alternative-nl", ""), row.get("alternative-de", ""), row.get("alternative-en", "")]
        hay = " ".join([n for n in names if n])
        key = _norm_station_key(hay)
        if q not in key:
            continue
        uri = meta.get("uri") or row.get("URI", "")
        if uri in seen:
            continue
        seen.add(uri)
        fac = meta.get("facilities", {})
        results.append({
            "name": row.get("name", ""),
            "display_name": meta.get("display_name") or row.get("name", ""),
            "uri": uri,
            "country_code": row.get("country-code", ""),
            "city": fac.get("city", ""),
            "zip": fac.get("zip", ""),
            "street": fac.get("street", ""),
            "latitude": row.get("latitude", ""),
            "longitude": row.get("longitude", ""),
            "alternative_names": [n for n in names[1:] if n],
        })
        if len(results) >= limit:
            break
    return results


def resolve_station(query: str) -> dict | None:
    if not query:
        return None
    q_norm = _norm_station_key(query)
    for row in STATION_ROWS:
        uri = row.get("URI", "")
        hafas = uri.split("/")[-1] if uri else ""
        if q_norm in (_norm_station_key(uri), _norm_station_key(hafas)):
            return _enrich_station_row(row, "exact")

    for row in STATION_ROWS:
        names = [row.get("name", ""), row.get("alternative-fr", ""), row.get("alternative-nl", ""), row.get("alternative-de", ""), row.get("alternative-en", "")]
        if any(_norm_station_key(n) == q_norm for n in names if n):
            return _enrich_station_row(row, "exact")

    for row in STATION_ROWS:
        names = [row.get("name", ""), row.get("alternative-fr", ""), row.get("alternative-nl", ""), row.get("alternative-de", "")]
        if any(_norm_station_key(n).startswith(q_norm) for n in names if n):
            return _enrich_station_row(row, "fuzzy")

    for row in STATION_ROWS:
        names = [row.get("name", ""), row.get("alternative-fr", ""), row.get("alternative-nl", ""), row.get("alternative-de", "")]
        if any(q_norm in _norm_station_key(n) for n in names if n):
            return _enrich_station_row(row, "approximate")

    return None


def _enrich_station_row(row: dict, confidence: str) -> dict:
    uri = row.get("URI", "")
    hafas_id = uri.split("/")[-1] if uri else ""
    meta = get_station_meta(row.get("name", ""))
    fac = meta.get("facilities", {})
    return {
        "name": row.get("name", ""),
        "display_name": meta.get("display_name") or row.get("name", ""),
        "uri": uri,
        "station_id": f"BE.NMBS.{hafas_id}" if hafas_id else "",
        "hafas_id": hafas_id,
        "country_code": row.get("country-code", ""),
        "latitude": row.get("latitude", ""),
        "longitude": row.get("longitude", ""),
        "alternative_names": [row.get(k, "") for k in ("alternative-fr", "alternative-nl", "alternative-de", "alternative-en") if row.get(k)],
        "city": fac.get("city", ""),
        "confidence": confidence,
    }


def station_search_scored(query: str, limit: int = 15) -> list[dict]:
    if not query:
        return []
    q_norm = _norm_station_key(query)
    seen: set[str] = set()
    results: list[dict] = []

    def _score(row: dict) -> tuple[int, str]:
        names = [row.get("name", ""), row.get("alternative-fr", ""), row.get("alternative-nl", ""), row.get("alternative-de", "")]
        norms = [_norm_station_key(n) for n in names if n]
        if any(n == q_norm for n in norms):
            return (0, "exact")
        if any(n.startswith(q_norm) for n in norms):
            return (1, "prefix")
        return (2, "substring")

    for row in STATION_ROWS:
        names = [row.get("name", ""), row.get("alternative-fr", ""), row.get("alternative-nl", ""), row.get("alternative-de", "")]
        if not any(q_norm in _norm_station_key(n) for n in names if n):
            continue
        uri = row.get("URI", "")
        if uri in seen:
            continue
        seen.add(uri)
        order, conf = _score(row)
        results.append((order, _enrich_station_row(row, conf)))

    results.sort(key=lambda x: x[0])
    return [r for _, r in results[:limit]]


def build_station_info_response(station: str, departures: list[dict], arrivals: list[dict], meta: dict) -> dict:
    station_meta = meta.get("station", {})
    fac = meta.get("facilities", {})
    embark = meta.get("embarkment", {})

    transfer_minutes = None
    try:
        ot = station_meta.get("official_transfer_time") or 0
        if ot:
            transfer_minutes = max(0, int(float(str(ot).strip() or 0) / 60))
    except Exception:
        transfer_minutes = None

    address_parts = [fac.get("street"), " ".join([p for p in [fac.get("zip"), fac.get("city")] if p]).strip()]
    address = ", ".join([p for p in address_parts if p])

    return {
        "station": station,
        "departures": departures,
        "arrivals": arrivals,
        "count_departures": len(departures),
        "count_arrivals": len(arrivals),
        "meta": {
            "uri": meta.get("uri") or station_meta.get("uri"),
            "name": meta.get("display_name") or station,
            "alternative_names": {
                "nl": station_meta.get("alternative_nl"),
                "fr": station_meta.get("alternative_fr"),
                "de": station_meta.get("alternative_de"),
                "en": station_meta.get("alternative_en"),
            },
            "codes": {
                "taf_tap_code": station_meta.get("taf_tap_code", ""),
                "telegraph_code": station_meta.get("telegraph_code", ""),
                "country_code": station_meta.get("country_code", ""),
            },
            "stats": {
                "avg_stop_times": station_meta.get("avg_stop_times"),
                "official_transfer_time_seconds": station_meta.get("official_transfer_time"),
                "official_transfer_time_minutes": transfer_minutes,
                "weekday_embarkments": embark.get("average_weekday_embarkments"),
                "saturday_embarkments": embark.get("average_saturday_embarkments"),
                "sunday_embarkments": embark.get("average_sunday_embarkments"),
            },
            "address": {
                "street": fac.get("street"),
                "zip": fac.get("zip"),
                "city": fac.get("city"),
                "full": address,
            },
            "facilities": fac,
        },
    }
