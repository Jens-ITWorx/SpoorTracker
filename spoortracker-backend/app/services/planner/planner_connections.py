from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from ...deps import traindb
from ...helpers import reliability_badge_dict, reliability_for_prediction
from ...irail import fetch_connections, get_last_upstream_error
from ...provenance import build_provenance, merge_provenance
from ...realtime_runtime import runtime_registry
from ...triplogic import build_trip_segments, segment_risk_label
from .planner_core import _get_route_prediction, _normalize_date
from .planner_realtime import enrich_connections_with_runtime
from .planner_scoring import build_connection_score, sort_score_for_mode


def _transfer_score(
    wait_min: float,
    inbound_delay_min: float = 0.0,
    outbound_delay_min: float = 0.0,
    platform_change_prob: float = 0.0,
    station_complexity: int = 1,
    historical_miss_rate: float = 0.0,
) -> dict:
    buffer = wait_min - inbound_delay_min + min(outbound_delay_min, inbound_delay_min * 0.5)
    buffer = max(buffer, 0.0)

    if buffer >= 15:
        score = 95
    elif buffer >= 10:
        score = 85
    elif buffer >= 6:
        score = 70
    elif buffer >= 3:
        score = 45
    elif buffer >= 1:
        score = 20
    else:
        score = 5

    if platform_change_prob > 0.3:
        score -= round(platform_change_prob * 20)
    if station_complexity >= 3:
        score -= 8
    elif station_complexity == 2:
        score -= 3
    if historical_miss_rate > 0.1:
        score -= round(historical_miss_rate * 30)

    score = max(0, min(100, score))

    if score >= 80:
        label, color = "Safe", "var(--green)"
    elif score >= 55:
        label, color = "Tight", "var(--yellow)"
    elif score >= 30:
        label, color = "Risky", "var(--accent)"
    else:
        label, color = "Likely missed", "#c0392b"

    return {
        "score": score,
        "label": label,
        "color": color,
        "buffer_min": round(buffer, 1),
        "wait_min": wait_min,
        "inbound_delay": inbound_delay_min,
        "outbound_delay": outbound_delay_min,
        "factors": {
            "platform_change_prob": round(platform_change_prob, 2),
            "station_complexity": station_complexity,
            "historical_miss_rate": round(historical_miss_rate, 2),
        },
    }



def _platform_change_prob(station_name: str) -> float:
    if not traindb:
        return 0.0
    try:
        intel = traindb.get_station_intelligence(station_name)
        changes = intel.get("platform_changes", 0)
        total = intel.get("total_stops", 1) or 1
        return min(changes / total, 0.8)
    except Exception:
        return 0.0



def _station_complexity(name: str) -> int:
    complex_stations = {
        3: {"brussel", "bruxelles", "brussels", "gent", "gand", "antwerpen", "anvers", "liege", "luik", "leuven", "louvain"},
        2: {"mechelen", "malines", "kortrijk", "courtrai", "hasselt", "namur", "namen", "charleroi", "leuven", "mons", "bergen"},
    }
    lowered = (name or "").lower()
    for complexity, names in complex_stations.items():
        if any(token in lowered for token in names):
            return complexity
    return 1



def _enrich_transfer_scores(connections: list[dict], from_station: str, to_station: str) -> None:
    for conn in connections:
        segments = conn.get("segments") or []
        for idx, segment in enumerate(segments[:-1]):
            next_segment = segments[idx + 1]
            transfer_station = segment.get("to") or ""
            wait_min = float(conn.get("wait_min") or 0)

            seg_arr = segment.get("arrival_time") or ""
            next_dep = next_segment.get("departure_time") or ""
            if seg_arr and next_dep and len(seg_arr) == 5 and len(next_dep) == 5:
                try:
                    ah, am = map(int, seg_arr.split(":"))
                    dh, dm = map(int, next_dep.split(":"))
                    calc_wait = (dh * 60 + dm) - (ah * 60 + am)
                    if calc_wait < 0:
                        calc_wait += 24 * 60
                    wait_min = float(calc_wait)
                except Exception:
                    pass

            inbound_delay = float(segment.get("arrival_delay_min") or 0)
            outbound_delay = float(next_segment.get("departure_delay_min") or 0)
            transfer_score = _transfer_score(
                wait_min=wait_min,
                inbound_delay_min=inbound_delay,
                outbound_delay_min=outbound_delay,
                platform_change_prob=_platform_change_prob(str(transfer_station)),
                station_complexity=_station_complexity(str(transfer_station)),
            )
            segment["transfer_score"] = transfer_score



