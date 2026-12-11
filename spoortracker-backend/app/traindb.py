"""
SpoorTrack — TrainDB klasse.
=================================================
Centrale database-interface. Erft via mixins:
  - SchemaDB       → schema init & migrations
  - CanonicalDB    → canonicale rit-informatie
  - IngestDB       → data ingest van iRail API
  - TripQueriesDB  → trip queries & tripanalyses
  - TrainQueriesDB → train intelligence & map queries
  - StationQueriesDB → station queries
  - AggStatsDB     → statistieken & aggregaties

Gebruik:
    db = TrainDB(data_dir="/data")
    trips = db.query_trips(from_date="2026-01-01")
"""
import sqlite3, logging, json, time as _time
from contextvars import ContextVar
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

from .config import now_bel
from .db.connection import ClosingConnection
from .schema import SchemaDB
from .canonical import CanonicalDB
from .ingest import IngestDB
from .repositories.station_queries import StationQueriesDB
from .repositories.trip_queries import TripQueriesDB
from .repositories.train_queries import TrainQueriesDB
from .aggstats import AggStatsDB
from .services.stats.delay_policy import trip_destination_delay_expr, trip_peak_delay_expr, trip_last_cancelled_subquery

# Re-exporteer top-level helpers voor backwards compatibility
from .schema import (
    _to_int, operational_day, calendar_day,
    trip_date_range_for_board, _extract_number, _detect_type
)

log = logging.getLogger("spoortrack.traindb")


_STRICT_SCHEMA_INIT: ContextVar[bool] = ContextVar("spoortrack_strict_schema_init", default=False)


class _MigrationExecutionAbort(BaseException):
    """Fence a schema-init SQLite failure past legacy broad Exception handlers."""

    def __init__(self, sql: str, cause: sqlite3.Error):
        self.sql = sql
        self.cause = cause
        preview = " ".join(str(sql).split())[:160]
        super().__init__(f"Schema migration failed: {preview}: {cause}")


class _MigrationAwareConnection(ClosingConnection):
    """SQLite connection that makes schema initialization fail closed.

    Historical migrations intentionally re-run ``ALTER TABLE ... ADD COLUMN``
    statements when the bookkeeping table is missing. A duplicate-column error
    is therefore the only explicitly tolerated migration error. Every other
    SQLite error during schema initialization must bypass the legacy
    ``except Exception: pass`` block, trigger a transaction rollback and abort
    startup instead of being recorded as successfully applied.
    """

    def execute(self, sql, parameters=(), /):
        try:
            return super().execute(sql, parameters)
        except sqlite3.Error as exc:
            if not _STRICT_SCHEMA_INIT.get():
                raise
            normalized = " ".join(str(sql).strip().split()).upper()
            message = str(exc).lower()
            if (
                isinstance(exc, sqlite3.OperationalError)
                and normalized.startswith("ALTER TABLE ")
                and "duplicate column name" in message
            ):
                log.info("Migratiekolom bestaat al; idempotent overgeslagen: %s", " ".join(str(sql).split())[:160])
                return super().execute("SELECT 1")
            raise _MigrationExecutionAbort(str(sql), exc) from exc


