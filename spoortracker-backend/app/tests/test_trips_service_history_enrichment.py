from app.services import trips_service
import threading


def test_history_enriches_routes_with_one_bulk_lookup(monkeypatch):
    calls: list[list[str]] = []
    rows = [
        {"trip_id": "trip-1", "origin_name": "Eupen", "dest_name": "Eupen", "direction": "Eupen"},
        {"trip_id": "trip-2", "origin_name": "Oostende", "dest_name": "Oostende", "direction": "Oostende"},
    ]

    monkeypatch.setattr(trips_service.trips_repository, "count_trips_full", lambda **_filters: 2)
    monkeypatch.setattr(trips_service.trips_repository, "query_trips", lambda **_filters: rows)
    monkeypatch.setattr(trips_service.trips_repository, "summary_full_filtered", lambda **_filters: {"total": 2})
    monkeypatch.setattr(trips_service.trips_repository, "traindb_stats", lambda: {})

    def bulk(ids: list[str]):
        calls.append(ids)
        return {
            "trip-1": {"origin_name": "Oostende", "dest_name": "Eupen"},
            "trip-2": {"origin_name": "Eupen", "dest_name": "Oostende"},
        }

    monkeypatch.setattr(trips_service.trips_repository, "canonical_origin_dest_bulk", bulk)

    payload = trips_service.get_history()

    assert calls == [["trip-1", "trip-2"]]
    assert payload["rows"][0]["origin_name"] == "Oostende"
    assert payload["rows"][0]["dest_name"] == "Eupen"
    assert payload["rows"][1]["origin_name"] == "Eupen"


def test_history_runs_independent_page_queries_concurrently(monkeypatch):
    barrier = threading.Barrier(3)

    def meet(value):
        barrier.wait(timeout=2)
        return value

    monkeypatch.setattr(trips_service.trips_repository, "count_trips_full", lambda **_filters: meet(0))
    monkeypatch.setattr(trips_service.trips_repository, "query_trips", lambda **_filters: meet([]))
    monkeypatch.setattr(trips_service.trips_repository, "summary_full_filtered", lambda **_filters: meet({"total": 0}))
    monkeypatch.setattr(trips_service.trips_repository, "canonical_origin_dest_bulk", lambda _ids: {})
    monkeypatch.setattr(trips_service.trips_repository, "traindb_stats", lambda: {})

    payload = trips_service.get_history()

    assert payload["total"] == 0
    assert payload["rows"] == []
    assert barrier.n_waiting == 0


def test_history_sections_only_run_requested_queries(monkeypatch):
    repo = trips_service.trips_repository
    monkeypatch.setattr(repo, "count_trips_full", lambda **filters: 0)
    monkeypatch.setattr(repo, "query_trips", lambda **filters: [])
    monkeypatch.setattr(repo, "canonical_origin_dest_bulk", lambda ids: {})
    seen = []
    monkeypatch.setattr(repo, "summary_full_filtered", lambda **filters: seen.append(filters) or {"total": 0})
    assert trips_service.get_history(section="rows") == {"total": 0, "offset": 0, "limit": 200, "has_more": False, "rows": []}
    assert seen == []
    assert trips_service.get_history(station="Gent", section="summary") == {"summary": {"total": 0}}
    assert seen[0]["station_name"] == "Gent"


def test_history_cancellations_and_train_search_match_rows_summary_and_exports(tmp_path, monkeypatch):
    import csv
    import io

    import openpyxl
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routers.trips import router
    from app.traindb import TrainDB

    db = TrainDB(data_dir=str(tmp_path))
    with db._conn() as conn:
        conn.executescript("""
            INSERT INTO trips(trip_id, vehicle_id, shortname, train_number, train_type, trip_date, first_seen, last_seen) VALUES
                (1, 'BE.NMBS.111', 'IC 111', '111', 'IC', '2026-12-01', '', ''),
                (2, 'BE.NMBS.222', 'IC 222', '222', 'IC', '2026-12-01', '', '');
            INSERT INTO trip_stops(departure_connection, trip_id, stop_seq, station_id, standard_name, sched_dep_ts, arr_canceled, updated_at) VALUES
                ('first', 1, 0, 'a', 'Alfa', 100, 0, ''),
                ('last', 1, 1, 'b', 'Beta', 200, 1, ''),
                ('regular', 2, 0, 'a', 'Alfa', 100, 0, '');
        """)
        conn.commit()
    monkeypatch.setattr(trips_service.trips_repository, "require_traindb", lambda: db)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    summary = client.get("/api/history", params={"section": "summary", "station": "IC 222"}).json()["summary"]
    assert summary["total"] == 1
    assert summary["canceled_count"] == 0

    params = {"canceled_only": "true"}
    rows = client.get("/api/history", params={**params, "section": "rows"}).json()
    assert rows["total"] == 1
    assert [(row["shortname"], row["destination_canceled"]) for row in rows["rows"]] == [("IC 111", 1)]
    summary = client.get("/api/history", params={**params, "section": "summary"}).json()["summary"]
    assert summary["total"] == summary["canceled_count"] == 1

    csv_response = client.get("/api/history/export", params=params)
    assert csv_response.status_code == 200
    assert [row["shortname"] for row in csv.DictReader(io.StringIO(csv_response.text))] == ["IC 111"]
    xlsx_response = client.get("/api/history/export/xlsx", params=params)
    assert xlsx_response.status_code == 200
    workbook = openpyxl.load_workbook(io.BytesIO(xlsx_response.content), read_only=True)
    try:
        assert [row[1] for row in workbook.active.iter_rows(min_row=2, values_only=True)] == ["IC 111"]
    finally:
        workbook.close()
