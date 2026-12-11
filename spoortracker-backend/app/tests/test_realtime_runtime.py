from __future__ import annotations

import asyncio
import pytest
from datetime import datetime, timedelta, timezone

from app.realtime_runtime.models import (
    RuntimeLifecycle,
    RuntimeTrain,
    normalize_delay_seconds,
    normalize_train_id,
)
from app.realtime_runtime.registry import RealtimeTrainRegistry


def test_normalize_train_id_collapses_common_nmbs_forms():
    assert normalize_train_id("IC 832") == "BE.NMBS.IC.832"
    assert normalize_train_id("BE.NMBS.IC.832") == "BE.NMBS.IC.832"
    assert normalize_train_id("be.nmbs.ic.832") == "BE.NMBS.IC.832"


def test_normalize_delay_seconds_accepts_seconds_minutes_and_milliseconds_shape():
    assert normalize_delay_seconds({"delay_seconds": 420}) == 420
    assert normalize_delay_seconds({"delay_sec": "180"}) == 180
    assert normalize_delay_seconds({"delay_minutes": 7}) == 420
    assert normalize_delay_seconds({"delay_min": "3"}) == 180
    assert normalize_delay_seconds({"delay": 300000}) == 300
    assert normalize_delay_seconds({"delay": -120}) == 0
    assert normalize_delay_seconds({"delay_seconds": 999999}) == 21600


def test_runtime_train_from_payload_derives_lifecycle_and_map_shape():
    train = RuntimeTrain.from_payload(
        {
            "id": "IC 832",
            "shortname": "IC 832",
            "type": "IC",
            "lat": 50.8467,
            "lon": 4.3525,
            "delay_seconds": 360,
            "destination": "Antwerpen-Centraal",
            "position_source": "origin_station",
            "position_confidence": "low",
        },
        source="unit",
    )

    payload = train.to_map_payload()
    assert train.train_id == "BE.NMBS.IC.832"
    assert train.lifecycle is RuntimeLifecycle.DELAYED
    assert train.delay_seconds == 360
    assert train.delay_minutes == 6
    assert payload["delay_bucket"] == "major_delay"
    assert payload["position_source"] == "origin_station"
    assert payload["position_confidence"] == "low"


def test_runtime_train_from_payload_defaults_malformed_poll_count():
    train = RuntimeTrain.from_payload({"id": "IC 832", "poll_count": "not-a-number"}, source="unit")

    assert train.poll_count == 1


def test_runtime_train_from_payload_rejects_out_of_range_coordinates():
    train = RuntimeTrain.from_payload({"id": "IC 832", "lat": 91, "lon": 181}, source="unit")
    payload = train.to_map_payload()

    assert train.position is None
    assert payload["lat"] is None
    assert payload["lon"] is None


def test_runtime_train_merge_ignores_different_normalized_train_id():
    train = RuntimeTrain.from_payload(
        {"id": "IC 832", "shortname": "IC 832", "delay_seconds": 60},
        source="unit",
    )

    train.merge(
        {"id": "IC 833", "shortname": "IC 833", "delay_seconds": 600, "destination": "Gent-Sint-Pieters"},
        source="unit",
    )

    assert train.train_id == "BE.NMBS.IC.832"
    assert train.shortname == "IC 832"
    assert train.delay_seconds == 60
    assert train.destination == ""


def test_runtime_train_merge_ignores_older_payload_state():
    recent_seen = datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc)
    older_seen = datetime(2026, 5, 14, 11, 55, tzinfo=timezone.utc)
    train = RuntimeTrain.from_payload(
        {
            "id": "IC 832",
            "lat": 50.2,
            "lon": 4.2,
            "delay_seconds": 360,
            "last_seen": recent_seen,
        },
        source="recent",
    )

    train.merge(
        {
            "id": "IC 832",
            "lat": 50.1,
            "lon": 4.1,
            "delay_seconds": 0,
            "last_seen": older_seen,
        },
        source="older",
    )

    assert train.delay_seconds == 360
    assert train.position is not None
    assert train.position.lat == 50.2
    assert train.position.lon == 4.2
    assert train.lifecycle is RuntimeLifecycle.DELAYED
    assert train.last_seen == recent_seen


def test_runtime_train_inactive_payload_is_cancelled_and_inactive_on_map():
    train = RuntimeTrain.from_payload(
        {"id": "IC 700", "lat": 50.1, "lon": 4.1, "active": False},
        source="unit",
    )
    payload = train.to_map_payload()

    assert train.lifecycle is RuntimeLifecycle.CANCELLED
    assert payload["lifecycle"] == "cancelled"
    assert payload["active"] is False


def test_runtime_train_cancelled_status_is_cancelled_and_inactive_on_map():
    train = RuntimeTrain.from_payload(
        {"id": "IC 701", "lat": 50.1, "lon": 4.1, "status": "cancelled"},
        source="unit",
    )
    payload = train.to_map_payload()

    assert train.lifecycle is RuntimeLifecycle.CANCELLED
    assert payload["lifecycle"] == "cancelled"
    assert payload["active"] is False


def test_registry_collapses_duplicates_and_exports_map_snapshot():
    registry = RealtimeTrainRegistry(stale_after_seconds=120)
    registry.ingest_many(
        [
            {"id": "IC 832", "lat": 50.1, "lon": 4.1, "delay_seconds": 60},
            {"id": "BE.NMBS.IC.832", "lat": 50.2, "lon": 4.2, "delay_seconds": 360},
        ],
        source="unit",
    )

    snapshot = registry.map_snapshot(limit=10)

    assert snapshot["count"] == 1
    assert snapshot["trains"][0]["id"] == "BE.NMBS.IC.832"
    assert snapshot["trains"][0]["delay_seconds"] == 360
    assert snapshot["trains"][0]["lat"] == 50.2
    assert snapshot["stats"]["registry"]["total_count"] == 1


def test_registry_map_snapshot_reports_live_map_stats_without_promoting_registry_total():
    registry = RealtimeTrainRegistry(stale_after_seconds=120)
    registry.ingest_many(
        [
            {"id": "IC 100", "lat": 50.85, "lon": 4.35, "delay_seconds": 0},
            {"id": "BE.NMBS.IC.100", "lat": 50.86, "lon": 4.36, "delay_seconds": 60},
            {"id": "IC 101", "delay_seconds": 0},
            {"id": "IC 102", "lat": 0, "lon": 0, "delay_seconds": 0},
            {"id": "IC 103", "lat": 50.9, "lon": 4.4, "status": "cancelled"},
        ],
        source="unit",
    )
    stale_train = registry.get("BE.NMBS.IC.104")
    registry.ingest_many([{"id": "IC 104", "lat": 50.91, "lon": 4.41}], source="unit")
    stale_train = registry.get("BE.NMBS.IC.104")
    assert stale_train is not None
    stale_train.last_seen = datetime.now(timezone.utc) - timedelta(seconds=600)
    registry.cleanup_stale()

    snapshot = registry.map_snapshot(limit=10)
    stats = snapshot["stats"]

    assert snapshot["count"] == 1
    assert stats["raw_source_count"] == 5
    assert stats["registry_total_count"] == 5
    assert stats["active_train_count"] == 3
    assert stats["visible_train_count"] == 1
    assert stats["positionless_count"] == 2
    assert stats["stale_train_count"] == 1
    assert stats["duplicate_count"] == 0
    assert all(w.get("code") != "registry_total_as_live_count" for w in stats["warnings"])


