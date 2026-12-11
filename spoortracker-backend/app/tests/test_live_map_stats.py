from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.live_map_stats import compute_live_map_stats
from app.services.stations.station_core import _merge_direct_positions_with_local_context, _position_confidence_for_source, _trains_from_snapshot


def test_live_map_stats_dedupes_and_counts_only_drawable_active_trains():
    now = datetime(2026, 6, 11, 12, 0, tzinfo=timezone.utc)
    raw_rows = []
    raw_rows.extend(
        {"id": "IC 100", "lat": 50.85, "lon": 4.35, "last_seen": now.isoformat()}
        for _ in range(5000)
    )
    raw_rows.extend(
        {"id": f"IC {200 + idx}", "lat": 50.7 + idx / 10000, "lon": 4.1, "last_seen": now.isoformat()}
        for idx in range(25)
    )
    raw_rows.extend(
        {"id": f"IC {300 + idx}", "last_seen": now.isoformat()}
        for idx in range(500)
    )
    raw_rows.extend(
        {"id": f"IC {900 + idx}", "lat": 50.8, "lon": 4.2, "last_seen": (now - timedelta(minutes=20)).isoformat()}
        for idx in range(475)
    )
    assert len(raw_rows) == 6000

    stats = compute_live_map_stats(
        raw_rows,
        source="irail_trains",
        generated_at=now,
        ttl_seconds=180,
    )

    assert stats["raw_source_count"] == 6000
    assert stats["duplicate_count"] == 4999
    assert stats["active_train_count"] == 526
    assert stats["visible_train_count"] == 26
    assert stats["positionless_count"] == 500
    assert stats["stale_train_count"] == 475
    assert any(w["code"] == "raw_visible_gap" for w in stats["warnings"])
    assert any(w["code"] == "positionless_live_records" for w in stats["warnings"])


def test_live_map_stats_keeps_station_calls_and_snapshots_diagnostic():
    now = datetime(2026, 6, 11, 12, 0, tzinfo=timezone.utc)
    stats = compute_live_map_stats(
        [
            {"station": "Brussel-Centraal", "departure_time": "12:00", "vehicle": "IC 100"},
            {"snapshot_id": 1, "count": 100},
            {"id": "IC 101", "lat": 50.85, "lon": 4.35, "last_seen": now.isoformat()},
        ],
        source="mixed_debug",
        generated_at=now,
        registry_metrics={"total_count": 9000, "active_count": 1, "stale_count": 0},
        snapshot_count=1,
        station_call_count=1,
    )

    assert stats["raw_source_count"] == 3
    assert stats["station_call_count"] == 1
    assert stats["snapshot_count"] == 1
    assert stats["registry_total_count"] == 9000
    assert stats["active_train_count"] == 1
    assert stats["visible_train_count"] == 1
    assert any(w["code"] == "registry_total_diagnostic_only" for w in stats["warnings"])


def test_direct_position_merge_excludes_non_drawable_coordinates_from_live_trains():
    direct_payload = {
        "stats": {"raw_source_count": 12000},
        "trains": [
            {"id": "BE.NMBS.IC100", "lat": 50.85, "lon": 4.35, "destination": "Gent", "position_source": "origin_station"},
            {"id": "BE.NMBS.ICE319", "lat": 50.107282, "lon": 8.665295, "destination": "Frankfurt"},
            {"id": "BE.NMBS.IC0", "lat": 0, "lon": 0, "destination": "Onbekend"},
            {"id": "BE.NMBS.ICX", "destination": "Geen positie"},
        ],
    }

    payload = _merge_direct_positions_with_local_context(direct_payload, None, limit=100)

    assert payload["count"] == 1
    assert [train["id"] for train in payload["trains"]] == ["BE.NMBS.IC100"]
    assert payload["trains"][0]["position_confidence"] == "low"
    assert payload["stats"]["visible_train_count"] == 1
    assert payload["stats"]["active_train_count"] == 1
    assert payload["stats"]["raw_source_count"] == 12000


def test_position_confidence_is_derived_from_position_source():
    assert _position_confidence_for_source("origin_station") == "low"
    assert _position_confidence_for_source("liveboard_station_anchor") == "low"
    assert _position_confidence_for_source("interpolated_segment") == "medium"
    assert _position_confidence_for_source("segment_station_anchor") == "low"
    assert _position_confidence_for_source("irail_trains_endpoint") == "medium"


def test_snapshot_fallback_excludes_invalid_live_coordinates_from_payload():
    snapshot = {
        "features": [
            {
                "type": "Feature",
                "properties": {"id": "BE.NMBS.IC100"},
                "geometry": {"type": "Point", "coordinates": [4.35, 50.85]},
            },
            {
                "type": "Feature",
                "properties": {"id": "BE.NMBS.ICE319"},
                "geometry": {"type": "Point", "coordinates": [8.665295, 50.107282]},
            },
            {
                "type": "Feature",
                "properties": {"id": "BE.NMBS.IC0"},
                "geometry": {"type": "Point", "coordinates": [0, 0]},
            },
        ],
    }

    trains = _trains_from_snapshot(snapshot, 100)

    assert [train["id"] for train in trains] == ["BE.NMBS.IC100"]


def test_live_map_stamp_prunes_rows_that_are_not_visible_live_trains():
    from app.services.stations.station_core import _stamp_live_map_stats

    payload = {
        "timestamp": "2026-06-17T23:31:45+00:00",
        "count": 1,
        "trains": [
            {
                "id": "BE.NMBS.IC545",
                "lat": 51.197208,
                "lon": 3.216673,
                "active": True,
                "freshness": "recent",
                "freshness_s": 698,
                "last_seen": "2026-06-17T23:20:07+00:00",
            }
        ],
        "stats": {"source": "db_map_feed_direct"},
    }

    stamped = _stamp_live_map_stats(payload, source="db_map_feed_direct")

    assert stamped["count"] == 0
    assert stamped["trains"] == []
    assert stamped["stats"]["raw_source_count"] == 1
    assert stamped["stats"]["visible_train_count"] == 0
    assert stamped["stats"]["active_train_count"] == 0
    assert stamped["stats"]["data_status"] == "empty"
