from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.realtime_runtime.intelligence import build_network_intelligence


def test_build_network_intelligence_summarizes_train_snapshot_and_registry_status():
    snapshot = {
        "trains": [
            {
                "id": "IC 101",
                "shortname": "IC 101",
                "type": "IC",
                "delay_seconds": 0,
                "destination": "Gent-Sint-Pieters",
                "next_stop": "Brussel-Zuid",
            },
            {
                "id": "IC 202",
                "shortname": "IC 202",
                "type": "IC",
                "delay_seconds": 420,
                "destination": "Antwerpen-Centraal",
                "next_stop": "Mechelen",
            },
            {
                "id": "S 303",
                "shortname": "S 303",
                "type": "S",
                "delay_minutes": 16,
                "destination": "Leuven",
                "next_stop": "Kortenberg",
            },
            {"id": "IC 404", "active": False, "status": "cancelled", "delay_seconds": 120},
            {"id": "IC 505", "lifecycle": "stale", "delay_seconds": 60},
        ]
    }

    intelligence = build_network_intelligence(snapshot, status={"registry": {"source_count": 2}})

    assert intelligence["total_count"] == 5
    assert intelligence["active_count"] == 3
    assert intelligence["delayed_count"] == 3
    assert intelligence["stale_count"] == 1
    assert intelligence["cancelled_count"] == 1
    assert intelligence["delay_density"] == 0.6
    assert intelligence["avg_delay_minutes"] == 5.2
    assert intelligence["max_delay_minutes"] == 16
    assert intelligence["delay_buckets"] == {
        "on_time": 2,
        "minor_delay": 1,
        "major_delay": 1,
        "severe_delay": 1,
    }
    assert intelligence["top_delay_trains"] == [
        {
            "id": "S 303",
            "shortname": "S 303",
            "type": "S",
            "delay_seconds": 960,
            "delay_minutes": 16,
            "destination": "Leuven",
            "next_stop": "Kortenberg",
        },
        {
            "id": "IC 202",
            "shortname": "IC 202",
            "type": "IC",
            "delay_seconds": 420,
            "delay_minutes": 7,
            "destination": "Antwerpen-Centraal",
            "next_stop": "Mechelen",
        },
        {
            "id": "IC 404",
            "shortname": "",
            "type": "",
            "delay_seconds": 120,
            "delay_minutes": 2,
            "destination": "",
            "next_stop": "",
        },
    ]
    assert intelligence["registry"] == {"source_count": 2}


def test_build_network_intelligence_accepts_geojson_features():
    snapshot = {
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "id": "IC 901",
                    "shortname": "IC 901",
                    "train_type": "IC",
                    "delay_sec": 300,
                    "direction": "Oostende",
                },
            },
            {
                "type": "Feature",
                "properties": {
                    "train_id": "S 902",
                    "type": "S",
                    "delay": 120000,
                    "active": True,
                },
            },
        ]
    }

    intelligence = build_network_intelligence(snapshot)

    assert intelligence["total_count"] == 2
    assert intelligence["active_count"] == 2
    assert intelligence["delayed_count"] == 2
    assert intelligence["delay_buckets"]["major_delay"] == 1
    assert intelligence["delay_buckets"]["minor_delay"] == 1
    assert intelligence["avg_delay_minutes"] == 3.5
    assert intelligence["top_delay_trains"][0]["id"] == "IC 901"
    assert intelligence["top_delay_trains"][0]["destination"] == "Oostende"
    assert "registry" not in intelligence


def test_build_network_intelligence_limits_top_delay_trains_to_ten():
    snapshot = {
        "trains": [
            {"id": f"IC {index}", "shortname": f"IC {index}", "delay_seconds": index * 60}
            for index in range(1, 13)
        ]
    }

    intelligence = build_network_intelligence(snapshot)

    assert len(intelligence["top_delay_trains"]) == 10
    assert [train["id"] for train in intelligence["top_delay_trains"][:3]] == ["IC 12", "IC 11", "IC 10"]


def test_build_network_intelligence_returns_stable_defaults_for_malformed_input():
    expected_defaults = {
        "total_count": 0,
        "active_count": 0,
        "delayed_count": 0,
        "stale_count": 0,
        "cancelled_count": 0,
        "delay_density": 0,
        "avg_delay_minutes": 0,
        "max_delay_minutes": 0,
        "delay_buckets": {
            "on_time": 0,
            "minor_delay": 0,
            "major_delay": 0,
            "severe_delay": 0,
        },
        "top_delay_trains": [],
    }

    assert build_network_intelligence(None) == expected_defaults
    assert build_network_intelligence({"trains": "broken", "features": [{"properties": "also-broken"}]}) == expected_defaults


def test_build_network_intelligence_is_exported_from_runtime_package():
    from app.realtime_runtime import build_network_intelligence as exported

    assert exported({"trains": [{"id": "IC 1", "delay_seconds": 0}]})["total_count"] == 1


if __name__ == "__main__":
    for name, value in list(globals().items()):
        if name.startswith("test_") and callable(value):
            value()
