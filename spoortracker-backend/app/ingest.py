"""SpoorTrack traindb — Data ingest."""
import sqlite3, logging, json
from datetime import datetime, timezone, timedelta
from typing import Optional
from .config import now_bel, ts_to_bel, ts_to_bel_hhmm, BEL_TZ
from .schema import _to_int, _extract_number, _detect_type, operational_day
from .repositories.trips.trip_endpoints import refresh_trip_endpoint_names

log = logging.getLogger("spoortrack.traindb")


class IngestDB:
    """Mixin: verwerking van iRail API responses naar SQLite."""
    # Verwacht self._conn() van TrainDB core

    def upsert_stations(self, stations: list[dict]):
        """Cache station-metadata van iRail /stations.

        Belangrijk voor de live map: de parser geeft al genormaliseerde
        velden terug (`station_id`, `standard_name`, `lon`, `lat`). Oudere
        code keek enkel naar de ruwe iRail-velden (`id`, `locationX`,
        `locationY`) en sloeg daardoor in de praktijk geen geldige
        stationcoördinaten op. Gevolg: de liveboard-treinen werden wel
        gepolld, maar konden niet naar kaartmarkers worden vertaald.
        """
        now = datetime.now(timezone.utc).isoformat()

        def _sid(value: str) -> str:
            value = (value or "").strip()
            if not value:
                return ""
            if value.startswith("BE.NMBS."):
                return value
            if "/stations/NMBS/" in value:
                code = value.rstrip("/").split("/")[-1]
                return f"BE.NMBS.{code}"
            return value

        def _uic(value: str) -> str:
            value = (value or "").strip()
            if "/stations/NMBS/" in value:
                return value.rstrip("/").split("/")[-1]
            return value.replace("BE.NMBS.00", "").replace("BE.NMBS.", "")

        with self._conn() as conn:
            for s in stations:
                sid = _sid(s.get("station_id") or s.get("id") or s.get("@id") or s.get("uri") or "")
                if not sid:
                    continue
                raw_uic = s.get("uic") or s.get("UICCode") or _uic(s.get("station_id") or s.get("id") or sid)
                standard_name = (
                    s.get("standard_name")
                    or s.get("standardname")
                    or s.get("name_nl")
                    or s.get("name")
                    or sid
                )
                try:
                    lon = float(s.get("lon") if s.get("lon") is not None else s.get("locationX") or 0)
                    lat = float(s.get("lat") if s.get("lat") is not None else s.get("locationY") or 0)
                except Exception:
                    lon = lat = 0.0

                conn.execute("""
                    INSERT INTO stations (station_id, uic, standard_name, lon, lat, updated_at)
                    VALUES (?,?,?,?,?,?)
                    ON CONFLICT(station_id) DO UPDATE SET
                        standard_name=excluded.standard_name,
                        uic=COALESCE(NULLIF(excluded.uic, ''), uic),
                        lon=CASE WHEN excluded.lon IS NOT NULL AND excluded.lon != 0 THEN excluded.lon ELSE lon END,
                        lat=CASE WHEN excluded.lat IS NOT NULL AND excluded.lat != 0 THEN excluded.lat ELSE lat END,
                        updated_at=excluded.updated_at
                """, (sid, str(raw_uic or ""), standard_name, lon, lat, now))

    def ingest_liveboard(self, departures: list[dict], polled_at: str) -> tuple[int,int]:
        """
        Verwerk liveboard-departures:
        - maak nieuwe trip aan als die nog niet bestaat
        - update de eerste stop (vertraging, platform, left)
        Returns (trips_new, trips_updated)
        """
        trip_date = polled_at[:10]
        new = upd = 0
        with self._conn() as conn:
            for dep in departures:
                vehicle_id = dep.get("vehicle", "")     # "BE.NMBS.IC1832"
                if not vehicle_id.startswith("BE.NMBS."):
                    continue

                vinfo      = dep.get("vehicleinfo", {})
                shortname  = vinfo.get("shortname") or vehicle_id.replace("BE.NMBS.","").replace("."," ")
                number     = vinfo.get("number") or _extract_number(shortname)
                train_type = _detect_type(vehicle_id)

                sinfo      = dep.get("stationinfo", {})
                station_id = sinfo.get("id", "")
                std_name   = sinfo.get("standardname") or dep.get("station", "")
                direction  = dep.get("direction", {})
                if isinstance(direction, dict):
                    direction = direction.get("name", "")
                # Liveboard-vertrekken dragen geen apart direction-veld; het
                # station van de vertrekregel ís de bestemming. Zo krijgt de
                # rit meteen een routelabel, ook vóór de vehicle-poll.
                if not direction:
                    direction = std_name or ""

                dep_ts     = int(dep.get("time") or 0)
                delay_s    = int(dep.get("delay") or 0)
                platform_n = dep.get("platforminfo", {}).get("name") or dep.get("platform","")
                platform_c = dep.get("platforminfo", {}).get("name") or dep.get("platform","")
                is_normal  = dep.get("platforminfo", {}).get("normal","1") == "1"
                left       = int(dep.get("left") or 0)
                canceled   = int(dep.get("canceled") or 0)
                dep_conn   = dep.get("departureConnection","")

                # Start de transactie met één atomische trip-upsert. Een losse
                # SELECT gevolgd door INSERT laat twee liveboard-polls allebei
                # concluderen dat de rit nog niet bestaat, waarna één poll op de
                # UNIQUE(vehicle_id, trip_date)-constraint botst. De geretourneerde
                # poll_count onderscheidt de insert (1) van iedere update (>= 2).
                trip = conn.execute("""
                    INSERT INTO trips
                        (vehicle_id, shortname, train_number, train_type,
                         trip_date, origin_id, direction,
                         first_seen, last_seen, poll_count)
                    VALUES (?,?,?,?,?,?,?,?,?,1)
                    ON CONFLICT(vehicle_id, trip_date) DO UPDATE SET
                        first_seen=CASE
                            WHEN julianday(excluded.first_seen) < julianday(trips.first_seen)
                            THEN excluded.first_seen
                            ELSE trips.first_seen
                        END,
                        last_seen=CASE
                            WHEN julianday(excluded.last_seen) > julianday(trips.last_seen)
                            THEN excluded.last_seen
                            ELSE trips.last_seen
                        END,
                        poll_count=trips.poll_count+1
                    RETURNING trip_id, poll_count
                """, (vehicle_id, shortname, number, train_type,
                      trip_date, None, direction,   # origin_id=NULL: vehicle poll zet correct
                      polled_at, polled_at)).fetchone()
                trip_id = trip["trip_id"]
                if trip["poll_count"] == 1:
                    new += 1
                else:
                    upd += 1

                # Sla hub-station op in stations-cache (nodig voor fallback JOIN)
                if station_id:
                    uic_hub = station_id.replace("BE.NMBS.00","").replace("BE.NMBS.","")
                    conn.execute("""
                        INSERT INTO stations (station_id, uic, standard_name, lon, lat, updated_at)
                        VALUES (?,?,?,?,?,?)
                        ON CONFLICT(station_id) DO UPDATE SET
                            standard_name=COALESCE(excluded.standard_name, standard_name),
                            updated_at=excluded.updated_at
                    """, (station_id, uic_hub, std_name, 0.0, 0.0, polled_at))

                # Stop upsert (eerste stop via liveboard)
                if dep_conn:
                    stop_exists = conn.execute(
                        "SELECT 1 FROM trip_stops WHERE departure_connection=?",
                        (dep_conn,)
                    ).fetchone()
                    if stop_exists:
                        conn.execute("""
                            UPDATE trip_stops SET
                                departure_delay=?, platform_current=?,
                                left_station=?, dep_canceled=?, updated_at=?
                            WHERE departure_connection=?
                        """, (delay_s,
                              dep.get("platforminfo",{}).get("name", platform_c),
                              left, canceled, polled_at, dep_conn))
                    else:
                        conn.execute("""
                            INSERT INTO trip_stops
                                (departure_connection, trip_id, stop_seq,
                                 station_id, standard_name,
                                 sched_arr_ts, sched_dep_ts,
                                 arrival_delay, departure_delay,
                                 platform_normal, platform_current,
                                 left_station, dep_canceled, updated_at)
                            VALUES (?,?,0,?,?,NULL,?,0,?,?,?,?,?,?)
                        """, (dep_conn, trip_id,
                              station_id, std_name,
                              dep_ts, delay_s,
                              platform_n, platform_c,
                              left, canceled, polled_at))
                        refresh_trip_endpoint_names(conn, trip_id)

        return new, upd

    def ingest_vehicle(self, vehicle_id: str, trip_date: str,
                       stops: list[dict], polled_at: str) -> tuple[int,int]:
        """
        Verwerk /vehicle response:
        - update bestaande trip met origin/dest
        - upsert alle stops met sched tijden en delays
        - CORRIGEER stop_seq van eerder via liveboard ingevoerde stops
        - detecteer koppelvertragingen
        Returns (stops_new, stops_updated)
        """
        stops_new = stops_upd = 0
        with self._conn() as conn:
            trip = conn.execute(
                "SELECT trip_id FROM trips WHERE vehicle_id=? AND trip_date=?",
                (vehicle_id, trip_date)
            ).fetchone()
            if not trip:
                return 0, 0
            trip_id = trip["trip_id"]

            if stops:
                first_s = stops[0].get("stationinfo",{})
                last_s  = stops[-1].get("stationinfo",{})

                # Zorg dat origin + dest altijd in de stations-cache zitten,
                # zodat de LEFT JOIN in query_trips altijd slaagt (fix vertrekstation bug).
                for si in (first_s, last_s):
                    sid = si.get("id","")
                    if not sid:
                        continue
                    uic = sid.replace("BE.NMBS.00","").replace("BE.NMBS.","")
                    conn.execute("""
                        INSERT INTO stations (station_id, uic, standard_name, lon, lat, updated_at)
                        VALUES (?,?,?,?,?,?)
                        ON CONFLICT(station_id) DO UPDATE SET
                            standard_name=COALESCE(excluded.standard_name, standard_name),
                            updated_at=excluded.updated_at
                    """, (sid, uic,
                           si.get("standardname") or si.get("name",""),
                           float(si.get("locationX") or 0),
                           float(si.get("locationY") or 0),
                           polled_at))

                conn.execute("""
                    UPDATE trips SET
                        origin_id=?, dest_id=?,
                        last_seen=?, poll_count=poll_count+1
                    WHERE trip_id=?
                """, (first_s.get("id"), last_s.get("id"), polled_at, trip_id))

            # Bouw twee lookup-maps:
            # 1. departureConnection → echte seq (werkt voor alle stops mét dep_conn)
            # 2. station_id → echte seq (fallback voor laatste stops ZONDER dep_conn)
            dc_to_seq: dict[str, int] = {}
            sid_to_seq: dict[str, int] = {}
            for seq, stop in enumerate(stops):
                dc = stop.get("departureConnection","")
                if dc:
                    dc_to_seq[dc] = seq
                sid = stop.get("stationinfo",{}).get("id","")
                if sid:
                    sid_to_seq[sid] = seq  # laatste entry wint als station meerdere keren voorkomt

            # CORRIGEER stop_seq van bestaande stops die via liveboard zijn ingevoerd
            # met verkeerde stop_seq=0 (de hub-stop moet zijn echte positie krijgen)
            existing_stops = conn.execute("""
                SELECT ts.departure_connection, ts.stop_seq, ts.station_id
                FROM trip_stops ts WHERE ts.trip_id=?
            """, (trip_id,)).fetchall()
            for es in existing_stops:
                dc = es["departure_connection"]
                # Probeer eerst op dep_conn, daarna op station_id (voor eindstations zonder dep_conn)
                correct_seq = dc_to_seq.get(dc)
                if correct_seq is None:
                    correct_seq = sid_to_seq.get(es["station_id"])
                if correct_seq is not None and correct_seq != es["stop_seq"]:
                    conn.execute(
                        "UPDATE trip_stops SET stop_seq=? WHERE departure_connection=?",
                        (correct_seq, dc)
                    )
                    log.debug(f"Corrected stop_seq {es['stop_seq']}→{correct_seq} for {dc}")

            prev_dep_delay_s = 0
            for seq, stop in enumerate(stops):
                sinfo   = stop.get("stationinfo", {})
                sid     = sinfo.get("id", "")
                sname   = sinfo.get("standardname") or stop.get("station","")
                dep_conn = stop.get("departureConnection","")

                sched_arr = _to_int(stop.get("scheduledArrivalTime"))
                sched_dep = _to_int(stop.get("scheduledDepartureTime"))
                arr_delay = _to_int(stop.get("arrivalDelay"))    # seconden
                dep_delay = _to_int(stop.get("departureDelay"))  # seconden

                # delay_change_s: hoeveel vertraging opgelopen (+) of ingehaald (-) op DEZE halte
                # = departure_delay - arrival_delay
                # Positief: trein vertrekt later dan hij aankwam (wachten, koppeling, vrij spoor)
                # Negatief: trein haalt tijd in tijdens verblijf (bijv. eerder vertrek dan aankomst)
                delay_change_s = dep_delay - arr_delay if (arr_delay is not None and dep_delay is not None) else 0

                # dwell_time_s: werkelijke verblijftijd op station
                # = (sched_dep + dep_delay) - (sched_arr + arr_delay)
                sched_arr_v = _to_int(stop.get("scheduledArrivalTime"))
                sched_dep_v = _to_int(stop.get("scheduledDepartureTime"))
                if sched_arr_v and sched_dep_v and arr_delay is not None and dep_delay is not None:
                    dwell_time_s = (sched_dep_v + dep_delay) - (sched_arr_v + arr_delay)
                    dwell_time_s = dwell_time_s if dwell_time_s >= 0 else None
                else:
                    dwell_time_s = None
                pi        = stop.get("platforminfo", {})
                plat_norm = pi.get("normal") or stop.get("platform","")
                plat_curr = pi.get("name")   or stop.get("platform","")
                left      = int(stop.get("left") or 0)
                arr_can   = int(stop.get("arrivalCanceled")   or 0)
                dep_can   = int(stop.get("departureCanceled") or 0)
                is_extra  = int(stop.get("isExtraStop") or 0)

                # Koppeldetectie: sprong in arrivalDelay t.o.v. vorige departureDelay
                if seq > 0 and arr_delay - prev_dep_delay_s >= 180:  # ≥3 min sprong
                    gained = arr_delay - prev_dep_delay_s
                    conn.execute("""
                        INSERT INTO coupling_detections
                            (trip_date, outgoing_vehicle, coupling_station,
                             coupling_name, delay_before_s, delay_after_s,
                             gained_delay_s, detected_at)
                        VALUES (?,?,?,?,?,?,?,?)
                        ON CONFLICT(trip_date, outgoing_vehicle, coupling_station)
                        DO UPDATE SET
                            delay_after_s=excluded.delay_after_s,
                            gained_delay_s=excluded.gained_delay_s,
                            detected_at=excluded.detected_at
                    """, (trip_date, vehicle_id, sid, sname,
                          prev_dep_delay_s, arr_delay, gained, polled_at))

                prev_dep_delay_s = dep_delay

                if not dep_conn:
                    # Genereer een URI als iRail die niet meegeeft (laatste stop)
                    uic = sid.replace("BE.NMBS.00","").replace("BE.NMBS.","")
                    short = vehicle_id.replace("BE.NMBS.","")
                    dep_conn = f"http://irail.be/connections/{uic}/{trip_date.replace('-','')}/{short}"
                    if seq > 0:
                        dep_conn += f"_arr{seq}"  # onderscheid per stop

                existing = conn.execute(
                    "SELECT 1 FROM trip_stops WHERE departure_connection=?",
                    (dep_conn,)
                ).fetchone()

                if existing:
                    conn.execute("""
                        UPDATE trip_stops SET
                            stop_seq=?,
                            station_id=COALESCE(NULLIF(?, ''), station_id),
                            standard_name=COALESCE(NULLIF(?, ''), standard_name),
                            sched_arr_ts=COALESCE(?, sched_arr_ts),
                            sched_dep_ts=COALESCE(?, sched_dep_ts),
                            arrival_delay=?, departure_delay=?,
                            platform_normal=COALESCE(NULLIF(?, ''), platform_normal),
                            platform_current=COALESCE(NULLIF(?, ''), platform_current),
                            left_station=?,
                            arr_canceled=?, dep_canceled=?,
                            is_extra_stop=?,
                            delay_change_s=?,
                            dwell_time_s=COALESCE(?, dwell_time_s),
                            updated_at=?
                        WHERE departure_connection=?
                    """, (seq, sid, sname, sched_arr, sched_dep,
                          arr_delay, dep_delay, plat_norm, plat_curr, left,
                          arr_can, dep_can, is_extra, delay_change_s,
                          dwell_time_s, polled_at, dep_conn))
                    stops_upd += 1
                else:
                    conn.execute("""
                        INSERT INTO trip_stops
                            (departure_connection, trip_id, stop_seq,
                             station_id, standard_name,
                             sched_arr_ts, sched_dep_ts,
                             arrival_delay, departure_delay,
                             platform_normal, platform_current,
                             left_station, arr_canceled, dep_canceled,
                             is_extra_stop, updated_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """, (dep_conn, trip_id, seq,
                          sid, sname, sched_arr, sched_dep,
                          arr_delay, dep_delay,
                          plat_norm, plat_curr,
                          left, arr_can, dep_can, is_extra, polled_at))
                    stops_new += 1

            # Haltes en stop_seq zijn net gecorrigeerd: routefilter-namen bijwerken.
            refresh_trip_endpoint_names(conn, trip_id)

        return stops_new, stops_upd

    def ingest_occupancy(self, departures: list[dict], trip_date: str, polled_at: str):
        """Sla bezettingsgraden op uit liveboard-data."""
        with self._conn() as conn:
            for dep in departures:
                occ_raw = dep.get("occupancy") or ""
                # iRail stuurt soms {"name":"low","icon":"..."} i.p.v. een string
                if isinstance(occ_raw, dict):
                    occ_raw = occ_raw.get("name", "")
                occ = str(occ_raw).lower()
                if occ not in ("low", "medium", "high"):
                    continue
                vid  = dep.get("vehicle", "")
                sid  = dep.get("stationinfo", {}).get("id", "")
                sn   = dep.get("stationinfo", {}).get("standardname", dep.get("station",""))
                if not vid or not sid:
                    continue
                conn.execute("""
                    INSERT INTO occupancy_log
                        (trip_date, vehicle_id, station_id, station_name, occupancy, recorded_at)
                    VALUES (?,?,?,?,?,?)
                    ON CONFLICT(trip_date, vehicle_id, station_id)
                    DO UPDATE SET occupancy=excluded.occupancy, recorded_at=excluded.recorded_at
                """, (trip_date, vid, sid, sn, occ, polled_at))

    def ingest_platform_changes(self, departures: list[dict], trip_date: str, polled_at: str):
        """Detecteer en bewaar spoorwijzigingen."""
        with self._conn() as conn:
            for dep in departures:
                pi = dep.get("platforminfo", {})
                norm  = pi.get("normal", "")
                curr  = pi.get("name", "") or pi.get("current", "")
                if not norm or not curr or norm == curr:
                    continue
                vid  = dep.get("vehicle", "")
                sid  = dep.get("stationinfo", {}).get("id", "")
                sn   = dep.get("stationinfo", {}).get("standardname", dep.get("station",""))
                if not vid or not sid:
                    continue
                conn.execute("""
                    INSERT INTO platform_changes
                        (trip_date, vehicle_id, station_id, station_name,
                         platform_sched, platform_actual, recorded_at)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(trip_date, vehicle_id, station_id)
                    DO UPDATE SET platform_actual=excluded.platform_actual,
                                  recorded_at=excluded.recorded_at
                """, (trip_date, vid, sid, sn, norm, curr, polled_at))

    def ingest_alerts(self, disturbances: list[dict], alert_date: str, polled_at: str):
        """Bewaar storingen uit /disturbances."""
        with self._conn() as conn:
            for d in disturbances:
                header = d.get("title") or d.get("header", "")
                body   = d.get("description") or d.get("body", "")
                atype  = d.get("type", "disturbance")
                if not header:
                    continue
                conn.execute("""
                    INSERT INTO service_alerts
                        (alert_date, vehicle_id, station_id, header, body,
                         alert_type, starts_at, ends_at, first_seen, last_seen)
                    VALUES (?,'',NULL,?,?,?,?,?,?,?)
                    ON CONFLICT(alert_date, vehicle_id, header)
                    DO UPDATE SET last_seen=excluded.last_seen, body=excluded.body
                """, (alert_date, header, body, atype,
                      d.get("starts_at"), d.get("ends_at"), polled_at, polled_at))

    def log_poll(self, polled_at: str, source: str, trips_new=0, trips_upd=0,
                 stops_new=0, stops_upd=0, duration_ms=0, error=None):
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO poll_log
                    (polled_at, source, trips_new, trips_upd,
                     stops_new, stops_upd, duration_ms, error)
                VALUES (?,?,?,?,?,?,?,?)
            """, (polled_at, source, trips_new, trips_upd,
                  stops_new, stops_upd, duration_ms, error))

    def ingest_composition(self, vehicle_id: str, trip_date: str,
                            composition: dict, polled_at: str) -> bool:
        """
        Bewaar wagonssamenstelling historisch in composition_log.
        Overschrijft bestaande entry voor zelfde vehicle+datum (laatste stand wint).
        Retourneert True als er iets opgeslagen is.
        """
        if not composition or not composition.get("units"):
            return False
        import json as _json
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO composition_log
                    (vehicle_id, trip_date, unit_count,
                     total_seats_1, total_seats_2, total_standing, total_capacity,
                     has_bike, has_toilet, has_ac, has_bar, has_prm, has_quiet_zone,
                     traction_type, material_summary, payload_json, polled_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(vehicle_id, trip_date) DO UPDATE SET
                    unit_count=excluded.unit_count,
                    total_seats_1=excluded.total_seats_1,
                    total_seats_2=excluded.total_seats_2,
                    total_standing=excluded.total_standing,
                    total_capacity=excluded.total_capacity,
                    has_bike=excluded.has_bike,
                    has_toilet=excluded.has_toilet,
                    has_ac=excluded.has_ac,
                    has_bar=excluded.has_bar,
                    has_prm=excluded.has_prm,
                    has_quiet_zone=excluded.has_quiet_zone,
                    traction_type=excluded.traction_type,
                    material_summary=excluded.material_summary,
                    payload_json=excluded.payload_json,
                    polled_at=excluded.polled_at
            """, (
                vehicle_id, trip_date,
                composition.get("unit_count", 0),
                composition.get("total_seats_1", 0),
                composition.get("total_seats_2", 0),
                composition.get("total_standing", 0),
                composition.get("total_capacity", 0),
                int(composition.get("has_bike", False)),
                int(composition.get("has_toilet", False)),
                int(composition.get("has_ac", False)),
                int(composition.get("has_bar", False)),
                int(composition.get("has_prm", False)),
                int(composition.get("has_quiet_zone", False)),
                ",".join(composition.get("traction_types", [])) or None,
                composition.get("material_summary"),
                _json.dumps(composition.get("units", []), ensure_ascii=False),
                polled_at,
            ))
            # Markeer de trips-rij dat er een samenstelling beschikbaar is
            conn.execute("""
                UPDATE trips SET has_composition = 1
                WHERE vehicle_id = ? AND trip_date = ?
            """, (vehicle_id, trip_date))
        return True

    def ingest_vehicle_alerts(self, vehicle_id: str, trip_date: str,
                               alerts: list[dict], polled_at: str) -> int:
        """
        Bewaar alerts die meekomen in /vehicle responses historisch.
        Aanvullend op service_alerts (die van /disturbances komen).
        Retourneert aantal opgeslagen alerts.
        """
        if not alerts:
            return 0
        saved = 0
        with self._conn() as conn:
            for a in alerts:
                header = a.get("header", "").strip()
                if not header:
                    continue
                conn.execute("""
                    INSERT INTO vehicle_alerts_log
                        (vehicle_id, trip_date, header, body, first_seen, last_seen)
                    VALUES (?,?,?,?,?,?)
                    ON CONFLICT(vehicle_id, trip_date, header) DO UPDATE SET
                        body=excluded.body,
                        last_seen=excluded.last_seen
                """, (vehicle_id, trip_date, header,
                      a.get("body", ""), polled_at, polled_at))
                saved += 1
        return saved

    def ingest_travel_times(self, vehicle_id: str, trip_date: str,
                             stops: list[dict], polled_at: str):
        """
        Bereken en bewaar geplande + werkelijke reistijd op de trips-rij.
        Wordt aangeroepen vanuit ingest_vehicle nadat stops verwerkt zijn.
        """
        if not stops or len(stops) < 2:
            return
        first = stops[0]
        last  = stops[-1]
        sched_dep  = _to_int(first.get("scheduledDepartureTime") or first.get("scheduledArrivalTime"))
        sched_arr  = _to_int(last.get("scheduledArrivalTime")    or last.get("scheduledDepartureTime"))
        dep_delay  = _to_int(first.get("departureDelay")) or 0
        arr_delay  = _to_int(last.get("arrivalDelay"))    or 0
        if not sched_dep or not sched_arr or sched_arr <= sched_dep:
            return
        planned_s = sched_arr - sched_dep
        actual_s  = planned_s + arr_delay - dep_delay
        with self._conn() as conn:
            conn.execute("""
                UPDATE trips SET
                    total_travel_time_s  = ?,
                    actual_travel_time_s = ?
                WHERE vehicle_id = ? AND trip_date = ?
            """, (planned_s, actual_s, vehicle_id, trip_date))
