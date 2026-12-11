from __future__ import annotations

import sqlite3
import threading

from fastapi.testclient import TestClient

from app.main import app
from app.services.stats import stats_metrics
from app.services import trips_service
from app.services.stats.report_pdf import _line_items
from app.services.stats.report_engine import build_report_meta, enrich_report_payload, normalize_report_type


def test_report_queries_run_concurrently():
    barrier = threading.Barrier(4, timeout=2)

    def query(value):
        barrier.wait()
        return value

    result = stats_metrics._run_report_queries(
        summary=lambda: query("summary"),
        rows=lambda: query("rows"),
        trend=lambda: query("trend"),
        weekdays=lambda: query("weekdays"),
    )

    assert result == {
        "summary": "summary",
        "rows": "rows",
        "trend": "trend",
        "weekdays": "weekdays",
    }


def test_report_engine_enriches_network_payload_with_explicit_contract():
    payload = enrich_report_payload(
        {
            "rapport_type": "netwerk",
            "summary": {"total": 12, "on_time": 10, "delayed": 2},
            "charts": {"routes": [{"route": "A → B", "trips": 12}], "by_type": []},
        },
        report_type="netwerk",
        from_date="2026-01-01",
        to_date="2026-01-31",
        filters={"train_type": "IC", "unused": None},
    )
    meta = payload["meta"]
    assert meta["report_type"] == "netwerk"
    assert meta["canonical_report_type"] == "network"
    assert meta["explicit_report_type"] is True
    assert meta["records_considered"] == 12
    assert meta["filters"] == {"train_type": "IC"}
    assert meta["provenance"]["contract"] == "report_network"
    assert meta["provenance"]["source"] == "traindb_network_history"
    assert meta["coverage"]["charts"]["routes"] == 1


def test_report_type_aliases_are_normalized():
    assert normalize_report_type("network") == "netwerk"
    assert normalize_report_type("train-types") == "materieel"
    assert normalize_report_type("delays") == "vertraging"
    assert normalize_report_type("personal") == "persoonlijk"


def test_explicit_report_endpoints_expose_report_contracts(authenticated_api_client):
    response = authenticated_api_client.get("/api/reports/network?days=30")
    assert response.status_code == 200, response.text
    network = response.json()
    assert network["meta"]["provenance"]["contract"] == "report_network"
    assert network["meta"]["explicit_report_type"] is True
    assert network["meta"]["canonical_report_type"] == "network"
    assert isinstance(network["charts"]["trend"], list)
    assert isinstance(network["charts"]["by_weekday"], list)

    response = authenticated_api_client.get("/api/reports/delays?days=30")
    assert response.status_code == 200, response.text
    delays = response.json()
    assert delays["meta"]["provenance"]["contract"] == "report_delay"
    assert delays["meta"]["canonical_report_type"] == "delay"

    response = authenticated_api_client.get("/api/reports/train-types?days=30")
    assert response.status_code == 200, response.text
    train_types = response.json()
    assert train_types["meta"]["provenance"]["contract"] == "report_train_type"
    assert train_types["meta"]["canonical_report_type"] == "train_type"


def test_compat_reports_analytics_returns_analytics_contract_not_network_report():
    with TestClient(app) as client:
        payload = client.get("/api/reports/analytics?view=delay_by_hour&days=30").json()

    assert payload["view"] == "delay_by_hour"
    assert "data" in payload
    assert "rapport_type" not in payload


