from __future__ import annotations

import json
import time


def test_rail_snapper_projects_position_to_nearest_cached_track(tmp_path):
    from app.rail_snap import RailSnapper

    cache_path = tmp_path / "rail_geometry.json"
    cache_path.write_text(
        json.dumps(
            {
                "generated_at": time.time(),
                "segments": [
                    {
                        "a": [50.9700, 3.9800],
                        "b": [50.9700, 3.9900],
                        "ref": "L50",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    snapped = RailSnapper(cache_path).snap(50.9704, 3.9850, max_distance_m=100)

    assert snapped is not None
    assert snapped["rail_ref"] == "L50"
    assert snapped["lat"] == 50.97
    assert snapped["lon"] == 3.985
    assert snapped["distance_m"] < 50


def test_map_item_keeps_original_position_when_rail_snapped(monkeypatch):
    from app import map_service

    monkeypatch.setattr(
        map_service,
        "snap_to_rail",
        lambda lat, lon: {
            "lat": 50.9700,
            "lon": 3.9850,
            "distance_m": 44.2,
            "rail_ref": "L50",
        },
    )
    item = {
        "lat": 50.9704,
        "lon": 3.9850,
        "position_source": "segment_station_anchor",
        "position_confidence": "low",
    }

    snapped = map_service._snap_item_to_rail(item)

    assert snapped["lat"] == 50.9700
    assert snapped["lon"] == 3.9850
    assert snapped["original_lat"] == 50.9704
    assert snapped["original_lon"] == 3.9850
    assert snapped["rail_snapped"] is True
    assert snapped["rail_snap_distance_m"] == 44.2
    assert snapped["rail_ref"] == "L50"
    assert snapped["position_source"] == "segment_station_anchor+rail_snap"


def test_low_confidence_station_anchor_is_not_drawn_without_rail_snap(monkeypatch):
    from app import map_service

    monkeypatch.setattr(map_service, "snap_to_rail", lambda lat, lon: None)
    monkeypatch.setattr(map_service, "rail_snap_geometry_available", lambda: True)

    item = {
        "lat": 50.9704,
        "lon": 3.9850,
        "position_source": "segment_station_anchor",
        "position_confidence": "low",
    }

    assert map_service._snap_item_to_rail(item, require_for_low_confidence=True) is None


def test_direct_live_coordinate_can_remain_visible_when_rail_cache_misses(monkeypatch):
    from app import map_service

    monkeypatch.setattr(map_service, "snap_to_rail", lambda lat, lon: None)
    monkeypatch.setattr(map_service, "rail_snap_geometry_available", lambda: True)

    item = {
        "lat": 50.9704,
        "lon": 3.9850,
        "position_source": "trip_coords",
        "position_confidence": "medium",
    }

    assert map_service._snap_item_to_rail(item, require_for_low_confidence=True) is item


def test_runtime_registry_preserves_rail_snap_metadata():
    from app.realtime_runtime import RealtimeTrainRegistry

    registry = RealtimeTrainRegistry()
    registry.ingest_many(
        [
            {
                "id": "BE.NMBS.IC100",
                "shortname": "IC 100",
                "lat": 50.9700,
                "lon": 3.9850,
                "status": "active",
                "position_source": "station_dwell+rail_snap",
                "position_confidence": "medium",
                "rail_snapped": True,
                "rail_snap_distance_m": 44.2,
                "rail_ref": "L50",
                "original_lat": 50.9704,
                "original_lon": 3.9850,
            }
        ],
        source="db_map_feed",
    )

    payload = registry.map_snapshot()["trains"][0]

    assert payload["rail_snapped"] is True
    assert payload["rail_snap_distance_m"] == 44.2
    assert payload["rail_ref"] == "L50"
    assert payload["original_lat"] == 50.9704
    assert payload["original_lon"] == 3.9850
    assert payload["position_source"] == "station_dwell+rail_snap"
