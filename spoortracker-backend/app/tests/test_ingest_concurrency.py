from concurrent.futures import ThreadPoolExecutor
import threading

from app.traindb import TrainDB


class _BarrierConnection:
    """Laat concurrerende tests exact tegelijk aan de trip-insert beginnen."""

    def __init__(self, connection, barrier: threading.Barrier):
        self._connection = connection
        self._barrier = barrier

    def __enter__(self):
        self._connection.__enter__()
        return self

    def __exit__(self, *args):
        return self._connection.__exit__(*args)

    def __getattr__(self, name):
        return getattr(self._connection, name)

    def execute(self, sql, parameters=()):
        if "INSERT INTO TRIPS" in " ".join(sql.upper().split()):
            self._barrier.wait(timeout=5)
        return self._connection.execute(sql, parameters)


def test_concurrent_liveboard_ingest_atomically_upserts_trip(tmp_path):
    """Twee polls mogen dezelfde rit niet allebei als ontbrekend behandelen."""

    barrier = threading.Barrier(2)

    class CoordinatedTrainDB(TrainDB):
        def _conn(self):
            return _BarrierConnection(super()._conn(), barrier)

    db = CoordinatedTrainDB(data_dir=str(tmp_path))
    departure = {
        "vehicle": "BE.NMBS.IC1832",
        "vehicleinfo": {"shortname": "IC 1832", "number": "1832"},
        "station": "Brussel-Centraal",
        # Leeg station_id voorkomt een write vóór het gesynchroniseerde
        # trip-statement; departureConnection test tegelijk de stop-invariant.
        "stationinfo": {"id": "", "standardname": "Brussel-Centraal"},
        "time": "1787479200",
        "delay": "120",
        "platform": "3",
        "left": "0",
        "canceled": "0",
        "direction": {"name": "Antwerpen-Centraal"},
        "departureConnection": "https://irail.be/connections/test/20260823/IC1832",
    }
    polled_at = "2026-08-23T08:00:00+00:00"

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(db.ingest_liveboard, [departure], polled_at)
            for _ in range(2)
        ]
        results = [future.result(timeout=10) for future in futures]

    assert sorted(results) == [(0, 1), (1, 0)]
    with db._conn() as conn:
        trip = conn.execute(
            """
            SELECT trip_id, first_seen, last_seen, poll_count
            FROM trips
            WHERE vehicle_id=? AND trip_date=?
            """,
            (departure["vehicle"], "2026-08-23"),
        ).fetchone()
        stops = conn.execute(
            "SELECT trip_id, COUNT(*) AS stop_count FROM trip_stops GROUP BY trip_id"
        ).fetchall()

    assert trip is not None
    assert trip["first_seen"] == polled_at
    assert trip["last_seen"] == polled_at
    assert trip["poll_count"] == 2
    assert [(row["trip_id"], row["stop_count"]) for row in stops] == [
        (trip["trip_id"], 1)
    ]


def test_liveboard_ingest_keeps_seen_window_when_older_poll_commits_last(tmp_path):
    """Een trage oudere poll mag de reeds opgeslagen tijdsgrenzen niet terugzetten."""

    db = TrainDB(data_dir=str(tmp_path))
    departure = {
        "vehicle": "BE.NMBS.IC1832",
        "vehicleinfo": {"shortname": "IC 1832", "number": "1832"},
        "station": "Brussel-Centraal",
        "stationinfo": {"id": "", "standardname": "Brussel-Centraal"},
        "time": "1787479200",
        "delay": "120",
        "platform": "3",
        "left": "0",
        "canceled": "0",
        "direction": {"name": "Antwerpen-Centraal"},
        "departureConnection": "https://irail.be/connections/test/20260823/IC1832",
    }
    older_poll = "2026-08-23T08:00:00+00:00"
    newer_poll = "2026-08-23T08:00:30+00:00"

    # Simuleer dat de nieuwere netwerkrequest eerst voltooit en de oudere poll
    # pas daarna commit. Het observatievenster moet beide tijdstippen omvatten.
    assert db.ingest_liveboard([departure], newer_poll) == (1, 0)
    assert db.ingest_liveboard([departure], older_poll) == (0, 1)

    with db._conn() as conn:
        trip = conn.execute(
            """
            SELECT first_seen, last_seen, poll_count
            FROM trips
            WHERE vehicle_id=? AND trip_date=?
            """,
            (departure["vehicle"], "2026-08-23"),
        ).fetchone()

    assert trip is not None
    assert trip["first_seen"] == older_poll
    assert trip["last_seen"] == newer_poll
    assert trip["poll_count"] == 2
