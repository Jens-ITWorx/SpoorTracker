"""User-scoped personal trip export helpers.

These exports intentionally read only ``personal_db.user_trips`` through the
canonical personal service. The legacy global TripStore is not a user boundary
and must never back authenticated user exports.
"""
from __future__ import annotations

import csv
import io
import json

from fastapi.responses import StreamingResponse

from ..config import EXPORT_MAX_ROWS
from . import personal_service


def _user_rows(user_id: str, from_date: str | None, to_date: str | None) -> list[dict]:
    result = personal_service.list_user_trips(
        str(user_id),
        limit=EXPORT_MAX_ROWS,
        offset=0,
        from_date=from_date,
        to_date=to_date,
    )
    return list(result.get("data") or [])


def export_user_trips_json(user_id: str, from_date: str | None = None, to_date: str | None = None):
    rows = _user_rows(user_id, from_date, to_date)
    payload = json.dumps({"trips": rows, "count": len(rows)}, ensure_ascii=False, indent=2)
    return StreamingResponse(
        iter([payload]),
        media_type="application/json",
        headers={"Content-Disposition": "attachment; filename=spoortracker-mijn-ritten.json"},
    )


def export_user_trips_csv(user_id: str, from_date: str | None = None, to_date: str | None = None):
    rows = _user_rows(user_id, from_date, to_date)
    out = io.StringIO()
    fields = [
        "trip_id",
        "trip_date",
        "planned_departure",
        "planned_arrival",
        "actual_departure",
        "actual_arrival",
        "vehicle_id",
        "train_number",
        "train_type",
        "origin_name",
        "destination_name",
        "platform_origin",
        "platform_destination",
        "delay_minutes",
        "status",
        "source",
        "notes",
        "created_at",
        "updated_at",
    ]
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return StreamingResponse(
        iter([out.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=spoortracker-mijn-ritten.csv"},
    )
