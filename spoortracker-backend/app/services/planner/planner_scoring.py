from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from ..stats.delay_policy import first_present


SortMode = str


@dataclass(frozen=True)
class ScoreWeights:
    speed: float
    reliability: float
    transfer: float
    comfort: float
    live: float


WEIGHTS: dict[str, ScoreWeights] = {
    "reliable": ScoreWeights(speed=0.18, reliability=0.34, transfer=0.24, comfort=0.10, live=0.14),
    "duration": ScoreWeights(speed=0.52, reliability=0.18, transfer=0.14, comfort=0.06, live=0.10),
    "fastest": ScoreWeights(speed=0.52, reliability=0.18, transfer=0.14, comfort=0.06, live=0.10),
    "fewest_transfers": ScoreWeights(speed=0.16, reliability=0.22, transfer=0.44, comfort=0.08, live=0.10),
    "safest_transfer": ScoreWeights(speed=0.12, reliability=0.24, transfer=0.48, comfort=0.06, live=0.10),
}


def _clamp(value: float, minimum: float = 0.0, maximum: float = 100.0) -> int:
    return int(round(max(minimum, min(maximum, value))))


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except Exception:
        return default


def _segments(conn: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    raw = conn.get("segments") or conn.get("legs") or []
    return [item for item in raw if isinstance(item, Mapping)]


def _changes(conn: Mapping[str, Any], segments: Iterable[Mapping[str, Any]]) -> int:
    raw = conn.get("changes", conn.get("transfers"))
    if raw is not None:
        return max(0, int(_num(raw)))
    return max(0, len(list(segments)) - 1)


def _duration_min(conn: Mapping[str, Any]) -> float:
    duration = _num(conn.get("duration_min") or conn.get("durationMinutes"), 0)
    if duration > 0:
        return duration
    text = str(conn.get("duration") or "")
    digits = "".join(ch if ch.isdigit() else " " for ch in text).split()
    return _num(digits[0], 999) if digits else 999


def _max_live_delay_min(conn: Mapping[str, Any], segments: list[Mapping[str, Any]]) -> float:
    runtime = conn.get("runtime_context") if isinstance(conn.get("runtime_context"), Mapping) else {}
    values = [_num(runtime.get("max_delay_minutes"), 0), _num(first_present(conn.get("delay_minutes"), conn.get("delay_min"), default=0), 0)]
    for segment in segments:
        values.extend([
            _num(segment.get("arrival_delay_min"), 0),
            _num(segment.get("departure_delay_min"), 0),
            _num(first_present(segment.get("delay_minutes"), segment.get("delay_min"), default=0), 0),
        ])
        runtime_train = segment.get("runtime_train") if isinstance(segment.get("runtime_train"), Mapping) else {}
        values.append(_num(first_present(runtime_train.get("delay_minutes"), runtime_train.get("delay_min"), default=0), 0))
    return max(values or [0])


def _min_transfer_buffer(segments: list[Mapping[str, Any]]) -> float | None:
    buffers = [_num(segment.get("transfer_buffer_min"), -1) for segment in segments]
    buffers = [value for value in buffers if value >= 0]
    return min(buffers) if buffers else None


def _risk_counts(segments: list[Mapping[str, Any]]) -> dict[str, int]:
    counts = {"low": 0, "medium": 0, "high": 0, "very_high": 0}
    for segment in segments:
        risk = str(segment.get("connection_risk") or "none").lower()
        if risk in counts:
            counts[risk] += 1
        transfer_score = segment.get("transfer_score") if isinstance(segment.get("transfer_score"), Mapping) else {}
        label = str(transfer_score.get("label") or "").lower()
        if "likely" in label or "miss" in label:
            counts["very_high"] += 1
        elif "risky" in label:
            counts["high"] += 1
        elif "tight" in label:
            counts["medium"] += 1
    return counts


def compute_speed_score(duration_min: float) -> int:
    if duration_min <= 0 or duration_min >= 999:
        return 35
    # 30 min is excellent; 180+ min is low but not zero because long trips can be valid.
    return _clamp(112 - duration_min * 0.45, 20, 100)


def compute_reliability_score(prediction: Mapping[str, Any] | None, max_live_delay_min: float, risk_counts: Mapping[str, int]) -> tuple[int, dict[str, Any]]:
    prediction = prediction or {}
    sample_size = int(_num(prediction.get("sample_size"), 0))
    on_time_pct = _num(prediction.get("on_time_probability_pct"), 62 if sample_size < 5 else 50)
    predicted_delay = _num(prediction.get("predicted_delay_min"), 0)
    score = on_time_pct
    if sample_size < 5:
        score = 62
    score -= min(max_live_delay_min * 2.0, 28)
    score -= min(predicted_delay * 1.4, 22)
    score -= risk_counts.get("very_high", 0) * 18 + risk_counts.get("high", 0) * 10 + risk_counts.get("medium", 0) * 4
    confidence = "high" if sample_size >= 30 else "medium" if sample_size >= 10 else "low"
    return _clamp(score, 5, 100), {"sample_size": sample_size, "on_time_pct": round(on_time_pct, 1), "predicted_delay_min": round(predicted_delay, 1), "confidence": confidence}


def compute_transfer_score(changes: int, min_buffer: float | None, risk_counts: Mapping[str, int]) -> tuple[int, dict[str, Any]]:
    score = 100 - changes * 22
    if min_buffer is not None:
        if min_buffer < 3:
            score -= 42
        elif min_buffer < 6:
            score -= 26
        elif min_buffer < 10:
            score -= 10
        elif min_buffer >= 15:
            score += 5
    score -= risk_counts.get("very_high", 0) * 22 + risk_counts.get("high", 0) * 12 + risk_counts.get("medium", 0) * 5
    return _clamp(score, 0, 100), {"changes": changes, "min_buffer_min": min_buffer, "risk_counts": dict(risk_counts)}


def compute_comfort_score(changes: int, duration_min: float, has_runtime_match: bool) -> int:
    score = 86 - changes * 15
    if duration_min > 120:
        score -= 10
    elif duration_min <= 45:
        score += 4
    if has_runtime_match:
        score += 4
    return _clamp(score, 10, 100)


def compute_live_score(max_delay_min: float, has_runtime_match: bool, has_conflict: bool) -> int:
    score = 78 if has_runtime_match else 62
    score -= min(max_delay_min * 2.4, 35)
    if has_conflict:
        score -= 10
    return _clamp(score, 5, 100)


def _label(overall: int, risk_counts: Mapping[str, int], max_delay_min: float) -> tuple[str, str]:
    if risk_counts.get("very_high", 0) or overall < 40:
        return "Riskant alternatief", "critical"
    if risk_counts.get("high", 0) or max_delay_min >= 15 or overall < 58:
        return "Voorzichtig plannen", "warning"
    if overall >= 82:
        return "Sterk aanbevolen", "strong"
    if overall >= 70:
        # Not "Aanbevolen": the planner UI reserves that word for the single
        # top-ranked option, and a quality tier with the same name made every
        # decent option look equally recommended.
        return "Goede optie", "good"
    return "Alternatief", "neutral"


def build_score_explanation(
    *,
    overall: int,
    speed: int,
    reliability: int,
    transfer: int,
    comfort: int,
    live: int,
    duration_min: float,
    changes: int,
    max_delay_min: float,
    min_buffer: float | None,
    risk_counts: Mapping[str, int],
    prediction_meta: Mapping[str, Any],
) -> dict[str, Any]:
    strengths: list[str] = []
    warnings: list[str] = []
    tradeoffs: list[str] = []

    if changes == 0:
        strengths.append("Directe verbinding zonder overstap")
    elif changes == 1:
        strengths.append("Eén overstap")
    else:
        tradeoffs.append(f"{changes} overstappen")

    if duration_min and duration_min < 999:
        if speed >= 80:
            strengths.append(f"Snelle reistijd ({round(duration_min)} min)")
        else:
            tradeoffs.append(f"Reistijd {round(duration_min)} min")

    if min_buffer is not None:
        if min_buffer >= 12:
            strengths.append(f"Ruime overstapbuffer ({round(min_buffer)} min)")
        elif min_buffer < 6:
            warnings.append(f"Krappe overstapbuffer ({round(min_buffer)} min)")

    if reliability >= 78:
        strengths.append("Betrouwbaar volgens beschikbare historie")
    elif reliability < 55:
        warnings.append("Lagere betrouwbaarheid volgens beschikbare data")

    if max_delay_min >= 15:
        warnings.append(f"Hoge actuele vertraging: +{round(max_delay_min)} min")
    elif max_delay_min > 0:
        tradeoffs.append(f"Actuele vertraging: +{round(max_delay_min)} min")
    elif live >= 75:
        strengths.append("Geen relevante livevertraging gevonden")

    if risk_counts.get("very_high", 0):
        warnings.append("Zeer hoog overstaprisico")
    elif risk_counts.get("high", 0):
        warnings.append("Verhoogd overstaprisico")

    confidence = prediction_meta.get("confidence") or "low"
    if confidence == "low":
        tradeoffs.append("Beperkte historische dekking")

    label, tone = _label(overall, risk_counts, max_delay_min)
    primary = strengths[0] if strengths else warnings[0] if warnings else tradeoffs[0] if tradeoffs else "Gebalanceerde reisoptie"
    summary_parts = [primary]
    if warnings:
        summary_parts.append(f"Let op: {warnings[0]}")
    elif tradeoffs:
        summary_parts.append(tradeoffs[0])

    return {
        "label": label,
        "tone": tone,
        "primary_reason": primary,
        "summary": " · ".join(summary_parts),
        "strengths": strengths[:4],
        "warnings": warnings[:4],
        "tradeoffs": tradeoffs[:3],
    }


def build_connection_score(
    conn: Mapping[str, Any],
    *,
    from_station: str = "",
    to_station: str = "",
    sort_by: str = "reliable",
    prediction: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    segments = _segments(conn)
    changes = _changes(conn, segments)
    duration_min = _duration_min(conn)
    max_delay = _max_live_delay_min(conn, segments)
    min_buffer = _min_transfer_buffer(segments)
    risk_counts = _risk_counts(segments)
    runtime = conn.get("runtime_context") if isinstance(conn.get("runtime_context"), Mapping) else {}
    has_runtime_match = bool(_num(runtime.get("matched_segments"), 0) > 0)
    has_conflict = bool(runtime.get("has_conflict") or risk_counts.get("high") or risk_counts.get("very_high"))

    speed = compute_speed_score(duration_min)
    reliability, prediction_meta = compute_reliability_score(prediction, max_delay, risk_counts)
    transfer, transfer_meta = compute_transfer_score(changes, min_buffer, risk_counts)
    comfort = compute_comfort_score(changes, duration_min, has_runtime_match)
    live = compute_live_score(max_delay, has_runtime_match, has_conflict)
    normalized_sort = "fastest" if sort_by == "duration" else (sort_by or "reliable")
    weights = WEIGHTS.get(normalized_sort, WEIGHTS["reliable"])
    overall = _clamp(
        speed * weights.speed
        + reliability * weights.reliability
        + transfer * weights.transfer
        + comfort * weights.comfort
        + live * weights.live
    )
    explanation = build_score_explanation(
        overall=overall,
        speed=speed,
        reliability=reliability,
        transfer=transfer,
        comfort=comfort,
        live=live,
        duration_min=duration_min,
        changes=changes,
        max_delay_min=max_delay,
        min_buffer=min_buffer,
        risk_counts=risk_counts,
        prediction_meta=prediction_meta,
    )
    return {
        "version": "planner_score_v1",
        "overall": overall,
        "score_label": explanation["label"],
        "tone": explanation["tone"],
        "primary_reason": explanation["primary_reason"],
        "components": {
            "speed": speed,
            "reliability": reliability,
            "transfer": transfer,
            "comfort": comfort,
            "live": live,
        },
        "weights": weights.__dict__,
        "factors": {
            "from": from_station,
            "to": to_station,
            "duration_min": None if duration_min >= 999 else round(duration_min, 1),
            "changes": changes,
            "max_live_delay_min": round(max_delay, 1),
            "min_transfer_buffer_min": None if min_buffer is None else round(min_buffer, 1),
            "risk_counts": dict(risk_counts),
            "prediction": dict(prediction_meta),
            "runtime_matched": has_runtime_match,
        },
        "explanation": explanation,
    }


def sort_score_for_mode(score: Mapping[str, Any], sort_by: str = "reliable") -> int:
    components = score.get("components") if isinstance(score.get("components"), Mapping) else {}
    normalized = "fastest" if sort_by == "duration" else (sort_by or "reliable")
    if normalized == "fastest":
        return int(_num(components.get("speed"), score.get("overall", 0)))
    if normalized in {"fewest_transfers", "safest_transfer"}:
        return int(_num(components.get("transfer"), score.get("overall", 0)))
    return int(_num(score.get("overall"), 0))