def test_registry_cleanup_marks_stale_and_can_hide_inactive_trains():
    registry = RealtimeTrainRegistry(stale_after_seconds=60)
    registry.ingest_many([{"id": "IC 900", "lat": 50.1, "lon": 4.1}], source="unit")
    train = registry.get("BE.NMBS.IC.900")
    assert train is not None
    train.last_seen = datetime.now(timezone.utc) - timedelta(seconds=90)

    registry.cleanup_stale()

    active_snapshot = registry.map_snapshot(active_only=True)
    full_snapshot = registry.map_snapshot(active_only=False)

    assert active_snapshot["count"] == 0
    assert full_snapshot["count"] == 1
    assert full_snapshot["trains"][0]["lifecycle"] == "stale"
    assert registry.metrics()["stale_count"] == 1


def test_registry_map_snapshot_normalizes_limit_values():
    registry = RealtimeTrainRegistry()
    registry.ingest_many(
        [{"id": f"IC {number}", "lat": 50.0 + (number / 10000), "lon": 4.0} for number in range(1, 4)],
        source="unit",
    )

    assert registry.map_snapshot(limit="abc")["count"] == 3
    assert registry.map_snapshot(limit=None)["count"] == 3
    assert registry.map_snapshot(limit=0)["count"] == 3
    assert registry.map_snapshot(limit=-5)["count"] == 1

    large_registry = RealtimeTrainRegistry()
    large_registry.ingest_many(
        [{"id": f"IC {number}", "lat": 50.0 + (number / 10000), "lon": 4.0} for number in range(1, 1003)],
        source="unit",
    )

    assert large_registry.map_snapshot(limit=5000)["count"] == 1000


def test_registry_metrics_active_count_includes_delayed_trains():
    registry = RealtimeTrainRegistry()
    registry.ingest_many(
        [
            {"id": "IC 100", "lat": 50.1, "lon": 4.1, "delay_seconds": 0},
            {"id": "IC 101", "lat": 50.2, "lon": 4.2, "delay_seconds": 360},
            {"id": "IC 102", "lat": 50.3, "lon": 4.3, "status": "cancelled"},
        ],
        source="unit",
    )

    metrics = registry.metrics()

    assert metrics["active_count"] == 2
    assert metrics["delayed_count"] == 1
    assert metrics["cancelled_count"] == 1


def test_registry_metrics_include_freshness_summary():
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc)
    registry = RealtimeTrainRegistry()
    registry.ingest_many(
        [
            {"id": "IC 200", "lat": 50.1, "lon": 4.1, "last_seen": now - timedelta(seconds=15)},
            {"id": "IC 201", "lat": 50.2, "lon": 4.2, "last_seen": now - timedelta(seconds=75)},
        ],
        source="unit",
    )

    metrics = registry.metrics(now=now)

    assert metrics["min_freshness_s"] == 15
    assert metrics["max_freshness_s"] == 75
    assert metrics["avg_freshness_s"] == 45
    assert metrics["latest_seen_at"] == (now - timedelta(seconds=15)).isoformat()
    assert metrics["oldest_seen_at"] == (now - timedelta(seconds=75)).isoformat()


def test_registry_map_snapshot_preserves_live_map_contract_keys():
    registry = RealtimeTrainRegistry()
    registry.ingest_many(
        [
            {
                "id": "L 123",
                "shortname": "L 123",
                "type": "L",
                "lat": 51.0,
                "lon": 4.4,
                "delay": 120,
                "direction": "Gent-Sint-Pieters",
            }
        ],
        source="unit",
    )

    payload = registry.map_snapshot(limit=500, train_type=None, active_only=True)

    assert set(["timestamp", "count", "trains", "stats"]).issubset(payload.keys())
    train = payload["trains"][0]
    for key in ["id", "shortname", "type", "lat", "lon", "delay", "delay_seconds", "delay_minutes", "direction"]:
        assert key in train


def test_registry_station_context_matches_station_fields_and_summarizes_delays():
    registry = RealtimeTrainRegistry()
    registry.ingest_many(
        [
            {
                "id": "IC 100",
                "lat": 50.8,
                "lon": 4.3,
                "next_stop": "Brussel-Centraal",
                "destination": "Antwerpen-Centraal",
                "delay_seconds": 360,
            },
            {
                "id": "IC 101",
                "lat": 50.9,
                "lon": 4.4,
                "previous_stop": "Brussel-Centraal",
                "destination": "Oostende",
                "delay_seconds": 0,
            },
            {
                "id": "IC 102",
                "lat": 51.0,
                "lon": 4.5,
                "destination": "Gent-Sint-Pieters",
                "delay_seconds": 900,
            },
        ],
        source="unit",
    )

    payload = registry.station_context("brussel centraal", limit=10)

    assert payload["station"] == "brussel centraal"
    assert payload["normalized_station"] == "brusselcentraal"
    assert payload["count"] == 2
    assert payload["insights"]["active_count"] == 2
    assert payload["insights"]["delayed_count"] == 1
    assert payload["insights"]["delay_density"] == 0.5
    assert payload["insights"]["avg_delay_minutes"] == 3
    assert payload["insights"]["max_delay_minutes"] == 6
    assert payload["insights"]["match_counts"]["next_stop"] == 1
    assert payload["insights"]["match_counts"]["previous_stop"] == 1
    assert [train["station_match"] for train in payload["trains"]] == ["next_stop", "previous_stop"]