def _score_connection(conn: dict, from_station: str, to_station: str, mode: str = "reliable") -> float:
    """Legacy numeric score kept for older tests/adapters.

    The richer scorecard lives in planner_scoring.build_connection_score.
    """
    prediction = _get_route_prediction(from_station, to_station) if traindb else {"sample_size": 0}
    return float(build_connection_score(conn, from_station=from_station, to_station=to_station, sort_by=mode, prediction=prediction).get("overall", 0))



def _explain_connection(conn: dict, from_station: str, to_station: str) -> dict:
    scorecard = conn.get("score") if isinstance(conn.get("score"), dict) else build_connection_score(
        conn,
        from_station=from_station,
        to_station=to_station,
        sort_by="reliable",
        prediction={"sample_size": 0},
    )
    explanation = scorecard.get("explanation", {}) if isinstance(scorecard, dict) else {}
    return {
        "label": explanation.get("label") or scorecard.get("score_label") or "Alternatief",
        "score": scorecard.get("overall", conn.get("reliability_score", 0)),
        "strengths": explanation.get("strengths", [])[:4],
        "warnings": explanation.get("warnings", [])[:4],
        "tradeoffs": explanation.get("tradeoffs", [])[:3],
        "primary_reason": explanation.get("primary_reason") or scorecard.get("primary_reason") or "",
        "summary": explanation.get("summary") or scorecard.get("primary_reason") or "",
    }



def _build_prediction_badge(prediction: dict | None) -> dict | None:
    pred_mini = {
        "sample_size": prediction.get("sample_size", 0) if prediction else 0,
        "on_time_probability_pct": prediction.get("on_time_probability_pct", 0) if prediction else 0,
        "predicted_delay_min": prediction.get("predicted_delay_min", 0) if prediction else 0,
        "predicted_peak_delay_min": prediction.get("predicted_peak_delay_min", 0) if prediction else 0,
        "confidence": prediction.get("confidence", "laag") if prediction else "laag",
    }
    return reliability_badge_dict(reliability_for_prediction(pred_mini))



def _prepare_connections(connections: list[dict], from_station: str, to_station: str, sort_by: str, prediction: dict | None) -> list[dict]:
    for connection in connections:
        if not connection.get("segments"):
            connection["segments"] = build_trip_segments(connection)
        for segment in connection.get("segments", []):
            segment["risk_label"] = segment_risk_label(segment.get("connection_risk", "none"))
        connection["reliability_badge"] = _build_prediction_badge(prediction)
    _enrich_transfer_scores(connections, from_station, to_station)
    for connection in connections:
        scorecard = build_connection_score(
            connection,
            from_station=from_station,
            to_station=to_station,
            sort_by=sort_by,
            prediction=prediction or {"sample_size": 0},
        )
        connection["score"] = scorecard
        connection["reliability_score"] = int(scorecard.get("overall", 0))
        connection["score_label"] = scorecard.get("score_label")
        connection["recommendation_level"] = scorecard.get("tone")
        connection["explanation"] = _explain_connection(connection, from_station, to_station)
        connection["sort_score"] = sort_score_for_mode(scorecard, sort_by)
    connections.sort(key=lambda item: -item.get("sort_score", item.get("reliability_score", 0)))
    return connections


