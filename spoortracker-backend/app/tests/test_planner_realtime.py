from __future__ import annotations

from app.realtime_runtime.registry import RealtimeTrainRegistry


def test_enrich_connections_with_runtime_marks_delayed_segments_and_conflicts():
    from app.services.planner.planner_realtime import enrich_connections_with_runtime

    registry = RealtimeTrainRegistry()
    registry.ingest_many(
        [
            {
                "id": "IC 100",
                "lat": 50.8,
                "lon": 4.3,
                "destination": "Antwerpen-Centraal",
                "delay_seconds": 600,
            },
            {
                "id": "IC 101",
                "lat": 50.9,
                "lon": 4.4,
                "destination": "Gent-Sint-Pieters",
                "delay_seconds": 0,
            },
        ],
        source="unit",
    )
    connections = [
        {
            "id": "route-a",
            "segments": [
                {"train_id": "IC 100", "from": "Brussel-Centraal", "to": "Mechelen"},
                {"train_id": "IC 101", "from": "Mechelen", "to": "Antwerpen-Centraal"},
            ],
        }
    ]

    enriched = enrich_connections_with_runtime(connections, registry=registry)

    assert enriched[0]["runtime_context"]["matched_segments"] == 2
    assert enriched[0]["runtime_context"]["delayed_segments"] == 1
    assert enriched[0]["runtime_context"]["max_delay_minutes"] == 10
    assert enriched[0]["runtime_context"]["has_conflict"] is True
    assert enriched[0]["realtime_warnings"] == [
        {
            "type": "delayed_segment",
            "severity": "warning",
            "message": "IC 100 heeft +10 min vertraging",
            "segment_index": 0,
            "train_id": "BE.NMBS.IC.100",
            "delay_minutes": 10,
        }
    ]
    assert enriched[0]["segments"][0]["runtime_train"]["id"] == "BE.NMBS.IC.100"
    assert enriched[0]["segments"][0]["runtime_train"]["delay_minutes"] == 10
    assert enriched[0]["segments"][1]["runtime_train"]["delay_minutes"] == 0


def test_enrich_connections_with_runtime_is_safe_for_missing_segments_and_registry():
    from app.services.planner.planner_realtime import enrich_connections_with_runtime

    connections = [{"id": "route-empty"}, {"id": "route-no-match", "segments": [{"train_id": "IC 404"}]}]

    enriched = enrich_connections_with_runtime(connections, registry=None)

    assert enriched[0]["runtime_context"]["matched_segments"] == 0
    assert enriched[0]["runtime_context"]["has_conflict"] is False
    assert enriched[1]["runtime_context"]["matched_segments"] == 0
    assert enriched[1]["segments"][0]["runtime_train"] is None


def test_connections_payload_embeds_realtime_context_from_runtime_registry():
    import asyncio

    from app.realtime_runtime import runtime_registry
    from app.services.planner import planner_connections

    async def fake_fetch_connections(from_station, to_station, time=None, date=None):
        return [
            {
                "id": "route-a",
                "segments": [{"train_id": "IC 200", "from": from_station, "to": to_station}],
            }
        ]

    original_fetch_connections = planner_connections.fetch_connections
    original_get_route_prediction = planner_connections._get_route_prediction
    try:
        runtime_registry.reset()
        runtime_registry.ingest_many(
            [
                {
                    "id": "IC 200",
                    "lat": 50.8,
                    "lon": 4.3,
                    "destination": "Antwerpen-Centraal",
                    "delay_seconds": 900,
                }
            ],
            source="unit",
        )
        planner_connections.fetch_connections = fake_fetch_connections
        planner_connections._get_route_prediction = lambda *args, **kwargs: {"sample_size": 0}

        payload = asyncio.run(
            planner_connections.get_connections_payload(
                from_station="Brussel-Centraal",
                to_station="Antwerpen-Centraal",
            )
        )

        connection = payload["connections"][0]
        assert connection["runtime_context"]["matched_segments"] == 1
        assert connection["runtime_context"]["delayed_segments"] == 1
        assert connection["runtime_context"]["has_conflict"] is True
        assert connection["segments"][0]["runtime_train"]["id"] == "BE.NMBS.IC.200"
    finally:
        planner_connections.fetch_connections = original_fetch_connections
        planner_connections._get_route_prediction = original_get_route_prediction
        runtime_registry.reset()


def test_connections_payload_supports_arrival_mode_and_transfer_filters():
    import asyncio

    from app.services.planner import planner_connections

    calls = []

    async def fake_fetch_connections(from_station, to_station, time=None, date=None, time_selection="depart"):
        calls.append({"time": time, "date": date, "time_selection": time_selection})
        return [
            {"id": "direct", "changes": 0, "duration_min": 25, "segments": [{"train_id": "IC 1", "from": from_station, "to": to_station}]},
            {"id": "transfer", "changes": 2, "duration_min": 20, "segments": [{"train_id": "IC 2", "from": from_station, "to": "A"}, {"train_id": "IC 3", "from": "A", "to": to_station}]},
        ]

    original_fetch_connections = planner_connections.fetch_connections
    original_get_route_prediction = planner_connections._get_route_prediction
    try:
        planner_connections.fetch_connections = fake_fetch_connections
        planner_connections._get_route_prediction = lambda *args, **kwargs: {"sample_size": 0}

        payload = asyncio.run(
            planner_connections.get_connections_payload(
                from_station="Brussel-Centraal",
                to_station="Gent-Sint-Pieters",
                time="17:30",
                date="2026-06-08",
                sort_by="duration",
                travel_mode="arrive",
                only_direct=True,
            )
        )

        assert calls[0]["time_selection"] == "arrive"
        assert payload["travel_mode"] == "arrive"
        assert payload["search_context"]["mode"] == "arrive"
        assert payload["search_context"]["only_direct"] is True
        assert [item["id"] for item in payload["connections"]] == ["direct"]
        assert payload["sort_label"] == "Snelste reis"
    finally:
        planner_connections.fetch_connections = original_fetch_connections
        planner_connections._get_route_prediction = original_get_route_prediction
