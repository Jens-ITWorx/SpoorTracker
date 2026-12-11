"""
SpoorTrack traindb — Schema & migraties.
Bevat _init_db() en alle CREATE TABLE / CREATE INDEX statements.
"""
import sqlite3, logging, json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from .config import now_bel

log = logging.getLogger("spoortrack.traindb")


# ── Top-level helpers ─────────────────────────────────────────
def _to_int(val) -> int:
    try: return int(val or 0)
    except: return 0


def operational_day(dt: datetime | None = None, tz=None) -> str:
    """
    Geeft de 'operationele dag' terug als YYYY-MM-DD string.
    Ritten na middernacht tot 04:00 horen nog bij de vorige dag.
    """
    if dt is None:
        from datetime import timezone
        import zoneinfo
        tz = tz or zoneinfo.ZoneInfo("Europe/Brussels")
        dt = datetime.now(tz)
    # Ritten 00:00–03:59 horen bij de vorige kalenderdag
    if dt.hour < 4:
        dt = dt - timedelta(hours=4)
    return dt.strftime("%Y-%m-%d")


def calendar_day(dt: datetime | None = None, tz=None) -> str:
    """Kalenderdag (niet gecorrigeerd voor operationele dag)."""
    if dt is None:
        import zoneinfo
        tz = tz or zoneinfo.ZoneInfo("Europe/Brussels")
        dt = datetime.now(tz)
    return dt.strftime("%Y-%m-%d")


def trip_date_range_for_board(board_date: str) -> tuple[str, str]:
    """
    Geeft (van, tot) trip_date terug zodat je ook over-middernacht ritten pakt.
    board_date is de dag waarvoor je een stationsbord wil.
    """
    try:
        dt = datetime.strptime(board_date, "%Y-%m-%d")
        prev = (dt - timedelta(days=1)).strftime("%Y-%m-%d")
        return prev, board_date
    except Exception:
        return board_date, board_date


def _extract_number(shortname: str) -> str:
    import re
    m = re.search(r'\d+', shortname)
    return m.group(0) if m else ""


def _detect_type(vehicle_id: str) -> str:
    v = vehicle_id.upper().replace("BE.NMBS.", "").replace(" ", "")
    if v.startswith("IC"):  return "IC"
    if v.startswith("S"):   return "S"
    if v.startswith("L"):   return "L"
    if v.startswith("P"):   return "P"
    if any(v.startswith(p) for p in ("INT","TH","EC","ICE","TGV","EUR","TAL")): return "INT"
    return "IC"