def test_live_train_map_normalizes_bad_limit_and_delay_without_mutating_source_train():
    from app.realtime_runtime import runtime_registry
    from app.services.stations import station_core

    original_train = {
        "id": "L 123",
        "shortname": "L 123",
        "type": "L",
        "lat": 51.0,
        "lon": 4.4,
        "delay": "n/a",
        "direction": "Gent-Sint-Pieters",
    }
    original_snapshot = dict(original_train)

    class FakeCache:
        def get(self, key):
            return None

        def set(self, key, value, ttl_s=300, ttl=None):
            self.value = value

    class FakeMapFeedService:
        def __init__(self, db):
            pass

        def build_map_feed(self, **kwargs):
            return {
                "timestamp": "db-ts",
                "count": 1,
                "trains": [original_train],
                "stats": {"source": "db_map_feed", "accepted": 1},
            }

    original_service = station_core.MapFeedService
    original_cache = station_core.perf_cache
    try:
        runtime_registry.reset()
        station_core.MapFeedService = FakeMapFeedService
        station_core.perf_cache = FakeCache()

        payload = asyncio.run(station_core.get_live_train_map(limit="abc", train_type=None, active_only=True))

        assert set(["timestamp", "count", "trains", "stats"]).issubset(payload.keys())
        assert payload["count"] == 1
        assert payload["trains"][0]["delay"] == 0
        assert payload["trains"][0]["delay_seconds"] == 0
        assert payload["trains"][0]["delay_minutes"] == 0
        assert original_train == original_snapshot
    finally:
        station_core.MapFeedService = original_service
        station_core.perf_cache = original_cache
        runtime_registry.reset()


def test_realtime_manager_status_includes_registry_metrics():
    from app.realtime import realtime_manager

    status = realtime_manager.status()

    assert "registry" in status
    assert "total_count" in status["registry"]
    assert "active_count" in status["registry"]
    assert "stale_count" in status["registry"]


def test_realtime_health_exposes_user_and_operator_messages():
    from app.realtime_runtime.health import build_connectivity_model, evaluate_realtime_health

    status = {
        "started": True,
        "connections": 0,
        "registry": {"total_count": 0, "active_count": 0, "max_freshness_s": 0},
        "snapshots": {"count": 0},
        "intelligence": {"delay_density": 0},
        "poller": {"status": "unknown"},
    }

    health = evaluate_realtime_health(status)
    connectivity = build_connectivity_model(status)

    assert health["status"] == "warming"
    assert "user_message" in health
    assert "operator_message" in health
    assert "Liveposities" in health["user_message"]
    assert connectivity["user_message"] == connectivity["message"]
    assert "active_records=0" in connectivity["operator_message"]


def test_realtime_manager_status_includes_network_intelligence_from_latest_snapshot():
    from app.realtime import realtime_manager
    from app.realtime_runtime import runtime_snapshot_store

    runtime_snapshot_store.reset()
    runtime_snapshot_store.record(
        {
            "generated_at": "status-intelligence",
            "trains": [
                {"id": "IC 700", "delay_seconds": 0},
                {"id": "IC 701", "delay_seconds": 600},
            ],
            "count": 2,
        },
        source="unit",
    )

    status = realtime_manager.status()

    assert status["intelligence"]["total_count"] == 2
    assert status["intelligence"]["delayed_count"] == 1
    assert status["intelligence"]["top_delay_trains"][0]["id"] == "IC 701"
    runtime_snapshot_store.reset()


def test_runtime_snapshot_store_caps_records_and_protects_snapshot_copy():
    from app.realtime_runtime.snapshots import RuntimeSnapshotStore

    store = RuntimeSnapshotStore(max_items=2)
    first = {"generated_at": "t1", "features": [{"id": "a"}], "count": 1}
    store.record(first, source="unit")
    first["features"].append({"id": "mutated"})
    preserved = store.latest()
    store.record({"generated_at": "t2", "features": [], "count": 0}, source="unit")
    store.record({"generated_at": "t3", "features": [{"id": "c"}], "count": 1}, source="unit")

    summary = store.summary()
    latest = store.latest()
    records = store.list_records()

    assert summary["count"] == 2
    assert summary["max_items"] == 2
    assert summary["latest_generated_at"] == "t3"
    assert preserved is not None
    assert preserved["snapshot"]["features"] == [{"id": "a"}]
    assert latest is not None
    assert latest["snapshot"]["generated_at"] == "t3"
    assert records[0]["snapshot"]["generated_at"] == "t2"
    assert all(item.get("id") != "mutated" for item in records[0]["snapshot"].get("features", []))


def test_runtime_snapshot_store_handles_malformed_count_without_raising():
    from app.realtime_runtime.snapshots import RuntimeSnapshotStore

    store = RuntimeSnapshotStore(max_items=2)

    record = store.record({"generated_at": "bad-count", "count": "n/a", "features": []}, source="unit")

    assert record["count"] == 0
    assert store.summary()["latest_count"] == 0


def test_runtime_snapshot_store_keeps_repository_factory_lazy_until_persisting():
    from app.realtime_runtime.snapshots import RuntimeSnapshotStore

    created = []

    class FakeRepository:
        def save(self, snapshot, *, source, recorded_at=None):
            pass

        def summary(self):
            return {"count": 0}

    def repository_factory():
        created.append("created")
        return FakeRepository()

    store = RuntimeSnapshotStore(max_items=2, repository=repository_factory)

    assert store.summary()["persisted"] is None
    assert created == []

    store.record({"generated_at": "lazy", "features": [], "count": 0}, source="unit")

    assert created == ["created"]


def test_realtime_manager_snapshot_records_snapshot_history():
    from app.realtime import RealtimeManager
    from app.realtime_runtime import runtime_snapshot_store

    class FakeBuilder:
        async def build_snapshot(self):
            return {"generated_at": "runtime-ts", "features": [{"id": "train"}], "count": 1}

    runtime_snapshot_store.reset()
    manager = RealtimeManager(interval_seconds=1)
    manager.builder = FakeBuilder()
    manager.hub = type("FakeHub", (), {"connections": set()})()

    payload = asyncio.run(manager.snapshot())
    status = manager.status()

    assert payload["generated_at"] == "runtime-ts"
    assert status["snapshots"]["count"] == 1
    assert status["snapshots"]["latest_generated_at"] == "runtime-ts"
    assert status["last_snapshot_at"].endswith("Z")
    assert "+00:00" not in status["last_snapshot_at"]
    runtime_snapshot_store.reset()


def test_map_socket_hub_disconnects_cancelled_initial_snapshot():
    from app.map_runtime import MapSocketHub

    class CancelledBuilder:
        async def build_snapshot(self):
            raise asyncio.CancelledError()

    class FakeClient:
        host = "unit"

    class FakeWebSocket:
        client = FakeClient()

        def __init__(self):
            self.accepted = False
            self.sent: list[str] = []

        async def accept(self):
            self.accepted = True

        async def send_text(self, text):
            self.sent.append(text)

    hub = MapSocketHub(CancelledBuilder(), interval_seconds=1)
    websocket = FakeWebSocket()

    connected = asyncio.run(hub.connect(websocket))

    assert connected is False
    assert websocket.accepted is True
    assert websocket.sent == []
    assert websocket not in hub.connections


