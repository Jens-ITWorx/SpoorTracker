from __future__ import annotations

from app.services.stats.report_calculations import (
    build_delay_buckets_from_summary,
    coverage_score,
    enrich_calculations,
    route_rankings,
    train_type_rankings,
    trend_summary,
)
from app.services.stats.delay_policy import (
    effective_delay_minute_values,
    effective_delay_seconds,
    first_present,
    seconds_to_minutes,
)


def test_delay_buckets_keep_unknown_distribution_explicit():
    buckets = build_delay_buckets_from_summary({"total": 10, "on_time": 7, "delayed": 2, "cancelled": 1})
    assert buckets["on_time"] == 7
    assert buckets["unknown_delay"] == 2
    assert buckets["cancelled"] == 1
    assert buckets["estimated_distribution"] is True


def test_route_rankings_surface_problem_and_stable_routes():
    rankings = route_rankings([
        {"route": "A → B", "trips": 10, "avg_delay_min": 8, "pct_on_time": 40},
        {"route": "C → D", "trips": 20, "avg_delay_min": 1, "pct_on_time": 95},
    ])
    assert rankings["problem_routes"][0]["route"] == "A → B"
    assert rankings["stable_routes"][0]["route"] == "C → D"


def test_train_type_rankings_explain_best_and_worst_types():
    rankings = train_type_rankings([
        {"train_type": "IC", "total_trips": 20, "delayed_trips": 5, "avg_delay_min": 3, "pct_on_time": 75},
        {"train_type": "P", "total_trips": 10, "delayed_trips": 8, "avg_delay_min": 12, "pct_on_time": 20},
    ])
    assert rankings["types"][0]["train_type"] == "IC"
    assert rankings["worst_types"][0]["train_type"] == "P"


def test_rankings_exclude_cancellations_from_recomputed_punctuality_denominator():
    routes = route_rankings([
        {"route": "A -> B", "trips": 10, "delayed": 2, "cancelled": 3, "avg_delay_min": 4},
    ])
    types = train_type_rankings([
        {"train_type": "IC", "total_trips": 10, "delayed_trips": 2, "cancelled_trips": 3, "avg_delay_min": 4},
    ])

    assert routes["problem_routes"][0]["pct_on_time"] == 71.4
    assert types["types"][0]["pct_on_time"] == 71.4


def test_delay_policy_preserves_zero_and_keeps_seconds_minutes_separate():
    assert first_present(0, 300) == 0
    assert effective_delay_seconds(0, 300) == 300
    assert seconds_to_minutes(300, ndigits=0) == 5
    assert effective_delay_minute_values(0, 7) == 7


def test_trend_summary_direction_and_delta():
    trend = trend_summary([{"avg_delay_min": 2}, {"avg_delay_min": 5}])
    assert trend["points"] == 2
    assert trend["direction"] == "up"
    assert trend["delta"] == 3


def test_coverage_score_labels_sparse_reports():
    score = coverage_score(records=10, chart_coverage={"chart_count": 2, "populated_charts": 1})
    assert score["score"] > 0
    assert score["label"] in {"beperkt", "bruikbaar", "sterk"}


def test_enrich_calculations_adds_recommendations_and_rankings():
    payload = enrich_calculations({
        "summary": {"total": 10, "on_time": 4, "delayed": 6, "avg_arrival_delay_min": 11, "pct_on_time": 40},
        "charts": {"routes": [{"route": "A → B", "trips": 10, "avg_delay_min": 11, "pct_on_time": 40}]},
    }, report_type="netwerk")
    assert "delay_buckets" in payload["calculations"]
    assert payload["calculations"]["route_rankings"]["problem_routes"]
    assert payload["recommendations"]


def test_report_recommendations_preserve_explicit_zero_fallback_fields():
    payload = enrich_calculations({
        "summary": {"total_trips": 5, "pct_on_time": 100, "avg_arrival_delay_min": 0, "avg_delay_min": 12},
        "charts": {"routes": [{"route": "A -> B", "trips": 5, "avg_delay_min": 0, "pct_on_time": 100}]},
    }, report_type="netwerk")

    assert payload["recommendations"][0]["title"] != "Nog geen analyseerbare data"
    assert all("Hoge gemiddelde vertraging" != rec["title"] for rec in payload["recommendations"])


def test_explicit_report_endpoints_include_calculations_and_coverage_score(authenticated_api_client):
    response = authenticated_api_client.get("/api/reports/network?days=30")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "calculations" in payload
    assert "delay_buckets" in payload["calculations"]
    assert "recommendations" in payload
    assert "coverage_score" in payload["meta"]
    assert "coverage_score" in payload["source_stats"]

    delay_response = authenticated_api_client.get("/api/reports/delays?days=30")
    assert delay_response.status_code == 200, delay_response.text
    delay_payload = delay_response.json()
    assert delay_payload["meta"]["provenance"]["contract"] == "report_delay"
    assert "recommendations" in delay_payload
