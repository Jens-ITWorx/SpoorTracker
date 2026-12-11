from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from ...irail import fetch_connections
from .planner_connections import _prepare_connections
from .planner_core import _get_route_prediction
from ..stats.delay_policy import first_present


def _step_note(step_type: str, seg: dict, buffer_min: float | None = None) -> str:
    risk = seg.get("connection_risk", "none")
    delay = first_present(seg.get("dep_delay_min"), seg.get("arr_delay_min"), default=0)
    if step_type == "depart":
        return f"Verwachte vertraging: +{round(delay)} min" if delay > 5 else "Op schema"
    if step_type == "transfer":
        if risk == "very_high":
            return "⚠ Overstap vrijwel zeker verloren — alternatief sterk aanbevolen"
        if risk == "high":
            return "⚠ Krappe overstap — hou alternatieven in de gaten"
        if risk == "medium":
            return "~ Overstap kan onder druk komen bij vertraging"
        if buffer_min is not None and buffer_min >= 10:
            return f"Ruime overstap: {round(buffer_min)} min buffer"
        return "Overstap ok"
    if step_type == "arrive":
        if delay > 10:
            return f"Verwachte aankomstvertraging: +{round(delay)} min"
        if delay > 0:
            return f"Lichte vertraging mogelijk: +{round(delay)} min"
        return "Op schema aangekomen"
    return ""



def _guide_advice(steps: list[dict], from_station: str, to_station: str) -> str:
    risky = [step for step in steps if step.get("risk") in ("high", "very_high")]
    urgent = [step for step in steps if step.get("urgent")]
    if urgent:
        location = urgent[0].get("location", "")
        return f"Let op: overstap in {location} is erg krap. Overweeg een vroeger vertrek of alternatieve route."
    if risky:
        return "Eén of meer overstappen kunnen onder druk komen bij vertraging. Monitor de live status."
    if any(step.get("delay_min", 0) > 10 for step in steps):
        return "Reisplan heeft vertraging. Reken extra tijd in."
    return "Reisplan ziet er goed uit. Vertrek op tijd!"



def _alt_advantage(alt: dict, selected: dict) -> str:
    alt_score = alt.get("reliability_score", 0)
    sel_score = selected.get("reliability_score", 0)
    alt_segments = alt.get("segments", [])
    sel_segments = selected.get("segments", [])
    n_alt = max(0, len(alt_segments) - 1)
    n_sel = max(0, len(sel_segments) - 1)
    if alt_score > sel_score + 10:
        return f"Betrouwbaarder (+{alt_score - sel_score} punten)"
    if n_alt < n_sel:
        return "Minder overstappen"
    if n_alt > n_sel:
        return "Meer overstappen maar stabieler"
    return "Alternatief schema"