def test_realtime_snapshot_history_presenters_use_existing_envelope_shape():
    from app.presenters import realtime_presenter

    records_payload = realtime_presenter.format_realtime_snapshot_history(
        [{"generated_at": "t1", "snapshot": {"count": 1}}],
        summary={"count": 1, "max_items": 120},
    )
    latest_payload = realtime_presenter.format_realtime_snapshot_latest(
        {"generated_at": "t1", "snapshot": {"count": 1}},
    )

    assert records_payload["error"] is None
    assert records_payload["meta"]["source"] == "realtime_snapshot_store"
    assert records_payload["meta"]["count"] == 1
    assert records_payload["meta"]["summary"]["max_items"] == 120
    assert records_payload["data"][0]["generated_at"] == "t1"
    assert latest_payload["meta"]["count"] == 1
    assert latest_payload["data"]["generated_at"] == "t1"


def test_realtime_snapshot_history_router_reads_snapshot_store():
    from app.realtime_runtime import runtime_snapshot_store
    from app.routers import realtime as realtime_router

    runtime_snapshot_store.reset()
    runtime_snapshot_store.record({"generated_at": "t1", "features": [{"id": "a"}], "count": 1}, source="unit")
    runtime_snapshot_store.record({"generated_at": "t2", "features": [], "count": 0}, source="unit")

    history = asyncio.run(realtime_router.realtime_snapshot_history(limit=1))
    latest = asyncio.run(realtime_router.realtime_snapshot_latest())

    assert history["meta"]["count"] == 1
    assert history["data"][0]["generated_at"] == "t2"
    assert latest["data"]["generated_at"] == "t2"
    runtime_snapshot_store.reset()


def test_runtime_health_evaluator_classifies_error_warming_stale_and_healthy():
    from datetime import datetime, timedelta, timezone

    from app.realtime_runtime.health import evaluate_realtime_health

    now = datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc)
    healthy_status = {
        "started": True,
        "last_error": None,
        "connections": 2,
        "registry": {"total_count": 4, "active_count": 3, "stale_count": 0},
        "snapshots": {
            "count": 2,
            "latest_count": 4,
            "latest_recorded_at": (now - timedelta(seconds=5)).isoformat(),
        },
    }

    assert evaluate_realtime_health(healthy_status, now=now)["status"] == "healthy"

    error_status = {**healthy_status, "last_error": "snapshot failed"}
    assert evaluate_realtime_health(error_status, now=now)["status"] == "error"

    warming_status = {**healthy_status, "snapshots": {"count": 0, "latest_count": 0}}
    assert evaluate_realtime_health(warming_status, now=now)["status"] == "warming"

    empty_status = {
        **healthy_status,
        "registry": {"total_count": 0, "active_count": 0, "stale_count": 0},
        "snapshots": {
            "count": 1,
            "latest_count": 0,
            "latest_recorded_at": now.isoformat(),
        },
    }
    assert evaluate_realtime_health(empty_status, now=now)["status"] == "empty"

    stale_status = {
        **healthy_status,
        "snapshots": {
            "count": 2,
            "latest_count": 4,
            "latest_recorded_at": (now - timedelta(seconds=120)).isoformat(),
        },
    }
    stale = evaluate_realtime_health(stale_status, now=now, max_snapshot_age_seconds=30)
    assert stale["status"] == "stale"
    assert stale["snapshot_age_s"] == 120


def test_runtime_health_evaluator_marks_high_delay_density_degraded():
    from datetime import datetime, timezone

    from app.realtime_runtime.health import evaluate_realtime_health

    now = datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc)
    status = {
        "started": True,
        "last_error": None,
        "connections": 1,
        "registry": {"total_count": 10, "active_count": 10, "stale_count": 0},
        "snapshots": {
            "count": 1,
            "latest_count": 10,
            "latest_recorded_at": now.isoformat(),
        },
        "intelligence": {
            "delay_density": 0.72,
            "delayed_count": 7,
            "total_count": 10,
        },
    }

    health = evaluate_realtime_health(status, now=now, max_delay_density=0.5)

    assert health["status"] == "degraded"
    assert health["severity"] == "warning"
    assert health["checks"]["delay_density_acceptable"] is False
    assert health["intelligence"]["delay_density"] == 0.72


def test_runtime_health_evaluator_marks_registry_freshness_stale():
    from datetime import datetime, timezone

    from app.realtime_runtime.health import evaluate_realtime_health

    now = datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc)
    status = {
        "started": True,
        "last_error": None,
        "connections": 1,
        "registry": {"total_count": 10, "active_count": 10, "max_freshness_s": 240},
        "snapshots": {
            "count": 1,
            "latest_count": 10,
            "latest_recorded_at": now.isoformat(),
        },
        "intelligence": {"delay_density": 0.1},
    }

    health = evaluate_realtime_health(status, now=now, max_registry_freshness_seconds=120)

    assert health["status"] == "stale"
    assert health["checks"]["registry_recent"] is False


def test_realtime_health_router_uses_manager_status():
    from app.realtime_runtime import runtime_registry, runtime_snapshot_store
    from app.routers import realtime as realtime_router

    runtime_registry.reset()
    runtime_snapshot_store.reset()
    runtime_registry.ingest_many([{"id": "IC 700", "lat": 50.8, "lon": 4.3}], source="unit")
    runtime_snapshot_store.record({"generated_at": "t1", "features": [{"id": "IC 700"}], "count": 1}, source="unit")

    payload = asyncio.run(realtime_router.realtime_health())

    assert payload["error"] is None
    assert payload["meta"]["source"] == "realtime_health"
    assert payload["data"]["status"] in {"healthy", "stale"}
    assert "checks" in payload["data"]
    runtime_registry.reset()
    runtime_snapshot_store.reset()


def test_runtime_event_store_caps_and_copies_events():
    from app.realtime_runtime.events import RuntimeEventStore

    store = RuntimeEventStore(max_items=2)
    first = {"train_id": "BE.NMBS.IC.1", "details": {"delay": 0}}
    store.record("train_created", train_id="BE.NMBS.IC.1", details=first["details"])
    first["details"]["delay"] = 999
    store.record("train_updated", train_id="BE.NMBS.IC.2", details={"delay": 60})
    store.record("train_stale", train_id="BE.NMBS.IC.3", details={"freshness_s": 200})

    records = store.list_events()
    summary = store.summary()

    assert len(records) == 2
    assert records[0]["event_type"] == "train_updated"
    assert records[1]["event_type"] == "train_stale"
    assert summary["count"] == 2
    assert summary["latest_event_type"] == "train_stale"
    assert all(record["details"].get("delay") != 999 for record in records)