def test_delay_report_accepts_sqlite_rows_from_report_queries(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE routes (origin TEXT, dest TEXT, trips INTEGER, avg_delay_min REAL, delayed INTEGER)")
    conn.execute("INSERT INTO routes VALUES ('Brussel-Zuid', 'Gent-Sint-Pieters', 4, 7.5, 2)")
    route_row = conn.execute("SELECT * FROM routes").fetchone()

    class FakeTrainDb:
        def summary_full_filtered(self, **_kwargs):
            return {
                "total": 4,
                "on_time": 2,
                "delayed": 2,
                "pct_on_time": 50,
                "avg_arrival_delay_min": 7.5,
                "max_peak_delay_min": 12,
                "canceled_count": 0,
            }

    monkeypatch.setattr(stats_metrics, "traindb", FakeTrainDb())
    monkeypatch.setattr(
        stats_metrics.stats_queries,
        "get_network_report_rows",
        lambda *_args, **_kwargs: {"routes": [route_row], "by_type": []},
    )

    payload = stats_metrics.get_typed_report("vertraging", None, None, None, None, None, None, 30, 10)

    assert payload["meta"]["provenance"]["contract"] == "report_delay"
    assert payload["table"][0]["route"] == "Brussel-Zuid → Gent-Sint-Pieters"
    assert payload["table"][0]["avg_delay_min"] == 7.5


def test_station_report_uses_real_station_intelligence_fields(monkeypatch):
    class FakeTrainDb:
        def summary_full_filtered(self, **_kwargs):
            return {
                "total": 8,
                "on_time": 6,
                "delayed": 2,
                "pct_on_time": 75,
                "avg_arrival_delay_min": 2.5,
                "max_peak_delay_min": 9,
            }

        def get_station_intelligence(self, station, days=30):
            return {
                "station": station,
                "sample_size": 11,
                "by_type": [{"type": "IC", "count": 7, "on_time_pct": 86, "avg_delay_min": 1.8}],
            }

    monkeypatch.setattr(stats_metrics, "traindb", FakeTrainDb())
    monkeypatch.setattr(
        stats_metrics.stats_queries,
        "get_analytics_rows",
        lambda view, *_args, **_kwargs: [{"hour": 8, "trips": 4, "avg_delay_min": 3.0, "pct_on_time": 75}]
        if view == "delay_by_hour"
        else [],
    )

    payload = stats_metrics.get_typed_report("station", "2026-06-01", "2026-06-17", "Brussel-Centraal", None, None, None, 30, 10)

    assert payload["charts"]["by_hour"][0]["hour"] == 8
    assert payload["charts"]["by_type"][0]["type"] == "IC"
    assert payload["charts"]["top_types"][0]["count"] == 7
    assert "8 haltepassages" in payload["insights"][0]
    assert "warnings" not in payload["meta"]


def test_report_typed_uses_same_explicit_contract_layer(authenticated_api_client):
    response = authenticated_api_client.get("/api/rapport/typed?rapport_type=materieel&days=30")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["meta"]["provenance"]["contract"] == "report_train_type"
    assert payload["meta"]["explicit_report_type"] is True
    assert payload["source_stats"]["primary_source"] == "traindb_train_type_history"


def test_legacy_rapport_declares_legacy_contract_and_recommended_endpoint():
    with TestClient(app) as client:
        payload = client.get("/api/rapport?from_date=2026-01-01&to_date=2026-01-31").json()
        meta = payload["meta"]
        assert meta["contract"] == "rapport_legacy"
        assert meta["legacy"] is True
        assert meta["explicit_report_type"] is False
        assert meta["recommended_endpoint"] == "/api/rapport/typed"


def test_report_pdf_endpoint_returns_real_pdf_bytes(authenticated_api_client):
    response = authenticated_api_client.post(
        "/api/reports/pdf",
        json={
            "title": "Test rapport",
            "subtitle": "2026-01-01 t/m 2026-01-31",
            "reportType": "netwerk",
            "summary": {"totalTrips": 12, "punctuality": 91, "avgDelay": 4},
            "typed": {
                "kpis": [{"label": "Ritten", "value": 12}],
                "insights": ["Punctualiteit is stabiel."],
                "meta": {"records_considered": 12, "data_quality": "complete"},
            },
            "tableRows": [{"label": "A → B", "trips": 12, "punctuality": 91, "delay": 4}],
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.content.startswith(b"%PDF-1.4")
    assert b"%%EOF" in response.content


def test_report_pdf_detail_rows_preserve_explicit_zero_values():
    lines = _line_items({
        "title": "Nulrapport",
        "summary": {"totalTrips": 1, "punctuality": 0, "avgDelay": 0},
        "tableRows": [{"label": "A -> B", "trips": 0, "punctuality": 0, "delay": 0}],
    })

    assert any("A -> B | ritten: 0 | op tijd: 0% | vertraging: 0 min" in line for line in lines)


def test_legacy_rapport_excludes_cancellations_from_operational_denominators(monkeypatch):
    class FakeRows(list):
        def fetchall(self):
            return self

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, sql, _params=()):
            if "strftime('%Y-%m'" in sql:
                return FakeRows([{
                    "month": "2026-01",
                    "trips": 2,
                    "operational_trips": 1,
                    "on_time": 1,
                    "avg_delay": 0,
                    "canceled_count": 1,
                }])
            return FakeRows([{
                "sqlite_wd": 1,
                "trips": 2,
                "operational_trips": 1,
                "on_time": 1,
                "avg_delay": 0,
            }])

    class FakeTrainDb:
        def _conn(self):
            return FakeConn()

    monkeypatch.setattr(trips_service.trips_repository, "require_traindb", lambda: FakeTrainDb())

    payload = trips_service.get_rapport("2026-01-01", "2026-01-31")

    assert payload["summary"]["total_trips"] == 2
    assert payload["summary"]["operational_trips"] == 1
    assert payload["summary"]["canceled_count"] == 1
    assert payload["summary"]["pct_on_time"] == 100
    assert payload["monthly"][0]["pct_on_time"] == 100
    assert payload["weekdays"][0]["pct_on_time"] == 100


def test_route_and_daybook_reports_keep_total_and_operational_counts_separate(monkeypatch):
    monkeypatch.setattr(trips_service.trips_repository, "get_monthly_routes", lambda _from, _to: [{
        "month": "2026-01",
        "origin_name": "A",
        "dest_name": "B",
        "direction": "B",
        "train_type": "IC",
        "trips": 2,
        "on_time": 1,
        "delayed": 0,
        "avg_delay_s": 0,
        "max_delay_s": 0,
    }])
    monkeypatch.setattr(trips_service.trips_repository, "query_trips", lambda **_filters: [
        {"trip_date": "2026-01-01", "last_delay_s": 0, "origin_name": "A", "dest_name": "B", "train_type": "IC", "canceled": False},
        {"trip_date": "2026-01-01", "last_delay_s": 3600, "origin_name": "A", "dest_name": "B", "train_type": "IC", "canceled": True},
    ])

    routes = trips_service.get_db_routes("2026-01-01", "2026-01-31")
    daybook = trips_service.get_daybook("2026-01-01", "2026-01-31")

    assert routes["routes"][0]["trips"] == 2
    assert routes["routes"][0]["operational_trips"] == 1
    assert routes["routes"][0]["pct_on_time"] == 100
    assert daybook["total_trips"] == 2
    assert daybook["operational_trips"] == 1
    assert daybook["pct_on_time"] == 100
    assert daybook["periods"][0]["avg_delay"] == 0


def test_typed_report_rejects_invalid_date_order(authenticated_api_client):
    response = authenticated_api_client.get("/api/reports/network?from_date=2026-02-01&to_date=2026-01-01")
    assert response.status_code == 422
    assert "from_date" in response.text


def test_report_capabilities_exposes_filter_contracts():
    with TestClient(app) as client:
        payload = client.get("/api/reports/capabilities").json()
    assert payload["status"] == "ok"
    assert payload["export"]["pdf"] is True
    assert "min_delay" in payload["filters"]["vertraging"]
    assert "include_international" in payload["filters"]["materieel"]
    assert "min_delay" not in payload["filters"]["netwerk"]
    assert payload["constraints"]["top_n"]["max"] == 100


def test_report_pdf_endpoint_rejects_oversized_payload(authenticated_api_client):
    response = authenticated_api_client.post(
        "/api/reports/pdf",
        json={"title": "x", "tableRows": [{"label": "x" * 600_000}]},
    )
    assert response.status_code == 413