async def get_planner_guide_payload(
    from_station: str,
    to_station: str,
    time: Optional[str] = None,
    date: Optional[str] = None,
    conn_idx: int = 0,
    sort_by: str = "reliable",
) -> dict:
    try:
        connections = await fetch_connections(from_station, to_station, time, date)
    except Exception as exc:
        raise HTTPException(502, f"iRail niet bereikbaar: {exc}")

    if not connections:
        return {
            "from": from_station,
            "to": to_station,
            "steps": [],
            "summary": {"status": "no_connections"},
            "alternatives": [],
        }

    prediction = _get_route_prediction(from_station, to_station)
    prepared_connections = _prepare_connections(connections, from_station, to_station, sort_by, prediction)
    conn_idx = max(0, min(conn_idx, len(prepared_connections) - 1))
    selected = prepared_connections[conn_idx]
    segments = selected.get("segments", [])
    steps = []

    if segments:
        first = segments[0]
        steps.append({
            "step_type": "depart",
            "step_number": 1,
            "action": f"Stap in {first.get('train_id', '')}",
            "location": from_station,
            "platform": first.get("platform_out"),
            "time": first.get("dep_time", ""),
            "delay_min": first.get("dep_delay_min", 0),
            "risk": first.get("connection_risk", "none"),
            "risk_label": first.get("risk_label", ""),
            "train_id": first.get("train_id", ""),
            "direction": first.get("to", {}).get("name", "") if isinstance(first.get("to"), dict) else str(first.get("to", "")),
            "note": _step_note("depart", first),
        })

    for idx, segment in enumerate(segments):
        if idx <= 0:
            continue
        previous = segments[idx - 1]
        buffer_min = segment.get("transfer_buffer_min")
        risk = segment.get("connection_risk", "none")
        steps.append({
            "step_type": "transfer",
            "step_number": len(steps) + 1,
            "action": f"Overstap naar {segment.get('train_id', '')}",
            "location": segment.get("from", {}).get("name", "") if isinstance(segment.get("from"), dict) else str(segment.get("from", "")),
            "platform_arrive": previous.get("platform_in"),
            "platform_depart": segment.get("platform_out"),
            "time_arrive": previous.get("arr_time", ""),
            "time_depart": segment.get("dep_time", ""),
            "arr_delay_min": previous.get("arr_delay_min", 0),
            "dep_delay_min": segment.get("dep_delay_min", 0),
            "buffer_min": buffer_min,
            "risk": risk,
            "risk_label": segment.get("risk_label", ""),
            "train_id": segment.get("train_id", ""),
            "direction": segment.get("to", {}).get("name", "") if isinstance(segment.get("to"), dict) else str(segment.get("to", "")),
            "note": _step_note("transfer", segment, buffer_min=buffer_min),
            "urgent": risk in ("high", "very_high"),
        })

    if segments:
        last = segments[-1]
        steps.append({
            "step_type": "arrive",
            "step_number": len(steps) + 1,
            "action": f"Aankomst in {to_station}",
            "location": to_station,
            "platform": last.get("platform_in"),
            "time": last.get("arr_time", ""),
            "delay_min": last.get("arr_delay_min", 0),
            "risk": "none",
            "risk_label": "",
            "train_id": last.get("train_id", ""),
            "note": _step_note("arrive", last),
        })

    total_delay = sum(step.get("delay_min", 0) for step in steps)
    risky_steps = [step for step in steps if step.get("risk") in ("high", "very_high")]
    summary = {
        "from": from_station,
        "to": to_station,
        "departure_time": steps[0].get("time") if steps else "",
        "arrival_time": steps[-1].get("time") if steps else "",
        "n_transfers": sum(1 for step in steps if step["step_type"] == "transfer"),
        "total_delay_min": round(total_delay / max(len(steps), 1), 1),
        "has_risk": bool(risky_steps),
        "risk_count": len(risky_steps),
        "reliability_score": selected.get("reliability_score", 0),
        "status": "risky" if risky_steps else "ok",
        "advice": _guide_advice(steps, from_station, to_station),
    }

    alternatives = []
    if risky_steps and len(prepared_connections) > 1:
        for alt in prepared_connections[1:3]:
            alt_segments = alt.get("segments", [])
            alt_risk = any(seg.get("connection_risk") in ("high", "very_high") for seg in alt_segments)
            alternatives.append({
                "conn_idx": prepared_connections.index(alt),
                "reliability_score": alt.get("reliability_score", 0),
                "n_transfers": max(0, len(alt_segments) - 1),
                "departure_time": alt_segments[0].get("dep_time", "") if alt_segments else "",
                "arrival_time": alt_segments[-1].get("arr_time", "") if alt_segments else "",
                "has_risk": alt_risk,
                "advantage": _alt_advantage(alt, selected),
            })

    return {
        "from": from_station,
        "to": to_station,
        "conn_idx": conn_idx,
        "steps": steps,
        "summary": summary,
        "alternatives": alternatives,
        "n_connections": len(prepared_connections),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