class TrainDB(SchemaDB, CanonicalDB, IngestDB, TripQueriesDB, TrainQueriesDB, StationQueriesDB, AggStatsDB):
    """
    SQLite-gebaseerde opslag voor SpoorTrack.
    Alle methoden zijn beschikbaar via mixin-overerving.
    """

    def __init__(self, data_dir: str = "/data"):
        self.db_path = str(Path(data_dir) / "trains.db")
        self._ensure_healthy()
        strict_token = _STRICT_SCHEMA_INIT.set(True)
        try:
            self._init_db()
        except _MigrationExecutionAbort as exc:
            log.critical("TrainDB schema-initialisatie afgebroken: %s", exc)
            raise RuntimeError("TrainDB schema-migratie is mislukt; startup wordt fail-closed afgebroken") from exc.cause
        finally:
            _STRICT_SCHEMA_INIT.reset(strict_token)
        self._ensure_perf_indexes()

    def _ensure_healthy(self):
        """Controleer snel of SQLite en de schemacatalogus leesbaar zijn."""
        import os, logging
        # Keep startup bounded: the nightly maintenance path performs the full
        # PRAGMA integrity_check over every page. Here we only verify that the
        # SQLite header and schema catalogue are readable.
        log = logging.getLogger("spoortrack.traindb")
        if not os.path.exists(self.db_path):
            return  # nieuw bestand, _init_db maakt het aan
        try:
            conn = sqlite3.connect(self.db_path, timeout=5)
            try:
                conn.execute("PRAGMA schema_version").fetchone()
                conn.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
            finally:
                conn.close()
        except sqlite3.OperationalError as e:
            # A temporary lock or unavailable mount is not database corruption.
            # The schema connection retries using its regular busy timeout.
            log.warning("trains.db tijdelijk niet beschikbaar tijdens startup: %s", e)
        except sqlite3.DatabaseError as e:
            log.error(f"trains.db corrupt ({e}) — verwijder en hermaak")
            backup = self.db_path + ".corrupt_" + __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")
            os.rename(self.db_path, backup)
            log.warning(f"Backup opgeslagen als {backup}")

    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=15, factory=_MigrationAwareConnection)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")   # 10s busy wait
        conn.execute("PRAGMA wal_autocheckpoint=1000")  # checkpoint regelmatig
        conn.close_on_exit = True
        return conn

    def _ensure_perf_indexes(self):
        """Voeg extra read-heavy indexes toe voor bestaande databases."""
        with self._conn() as conn:
            conn.executescript("""
                CREATE INDEX IF NOT EXISTS idx_trips_last_seen ON trips(last_seen);
                CREATE INDEX IF NOT EXISTS idx_trips_type_date ON trips(train_type, trip_date);
                CREATE INDEX IF NOT EXISTS idx_trips_route_date ON trips(origin_id, dest_id, trip_date);
                CREATE INDEX IF NOT EXISTS idx_stops_station_dep ON trip_stops(station_id, sched_dep_ts);
                CREATE INDEX IF NOT EXISTS idx_stops_name_dep ON trip_stops(standard_name, sched_dep_ts);
            """)

    def analytics_overview(self, days: int = 30) -> dict:
        """High-level historical analytics used by reports/admin screens.

        Delayed trip counts use destination-delay semantics, not peak delay.
        A recovered trip can still be analysed through peak-delay endpoints but
        must not inflate generic delayed-trip totals.
        """
        dest_delay = trip_destination_delay_expr("t", "s")
        last_cancelled = trip_last_cancelled_subquery("t", "s")
        with self._conn() as conn:
            total = conn.execute("SELECT COUNT(*) FROM trips").fetchone()[0]
            types = [dict(r) for r in conn.execute("""
                SELECT COALESCE(train_type, 'UNKNOWN') AS type, COUNT(*) AS count
                FROM trips
                GROUP BY COALESCE(train_type, 'UNKNOWN')
                ORDER BY count DESC
            """).fetchall()]
            delayed = conn.execute(f"""
                SELECT COUNT(*) FROM trips t
                WHERE COALESCE({last_cancelled},0)=0
                  AND COALESCE({dest_delay},0) > 60
            """).fetchone()[0]
        return {"total_trips": int(total or 0), "delayed_trips": int(delayed or 0), "types": types}

    def analytics_station_rankings(self, days: int = 30, limit: int = 20, min_trips: int = 1, sort_by: str = "trip_count") -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT COALESCE(standard_name, station_id, 'Onbekend') AS station,
                       station_id,
                       COUNT(DISTINCT trip_id) AS trip_count,
                       AVG(MAX(COALESCE(arrival_delay, 0), COALESCE(departure_delay, 0), 0))/60.0 AS avg_delay_min
                FROM trip_stops
                GROUP BY station_id, standard_name
                HAVING COUNT(DISTINCT trip_id) >= ?
                ORDER BY trip_count DESC
                LIMIT ?
            """, (int(min_trips), int(limit))).fetchall()
        return [dict(r) for r in rows]

    def analytics_route_rankings(self, month: str | None = None, limit: int = 20, min_trips: int = 1, sort_by: str = "trip_count") -> list[dict]:
        dest_delay = trip_destination_delay_expr("t", "s")
        last_cancelled = trip_last_cancelled_subquery("t", "s")
        with self._conn() as conn:
            rows = conn.execute(f"""
                SELECT COALESCE(fs.standard_name, t.origin_id, 'Onbekend') AS origin,
                       COALESCE(ls_name.standard_name, t.dest_id, 'Onbekend') AS destination,
                       COUNT(*) AS trip_count,
                       AVG(CASE WHEN COALESCE({last_cancelled},0)=0 THEN COALESCE({dest_delay},0) END)/60.0 AS avg_delay_min
                FROM trips t
                LEFT JOIN trip_stops fs ON fs.trip_id=t.trip_id AND fs.stop_seq=(SELECT MIN(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
                LEFT JOIN trip_stops ls_name ON ls_name.trip_id=t.trip_id AND ls_name.stop_seq=(SELECT MAX(stop_seq) FROM trip_stops WHERE trip_id=t.trip_id)
                WHERE (? IS NULL OR t.trip_date LIKE ?)
                GROUP BY origin, destination
                HAVING COUNT(*) >= ?
                ORDER BY trip_count DESC
                LIMIT ?
            """, (month, f"{month}%" if month else None, int(min_trips), int(limit))).fetchall()
        return [dict(r) for r in rows]

    def analytics_service_rankings(self, days: int = 30, limit: int = 20, min_runs: int = 1, sort_by: str = "runs") -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("""
                SELECT COALESCE(shortname, vehicle_id) AS service,
                       vehicle_id,
                       COALESCE(train_type, '') AS train_type,
                       COUNT(*) AS runs,
                       AVG(COALESCE(md.max_delay_s, 0))/60.0 AS avg_delay_min
                FROM trips t
                LEFT JOIN (SELECT trip_id, MAX(MAX(COALESCE(arrival_delay,0), COALESCE(departure_delay,0), 0)) AS max_delay_s FROM trip_stops GROUP BY trip_id) md ON md.trip_id=t.trip_id
                GROUP BY COALESCE(shortname, vehicle_id), vehicle_id, train_type
                HAVING COUNT(*) >= ?
                ORDER BY runs DESC
                LIMIT ?
            """, (int(min_runs), int(limit))).fetchall()
        return [dict(r) for r in rows]

    def vacuum(self):
        """VACUUM + ANALYZE voor DB performance. Gebruik maintenance() voor throttled versie."""
        import sqlite3 as _sq
        with self._conn() as conn:
            conn.execute("PRAGMA analysis_limit = 400")
            conn.execute("PRAGMA optimize")
            conn.execute("ANALYZE")
        raw = _sq.connect(self.db_path, timeout=120)
        raw.isolation_level = None
        try:
            raw.execute("VACUUM")
        finally:
            raw.close()
        log.info("VACUUM klaar")

    def maintenance(self, force: bool = False) -> dict:
        """
        Onderhoud: wekelijks VACUUM + ANALYZE; elke run poll_log-cleanup en retentie.
        Throttled op 1x/week via kv_store. Gebruik force=True om nu uit te voeren.
        """
        result = {}
        with self._conn() as conn:
            last_vac = conn.execute(
                "SELECT value FROM kv_store WHERE key='last_vacuum_at'"
            ).fetchone()
        last_ts = float(last_vac['value']) if last_vac else 0
        should_vac = force or (_time.time() - last_ts > 7 * 24 * 3600)
        if should_vac:
            t0 = _time.time()
            try:
                self.vacuum()
                ms = int((_time.time() - t0) * 1000)
                result['vacuum_ms'] = ms
                with self._conn() as conn:
                    conn.execute(
                        "INSERT INTO kv_store(key,value) VALUES(?,?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        ('last_vacuum_at', str(_time.time()))
                    )
            except Exception as e:
                result['vacuum_error'] = str(e)
        else:
            result['vacuum_skipped'] = True
        # Cleanup poll_log volgens dezelfde retentie als de nachtelijke job
        # (robuust bij zowel ISO- als epochformat)
        from .config import POLL_LOG_RETENTION_DAYS
        cutoff_ts = int(datetime.now(timezone.utc).timestamp()) - POLL_LOG_RETENTION_DAYS * 86400
        cutoff_ts_iso = datetime.fromtimestamp(cutoff_ts, tz=timezone.utc).isoformat()
        with self._conn() as conn:
            deleted = conn.execute(
                """
                DELETE FROM poll_log
                WHERE (instr(CAST(polled_at AS TEXT), '-') = 0 AND CAST(polled_at AS REAL) < ?)
                   OR (instr(CAST(polled_at AS TEXT), '-') > 0 AND datetime(polled_at) < datetime(?))
                """,
                (cutoff_ts, cutoff_ts_iso),
            ).rowcount
            result['poll_log_cleaned'] = deleted
        # Retentie: ritten/haltes en detail-logs (aggregaten blijven staan).
        from .config import LOG_RETENTION_DAYS, TRIP_RETENTION_DAYS
        from .repositories.retention import apply_retention
        try:
            result['retention'] = apply_retention(
                self._conn, trip_days=TRIP_RETENTION_DAYS, log_days=LOG_RETENTION_DAYS,
            )
        except Exception as e:
            result['retention_error'] = str(e)
        return result

    def get_dashboard_cached(self, max_age_s: int = 300):
        """Geeft gecached dashboard terug als het nog vers is (max_age_s seconden)."""
        try:
            with self._conn() as conn:
                row = conn.execute(
                    "SELECT value, updated_at FROM kv_store WHERE key='dashboard_cache'"
                ).fetchone()
            if not row:
                return None
            age = _time.time() - datetime.fromisoformat(row['updated_at']).timestamp()
            return json.loads(row['value']) if age <= max_age_s else None
        except Exception:
            return None

    def set_dashboard_cache(self, data: dict) -> None:
        """Sla dashboard snapshot op in kv_store."""
        try:
            with self._conn() as conn:
                conn.execute(
                    "INSERT INTO kv_store(key,value,updated_at) VALUES(?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    ('dashboard_cache', json.dumps(data),
                     datetime.now(timezone.utc).isoformat())
                )
        except Exception as e:
            log.debug(f"dashboard_cache write fout: {e}")

    # ── User personal data methods ─────────────────────────────────────────────
    # These delegate to personal_service which writes to profile.db.
    # TrainDB is the single injection point for all routes via deps.traindb.

    def get_user_trips(self, user_id: str, limit: int = 50, offset: int = 0) -> list:
        from .services.personal_service import list_user_trips
        result = list_user_trips(str(user_id), limit=limit, offset=offset)
        return result["data"]

    def save_user_trip(self, user_id: str, trip: dict) -> dict:
        from .services.personal_service import create_user_trip
        return create_user_trip(str(user_id), trip)

    def get_user_trip(self, user_id: str, trip_id: int) -> dict | None:
        from .services.personal_service import get_user_trip
        return get_user_trip(str(user_id), int(trip_id))

    def update_user_trip(self, user_id: str, trip_id: int, updates: dict) -> dict | None:
        from .services.personal_service import update_user_trip
        return update_user_trip(str(user_id), int(trip_id), updates)

    def delete_user_trip(self, user_id: str, trip_id: int) -> bool:
        from .services.personal_service import delete_user_trip
        return delete_user_trip(str(user_id), int(trip_id))

    def get_user_favorites(self, user_id: str, favorite_type: str | None = None, limit: int = 100) -> list:
        from .services.personal_service import list_user_favorites
        return list_user_favorites(str(user_id), favorite_type=favorite_type, limit=limit)

    def save_user_favorite(self, user_id: str, favorite_type: str,
                            favorite_value: str, label: str | None = None,
                            payload: dict | None = None) -> dict:
        from .services.personal_service import add_user_favorite
        return add_user_favorite(str(user_id), {
            "favorite_type": favorite_type,
            "label": label or favorite_value,
            "station_name": favorite_value if favorite_type == "station" else None,
            "meta": payload or {},
        })

    def delete_user_favorite(self, user_id: str, favorite_type: str, favorite_value: str) -> bool:
        from .services.personal_service import list_user_favorites, delete_user_favorite as _del
        favs = list_user_favorites(str(user_id), favorite_type=favorite_type)
        for f in favs:
            if (f.get("station_name") == favorite_value or
                    f.get("label") == favorite_value or
                    f.get("origin_name") == favorite_value):
                return _del(str(user_id), f["favorite_id"])
        return False

    def get_user_search_history(self, user_id: str, limit: int = 20) -> list:
        from .personal_db import get_conn
        with get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM user_recent_searches_v2 WHERE user_id=? ORDER BY created_at DESC LIMIT ?",
                (str(user_id), limit)
            ).fetchall()
        return [dict(r) for r in rows]

    def save_user_search_history(self, user_id: str, query: str,
                                  origin: str | None = None, destination: str | None = None,
                                  payload: dict | None = None) -> dict:
        from .personal_db import get_conn
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        with get_conn() as conn:
            cur = conn.execute("""
                INSERT INTO user_recent_searches_v2
                (user_id, origin_name, destination_name, search_type, created_at)
                VALUES (?,?,?,?,?)
            """, (str(user_id), origin or query, destination, "planner", now))
            row = dict(conn.execute(
                "SELECT * FROM user_recent_searches_v2 WHERE search_id=?", (cur.lastrowid,)
            ).fetchone())
        return row

    def get_user_insights(self, user_id: str) -> dict:
        from .services.personal_service import list_user_trips, list_user_favorites, list_routines
        trips  = list_user_trips(str(user_id), limit=1000)
        favs   = list_user_favorites(str(user_id))
        routs  = list_routines(str(user_id))
        rows   = trips["data"]
        total  = len(rows)
        on_time = sum(1 for t in rows if (t.get("delay_minutes") or 0) <= 0)
        total_delay = sum(int(t.get("delay_minutes") or 0) for t in rows)
        return {
            "total_trips":      total,
            "on_time_trips":    on_time,
            "delayed_trips":    total - on_time,
            "pct_on_time":      round(on_time / total * 100, 1) if total else 0,
            "total_delay_min":  total_delay,
            "avg_delay_min":    round(total_delay / total, 1) if total else 0,
            "favorite_count":   len(favs),
            "routine_count":    len(routs),
        }
