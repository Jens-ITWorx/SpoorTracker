from __future__ import annotations

from typing import Any

from . import personal_service


_PATCHABLE_FIELDS = (
    "origin_name",
    "destination_name",
    "trip_date",
    "planned_departure",
    "planned_arrival",
    "actual_departure",
    "actual_arrival",
    "vehicle_id",
    "train_number",
    "train_type",
    "platform_origin",
    "platform_destination",
    "delay_minutes",
    "status",
    "notes",
    "segments_json",
    "score_json",
    "planner_context_json",
)


def update_user_trip(user_id: str | int, trip_id: int, updates: dict[str, Any]) -> dict | None:
    """Patch exactly one authenticated user's personal trip.

    ``personal_service._normalise_trip_input`` is also used for creates and adds
    default ``status``/``source`` values. A PATCH must never inherit those create
    defaults, otherwise changing an unrelated field can silently reset lifecycle
    state. This boundary strips create-only defaults unless the caller explicitly
    supplied them and keeps both UPDATE and follow-up SELECT fenced by user_id.
    """
    raw = dict(updates or {})
    normalised = personal_service._normalise_trip_input(raw)

    if "status" not in raw:
        normalised.pop("status", None)
    if "source" not in raw:
        normalised.pop("source", None)

    sets: list[str] = []
    params: list[Any] = []
    for field in _PATCHABLE_FIELDS:
        if field in normalised:
            sets.append(f"{field}=?")
            params.append(normalised[field])

    if not sets:
        return None

    sets.append("updated_at=?")
    params.append(personal_service._now_iso())
    owner = str(user_id)
    params.extend([owner, int(trip_id)])

    with personal_service._personal_db.get_conn() as conn:
        cursor = conn.execute(
            f"UPDATE user_trips SET {','.join(sets)} WHERE user_id=? AND trip_id=?",
            params,
        )
        if cursor.rowcount < 1:
            return None
        row = conn.execute(
            "SELECT * FROM user_trips WHERE user_id=? AND trip_id=?",
            (owner, int(trip_id)),
        ).fetchone()

    return personal_service.present_user_trip(dict(row)) if row else None
