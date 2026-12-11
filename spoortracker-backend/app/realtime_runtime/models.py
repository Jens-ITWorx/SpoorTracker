from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


MAX_DELAY_SECONDS = 6 * 60 * 60
DELAYED_THRESHOLD_SECONDS = 5 * 60


class RuntimeLifecycle(str, Enum):
    ACTIVE = "active"
    DELAYED = "delayed"
    STALE = "stale"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class RuntimePosition:
    lat: float
    lon: float


@dataclass(frozen=True)
class DelayInfo:
    seconds: int
    minutes: int
    bucket: str


@dataclass
class RuntimeTrain:
    train_id: str
    shortname: str = ""
    train_number: str = ""
    category: str = ""
    origin: str = ""
    destination: str = ""
    previous_stop: str = ""
    next_stop: str = ""
    platform: str = ""
    position: RuntimePosition | None = None
    delay_seconds: int = 0
    delay_minutes: int = 0
    delay_bucket: str = "on_time"
    lifecycle: RuntimeLifecycle = RuntimeLifecycle.ACTIVE
    first_seen: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_seen: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_update_source: str = "unknown"
    poll_count: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: dict[str, Any], *, source: str) -> "RuntimeTrain":
        now = utc_now()
        train_id = normalize_train_id(
            payload.get("id")
            or payload.get("train_id")
            or payload.get("vehicle_id")
            or payload.get("trainNum")
            or payload.get("shortname")
            or ""
        )
        delay = build_delay_info(payload)
        lifecycle = lifecycle_from_payload(payload, delay.seconds)
        return cls(
            train_id=train_id,
            shortname=str(payload.get("shortname") or payload.get("train_no") or payload.get("trainNum") or "").strip(),
            train_number=str(payload.get("train_number") or payload.get("trainNum") or "")
            .replace("BE.NMBS.", "")
            .replace(".", " ")
            .strip(),
            category=str(payload.get("type") or payload.get("category") or payload.get("train_type") or "")
            .upper()
            .strip(),
            origin=str(payload.get("origin") or payload.get("from") or "").strip(),
            destination=str(payload.get("destination") or payload.get("direction") or payload.get("to") or "").strip(),
            previous_stop=str(payload.get("previous_stop") or payload.get("previous_station") or "").strip(),
            next_stop=str(payload.get("next_stop") or payload.get("next_station") or payload.get("direction") or "").strip(),
            platform=str(payload.get("platform") or "").strip(),
            position=position_from_payload(payload),
            delay_seconds=delay.seconds,
            delay_minutes=delay.minutes,
            delay_bucket=delay.bucket,
            lifecycle=lifecycle,
            first_seen=parse_datetime(payload.get("first_seen")) or now,
            last_seen=parse_datetime(payload.get("last_seen")) or now,
            last_update_source=source,
            poll_count=parse_poll_count(payload.get("poll_count")),
            metadata={
                "status": payload.get("status"),
                "active": payload.get("active", True),
                "position_source": payload.get("position_source"),
                "position_confidence": payload.get("position_confidence"),
                "trip_id": payload.get("trip_id"),
                "segment_pct": payload.get("segment_pct"),
                "stop_count": payload.get("stop_count"),
                "rail_snapped": payload.get("rail_snapped"),
                "rail_snap_distance_m": payload.get("rail_snap_distance_m"),
                "rail_ref": payload.get("rail_ref"),
                "original_lat": payload.get("original_lat"),
                "original_lon": payload.get("original_lon"),
            },
        )

    def merge(self, payload: dict[str, Any], *, source: str) -> None:
        incoming = RuntimeTrain.from_payload(payload, source=source)
        if incoming.train_id and incoming.train_id != self.train_id:
            return
        if incoming.last_seen < self.last_seen:
            return
        self.shortname = incoming.shortname or self.shortname
        self.train_number = incoming.train_number or self.train_number
        self.category = incoming.category or self.category
        self.origin = incoming.origin or self.origin
        self.destination = incoming.destination or self.destination
        self.previous_stop = incoming.previous_stop or self.previous_stop
        self.next_stop = incoming.next_stop or self.next_stop
        self.platform = incoming.platform or self.platform
        self.position = incoming.position or self.position
        self.delay_seconds = incoming.delay_seconds
        self.delay_minutes = incoming.delay_minutes
        self.delay_bucket = incoming.delay_bucket
        self.lifecycle = incoming.lifecycle
        self.last_seen = incoming.last_seen
        self.last_update_source = source
        self.poll_count = max(self.poll_count + 1, incoming.poll_count)
        self.metadata.update({key: value for key, value in incoming.metadata.items() if value not in (None, "")})

    def mark_stale(self, now: datetime) -> None:
        self.lifecycle = RuntimeLifecycle.STALE
        self.metadata["freshness_s"] = max(0, int((now - self.last_seen).total_seconds()))

    def to_map_payload(self, now: datetime | None = None) -> dict[str, Any]:
        current = now or utc_now()
        freshness_s = max(0, int((current - self.last_seen).total_seconds()))
        return {
            "id": self.train_id,
            "shortname": self.shortname or self.train_number or self.train_id.replace("BE.NMBS.", "").replace(".", " "),
            "train_number": self.train_number,
            "type": self.category,
            "lat": self.position.lat if self.position else None,
            "lon": self.position.lon if self.position else None,
            "status": "delayed" if self.lifecycle is RuntimeLifecycle.DELAYED else self.lifecycle.value,
            "active": self.lifecycle in {RuntimeLifecycle.ACTIVE, RuntimeLifecycle.DELAYED},
            "delay": self.delay_seconds,
            "delay_seconds": self.delay_seconds,
            "delay_sec": self.delay_seconds,
            "delay_minutes": self.delay_minutes,
            "delay_min": self.delay_minutes,
            "current_delay_min": self.delay_minutes,
            "delay_bucket": self.delay_bucket,
            "origin": self.origin,
            "destination": self.destination,
            "direction": self.destination,
            "previous_stop": self.previous_stop,
            "next_stop": self.next_stop or self.destination,
            "platform": self.platform,
            "first_seen": self.first_seen.isoformat(),
            "last_seen": self.last_seen.isoformat(),
            "freshness": "stale" if self.lifecycle is RuntimeLifecycle.STALE else "live",
            "freshness_s": freshness_s,
            "poll_count": self.poll_count,
            "position_source": self.metadata.get("position_source") or self.last_update_source,
            "position_confidence": self.metadata.get("position_confidence"),
            "segment_pct": self.metadata.get("segment_pct"),
            "trip_id": self.metadata.get("trip_id"),
            "stop_count": self.metadata.get("stop_count"),
            "rail_snapped": self.metadata.get("rail_snapped"),
            "rail_snap_distance_m": self.metadata.get("rail_snap_distance_m"),
            "rail_ref": self.metadata.get("rail_ref"),
            "original_lat": self.metadata.get("original_lat"),
            "original_lon": self.metadata.get("original_lon"),
            "lifecycle": self.lifecycle.value,
        }


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_train_id(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    raw = raw.replace("be.nmbs.", "BE.NMBS.").replace("BE-NMBS-", "BE.NMBS.")
    if raw.upper().startswith("BE.NMBS."):
        suffix = raw[len("BE.NMBS.") :]
    else:
        suffix = raw
    suffix = re.sub(r"\s+", ".", suffix.strip())
    suffix = re.sub(r"\.+", ".", suffix)
    return f"BE.NMBS.{suffix.upper()}"


def normalize_delay_seconds(payload: dict[str, Any]) -> int:
    minute_keys = ("delay_minutes", "delay_min", "current_delay_min")
    second_keys = ("delay_seconds", "delay_sec", "delay")
    for key in minute_keys:
        if payload.get(key) not in (None, ""):
            return clamp_delay(parse_number(payload.get(key)) * 60)
    for key in second_keys:
        if payload.get(key) not in (None, ""):
            value = parse_number(payload.get(key))
            if value > MAX_DELAY_SECONDS and value % 1000 == 0:
                value = value / 1000
            return clamp_delay(value)
    return 0


def delay_bucket_from_seconds(delay_seconds: Any) -> str:
    """Canonical live delay bucket for map/board/runtime payloads.

    Boundary semantics: exactly 5 minutes is major, exactly 15 minutes is
    severe, up to and including 60 seconds is on time. Every producer of the
    `delay_bucket` field must delegate here so map, national board and train
    detail never classify the same train differently.
    """
    try:
        seconds = int(delay_seconds or 0)
    except Exception:
        seconds = 0
    if seconds >= 15 * 60:
        return "severe_delay"
    if seconds >= 5 * 60:
        return "major_delay"
    if seconds > 60:
        return "minor_delay"
    return "on_time"


def build_delay_info(payload: dict[str, Any]) -> DelayInfo:
    seconds = normalize_delay_seconds(payload)
    minutes = round(seconds / 60)
    return DelayInfo(seconds=seconds, minutes=minutes, bucket=delay_bucket_from_seconds(seconds))


def lifecycle_from_payload(payload: dict[str, Any], delay_seconds: int) -> RuntimeLifecycle:
    cancelled = payload.get("cancelled") or payload.get("canceled")
    active = payload.get("active")
    status = str(payload.get("status") or "").strip().lower()
    if cancelled in (True, "1", 1, "true", "True"):
        return RuntimeLifecycle.CANCELLED
    if active in (False, "0", 0, "false", "False"):
        return RuntimeLifecycle.CANCELLED
    if status in {"cancelled", "canceled"}:
        return RuntimeLifecycle.CANCELLED
    if delay_seconds >= DELAYED_THRESHOLD_SECONDS:
        return RuntimeLifecycle.DELAYED
    return RuntimeLifecycle.ACTIVE


def position_from_payload(payload: dict[str, Any]) -> RuntimePosition | None:
    lat = parse_optional_float(payload.get("lat") if payload.get("lat") is not None else payload.get("latitude"))
    lon = parse_optional_float(payload.get("lon") if payload.get("lon") is not None else payload.get("longitude"))
    if lat is None or lon is None:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return RuntimePosition(lat=round(lat, 6), lon=round(lon, 6))


def parse_number(value: Any) -> float:
    try:
        result = float(value)
        if math.isfinite(result):
            return result
    except Exception:
        return 0.0
    return 0.0


def parse_optional_float(value: Any) -> float | None:
    try:
        result = float(value)
        if math.isfinite(result):
            return result
    except Exception:
        return None
    return None


def parse_poll_count(value: Any) -> int:
    try:
        result = int(value)
    except Exception:
        return 1
    return max(1, result)


def clamp_delay(value: float) -> int:
    return int(max(0, min(round(value), MAX_DELAY_SECONDS)))


def parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        text = str(value).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None
