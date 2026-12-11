"""Route-insights: historiek gecachet en DB-zware endpoints buiten de event loop."""
from __future__ import annotations

import inspect

from app.routers import planner, stats, trains
from app.services.stats import stats_core


class _FakeDB:
    def __init__(self):
        self.calls = 0

    def query_trips(self, **kwargs):
        self.calls += 1
        return [
            {"trip_date": "2026-11-18", "origin_name": "Brussel-Zuid", "dest_name": "Antwerpen-Centraal",
             "last_delay_s": 120, "max_delay_s": 300, "train_type": "IC", "shortname": "IC 1832",
             "first_dep_ts": 1763449200},
        ]


def test_route_history_is_cached_but_prediction_stays_per_request(monkeypatch):
    fake = _FakeDB()
    monkeypatch.setattr(stats_core, "traindb", fake)
    monkeypatch.setattr(stats_core, "_api_cache", stats_core.TTLCache())
    predictions = []
    monkeypatch.setattr(
        stats_core, "get_route_prediction_data",
        lambda f, t, when: predictions.append(when) or {"sample_size": 0},
    )

    first = stats_core.get_route_insights_data("Brussel-Zuid", "Antwerpen-Centraal")
    first["reliability_badge"] = {"mutated": True}  # aanroepers verrijken het resultaat
    second = stats_core.get_route_insights_data("Brussel-Zuid", "Antwerpen-Centraal")

    assert fake.calls == 1
    assert len(predictions) == 2
    assert second["sample_size"] == 1
    assert "reliability_badge" not in second
    assert second["prediction"] == {"sample_size": 0}


def test_db_heavy_endpoints_run_in_threadpool_not_on_event_loop():
    # async def zonder await draait synchrone SQL op de event loop en legt
    # dan de hele API stil (route-insights: 8-13 s).
    endpoints = [
        stats.get_route_insights_endpoint, stats.get_network_stats, stats.get_delay_heatmap,
        stats.get_reliability, stats.get_couplings, stats.trigger_compute_stats,
        stats.get_composition_stats_overview, trains.get_train_insights_endpoint,
        trains.get_composition_history, planner.get_route_prediction_endpoint,
    ]
    for endpoint in endpoints:
        assert not inspect.iscoroutinefunction(endpoint), endpoint.__name__