def test_runtime_event_store_filters_events_for_train_id():
    from app.realtime_runtime.events import RuntimeEventStore

    store = RuntimeEventStore(max_items=5)
    store.record("train_created", train_id="BE.NMBS.IC.100", details={})
    store.record("train_created", train_id="BE.NMBS.IC.101", details={})
    store.record("train_updated", train_id="BE.NMBS.IC.100", details={"delay_seconds": 600})

    events = store.list_events_for_train("IC 100", limit=10)

    assert [event["event_type"] for event in events] == ["train_created", "train_updated"]
    assert all(event["train_id"] == "BE.NMBS.IC.100" for event in events)


def test_registry_records_lifecycle_events_for_created_updated_and_stale():
    from datetime import datetime, timedelta, timezone

    from app.realtime_runtime import runtime_event_store
    from app.realtime_runtime.registry import RealtimeTrainRegistry

    runtime_event_store.reset()
    registry = RealtimeTrainRegistry(stale_after_seconds=30)
    registry.ingest_many([{"id": "IC 701", "lat": 50.8, "lon": 4.3, "delay_seconds": 0}], source="unit")
    registry.ingest_many([{"id": "IC 701", "lat": 50.9, "lon": 4.4, "delay_seconds": 300}], source="unit")
    train = registry.get("BE.NMBS.IC.701")
    assert train is not None
    train.last_seen = datetime.now(timezone.utc) - timedelta(seconds=60)
    registry.cleanup_stale()

    event_types = [event["event_type"] for event in runtime_event_store.list_events()]

    assert "train_created" in event_types
    assert "train_updated" in event_types
    assert "train_stale" in event_types
    runtime_event_store.reset()


def test_registry_train_context_exposes_train_and_lifecycle_events():
    from app.realtime_runtime import runtime_event_store

    runtime_event_store.reset()
    registry = RealtimeTrainRegistry()
    registry.ingest_many(
        [{"id": "IC 777", "lat": 50.8, "lon": 4.3, "destination": "Gent", "delay_seconds": 0}],
        source="unit",
    )
    registry.ingest_many(
        [{"id": "IC 777", "lat": 50.9, "lon": 4.4, "destination": "Gent", "delay_seconds": 600}],
        source="unit",
    )

    context = registry.train_context("IC 777", event_store=runtime_event_store, event_limit=5)
    missing = registry.train_context("IC 778", event_store=runtime_event_store)

    assert context["found"] is True
    assert context["train"]["id"] == "BE.NMBS.IC.777"
    assert context["train"]["delay_seconds"] == 600
    assert [event["event_type"] for event in context["lifecycle_events"]] == ["train_created", "train_updated"]
    assert missing["found"] is False
    assert missing["train"] is None
    runtime_event_store.reset()


def test_realtime_lifecycle_events_router_exposes_event_history():
    from app.realtime_runtime import runtime_event_store
    from app.routers import realtime as realtime_router

    runtime_event_store.reset()
    runtime_event_store.record("train_created", train_id="BE.NMBS.IC.800", details={"source": "unit"})

    payload = asyncio.run(realtime_router.realtime_lifecycle_events(limit=10))

    assert payload["error"] is None
    assert payload["meta"]["source"] == "runtime_event_store"
    assert payload["meta"]["count"] == 1
    assert payload["data"][0]["event_type"] == "train_created"
    runtime_event_store.reset()


def test_realtime_capabilities_advertise_runtime_station_context():
    from app.routers import realtime as realtime_router

    payload = asyncio.run(realtime_router.realtime_capabilities())

    assert payload["error"] is None
    assert payload["data"]["station_runtime_path"] == "/api/station-runtime"
    assert payload["data"]["network_intelligence_path"] == "/api/realtime/intelligence"
    assert payload["data"]["train_context_path"] == "/api/realtime/train/{train_id}"


def test_realtime_train_context_router_uses_central_registry_and_event_store():
    from app.realtime_runtime import runtime_event_store, runtime_registry
    from app.routers import realtime as realtime_router

    runtime_registry.reset()
    runtime_event_store.reset()
    runtime_registry.ingest_many(
        [{"id": "IC 778", "lat": 50.8, "lon": 4.3, "destination": "Gent", "delay_seconds": 600}],
        source="unit",
    )

    payload = asyncio.run(realtime_router.realtime_train_context("IC 778", event_limit=5))

    assert payload["error"] is None
    assert payload["data"]["found"] is True
    assert payload["data"]["train"]["id"] == "BE.NMBS.IC.778"
    assert payload["data"]["lifecycle_events"][0]["event_type"] == "train_created"
    runtime_registry.reset()
    runtime_event_store.reset()


def test_realtime_network_intelligence_router_uses_latest_snapshot_store():
    from app.realtime_runtime import runtime_snapshot_store
    from app.routers import realtime as realtime_router

    runtime_snapshot_store.reset()
    runtime_snapshot_store.record(
        {
            "generated_at": "network-intel",
            "trains": [
                {"id": "IC 100", "delay_seconds": 0},
                {"id": "IC 101", "delay_seconds": 1200},
            ],
            "count": 2,
        },
        source="unit",
    )

    payload = asyncio.run(realtime_router.realtime_network_intelligence())

    assert payload["error"] is None
    assert payload["meta"]["source"] == "realtime_network_intelligence"
    assert payload["data"]["total_count"] == 2
    assert payload["data"]["delayed_count"] == 1
    assert payload["data"]["top_delay_trains"][0]["id"] == "IC 101"
    assert any(alert["type"] == "severe_delay_train" for alert in payload["data"]["alerts"])
    runtime_snapshot_store.reset()


def test_realtime_alerts_router_uses_latest_intelligence_and_health():
    from app.realtime_runtime import runtime_snapshot_store
    from app.routers import realtime as realtime_router

    runtime_snapshot_store.reset()
    runtime_snapshot_store.record(
        {
            "generated_at": "alerts",
            "trains": [
                {"id": "IC 200", "delay_seconds": 0},
                {"id": "IC 201", "delay_seconds": 1800},
            ],
            "count": 2,
        },
        source="unit",
    )

    payload = asyncio.run(realtime_router.realtime_alerts())

    assert payload["error"] is None
    assert payload["meta"]["source"] == "realtime_alerts"
    assert payload["meta"]["count"] >= 1
    assert payload["data"][0]["type"] == "severe_delay_train"
    assert payload["data"][0]["context"]["train_id"] == "IC 201"
    runtime_snapshot_store.reset()


