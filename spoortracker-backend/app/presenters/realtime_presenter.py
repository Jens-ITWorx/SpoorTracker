from __future__ import annotations


def format_realtime_status(data: dict) -> dict:
    return {
        "meta": {"source": "runtime", "count": 1},
        "data": data,
        "error": None,
    }


def format_realtime_snapshot(payload: dict) -> dict:
    return {
        "meta": {
            "source": "realtime",
            "count": len(payload.get("features") or []),
            "generated_at": payload.get("generated_at"),
        },
        "data": payload,
        "error": None,
    }


def format_realtime_snapshot_history(records: list[dict], *, summary: dict) -> dict:
    return {
        "meta": {
            "source": "realtime_snapshot_store",
            "count": len(records),
            "summary": summary,
        },
        "data": records,
        "error": None,
    }


def format_realtime_snapshot_latest(record: dict | None) -> dict:
    return {
        "meta": {
            "source": "realtime_snapshot_store",
            "count": 1 if record else 0,
        },
        "data": record,
        "error": None,
    }


def format_realtime_persisted_snapshot_history(records: list[dict], *, summary: dict) -> dict:
    return {
        "meta": {
            "source": "realtime_snapshot_persistence",
            "count": len(records),
            "summary": summary,
        },
        "data": records,
        "error": None,
    }


def format_realtime_persisted_snapshot_latest(record: dict | None) -> dict:
    return {
        "meta": {
            "source": "realtime_snapshot_persistence",
            "count": 1 if record else 0,
        },
        "data": record,
        "error": None,
    }


def format_realtime_persisted_snapshot_lookup(record: dict | None) -> dict:
    found = record is not None
    return {
        "meta": {
            "source": "realtime_snapshot_persistence",
            "count": 1 if found else 0,
            "found": found,
        },
        "data": record,
        "error": None if found else {
            "code": "snapshot_not_found",
            "message": "Persisted runtime snapshot not found.",
        },
    }


def format_realtime_persisted_snapshot_replay(record: dict | None) -> dict:
    found = record is not None
    snapshot = record.get("snapshot") if found and isinstance(record, dict) else None
    replayable = bool(found and record.get("replayable", True) and isinstance(snapshot, dict))
    return {
        "meta": {
            "source": "realtime_snapshot_replay",
            "count": int(record.get("count") or 0) if replayable else 0,
            "found": found,
            "replayable": replayable,
            "snapshot_id": record.get("id") if found else None,
            "recorded_at": record.get("recorded_at") if found else None,
            "generated_at": record.get("generated_at") if found else None,
        },
        "data": snapshot if replayable else None,
        "error": None if replayable else {
            "code": "snapshot_not_found",
            "message": (
                "Persisted runtime snapshot is not replayable."
                if found
                else "Persisted runtime snapshot not found."
            ),
        },
    }


def format_realtime_health(data: dict) -> dict:
    return {
        "meta": {
            "source": "realtime_health",
            "count": 1,
        },
        "data": data,
        "error": None,
    }


def format_realtime_lifecycle_events(events: list[dict], *, summary: dict) -> dict:
    return {
        "meta": {
            "source": "runtime_event_store",
            "count": len(events),
            "summary": summary,
        },
        "data": events,
        "error": None,
    }


def format_realtime_train_context(data: dict) -> dict:
    return {
        "meta": {
            "source": "runtime_registry",
            "count": 1 if data.get("found") else 0,
            "found": data.get("found"),
        },
        "data": data,
        "error": None,
    }


def format_realtime_network_intelligence(data: dict) -> dict:
    return {
        "meta": {
            "source": "realtime_network_intelligence",
            "count": data.get("total_count", 0),
        },
        "data": data,
        "error": None,
    }


def format_realtime_alerts(alerts: list[dict]) -> dict:
    return {
        "meta": {
            "source": "realtime_alerts",
            "count": len(alerts),
        },
        "data": alerts,
        "error": None,
    }


def format_realtime_diagnostics(data: dict) -> dict:
    return {
        "meta": {
            "source": "realtime_diagnostics",
            "count": 1,
        },
        "data": data,
        "error": None,
    }


def format_realtime_snapshot_maintenance(data: dict) -> dict:
    return {
        "meta": {
            "source": "realtime_snapshot_maintenance",
            "count": 1,
        },
        "data": data,
        "error": None,
    }


def format_realtime_cleanup(data: dict) -> dict:
    return {
        "meta": {
            "source": "runtime_registry_cleanup",
            "count": 1,
        },
        "data": data,
        "error": None,
    }


def format_realtime_observability(data: dict) -> dict:
    return {
        "meta": {
            "source": "runtime_observability",
            "count": 1,
            "contract": data.get("version", "runtime_observability_v1"),
        },
        "data": data,
        "error": None,
    }


def format_realtime_capabilities(data: dict) -> dict:
    return {
        "meta": {"source": "realtime", "count": len(data.get("websocket_paths") or [])},
        "data": data,
        "error": None,
    }
