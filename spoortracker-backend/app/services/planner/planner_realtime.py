from __future__ import annotations

from copy import deepcopy
from typing import Any

from ...realtime_runtime.registry import RealtimeTrainRegistry


def enrich_connections_with_runtime(
    connections: list[dict[str, Any]],
    *,
    registry: RealtimeTrainRegistry | None,
) -> list[dict[str, Any]]:
    enriched = deepcopy(connections or [])
    for connection in enriched:
        segments = connection.get("segments")
        if not isinstance(segments, list):
            segments = []
            connection["segments"] = segments

        matched = 0
        delayed = 0
        max_delay_seconds = 0
        warnings = []
        for index, segment in enumerate(segments):
            runtime_train = _runtime_train_for_segment(segment, registry)
            segment["runtime_train"] = runtime_train
            if runtime_train is None:
                continue
            matched += 1
            delay_seconds = int(runtime_train.get("delay_seconds") or 0)
            max_delay_seconds = max(max_delay_seconds, delay_seconds)
            if delay_seconds >= 300:
                delayed += 1
                delay_minutes = round(delay_seconds / 60)
                warnings.append(
                    {
                        "type": "delayed_segment",
                        "severity": "critical" if delay_minutes >= 15 else "warning",
                        "message": f"{runtime_train.get('shortname') or runtime_train.get('id')} heeft +{delay_minutes} min vertraging",
                        "segment_index": index,
                        "train_id": runtime_train.get("id"),
                        "delay_minutes": delay_minutes,
                    }
                )

        connection["runtime_context"] = {
            "source": "runtime_registry",
            "matched_segments": matched,
            "delayed_segments": delayed,
            "max_delay_seconds": max_delay_seconds,
            "max_delay_minutes": round(max_delay_seconds / 60),
            "has_conflict": delayed > 0,
        }
        connection["realtime_warnings"] = warnings
    return enriched


def _runtime_train_for_segment(
    segment: dict[str, Any],
    registry: RealtimeTrainRegistry | None,
) -> dict[str, Any] | None:
    if registry is None or not isinstance(segment, dict):
        return None
    train_id = (
        segment.get("train_id")
        or segment.get("vehicle_id")
        or segment.get("service_id")
        or segment.get("trainNum")
        or segment.get("shortname")
    )
    if not train_id:
        return None
    train = registry.get(str(train_id))
    return train.to_map_payload() if train else None
