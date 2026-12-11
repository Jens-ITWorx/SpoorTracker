from __future__ import annotations

import os
from typing import Any

from ..auth import list_users
from . import personal_service


def resolve_mail_import_user(mailbox_email: str | None = None) -> dict | None:
    """Resolve a single active owner for automatic mailbox imports.

    Resolution is deliberately fail-closed:
    1. explicit MAIL_IMPORT_USER_ID when it references an active user;
    2. exact auth-user email match for the configured mailbox;
    3. the only active user in a true single-user deployment.

    Ambiguous multi-user installations never fall back to a global store.
    """
    active_users = [u for u in list_users() if bool(u.get("is_active"))]
    explicit = (os.getenv("MAIL_IMPORT_USER_ID") or "").strip()
    if explicit:
        try:
            expected_id = int(explicit)
        except ValueError:
            return None
        return next((u for u in active_users if int(u.get("id") or -1) == expected_id), None)

    mailbox = (mailbox_email or os.getenv("USER_EMAIL") or "").strip().lower()
    if mailbox:
        matches = [u for u in active_users if str(u.get("email") or "").strip().lower() == mailbox]
        if len(matches) == 1:
            return matches[0]

    if len(active_users) == 1:
        return active_users[0]
    return None


def _canonical_status(value: Any) -> str:
    status = str(value or "").strip().lower()
    if status in {"past", "completed", "arrived"}:
        return "completed"
    if status in {"cancelled", "canceled"}:
        return "cancelled"
    if status == "active":
        return "active"
    return "planned"


def canonical_user_trip_payload(trip: dict[str, Any]) -> dict[str, Any]:
    """Map the legacy NMBS-mail parser shape to the canonical user-trip schema."""
    metadata = {
        "mail_received_at": trip.get("received_at"),
        "booking_ref": trip.get("booking_ref"),
        "delay_reason": trip.get("delay_reason"),
        "import_source": "nmbs_mail",
    }
    return {
        "origin_name": trip.get("from_station"),
        "destination_name": trip.get("to_station"),
        "trip_date": trip.get("departure_date"),
        "planned_departure": trip.get("departure_time"),
        "actual_departure": trip.get("actual_departure"),
        "vehicle_id": trip.get("train_id"),
        "train_type": trip.get("train_type"),
        "platform_origin": trip.get("platform"),
        "delay_minutes": int(trip.get("delay_minutes") or 0),
        "status": _canonical_status(trip.get("status")),
        "source": "email",
        "planner_context": {k: v for k, v in metadata.items() if v not in (None, "")},
    }


def import_mail_trip(user_id: int | str, trip: dict[str, Any]) -> dict[str, Any]:
    """Create or refresh one canonical personal trip idempotently."""
    owner = str(user_id)
    payload = canonical_user_trip_payload(trip)
    with personal_service._personal_db.get_conn() as conn:
        existing = conn.execute(
            """
            SELECT * FROM user_trips
            WHERE user_id=? AND source='email'
              AND COALESCE(trip_date,'')=COALESCE(?, '')
              AND COALESCE(origin_name,'')=COALESCE(?, '')
              AND COALESCE(destination_name,'')=COALESCE(?, '')
              AND COALESCE(planned_departure,'')=COALESCE(?, '')
              AND COALESCE(vehicle_id,'')=COALESCE(?, '')
            ORDER BY trip_id DESC LIMIT 1
            """,
            (
                owner,
                payload.get("trip_date"),
                payload.get("origin_name"),
                payload.get("destination_name"),
                payload.get("planned_departure"),
                payload.get("vehicle_id"),
            ),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE user_trips
                SET delay_minutes=?, actual_departure=?, platform_origin=?, status=?,
                    planner_context_json=?, updated_at=?
                WHERE user_id=? AND trip_id=?
                """,
                (
                    payload.get("delay_minutes", 0),
                    payload.get("actual_departure"),
                    payload.get("platform_origin"),
                    payload.get("status"),
                    personal_service._json_dumps(payload.get("planner_context")),
                    personal_service._now_iso(),
                    owner,
                    int(existing["trip_id"]),
                ),
            )
            refreshed = conn.execute(
                "SELECT * FROM user_trips WHERE user_id=? AND trip_id=?",
                (owner, int(existing["trip_id"])),
            ).fetchone()
            return personal_service.present_user_trip(dict(refreshed))

    return personal_service.create_user_trip(owner, payload)