def test_realtime_diagnostics_router_bundles_runtime_debug_context():
    from app.realtime_runtime import runtime_event_store, runtime_registry, runtime_snapshot_store
    from app.routers import realtime as realtime_router

    runtime_registry.reset()
    runtime_snapshot_store.reset()
    runtime_event_store.reset()
    runtime_registry.ingest_many(
        [{"id": "IC 301", "lat": 50.8, "lon": 4.3, "delay_seconds": 1200}],
        source="unit",
    )
    runtime_snapshot_store.record(
        {
            "generated_at": "diagnostics",
            "trains": [{"id": "IC 301", "delay_seconds": 1200}],
            "count": 1,
        },
        source="unit",
    )

    payload = asyncio.run(realtime_router.realtime_diagnostics(event_limit=5))

    assert payload["error"] is None
    assert payload["meta"]["source"] == "realtime_diagnostics"
    assert payload["data"]["status"]["registry"]["total_count"] == 1
    assert payload["data"]["health"]["status"] in {"healthy", "degraded", "stale"}
    assert payload["data"]["intelligence"]["top_delay_trains"][0]["id"] == "IC 301"
    assert any(alert["type"] == "severe_delay_train" for alert in payload["data"]["alerts"])
    assert payload["data"]["snapshot_summary"]["count"] >= 1
    assert payload["data"]["lifecycle_events"][0]["event_type"] == "train_created"
    runtime_registry.reset()
    runtime_snapshot_store.reset()
    runtime_event_store.reset()


def test_realtime_snapshot_maintenance_router_runs_repository_maintenance():
    from app.routers import realtime as realtime_router

    payload = asyncio.run(realtime_router.realtime_snapshot_maintenance(max_age_days=7, max_records=1000))

    assert payload["error"] is None
    assert payload["meta"]["source"] == "realtime_snapshot_maintenance"
    assert "deleted_old" in payload["data"]
    assert "deleted_over_limit" in payload["data"]
    assert "summary" in payload["data"]
    assert "errors" in payload["data"]


def test_realtime_cleanup_stale_router_marks_old_trains_and_returns_metrics():
    from datetime import datetime, timedelta, timezone

    from app.realtime_runtime import runtime_event_store, runtime_registry
    from app.routers import realtime as realtime_router

    runtime_registry.reset()
    runtime_event_store.reset()
    runtime_registry.ingest_many(
        [{"id": "IC 401", "lat": 50.8, "lon": 4.3, "last_seen": datetime.now(timezone.utc) - timedelta(seconds=500)}],
        source="unit",
    )

    payload = asyncio.run(realtime_router.realtime_cleanup_stale())

    assert payload["error"] is None
    assert payload["meta"]["source"] == "runtime_registry_cleanup"
    assert payload["data"]["metrics"]["stale_count"] == 1
    assert payload["data"]["events"][-1]["event_type"] == "train_stale"
    runtime_registry.reset()
    runtime_event_store.reset()


def test_runtime_snapshot_repository_persists_lists_latest_and_cleans_up():
    from datetime import datetime, timedelta, timezone
    from pathlib import Path

    from app.realtime_runtime.persistence import RuntimeSnapshotRepository

    db_path = Path("data") / "runtime_snapshot_repository_test.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    try:
        repo = RuntimeSnapshotRepository(db_path)
        old_recorded_at = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        repo.save({"generated_at": "old", "features": [], "count": 0}, source="unit", recorded_at=old_recorded_at)
        repo.save({"generated_at": "new", "features": [{"id": "x"}], "count": 1}, source="unit")

        latest = repo.latest()
        rows = repo.list(limit=5)
        deleted = repo.cleanup_older_than(days=1)

        assert latest is not None
        assert latest["generated_at"] == "new"
        assert latest["snapshot"]["features"] == [{"id": "x"}]
        assert [row["generated_at"] for row in rows] == ["new", "old"]
        assert deleted == 1
        assert [row["generated_at"] for row in repo.list(limit=5)] == ["new"]
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)


def test_runtime_snapshot_repository_gets_record_by_id():
    from pathlib import Path

    from app.realtime_runtime.persistence import RuntimeSnapshotRepository

    db_path = Path("data") / "runtime_snapshot_repository_get_test.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    try:
        repo = RuntimeSnapshotRepository(db_path)
        saved = repo.save({"generated_at": "lookup", "features": [{"id": "IC 1"}], "count": 1}, source="unit")

        found = repo.get(saved["id"])
        missing = repo.get(999999)

        assert found is not None
        assert found["id"] == saved["id"]
        assert found["generated_at"] == "lookup"
        assert found["snapshot"]["features"] == [{"id": "IC 1"}]
        assert missing is None
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)


def test_runtime_snapshot_repository_lists_index_without_snapshot_payload():
    from pathlib import Path

    from app.realtime_runtime.persistence import RuntimeSnapshotRepository

    db_path = Path("data") / "runtime_snapshot_repository_index_test.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    try:
        repo = RuntimeSnapshotRepository(db_path)
        repo.save({"generated_at": "idx-1", "features": [{"id": "IC 1"}], "count": 1}, source="unit")
        repo.save({"generated_at": "idx-2", "features": [{"id": "IC 2"}], "count": 1}, source="unit")

        rows = repo.list_index(limit=2)

        assert [row["generated_at"] for row in rows] == ["idx-2", "idx-1"]
        assert all("snapshot" not in row for row in rows)
        assert all(row["replayable"] is True for row in rows)
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)


def test_runtime_snapshot_repository_marks_corrupt_payload_non_replayable():
    from contextlib import closing
    from pathlib import Path

    from app.realtime_runtime.persistence import RuntimeSnapshotRepository

    db_path = Path("data") / "runtime_snapshot_repository_corrupt_test.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    try:
        repo = RuntimeSnapshotRepository(db_path)
        saved = repo.save({"generated_at": "corrupt-me", "features": [], "count": 0}, source="unit")
        with closing(repo._conn()) as conn:
            with conn:
                conn.execute(
                    "UPDATE runtime_snapshots SET payload_json = ? WHERE id = ?",
                    ("{not-valid-json", saved["id"]),
                )

        found = repo.get(saved["id"])

        assert found is not None
        assert found["snapshot"] is None
        assert found["replayable"] is False
        assert found["payload_error"] == "invalid_json"
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)


def test_runtime_snapshot_repository_prunes_to_recent_limit():
    from pathlib import Path

    from app.realtime_runtime.persistence import RuntimeSnapshotRepository

    db_path = Path("data") / "runtime_snapshot_repository_prune_test.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    try:
        repo = RuntimeSnapshotRepository(db_path)
        for index in range(5):
            repo.save({"generated_at": f"t{index}", "features": [], "count": index}, source="unit")

        deleted = repo.prune_to_limit(max_records=2)

        assert deleted == 3
        assert [row["generated_at"] for row in repo.list(limit=10)] == ["t4", "t3"]
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)


def test_snapshot_store_can_persist_without_breaking_memory_recording():
    from pathlib import Path

    from app.realtime_runtime.persistence import RuntimeSnapshotRepository
    from app.realtime_runtime.snapshots import RuntimeSnapshotStore

    db_path = Path("data") / "runtime_snapshot_store_test.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    try:
        repo = RuntimeSnapshotRepository(db_path)
        store = RuntimeSnapshotStore(max_items=2, repository=repo)

        record = store.record({"generated_at": "persisted", "features": [{"id": "x"}], "count": 1}, source="unit")

        assert record["generated_at"] == "persisted"
        assert store.summary()["count"] == 1
        assert repo.latest()["generated_at"] == "persisted"
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)


