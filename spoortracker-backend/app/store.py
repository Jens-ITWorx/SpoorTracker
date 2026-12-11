"""
TripStore v5 — Persoonlijke ritten van de gebruiker.
====================================================
Beheert uitsluitend PERSOONLIJKE ritten:
  - Handmatig ingevoerd via /api/trips POST
  - Geimporteerd uit NMBS bevestigingsmail
  - Upcoming/active/completed door de gebruiker

DATABRON-SCHEIDING:
  TripStore  -> /api/trips/*   (van jou, handmatig)
  TrainDB    -> /api/history/* (nationaal, gepolled van iRail)

Opslag: SQLite in {data_dir}/trips.db
"""
import os, json, sqlite3, threading, logging
from datetime import datetime, timezone
from typing import Optional

from .db.connection import ClosingConnection
from .triplogic import enrich_trip, valid_trip_id
from .services.stats.delay_policy import effective_delay_minute_values, first_present

log = logging.getLogger("spoortrack.store")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trips (
    trip_id                   TEXT PRIMARY KEY,
    signature                 TEXT,
    train_id                  TEXT,
    train_type                TEXT,
    from_station              TEXT,
    to_station                TEXT,
    departure_date            TEXT,
    departure_time            TEXT,
    arrival_date              TEXT,
    arrival_time              TEXT,
    status                    TEXT DEFAULT 'upcoming',
    delay_minutes             INTEGER,
    delay_departure_minutes   INTEGER,
    delay_arrival_minutes     INTEGER,
    delay_reason              TEXT,
    platform                  TEXT,
    platform_planned          TEXT,
    platform_actual           TEXT,
    source                    TEXT DEFAULT '',
    booking_ref               TEXT DEFAULT '',
    note                      TEXT DEFAULT '',
    cancelled                 INTEGER DEFAULT 0,
    partial_cancel            INTEGER DEFAULT 0,
    missed_connection_risk    TEXT DEFAULT 'low',
    connection_buffer_minutes INTEGER,
    travel_minutes_planned    INTEGER,
    travel_minutes_actual     INTEGER,
    updated_at                TEXT,
    payload                   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trips_date   ON trips(departure_date);
CREATE INDEX IF NOT EXISTS idx_trips_status ON trips(status);
CREATE INDEX IF NOT EXISTS idx_trips_sig    ON trips(signature);
CREATE INDEX IF NOT EXISTS idx_trips_status_date_time ON trips(status, departure_date, departure_time);
CREATE INDEX IF NOT EXISTS idx_trips_source_date ON trips(source, departure_date);
CREATE INDEX IF NOT EXISTS idx_trips_type_date ON trips(train_type, departure_date);
"""


class TripStore:
    def __init__(self, data_dir: str = "/data"):
        self.data_dir = data_dir
        self.db_path  = os.path.join(data_dir, "trip_store.db")
        self._lock    = threading.Lock()
        self._init_db()
        self._migrate_json()

    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=15, factory=ClosingConnection)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.close_on_exit = True
        return conn

    def _init_db(self):
        with self._conn() as conn:
            conn.executescript(_SCHEMA)

    def _migrate_json(self):
        trips_dir  = os.path.join(self.data_dir, "trips")
        index_file = os.path.join(self.data_dir, "trips.json")
        with self._conn() as conn:
            count = conn.execute("SELECT COUNT(*) FROM trips").fetchone()[0]
        if count > 0:
            return
        index: dict = {}
        if os.path.exists(index_file):
            try:
                with open(index_file, "r", encoding="utf-8") as f:
                    index = json.load(f)
            except Exception as e:
                log.warning(f"JSON index niet leesbaar: {e}")
        migrated = 0
        for trip_id in list(index.keys()):
            path = os.path.join(trips_dir, f"{trip_id}.json")
            if not os.path.exists(path):
                continue
            try:
                with open(path, "r", encoding="utf-8") as f:
                    trip = json.load(f)
                self._upsert(trip)
                migrated += 1
            except Exception as e:
                log.warning(f"Migratie {trip_id}: {e}")
        if migrated:
            log.info(f"TripStore: {migrated} JSON-ritten → SQLite")

    def _upsert(self, trip: dict):
        t = trip
        sql = """
            INSERT INTO trips (
                trip_id, signature, train_id, train_type,
                from_station, to_station,
                departure_date, departure_time, arrival_date, arrival_time,
                status, delay_minutes, delay_departure_minutes, delay_arrival_minutes,
                delay_reason, platform, platform_planned, platform_actual,
                source, booking_ref, note, cancelled, partial_cancel,
                missed_connection_risk, connection_buffer_minutes,
                travel_minutes_planned, travel_minutes_actual, updated_at, payload
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(trip_id) DO UPDATE SET
                signature=excluded.signature, train_id=excluded.train_id,
                train_type=excluded.train_type,
                from_station=excluded.from_station, to_station=excluded.to_station,
                departure_date=excluded.departure_date, departure_time=excluded.departure_time,
                arrival_date=excluded.arrival_date, arrival_time=excluded.arrival_time,
                status=excluded.status,
                delay_minutes=excluded.delay_minutes,
                delay_departure_minutes=excluded.delay_departure_minutes,
                delay_arrival_minutes=excluded.delay_arrival_minutes,
                delay_reason=excluded.delay_reason,
                platform=excluded.platform, platform_planned=excluded.platform_planned,
                platform_actual=excluded.platform_actual,
                source=excluded.source, booking_ref=excluded.booking_ref, note=excluded.note,
                cancelled=excluded.cancelled, partial_cancel=excluded.partial_cancel,
                missed_connection_risk=excluded.missed_connection_risk,
                connection_buffer_minutes=excluded.connection_buffer_minutes,
                travel_minutes_planned=excluded.travel_minutes_planned,
                travel_minutes_actual=excluded.travel_minutes_actual,
                updated_at=excluded.updated_at, payload=excluded.payload
        """
        row = (
            t.get("id"), t.get("signature"), t.get("train_id"),
            (t.get("train_id") or "").split(" ")[0] or t.get("train_type", ""),
            t.get("from_station"), t.get("to_station"),
            t.get("departure_date"), t.get("departure_time"),
            t.get("arrival_date"), t.get("arrival_time"),
            t.get("status", "upcoming"),
            t.get("delay_minutes"), t.get("delay_departure_minutes"), t.get("delay_arrival_minutes"),
            t.get("delay_reason"), t.get("platform"), t.get("platform_planned"), t.get("platform_actual"),
            t.get("source", ""), t.get("booking_ref", ""), t.get("note", ""),
            1 if t.get("cancelled") else 0,
            1 if t.get("partial_cancel") else 0,
            t.get("missed_connection_risk", "low"),
            t.get("connection_buffer_minutes"),
            t.get("travel_minutes_planned"), t.get("travel_minutes_actual"),
            t.get("updated_at", datetime.now(timezone.utc).isoformat()),
            json.dumps(t, ensure_ascii=False),
        )
        with self._conn() as conn:
            conn.execute(sql, row)

    def _row_to_trip(self, row) -> dict:
        try:
            trip = json.loads(row["payload"])
        except Exception:
            trip = dict(row)
        return enrich_trip(trip)

    # ─── Publieke API ───────────────────────────────────────────────────────
    def save_trip(self, trip: dict, *, overwrite: bool = True) -> dict:
        trip = enrich_trip(trip)
        trip_id = trip.get("id")
        if not trip_id or not valid_trip_id(trip_id):
            raise ValueError("Trip zonder geldige id")
        trip["updated_at"] = datetime.now(timezone.utc).isoformat()
        with self._lock:
            if not overwrite:
                with self._conn() as conn:
                    exists = conn.execute(
                        "SELECT 1 FROM trips WHERE trip_id=?", (trip_id,)
                    ).fetchone()
                if exists:
                    raise FileExistsError("Trip bestaat al")
            self._upsert(trip)
        return trip

    def get_trip(self, trip_id: str) -> Optional[dict]:
        if not trip_id:
            return None
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload FROM trips WHERE trip_id=?", (trip_id,)
            ).fetchone()
        return self._row_to_trip(row) if row else None

    def delete_trip(self, trip_id: str) -> bool:
        if not trip_id:
            return False
        with self._lock:
            with self._conn() as conn:
                n = conn.execute(
                    "DELETE FROM trips WHERE trip_id=?", (trip_id,)
                ).rowcount
        return n > 0

    def get_trips(self, limit: int = 100, offset: int = 0,
                  status: Optional[str] = None,
                  from_date: Optional[str] = None,
                  to_date: Optional[str] = None,
                  source: Optional[str] = None,
                  train_type: Optional[str] = None,
                  search: Optional[str] = None) -> list:
        where, params = ["1=1"], []
        if status:
            where.append("status=?"); params.append(status)
        if from_date:
            where.append("departure_date>=?"); params.append(from_date)
        if to_date:
            where.append("departure_date<=?"); params.append(to_date)
        if source:
            where.append("source=?"); params.append(source)
        if train_type:
            where.append("UPPER(train_type)=UPPER(?)"); params.append(train_type)
        if search:
            q = f"%{search.lower()}%"
            where.append("""(LOWER(train_id) LIKE ? OR LOWER(from_station) LIKE ?
                OR LOWER(to_station) LIKE ? OR LOWER(note) LIKE ?)""")
            params.extend([q, q, q, q])
        order = "departure_date ASC, departure_time ASC" \
            if status in ("upcoming", "boarding", "active") \
            else "departure_date DESC, departure_time DESC"
        sql = f"""SELECT payload FROM trips
            WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?"""
        params.extend([limit, offset])
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_trip(r) for r in rows]

    def list_trips(self) -> list:
        return self.get_trips(limit=500)

    def count_trips(self) -> int:
        with self._conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM trips").fetchone()[0]

    def find_by_signature(self, signature: str) -> Optional[dict]:
        if not signature:
            return None
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload FROM trips WHERE signature=? LIMIT 1", (signature,)
            ).fetchone()
        return self._row_to_trip(row) if row else None

    def get_stats(self) -> dict:
        all_trips = self.get_trips(limit=10000)
        active  = [t for t in all_trips if t.get("status") in ("upcoming", "boarding", "active")]
        past    = [t for t in all_trips if t.get("status") not in ("upcoming", "boarding", "active")]
        delays  = [int(effective_delay_minute_values(t.get("delay_arrival_minutes"), t.get("delay_departure_minutes"), t.get("delay_minutes"))) for t in past]
        delayed = [d for d in delays if d > 0]
        route_totals: dict = {}
        risk_counts = {"low": 0, "medium": 0, "high": 0, "very_high": 0}
        for t in all_trips:
            key = f"{t.get('from_station')} → {t.get('to_station')}"
            route_totals.setdefault(key, {"count": 0, "delay": 0})
            route_totals[key]["count"] += 1
            route_totals[key]["delay"] += int(effective_delay_minute_values(t.get("delay_arrival_minutes"), t.get("delay_departure_minutes"), t.get("delay_minutes")))
            risk = t.get("missed_connection_risk") or "low"
            if risk in risk_counts:
                risk_counts[risk] += 1
        worst = max(route_totals.items(),
                    key=lambda kv: kv[1]["delay"] / max(kv[1]["count"], 1))[0] if route_totals else None
        pct_delayed = round(len(delayed) / len(past) * 100) if past else 0
        return {
            "total_trips":         len(all_trips),
            "past_trips":          len(past),
            "active_trips":        len(active),
            "upcoming_trips":      len([t for t in active if t.get("status") == "upcoming"]),
            "boarding_trips":      len([t for t in active if t.get("status") == "boarding"]),
            "total_delay_minutes": sum(delays),
            "avg_delay_minutes":   round(sum(delayed) / len(delayed), 1) if delayed else 0,
            "pct_delayed":         pct_delayed,
            "pct_on_time":         100 - pct_delayed,
            "worst_route":         worst,
            "risk_counts":         risk_counts,
            "generated_at":        datetime.now(timezone.utc).isoformat(),
        }