async def get_connections_payload(
    from_station: str,
    to_station: str,
    time: Optional[str] = None,
    date_str: Optional[str] = None,
    date: Optional[str] = None,
    sort_by: str = "reliable",
    travel_mode: str = "depart",
    max_transfers: Optional[int] = None,
    only_direct: bool = False,
) -> dict:
    normalized_date = _normalize_date(date_str or date or "")
    normalized_mode = "arrive" if str(travel_mode or "").lower() in {"arrive", "arrival", "aankomst"} else "depart"
    upstream_status = "ok"
    upstream_error = None
    try:
        try:
            connections = await fetch_connections(from_station, to_station, time, normalized_date, time_selection=normalized_mode)
        except TypeError as exc:
            # Several tests and local adapters monkeypatch the iRail facade with the
            # historical 4-argument signature. Keep that compatibility while the
            # real facade supports arrival/departure-oriented searches.
            if "time_selection" not in str(exc):
                raise
            connections = await fetch_connections(from_station, to_station, time, normalized_date)
        recent_error = get_last_upstream_error("connections")
        if recent_error and not connections:
            upstream_status = "unavailable"
            upstream_error = recent_error.get("message")
    except Exception as exc:
        connections = []
        upstream_status = "unavailable"
        upstream_error = f"{exc.__class__.__name__}: {exc}"

    pred_dt = None
    try:
        if normalized_date and time:
            pred_dt = datetime.fromisoformat(f"{normalized_date}T{time}")
        elif normalized_date:
            pred_dt = datetime.fromisoformat(f"{normalized_date}T12:00")
    except Exception:
        pred_dt = None

    prediction = _get_route_prediction(from_station, to_station, pred_dt)
    prepared_connections = _prepare_connections(connections, from_station, to_station, sort_by, prediction)
    prepared_connections = enrich_connections_with_runtime(prepared_connections, registry=runtime_registry)
    if only_direct:
        prepared_connections = [item for item in prepared_connections if int(item.get("changes") or item.get("transfers") or 0) == 0]
    elif max_transfers is not None:
        prepared_connections = [item for item in prepared_connections if int(item.get("changes") or item.get("transfers") or 0) <= int(max_transfers)]
    sort_labels = {
        "reliable": "Aanbevolen",
        "duration": "Snelste reis",
        "fastest": "Snelste reis",
        "fewest_transfers": "Minste overstappen",
        "safest_transfer": "Ruimste overstap",
    }
    empty_reason = "upstream_unavailable" if upstream_status != "ok" else ("no_connections" if not prepared_connections else None)
    warning_items = [upstream_error] if upstream_error else []
    provenance = build_provenance(
        source="irail_connections",
        count=len(prepared_connections),
        upstream_status=upstream_status,
        data_status="unavailable" if upstream_status != "ok" else ("empty" if not prepared_connections else "live"),
        quality="unavailable" if upstream_status != "ok" else None,
        warnings=warning_items,
        contract="planner_connections",
        notes=[
            f"travel_mode={normalized_mode}",
            f"sort_by={sort_by}",
            "iRail live planner is the primary source; no local GTFS route fallback is active yet.",
            "planner_score_v1 combines speed, reliability, transfer safety, comfort and live context.",
        ],
    )
    meta = merge_provenance({
        "source": "irail_connections",
        "upstream_status": upstream_status,
        "upstream_error": upstream_error,
        "empty_reason": empty_reason,
        "contract": "planner_connections",
        "scoring_version": "planner_score_v1",
        "ranking_basis": sort_labels.get(sort_by, sort_by),
    }, provenance)
    return {
        "from": from_station,
        "to": to_station,
        "connections": prepared_connections,
        "count": len(prepared_connections),
        "prediction": prediction,
        "sort_by": sort_by,
        "sort_label": sort_labels.get(sort_by, sort_by),
        "scoring": {
            "version": "planner_score_v1",
            "sort_by": sort_by,
            "basis": sort_labels.get(sort_by, sort_by),
            "explanation": "Verbindingen worden gescoord op reistijd, betrouwbaarheid, overstapveiligheid, comfort en live vertragingen.",
        },
        "travel_mode": normalized_mode,
        "search_context": {
            "from": from_station,
            "to": to_station,
            "date": normalized_date,
            "time": time,
            "mode": normalized_mode,
            "max_transfers": 0 if only_direct else max_transfers,
            "only_direct": bool(only_direct),
        },
        "meta": meta,
        "message": "De routeplannerbron antwoordt momenteel niet." if upstream_status != "ok" else None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