def test_snapshot_store_survives_persistence_failure():
    from app.realtime_runtime.snapshots import RuntimeSnapshotStore

    class FailingRepository:
        def save(self, snapshot, *, source, recorded_at=None):
            raise RuntimeError("db unavailable")

    store = RuntimeSnapshotStore(max_items=2, repository=FailingRepository())

    record = store.record({"generated_at": "memory-only", "features": [], "count": 0}, source="unit")

    assert record["generated_at"] == "memory-only"
    assert store.summary()["count"] == 1
    assert store.summary()["last_persist_error"] == "db unavailable"


def test_snapshot_store_exposes_persisted_records_when_repository_available():
    from app.realtime_runtime.snapshots import RuntimeSnapshotStore

    class FakeRepository:
        def __init__(self):
            self.saved = []

        def save(self, snapshot, *, source, recorded_at=None):
            self.saved.append({"generated_at": snapshot.get("generated_at"), "snapshot": snapshot})

        def list(self, *, limit=50):
            return list(reversed(self.saved))[:limit]

        def latest(self):
            return self.saved[-1] if self.saved else None

        def summary(self):
            return {"count": len(self.saved)}

    repository = FakeRepository()
    store = RuntimeSnapshotStore(max_items=2, repository=repository)
    store.record({"generated_at": "p1", "features": [], "count": 0}, source="unit")
    store.record({"generated_at": "p2", "features": [], "count": 0}, source="unit")

    assert [row["generated_at"] for row in store.list_persisted(limit=2)] == ["p2", "p1"]
    assert store.latest_persisted()["generated_at"] == "p2"


def test_snapshot_store_gets_persisted_record_by_id_when_repository_available():
    from app.realtime_runtime.snapshots import RuntimeSnapshotStore

    class FakeRepository:
        def __init__(self):
            self.records = {
                12: {"id": 12, "generated_at": "persisted-id", "snapshot": {"count": 1}},
            }

        def get(self, snapshot_id):
            return self.records.get(snapshot_id)

    store = RuntimeSnapshotStore(max_items=2, repository=FakeRepository())

    assert store.get_persisted(12)["generated_at"] == "persisted-id"
    assert store.get_persisted(13) is None


def test_snapshot_store_lists_persisted_index_without_snapshot_payload():
    from app.realtime_runtime.snapshots import RuntimeSnapshotStore

    class FakeRepository:
        def list_index(self, *, limit=50):
            return [
                {"id": 1, "generated_at": "idx", "count": 2, "replayable": True},
            ][:limit]

    store = RuntimeSnapshotStore(max_items=2, repository=FakeRepository())

    rows = store.list_persisted_index(limit=1)

    assert rows == [{"id": 1, "generated_at": "idx", "count": 2, "replayable": True}]


def test_snapshot_store_runs_repository_maintenance_without_private_access():
    from app.realtime_runtime.snapshots import RuntimeSnapshotStore

    class FakeRepository:
        def __init__(self):
            self.calls = []

        def cleanup_older_than(self, *, days):
            self.calls.append(("cleanup_older_than", days))
            return 2

        def prune_to_limit(self, *, max_records):
            self.calls.append(("prune_to_limit", max_records))
            return 1

        def summary(self):
            self.calls.append(("summary", None))
            return {"count": 4}

    repository = FakeRepository()
    store = RuntimeSnapshotStore(max_items=2, repository=repository)

    result = store.run_maintenance(max_age_days=3, max_records=10)

    assert repository.calls == [
        ("cleanup_older_than", 3),
        ("prune_to_limit", 10),
        ("summary", None),
    ]
    assert result == {
        "deleted_old": 2,
        "deleted_over_limit": 1,
        "summary": {"count": 4},
        "errors": [],
    }


def test_realtime_persisted_snapshot_router_uses_snapshot_store_repository():
    from app.realtime_runtime import runtime_snapshot_store
    from app.routers import realtime as realtime_router

    runtime_snapshot_store.reset()
    runtime_snapshot_store.record({"generated_at": "persisted-router", "features": [], "count": 0}, source="unit")

    payload = asyncio.run(realtime_router.realtime_persisted_snapshot_history(limit=1))
    latest = asyncio.run(realtime_router.realtime_persisted_snapshot_latest())
    by_id = asyncio.run(realtime_router.realtime_persisted_snapshot_by_id(latest["data"]["id"]))

    assert payload["error"] is None
    assert payload["meta"]["source"] == "realtime_snapshot_persistence"
    assert payload["meta"]["count"] >= 1
    assert payload["data"][0]["generated_at"] == "persisted-router"
    assert latest["data"]["generated_at"] == "persisted-router"
    assert by_id["data"]["generated_at"] == "persisted-router"
    runtime_snapshot_store.reset()


def test_realtime_persisted_snapshot_index_router_omits_snapshot_payload():
    from app.realtime_runtime import runtime_snapshot_store
    from app.routers import realtime as realtime_router

    runtime_snapshot_store.reset()
    runtime_snapshot_store.record({"generated_at": "persisted-index", "features": [{"id": "IC 1"}], "count": 1}, source="unit")

    payload = asyncio.run(realtime_router.realtime_persisted_snapshot_index(limit=1))

    assert payload["error"] is None
    assert payload["data"][0]["generated_at"] == "persisted-index"
    assert "snapshot" not in payload["data"][0]
    assert payload["data"][0]["replayable"] is True
    runtime_snapshot_store.reset()


def test_realtime_persisted_snapshot_router_reports_missing_id_in_envelope():
    from app.routers import realtime as realtime_router

    payload = asyncio.run(realtime_router.realtime_persisted_snapshot_by_id(999999999))

    assert payload["data"] is None
    assert payload["meta"]["source"] == "realtime_snapshot_persistence"
    assert payload["meta"]["found"] is False
    assert payload["error"] == {
        "code": "snapshot_not_found",
        "message": "Persisted runtime snapshot not found.",
    }


def test_realtime_persisted_snapshot_replay_returns_snapshot_payload():
    from app.realtime_runtime import runtime_snapshot_store
    from app.routers import realtime as realtime_router

    runtime_snapshot_store.reset()
    runtime_snapshot_store.record(
        {
            "generated_at": "persisted-replay",
            "features": [{"id": "IC 500"}],
            "count": 1,
        },
        source="unit",
    )
    latest = asyncio.run(realtime_router.realtime_persisted_snapshot_latest())

    payload = asyncio.run(realtime_router.realtime_persisted_snapshot_replay(latest["data"]["id"]))

    assert payload["error"] is None
    assert payload["meta"]["source"] == "realtime_snapshot_replay"
    assert payload["meta"]["snapshot_id"] == latest["data"]["id"]
    assert payload["data"]["generated_at"] == "persisted-replay"
    assert payload["data"]["features"] == [{"id": "IC 500"}]
    runtime_snapshot_store.reset()


