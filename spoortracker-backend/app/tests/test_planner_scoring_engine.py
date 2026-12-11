from __future__ import annotations

import asyncio

from app.services.planner.planner_scoring import build_connection_score, sort_score_for_mode


def _conn(*, duration=45, changes=0, delay=0, buffer=15, risk="none"):
    segments = []
    for idx in range(changes + 1):
        segments.append(
            {
                "train_id": f"IC {idx + 1}",
                "departure_delay_min": delay,
                "arrival_delay_min": delay,
                "connection_risk": risk,
                "transfer_buffer_min": buffer if idx > 0 else None,
                "is_transfer": idx > 0,
            }
        )
    return {"id": f"conn-{duration}-{changes}-{delay}-{risk}", "duration_min": duration, "changes": changes, "segments": segments}


def test_connection_score_contains_explainable_components():
    score = build_connection_score(
        _conn(duration=35, changes=0, delay=0),
        from_station="Brussel-Centraal",
        to_station="Gent-Sint-Pieters",
        prediction={"sample_size": 25, "on_time_probability_pct": 88, "predicted_delay_min": 2},
    )

    assert score["version"] == "planner_score_v1"
    assert 0 <= score["overall"] <= 100
    assert score["components"]["speed"] > 0
    assert score["components"]["reliability"] > 0
    assert score["components"]["transfer"] > 0
    assert score["components"]["live"] > 0
    assert score["score_label"] in {"Sterk aanbevolen", "Goede optie", "Alternatief", "Voorzichtig plannen", "Riskant alternatief"}
    assert score["explanation"]["summary"]
    assert "Directe verbinding" in " ".join(score["explanation"]["strengths"])


def test_connection_score_penalizes_risky_tight_delayed_transfer():
    safe = build_connection_score(_conn(duration=55, changes=1, delay=0, buffer=18, risk="none"), prediction={"sample_size": 30, "on_time_probability_pct": 85})
    risky = build_connection_score(_conn(duration=55, changes=1, delay=12, buffer=3, risk="high"), prediction={"sample_size": 30, "on_time_probability_pct": 85})

    assert safe["overall"] > risky["overall"]
    assert safe["components"]["transfer"] > risky["components"]["transfer"]
    assert risky["explanation"]["warnings"]


def test_sort_score_for_mode_uses_mode_specific_component():
    score = build_connection_score(_conn(duration=40, changes=2, delay=0, buffer=10), sort_by="fewest_transfers")

    assert sort_score_for_mode(score, "duration") == score["components"]["speed"]
    assert sort_score_for_mode(score, "fewest_transfers") == score["components"]["transfer"]
    assert sort_score_for_mode(score, "reliable") == score["overall"]


def test_connections_payload_exposes_scorecards(monkeypatch):
    from app.services.planner import planner_connections

    async def fake_fetch_connections(from_station, to_station, time=None, date=None, time_selection="depart"):
        return [
            _conn(duration=35, changes=0, delay=0),
            _conn(duration=30, changes=2, delay=8, buffer=4, risk="high"),
        ]

    monkeypatch.setattr(planner_connections, "fetch_connections", fake_fetch_connections)
    monkeypatch.setattr(planner_connections, "_get_route_prediction", lambda *args, **kwargs: {"sample_size": 30, "on_time_probability_pct": 82, "predicted_delay_min": 3})

    payload = asyncio.run(
        planner_connections.get_connections_payload(
            from_station="Brussel-Centraal",
            to_station="Gent-Sint-Pieters",
            sort_by="reliable",
        )
    )

    assert payload["scoring"]["version"] == "planner_score_v1"
    assert payload["meta"]["scoring_version"] == "planner_score_v1"
    for connection in payload["connections"]:
        assert connection["score"]["overall"] == connection["reliability_score"]
        assert connection["score"]["components"]["speed"] >= 0
        assert connection["explanation"]["summary"]