# ── Schema class (mixin) ──────────────────────────────────────
class SchemaDB:
    """Mixin: database initialisatie en schema migrations."""

    def _init_db(self):
            with self._conn() as conn:
                conn.executescript("""
                    -- ─────────────────────────────────────────────────────────────
                    -- STATIONS  (gecached van iRail /stations)
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS stations (
                        station_id   TEXT PRIMARY KEY,    -- "BE.NMBS.008821006"
                        uic          TEXT NOT NULL,       -- "8821006"
                        standard_name TEXT NOT NULL,      -- "Antwerpen-Centraal"  (NL)
                        name_fr      TEXT,
                        name_en      TEXT,
                        lon          REAL,                -- locationX
                        lat          REAL,                -- locationY
                        updated_at   TEXT NOT NULL
                    );

                    -- ─────────────────────────────────────────────────────────────
                    -- TRIPS  (één rij per trein per rijdag)
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS trips (
                        trip_id      INTEGER PRIMARY KEY AUTOINCREMENT,
                        vehicle_id   TEXT NOT NULL,   -- "BE.NMBS.IC1832"
                        shortname    TEXT NOT NULL,   -- "IC 1832"
                        train_number TEXT NOT NULL,   -- "1832"
                        train_type   TEXT NOT NULL,   -- "IC"
                        trip_date    TEXT NOT NULL,   -- "2026-03-07"
                        origin_id    TEXT,            -- station_id van eerste stop
                        dest_id      TEXT,            -- station_id van laatste stop
                        direction    TEXT,            -- richting-label van iRail
                        first_seen   TEXT NOT NULL,
                        last_seen    TEXT NOT NULL,
                        poll_count   INTEGER NOT NULL DEFAULT 1,
                        UNIQUE(vehicle_id, trip_date)
                    );
                    CREATE INDEX IF NOT EXISTS idx_trips_date    ON trips(trip_date);
                    CREATE INDEX IF NOT EXISTS idx_trips_vehicle ON trips(vehicle_id);
                    CREATE INDEX IF NOT EXISTS idx_trips_type    ON trips(train_type);
                    CREATE INDEX IF NOT EXISTS idx_trips_last_seen ON trips(last_seen);
                    CREATE INDEX IF NOT EXISTS idx_trips_type_date ON trips(train_type, trip_date);
                    CREATE INDEX IF NOT EXISTS idx_trips_route_date ON trips(origin_id, dest_id, trip_date);

                    -- ─────────────────────────────────────────────────────────────
                    -- TRIP_STOPS  (alle stops van een trip, per stop één rij)
                    -- Primaire sleutel = departureConnection URI (officiële iRail ID)
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS trip_stops (
                        departure_connection TEXT PRIMARY KEY,
                          -- "http://irail.be/connections/8821006/20260307/IC1832"
                        trip_id          INTEGER NOT NULL REFERENCES trips(trip_id)
                                             ON DELETE CASCADE,
                        stop_seq         INTEGER NOT NULL,   -- 0 = eerste stop
                        station_id       TEXT NOT NULL,      -- "BE.NMBS.008821006"
                        standard_name    TEXT NOT NULL,      -- denormalized voor snelle query
                        -- Geplande tijden (Unix timestamp, zoals iRail ze geeft)
                        sched_arr_ts     INTEGER,            -- scheduledArrivalTime
                        sched_dep_ts     INTEGER,            -- scheduledDepartureTime
                        -- Live vertraging (seconden, zoals iRail ze geeft)
                        arrival_delay    INTEGER NOT NULL DEFAULT 0,
                        departure_delay  INTEGER NOT NULL DEFAULT 0,
                        -- Platform
                        platform_normal  TEXT,               -- gepland perron
                        platform_current TEXT,               -- huidig perron
                        -- Status
                        left_station     INTEGER NOT NULL DEFAULT 0,  -- 1 = trein voorbij
                        arr_canceled     INTEGER NOT NULL DEFAULT 0,
                        dep_canceled     INTEGER NOT NULL DEFAULT 0,
                        is_extra_stop    INTEGER NOT NULL DEFAULT 0,
                        -- Wanneer voor het laatst bijgewerkt
                        updated_at       TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_stops_trip     ON trip_stops(trip_id);
                    CREATE INDEX IF NOT EXISTS idx_stops_station  ON trip_stops(station_id);
                    CREATE INDEX IF NOT EXISTS idx_stops_seq      ON trip_stops(trip_id, stop_seq);
                    CREATE INDEX IF NOT EXISTS idx_stops_station_dep ON trip_stops(station_id, sched_dep_ts);
                    CREATE INDEX IF NOT EXISTS idx_stops_name_dep ON trip_stops(standard_name, sched_dep_ts);

                    -- ─────────────────────────────────────────────────────────────
                    -- COUPLING_DETECTIONS  (automatisch gedetecteerde koppelwachten)
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS coupling_detections (
                        id               INTEGER PRIMARY KEY AUTOINCREMENT,
                        trip_date        TEXT NOT NULL,
                        outgoing_vehicle TEXT NOT NULL,   -- de trein die wachtte
                        coupling_station TEXT NOT NULL,   -- station_id
                        coupling_name    TEXT NOT NULL,   -- standardname van station
                        delay_before_s   INTEGER NOT NULL DEFAULT 0,  -- dep_delay vorige stop (sec)
                        delay_after_s    INTEGER NOT NULL DEFAULT 0,  -- arr_delay dit station (sec)
                        gained_delay_s   INTEGER NOT NULL DEFAULT 0,  -- extra vertraging (sec)
                        detected_at      TEXT NOT NULL,
                        UNIQUE(trip_date, outgoing_vehicle, coupling_station)
                    );
                    CREATE INDEX IF NOT EXISTS idx_coupling_date    ON coupling_detections(trip_date);
                    CREATE INDEX IF NOT EXISTS idx_coupling_station ON coupling_detections(coupling_station);
                    CREATE INDEX IF NOT EXISTS idx_coupling_vehicle ON coupling_detections(outgoing_vehicle);

                    -- ─────────────────────────────────────────────────────────────
                    -- POLL_LOG
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS poll_log (
                        id           INTEGER PRIMARY KEY AUTOINCREMENT,
                        polled_at    TEXT NOT NULL,
                        source       TEXT NOT NULL DEFAULT 'liveboard',  -- 'liveboard'|'vehicle'
                        trips_new    INTEGER NOT NULL DEFAULT 0,
                        trips_upd    INTEGER NOT NULL DEFAULT 0,
                        stops_new    INTEGER NOT NULL DEFAULT 0,
                        stops_upd    INTEGER NOT NULL DEFAULT 0,
                        duration_ms  INTEGER NOT NULL DEFAULT 0,
                        error        TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_poll_at ON poll_log(polled_at);

                    -- Opruimen: verouderde tabellen verwijderen
                    DROP TABLE IF EXISTS train_runs;
                    DROP TABLE IF EXISTS run_stops;
                    DROP TABLE IF EXISTS train_snapshots;
                    DROP TABLE IF EXISTS coupling_events;

                    -- ─────────────────────────────────────────────────────────────
                    -- DAILY_STATS  (dagelijkse geaggregeerde statistieken)
                    -- Wordt berekend uit de trip_stops data aan het einde van elke dag
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS daily_stats (
                        stat_date     TEXT NOT NULL,         -- "2026-03-12"
                        train_type    TEXT NOT NULL DEFAULT '',
                        total_trips   INTEGER NOT NULL DEFAULT 0,
                        canceled      INTEGER NOT NULL DEFAULT 0,
                        on_time       INTEGER NOT NULL DEFAULT 0,  -- last_delay_s = 0
                        light_delay   INTEGER NOT NULL DEFAULT 0,  -- 0 < last_delay_s ≤ 900
                        heavy_delay   INTEGER NOT NULL DEFAULT 0,  -- last_delay_s > 900
                        avg_delay_s   REAL    NOT NULL DEFAULT 0,
                        max_delay_s   INTEGER NOT NULL DEFAULT 0,
                        total_stops   INTEGER NOT NULL DEFAULT 0,
                        computed_at   TEXT NOT NULL,
                        PRIMARY KEY (stat_date, train_type)
                    );
                    CREATE INDEX IF NOT EXISTS idx_daily_date ON daily_stats(stat_date);

                    -- ─────────────────────────────────────────────────────────────
                    -- ROUTE_STATS  (statistieken per traject: van-naar)
                    -- Geaggregeerd per maand voor prestatieanalyse
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS route_stats (
                        route_month   TEXT NOT NULL,    -- "2026-03" (YYYY-MM)
                        origin_name   TEXT NOT NULL,
                        dest_name     TEXT NOT NULL,
                        train_type    TEXT NOT NULL DEFAULT '',
                        trips         INTEGER NOT NULL DEFAULT 0,
                        on_time       INTEGER NOT NULL DEFAULT 0,
                        delayed       INTEGER NOT NULL DEFAULT 0,
                        avg_delay_s   REAL    NOT NULL DEFAULT 0,
                        max_delay_s   INTEGER NOT NULL DEFAULT 0,
                        computed_at   TEXT NOT NULL,
                        PRIMARY KEY (route_month, origin_name, dest_name, train_type)
                    );
                    CREATE INDEX IF NOT EXISTS idx_route_month ON route_stats(route_month);
                    CREATE INDEX IF NOT EXISTS idx_route_od    ON route_stats(origin_name, dest_name);

                    -- ─────────────────────────────────────────────────────────────
                    -- OCCUPANCY_LOG  (bezettingsgraad per rit, van iRail liveboard)
                    -- Enkel als iRail bezettingsdata geeft (occupancy != 'unknown')
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS occupancy_log (
                        id            INTEGER PRIMARY KEY AUTOINCREMENT,
                        trip_date     TEXT NOT NULL,
                        vehicle_id    TEXT NOT NULL,
                        station_id    TEXT NOT NULL,
                        station_name  TEXT NOT NULL,
                        occupancy     TEXT NOT NULL,  -- 'low'|'medium'|'high'
                        recorded_at   TEXT NOT NULL,
                        UNIQUE(trip_date, vehicle_id, station_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_occ_date    ON occupancy_log(trip_date);
                    CREATE INDEX IF NOT EXISTS idx_occ_vehicle ON occupancy_log(vehicle_id);
                    CREATE INDEX IF NOT EXISTS idx_occ_station ON occupancy_log(station_id);

                    -- ─────────────────────────────────────────────────────────────
                    -- SERVICE_ALERTS  (storingen en dienstalerts per trein, van iRail)
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS service_alerts (
                        id            INTEGER PRIMARY KEY AUTOINCREMENT,
                        alert_date    TEXT NOT NULL,
                        vehicle_id    TEXT,           -- NULL = netwerkbreed
                        station_id    TEXT,
                        header        TEXT NOT NULL,
                        body          TEXT,
                        alert_type    TEXT NOT NULL DEFAULT 'disturbance',  -- 'disturbance'|'works'
                        starts_at     TEXT,
                        ends_at       TEXT,
                        first_seen    TEXT NOT NULL,
                        last_seen     TEXT NOT NULL,
                        UNIQUE(alert_date, vehicle_id, header)
                    );
                    CREATE INDEX IF NOT EXISTS idx_alert_date    ON service_alerts(alert_date);
                    CREATE INDEX IF NOT EXISTS idx_alert_vehicle ON service_alerts(vehicle_id);
                    CREATE TABLE IF NOT EXISTS daily_aggregates (
                        agg_date        TEXT NOT NULL,
                        station_id      TEXT,
                        station_name    TEXT,
                        train_type      TEXT,
                        total_trips     INTEGER DEFAULT 0,
                        on_time_trips   INTEGER DEFAULT 0,
                        delayed_trips   INTEGER DEFAULT 0,
                        avg_delay_s     REAL    DEFAULT 0,
                        max_delay_s     REAL    DEFAULT 0,
                        cancelled_trips INTEGER DEFAULT 0,
                        platform_changes INTEGER DEFAULT 0,
                        PRIMARY KEY (agg_date, station_id, train_type)
                    );
                    CREATE INDEX IF NOT EXISTS idx_agg_date    ON daily_aggregates(agg_date);
                    CREATE INDEX IF NOT EXISTS idx_agg_station ON daily_aggregates(station_id);


                    -- ─────────────────────────────────────────────────────────────
                    -- PLATFORM_CHANGES  (spoorwijzigingen gedetecteerd)
                    -- Nuttig voor analyse welke lijnen vaak van spoor wisselen
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS platform_changes (
                        id            INTEGER PRIMARY KEY AUTOINCREMENT,
                        trip_date     TEXT NOT NULL,
                        vehicle_id    TEXT NOT NULL,
                        station_id    TEXT NOT NULL,
                        station_name  TEXT NOT NULL,
                        platform_sched TEXT,
                        platform_actual TEXT,
                        recorded_at   TEXT NOT NULL,
                        UNIQUE(trip_date, vehicle_id, station_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_pc_date    ON platform_changes(trip_date);
                    CREATE INDEX IF NOT EXISTS idx_pc_station ON platform_changes(station_id);

                    -- ─────────────────────────────────────────────────────────────
                    -- MAP_TRAIN_CACHE  (afgeleide actieve kaartfeed)
                    -- ─────────────────────────────────────────────────────────────
                    CREATE TABLE IF NOT EXISTS map_train_cache (
                        vehicle_id       TEXT PRIMARY KEY,
                        trip_id          INTEGER,
                        trip_date        TEXT,
                        lat              REAL,
                        lon              REAL,
                        status           TEXT,
                        delay            INTEGER NOT NULL DEFAULT 0,
                        delay_bucket     TEXT,
                        previous_stop    TEXT,
                        next_stop        TEXT,
                        position_source  TEXT,
                        segment_pct      INTEGER,
                        freshness        TEXT,
                        freshness_s      INTEGER,
                        active           INTEGER NOT NULL DEFAULT 1,
                        updated_at       TEXT NOT NULL,
                        payload_json     TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_map_cache_active ON map_train_cache(active, updated_at);
                """)
                # ── Migraties voor bestaande databases ───────────────────────────
                # poll_log: herbouw als kolommen ontbreken
                cols = {r[1] for r in conn.execute("PRAGMA table_info(poll_log)")}
                needed = {"source","trips_new","trips_upd","stops_new","stops_upd","duration_ms"}
                if not needed.issubset(cols):
                    log.info("poll_log herbouwen (schema verouderd)")
                    conn.execute("DROP TABLE IF EXISTS poll_log")
                    conn.execute("""
                        CREATE TABLE poll_log (
                            id           INTEGER PRIMARY KEY AUTOINCREMENT,
                            polled_at    TEXT NOT NULL,
                            source       TEXT NOT NULL DEFAULT 'liveboard',
                            trips_new    INTEGER NOT NULL DEFAULT 0,
                            trips_upd    INTEGER NOT NULL DEFAULT 0,
                            stops_new    INTEGER NOT NULL DEFAULT 0,
                            stops_upd    INTEGER NOT NULL DEFAULT 0,
                            duration_ms  INTEGER NOT NULL DEFAULT 0,
                            error        TEXT
                        )""")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_poll_at ON poll_log(polled_at)")
                    conn.commit()
                # ── Schema versioning & migrations ─────────────────────────
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version     INTEGER PRIMARY KEY,
                        name        TEXT NOT NULL,
                        applied_at  TEXT NOT NULL
                    )
                """)
                conn.commit()

                # Registry van alle migraties — volgorde is belangrijk
                # Elke migratie: (version, name, sql_statements)
                MIGRATIONS = [
                    (1, "add_trip_geo",
                        ["ALTER TABLE trips ADD COLUMN lat REAL",
                         "ALTER TABLE trips ADD COLUMN lon REAL"]),
                    (2, "add_trip_stats",
                        ["ALTER TABLE trips ADD COLUMN total_stops INTEGER DEFAULT 0",
                         "ALTER TABLE trips ADD COLUMN recovered INTEGER DEFAULT 0"]),
                    (3, "add_stop_occupancy",
                        ["ALTER TABLE trip_stops ADD COLUMN occupancy TEXT DEFAULT 'unknown'"]),
                    (4, "add_trip_reliability_score",
                        ["ALTER TABLE trips ADD COLUMN reliability_score INTEGER"]),
                    (5, "add_stop_role",
                        ["ALTER TABLE trip_stops ADD COLUMN role TEXT DEFAULT 'passage'"]),
                    (6, "add_platform_scheduled",
                        ["ALTER TABLE trip_stops ADD COLUMN platform_scheduled TEXT",
                         "ALTER TABLE trip_stops ADD COLUMN dep_canceled INTEGER DEFAULT 0",
                         "ALTER TABLE trip_stops ADD COLUMN arr_canceled INTEGER DEFAULT 0"]),
                    (7, "add_map_train_cache",
                        ["CREATE TABLE IF NOT EXISTS map_train_cache (vehicle_id TEXT PRIMARY KEY, trip_id INTEGER, trip_date TEXT, lat REAL, lon REAL, status TEXT, delay INTEGER NOT NULL DEFAULT 0, delay_bucket TEXT, previous_stop TEXT, next_stop TEXT, position_source TEXT, segment_pct INTEGER, freshness TEXT, freshness_s INTEGER, active INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL, payload_json TEXT)",
                         "CREATE INDEX IF NOT EXISTS idx_map_cache_active ON map_train_cache(active, updated_at)"]),

# ── Migratie 8: kv_store (algemene key-value opslag voor cache & state) ──
                    (8, "add_kv_store",
                        ["CREATE TABLE IF NOT EXISTS kv_store (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT (datetime(\'now\')))"]),

                    # ── Migratie 9: afgeleide vertragingsvelden per trip ──────────────────
                    # peak_delay_s     = hoogste effectieve arrival/departure-delay onderweg
                    # delay_at_dest_s  = vertraging bij aankomst eindbestemming
                    # stop_count       = aantal gelogde haltes voor deze rit
                    (9, "add_trip_delay_analytics",
                        ["ALTER TABLE trips ADD COLUMN peak_delay_s INTEGER DEFAULT 0",
                         "ALTER TABLE trips ADD COLUMN delay_at_dest_s INTEGER DEFAULT 0",
                         "ALTER TABLE trips ADD COLUMN stop_count INTEGER DEFAULT 0",
                         "CREATE INDEX IF NOT EXISTS idx_trips_peak_delay ON trips(peak_delay_s, trip_date)",
                         "CREATE INDEX IF NOT EXISTS idx_trips_recovered ON trips(recovered, trip_date)"]),

                    # ── Migratie 10: delay_change + dwell_time per halte ─────────────────
                    (10, "add_stop_delay_change",
                        ["ALTER TABLE trip_stops ADD COLUMN delay_change_s INTEGER DEFAULT 0",
                         "ALTER TABLE trip_stops ADD COLUMN dwell_time_s INTEGER",
                         "CREATE INDEX IF NOT EXISTS idx_stops_delay_change ON trip_stops(delay_change_s)",
                         "CREATE INDEX IF NOT EXISTS idx_stops_station_change ON trip_stops(station_id, delay_change_s)"]),

                    # ── Migratie 11: composition_log ─────────────────────────────────────
                    # Bewaar wagonsamenstellingen historisch per rit+datum.
                    # Eén rij per trein per dag — payload_json bevat de volledige
                    # wagon-array zodat niets verloren gaat.
                    # Afgeleide telvelden staan direct op de rij voor snelle queries.
                    (11, "add_composition_log",
                        ["""CREATE TABLE IF NOT EXISTS composition_log (
                            id                INTEGER PRIMARY KEY AUTOINCREMENT,
                            vehicle_id        TEXT NOT NULL,
                            trip_date         TEXT NOT NULL,
                            unit_count        INTEGER NOT NULL DEFAULT 0,
                            total_seats_1     INTEGER NOT NULL DEFAULT 0,
                            total_seats_2     INTEGER NOT NULL DEFAULT 0,
                            total_standing    INTEGER NOT NULL DEFAULT 0,
                            total_capacity    INTEGER NOT NULL DEFAULT 0,
                            has_bike          INTEGER NOT NULL DEFAULT 0,
                            has_toilet        INTEGER NOT NULL DEFAULT 0,
                            has_ac            INTEGER NOT NULL DEFAULT 0,
                            has_bar           INTEGER NOT NULL DEFAULT 0,
                            has_prm           INTEGER NOT NULL DEFAULT 0,
                            has_quiet_zone    INTEGER NOT NULL DEFAULT 0,
                            traction_type     TEXT,
                            material_summary  TEXT,
                            payload_json      TEXT NOT NULL,
                            polled_at         TEXT NOT NULL,
                            UNIQUE(vehicle_id, trip_date)
                        )""",
                         "CREATE INDEX IF NOT EXISTS idx_comp_date    ON composition_log(trip_date)",
                         "CREATE INDEX IF NOT EXISTS idx_comp_vehicle  ON composition_log(vehicle_id)",
                         "CREATE INDEX IF NOT EXISTS idx_comp_capacity ON composition_log(total_capacity, trip_date)"]),

                    # ── Migratie 12: vehicle_alerts_log ──────────────────────────────────
                    # Alerts die meekomen in /vehicle responses (per rit, niet per dag).
                    # Aanvullend op service_alerts (die van /disturbances komen).
                    (12, "add_vehicle_alerts_log",
                        ["""CREATE TABLE IF NOT EXISTS vehicle_alerts_log (
                            id          INTEGER PRIMARY KEY AUTOINCREMENT,
                            vehicle_id  TEXT NOT NULL,
                            trip_date   TEXT NOT NULL,
                            header      TEXT NOT NULL,
                            body        TEXT,
                            first_seen  TEXT NOT NULL,
                            last_seen   TEXT NOT NULL,
                            UNIQUE(vehicle_id, trip_date, header)
                        )""",
                         "CREATE INDEX IF NOT EXISTS idx_valerts_date    ON vehicle_alerts_log(trip_date)",
                         "CREATE INDEX IF NOT EXISTS idx_valerts_vehicle  ON vehicle_alerts_log(vehicle_id)"]),

                    # ── Migratie 13: stop_occupancy op trip_stops ────────────────────────
                    # Per-stop bezettingsgraad vanuit /vehicle responses.
                    # De bestaande occupancy_log is per liveboard-poll (station-niveau),
                    # dit is per stop in de ritvolgorde (nauwkeuriger).
                    (13, "add_stop_occupancy_level",
                        ["ALTER TABLE trip_stops ADD COLUMN occupancy_level TEXT DEFAULT NULL"]),

                    # ── Migratie 14: trips tabel uitbreiden ───────────────────────────────
                    # total_travel_time_s  = geplande reistijd (dest_sched - origin_sched)
                    # actual_travel_time_s = werkelijke reistijd inclusief vertragingen
                    # has_composition      = 1 als er een composition_log bestaat voor deze rit
                    (14, "add_trip_travel_times",
                        ["ALTER TABLE trips ADD COLUMN total_travel_time_s INTEGER DEFAULT NULL",
                         "ALTER TABLE trips ADD COLUMN actual_travel_time_s INTEGER DEFAULT NULL",
                         "ALTER TABLE trips ADD COLUMN has_composition INTEGER DEFAULT 0"]),

                    # Herstel historische integriteit. Netwerkalerts hadden een NULL
                    # vehicle_id, waardoor SQLite de UNIQUE-constraint niet toepaste.
                    # Vul tegelijk ontbrekende ritgrenzen uit de eerste/laatste stop aan.
                    (15, "repair_alert_identity_and_trip_boundaries",
                        ["""DELETE FROM service_alerts
                            WHERE id NOT IN (SELECT MIN(id) FROM service_alerts GROUP BY alert_date, COALESCE(vehicle_id,''), header)""",
                         "UPDATE service_alerts SET vehicle_id='' WHERE vehicle_id IS NULL",
                         "CREATE UNIQUE INDEX IF NOT EXISTS idx_alert_identity_v2 ON service_alerts(alert_date, vehicle_id, header)",
                         """UPDATE trips SET origin_id=(SELECT station_id FROM trip_stops WHERE trip_id=trips.trip_id ORDER BY stop_seq ASC LIMIT 1)
                            WHERE origin_id IS NULL OR origin_id=''""",
                         """UPDATE trips SET dest_id=(SELECT station_id FROM trip_stops WHERE trip_id=trips.trip_id ORDER BY stop_seq DESC LIMIT 1)
                            WHERE dest_id IS NULL OR dest_id=''"""]),

                    # ── Migratie 16: naam eerste/laatste halte op trips ──────────────────
                    # Routefilter zonder gecorreleerde subqueries per rit. Alleen de
                    # kolommen; de backfill loopt gebatcht in de poller (zie
                    # repositories/trips/trip_endpoints.py), zodat startup snel blijft.
                    (16, "add_trip_endpoint_names",
                        ["ALTER TABLE trips ADD COLUMN first_stop_name TEXT",
                         "ALTER TABLE trips ADD COLUMN last_stop_name TEXT"]),
                ]

                applied = {r[0] for r in conn.execute(
                    "SELECT version FROM schema_migrations"
                ).fetchall()}

                for ver, name, sqls in MIGRATIONS:
                    if ver in applied:
                        continue
                    try:
                        for sql in sqls:
                            try:
                                conn.execute(sql)
                            except Exception:
                                pass  # kolom bestaat al — geen probleem
                        conn.execute(
                            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?,?,?)",
                            (ver, name, now_bel().isoformat())
                        )
                        conn.commit()
                        log.info(f"Migratie {ver} ({name}) toegepast")
                    except Exception as e:
                        log.warning(f"Migratie {ver} ({name}) fout: {e}")

            log.info(f"TrainDB klaar: {self.db_path} (schema versie {max(v for v,*_ in MIGRATIONS)})") 