def test_realtime_persisted_snapshot_routes_work_through_fastapi_router():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.realtime_runtime import runtime_snapshot_store
    from app.routers.realtime import router

    from app.auth import require_admin

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_admin] = lambda: {"role": "admin"}
    client = TestClient(app)
    runtime_snapshot_store.reset()
    runtime_snapshot_store.record({"generated_at": "http-replay", "features": [], "count": 0}, source="unit")

    latest_response = client.get("/api/realtime/snapshots/persisted/latest")
    assert latest_response.status_code == 200
    latest_id = latest_response.json()["data"]["id"]

    lookup_response = client.get(f"/api/realtime/snapshots/persisted/{latest_id}")
    replay_response = client.get(f"/api/realtime/snapshots/persisted/{latest_id}/replay")
    missing_response = client.get("/api/realtime/snapshots/persisted/999999999/replay")
    invalid_response = client.get("/api/realtime/snapshots/persisted/not-a-number")

    assert lookup_response.status_code == 200
    assert lookup_response.json()["meta"]["found"] is True
    assert replay_response.status_code == 200
    assert replay_response.json()["data"]["generated_at"] == "http-replay"
    assert missing_response.status_code == 200
    assert missing_response.json()["error"]["code"] == "snapshot_not_found"
    assert invalid_response.status_code == 422
    runtime_snapshot_store.reset()


def test_station_runtime_service_and_router_use_central_registry():
    from app.realtime_runtime import runtime_registry
    from app.routers import stations as stations_router
    from app.services import station_service

    runtime_registry.reset()
    runtime_registry.ingest_many(
        [
            {
                "id": "IC 900",
                "lat": 50.8,
                "lon": 4.3,
                "next_stop": "Brussel-Centraal",
                "destination": "Antwerpen-Centraal",
                "delay_seconds": 600,
            }
        ],
        source="unit",
    )

    service_payload = station_service.get_station_runtime("Brussel Centraal", limit=5)
    router_payload = asyncio.run(stations_router.get_station_runtime_endpoint(station="Brussel Centraal", limit=5))

    assert service_payload["stats"]["source"] == "runtime_registry"
    assert service_payload["count"] == 1
    assert service_payload["warnings"][0]["type"] == "station_delay_density"
    assert router_payload["count"] == 1
    assert router_payload["insights"]["delayed_count"] == 1
    runtime_registry.reset()


def test_station_info_and_page_embed_runtime_context_from_registry():
    from app.realtime_runtime import runtime_registry
    from app.services.stations import station_core

    class FakeQueries:
        def query_trips(self, *args, **kwargs):
            return []

        def summary_full_filtered(self, *args, **kwargs):
            return {"total": 0}

        def get_platform_changes(self, *args, **kwargs):
            return []

        def get_occupancy(self, *args, **kwargs):
            return []

        def get_station_intelligence(self, *args, **kwargs):
            return {}

        def get_service_alerts(self, *args, **kwargs):
            return []

        def get_platform_intelligence(self, *args, **kwargs):
            return {}

        def get_trending_routes(self, *args, **kwargs):
            return []

    async def fake_fetch_station_info(station):
        return {"departures": [], "arrivals": [], "meta": {"source": "unit"}}

    async def fake_fetch_stations_list():
        return [
            {
                "standard_name": "Brussel-Centraal",
                "lat": 50.8467,
                "lon": 4.3525,
                "station_id": "BE.NMBS.008813003",
            }
        ]

    original_queries = station_core.station_queries
    original_fetch_station_info = station_core.fetch_station_info
    original_fetch_stations_list = station_core.fetch_stations_list
    original_station_facilities = station_core._station_facilities
    original_geo_cache = station_core._stations_geo_cache
    try:
        runtime_registry.reset()
        station_core.station_queries = FakeQueries()
        station_core.fetch_station_info = fake_fetch_station_info
        station_core.fetch_stations_list = fake_fetch_stations_list
        station_core._station_facilities = lambda station: {}
        station_core._stations_geo_cache = {"Brussel Centraal": (50.8467, 4.3525)}
        runtime_registry.ingest_many(
            [
                {
                    "id": "IC 901",
                    "lat": 50.8,
                    "lon": 4.3,
                    "next_stop": "Brussel-Centraal",
                    "destination": "Antwerpen-Centraal",
                    "delay_seconds": 600,
                }
            ],
            source="unit",
        )

        info = asyncio.run(station_core.get_station_info("Brussel Centraal"))
        page = asyncio.run(station_core.get_station_page("Brussel Centraal"))

        assert info["runtime_context"]["count"] == 1
        assert info["runtime_context"]["insights"]["delayed_count"] == 1
        assert info["runtime_warnings"][0]["type"] == "station_delay_density"
        assert page["runtime_context"]["count"] == 1
        assert page["runtime_context"]["stats"]["source"] == "runtime_registry"
        assert page["runtime_warnings"][0]["severity"] == "warning"
    finally:
        station_core.station_queries = original_queries
        station_core.fetch_station_info = original_fetch_station_info
        station_core.fetch_stations_list = original_fetch_stations_list
        station_core._station_facilities = original_station_facilities
        station_core._stations_geo_cache = original_geo_cache
        runtime_registry.reset()
@pytest.mark.asyncio
async def test_sse_snapshot_does_not_persist_per_subscriber(monkeypatch):
    from app.realtime import RealtimeManager
    from app import realtime as realtime_module

    class Builder:
        async def build_snapshot(self):
            return {"trains": [], "count": 0}

    manager = RealtimeManager(interval_seconds=60)
    manager.builder = Builder()
    manager.hub = object()
    persisted = []
    monkeypatch.setattr(realtime_module.runtime_snapshot_store, "record", lambda *args, **kwargs: persisted.append(args))
    stream = manager.sse_stream()
    first = await anext(stream)
    await stream.aclose()
    assert "event: snapshot" in first
    assert persisted == []


def test_realtime_diagnostics_and_persisted_snapshots_require_admin():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routers.realtime import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    for path in (
        "/api/realtime/diagnostics",
        "/api/realtime/snapshots/persisted",
        "/api/realtime/snapshots/persisted/index",
        "/api/realtime/snapshots/persisted/latest",
        "/api/realtime/snapshots/persisted/1",
        "/api/realtime/snapshots/persisted/1/replay",
    ):
        assert client.get(path).status_code in (401, 403), path
