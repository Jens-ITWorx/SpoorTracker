"""
iRail Poller
============
Drie polling-niveaus:

  Snel  (elke 60s):  /liveboard van hub-stations
                     → trips aanmaken + eerste stop bijwerken
                     → bezettingsgraad + spoorwijzigingen loggen

  Diep  (elke 10min): /vehicle voor trips van vandaag
                      → alle stops + nauwkeurige vertragingen + koppeldetectie

  Nacht (elke dag rond 03:00):
                     → compute_daily_stats voor gisteren
                     → compute_route_stats voor vorige maand (1e van de maand)

Rate-limit iRail: max 3 req/s, 5 burst.
Wij sturen de hubs sequentieel in kleine batches zodat we nooit over de limiet gaan.
"""
import asyncio, logging, time, json, hashlib
from datetime import datetime, timezone, timedelta, date as _date
from .config import now_bel, ts_to_bel, ts_to_bel_hhmm, operational_day, board_day
from .realtime_runtime.observability import classify_upstream_error

# Poll observability — bijgehouden door de poller, gelezen door /api/health/metrics
_last_poll_ts:     float | None = None
_last_poll_errors: int          = 0
_last_poll_error_kind: str      = "none"
_last_poll_error: str | None    = None

log   = logging.getLogger("spoortrack.poller")
_task = None

_last_liveboard_hash: str | None = None
_last_vehicle_hashes: dict[str, str] = {}
_last_disturbances_hash: str | None = None

# Liveboard-hubs voor de historiek-ingest. Elke rit die één van deze borden
# passeert komt (met volledige stoplijst via /vehicle) in TrainDB. De tweede
# groep dekt regio's waarvan lokale lijnen geen klassieke hub raken:
# Charleroi (L Couvin/Erquelinnes), Tournai (L Moeskroen), Verviers (L Spa),
# Libramont (provincie Luxemburg), Ottignies (L Waver), Turnhout, Genk en de
# kusttermini via Oostende.
HUBS = [
    "Brussel-Centraal", "Brussel-Noord",    "Brussel-Zuid",
    "Antwerpen-Centraal", "Gent-Sint-Pieters", "Leuven",
    "Luik-Guillemins", "Brugge",            "Namen",
    "Hasselt",           "Kortrijk",         "Mechelen",
    "Aalst",             "Gent-Dampoort",    "Mons",
    "Charleroi-Central", "Tournai",          "Verviers-Central",
    "Libramont",         "Ottignies",        "Turnhout",
    "Genk",              "Oostende",
]


async def _fetch_with_limit(fetch_fn, items, concurrency=3):
    """Roep fetch_fn aan voor elk item, maar max `concurrency` tegelijk."""
    results = []
    for i in range(0, len(items), concurrency):
        batch   = items[i:i+concurrency]
        batch_r = await asyncio.gather(*[fetch_fn(x) for x in batch],
                                       return_exceptions=True)
        results.extend(batch_r)
        if i + concurrency < len(items):
            await asyncio.sleep(0.4)   # ~2.5 batches/s → ruim onder limiet
    return results


def get_poll_observability(now_ts: float | None = None) -> dict:
    """Return lightweight poller/upstream status for health endpoints.

    This intentionally does not call iRail. It only reports the state of the
    local poller so the frontend can distinguish "backend offline" from
    "external train data is delayed/unavailable".
    """
    current = now_ts if now_ts is not None else time.time()
    lag_s = round(current - _last_poll_ts, 1) if _last_poll_ts else None
    if _last_poll_errors:
        status = "degraded"
    elif lag_s is None:
        status = "unknown"
    elif lag_s > 900:
        status = "stale"
    elif lag_s > 300:
        status = "warning"
    else:
        status = "ok"
    return {
        "status": status,
        "last_poll_ts": _last_poll_ts,
        "lag_s": lag_s,
        "last_poll_errors": _last_poll_errors,
        "last_error_kind": _last_poll_error_kind,
        "last_error": _last_poll_error,
        "error_taxonomy": {
            "kind": _last_poll_error_kind,
            "retryable": _last_poll_error_kind in {"dns_error", "timeout", "rate_limited", "http_server_error", "network_error", "unknown_error"},
        },
    }


def _record_poll_success() -> None:
    global _last_poll_ts, _last_poll_error_kind, _last_poll_error
    _last_poll_ts = time.time()
    _last_poll_error_kind = "none"
    _last_poll_error = None


def _record_poll_error(exc: Exception) -> None:
    global _last_poll_errors, _last_poll_error_kind, _last_poll_error
    _last_poll_errors += 1
    _last_poll_error = str(exc)
    _last_poll_error_kind = classify_upstream_error(exc)


def _stable_hash(value) -> str:
    try:
        payload = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        payload = repr(value)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()




async def poll_liveboard(fetch_liveboard, traindb) -> int:
    global _last_liveboard_hash
    t0        = time.monotonic()
    polled_at = datetime.now(timezone.utc).isoformat()
    trip_date = now_bel().strftime("%Y-%m-%d")

    station_results = await _fetch_with_limit(fetch_liveboard, HUBS, concurrency=3)

    # Dedupliceer op departureConnection URI (officiële iRail unieke sleutel)
    seen, all_deps = set(), []
    for result in station_results:
        if isinstance(result, Exception):
            continue
        for dep in result:
            key = dep.get("departureConnection") or dep.get("vehicle","") + dep.get("time","")
            if key and key not in seen:
                seen.add(key)
                all_deps.append(dep)

    ms = int((time.monotonic() - t0) * 1000)

    if all_deps:
        current_hash = _stable_hash(all_deps)
        if current_hash == _last_liveboard_hash:
            await asyncio.to_thread(
                traindb.log_poll,
                polled_at,
                "liveboard",
                trips_new=0,
                trips_upd=0,
                duration_ms=ms,
            )
            log.debug(f"Liveboard ongewijzigd, ingest overgeslagen ({len(all_deps)} deps, {ms}ms)")
            return len(all_deps)

        def persist_liveboard():
            new_count, updated_count = traindb.ingest_liveboard(all_deps, polled_at)
            # Verrijkingsdata: bezetting en spoorwijzigingen uit liveboard
            traindb.ingest_occupancy(all_deps, trip_date, polled_at)
            traindb.ingest_platform_changes(all_deps, trip_date, polled_at)
            traindb.log_poll(
                polled_at,
                "liveboard",
                trips_new=new_count,
                trips_upd=updated_count,
                duration_ms=ms,
            )
            return new_count, updated_count

        new_t, upd_t = await asyncio.to_thread(persist_liveboard)
        _last_liveboard_hash = current_hash
        log.info(f"Liveboard: {new_t} nieuwe, {upd_t} bijgewerkt, {len(all_deps)} deps ({ms}ms)")
    else:
        log.warning("Liveboard: geen departures ontvangen van alle hubs!")
        await asyncio.to_thread(
            traindb.log_poll,
            polled_at,
            "liveboard",
            error="Geen departures ontvangen",
        )

    return len(all_deps)



async def poll_vehicles(fetch_vehicle, traindb) -> int:
    global _last_vehicle_hashes
    today     = now_bel().strftime("%Y-%m-%d")
    polled_at = datetime.now(timezone.utc).isoformat()
    now_ts    = int(now_bel().timestamp())

    # Prioriteer actief rijdende treinen (vertrektijd binnen ±3 uur)
    # SQLite-werk in een worker thread: synchroon op de event loop blokkeerde
    # het elke API-request tijdens de poll.
    all_trips = await asyncio.to_thread(traindb.query_trips, from_date=today, to_date=today, limit=300)
    if not all_trips:
        return 0

    prio_a, prio_b = [], []
    for t in all_trips:
        dep_ts = t.get("first_dep_ts") or 0
        # First enrich trains that are active now or still have weak route data.
        # Without /vehicle enrichment the map can only anchor trains to hub
        # liveboard stations; with it we can interpolate between route stops.
        weak_route = int(t.get("stop_count") or 0) < 2 or not t.get("dest_id")
        if weak_route or (dep_ts and abs(now_ts - int(dep_ts)) < 10800):
            prio_a.append(t)
        else:
            prio_b.append(t)

    # More route enrichment per cycle. This is still bounded/concurrent, but
    # prevents international and less common services from never getting full
    # stop data, which in turn made them disappear or stick to stations.
    trips = (prio_a + prio_b)[:120]
    log.debug(f"Vehicle poll: {len(prio_a)} actief/zwak-route + {len(prio_b)} rest → {len(trips)} gepolld")

    vehicle_ids = [t["vehicle_id"] for t in trips]
    t0 = time.monotonic()
    results = await _fetch_with_limit(
        lambda vid: fetch_vehicle(vid, today),
        vehicle_ids, concurrency=5
    )

    def persist_vehicles():
        stops_new = stops_upd = saved = skipped = 0
        for trip, vdata in zip(trips, results):
            if isinstance(vdata, Exception) or not vdata or not vdata.get("stops"):
                continue

            vehicle_hash = _stable_hash(vdata.get("stops"))
            if _last_vehicle_hashes.get(trip["vehicle_id"]) == vehicle_hash:
                skipped += 1
                continue

            sn, su = traindb.ingest_vehicle(
                vehicle_id=trip["vehicle_id"],
                trip_date=today,
                stops=vdata["stops"],
                polled_at=polled_at,
            )
            # Sla vehicle-alerts op (aanvullend op service_alerts van /disturbances)
            if vdata.get("alerts"):
                traindb.ingest_vehicle_alerts(
                    trip["vehicle_id"], today, vdata["alerts"], polled_at
                )
            _last_vehicle_hashes[trip["vehicle_id"]] = vehicle_hash
            stops_new += sn
            stops_upd += su
            saved     += 1

        ms = int((time.monotonic() - t0) * 1000)
        traindb.log_poll(polled_at, "vehicle",
                         stops_new=stops_new, stops_upd=stops_upd, duration_ms=ms)
        return stops_new, stops_upd, saved, skipped, ms

    stops_new, stops_upd, saved, skipped, ms = await asyncio.to_thread(persist_vehicles)
    log.debug(f"Vehicle: {saved}/{len(trips)} trips, {skipped} ongewijzigd overgeslagen, "
              f"{stops_new} nieuwe stops, {stops_upd} bijgewerkt ({ms}ms)")
    return saved


_last_disturbances: list = []
_last_disturbance_poll: float = 0.0



async def poll_disturbances(fetch_disturbances_fn, traindb=None) -> list:
    global _last_disturbances, _last_disturbance_poll, _last_disturbances_hash
    t0 = time.monotonic()
    polled_at = datetime.now(timezone.utc).isoformat()
    try:
        items = await fetch_disturbances_fn()
        items_hash = _stable_hash(items)
        _last_disturbances = items
        _last_disturbance_poll = time.time()
        if traindb and items and items_hash != _last_disturbances_hash:
            today = now_bel().strftime("%Y-%m-%d")
            await asyncio.to_thread(traindb.ingest_alerts, items, today, polled_at)
            _last_disturbances_hash = items_hash
        ms = int((time.monotonic() - t0) * 1000)
        if traindb:
            await asyncio.to_thread(
                traindb.log_poll,
                polled_at,
                "disturbances",
                trips_new=len(items) if isinstance(items, list) else 0,
                duration_ms=ms,
            )
        log.debug(f"Disturbances: {len(items)} actieve storingen")
        return items
    except Exception as e:
        ms = int((time.monotonic() - t0) * 1000)
        if traindb:
            await asyncio.to_thread(
                traindb.log_poll,
                polled_at,
                "disturbances",
                error=str(e),
                duration_ms=ms,
            )
        log.error(f"Disturbances poll fout: {e}")
        return _last_disturbances


def get_disturbance_snapshot() -> tuple[list, float]:
    return _last_disturbances, _last_disturbance_poll


def get_cached_disturbances() -> list:
    return _last_disturbances


async def poll_stations(fetch_stations_fn, traindb):
    """Eenmalig bij startup: vul de stations-cache."""
    try:
        stations = await fetch_stations_fn()
        if stations:
            await asyncio.to_thread(traindb.upsert_stations, stations)
            log.info(f"Stations-cache: {len(stations)} stations opgeslagen")
    except Exception as e:
        log.error(f"Stations-cache fout: {e}")


def _run_nightly_stats_sync(traindb):
    """Voer het blokkerende nachtelijke SQLite-onderhoud uit."""
    import time as _time
    from .config import POLL_LOG_RETENTION_DAYS, DB_VACUUM_INTERVAL_DAYS

    yesterday = (_date.today() - timedelta(days=1)).isoformat()
    today = _date.today()

    # ── Dagelijkse stats ─────────────────────────────────────────
    try:
        n = traindb.compute_daily_stats(yesterday)
        log.info(f"Nacht: daily_stats berekend voor {yesterday} ({n} trips)")
    except Exception as e:
        log.error(f"daily_stats fout: {e}")

    # ── Herstel NULL origin_id ───────────────────────────────────
    try:
        fixed = traindb.repair_origin_ids()
        if fixed:
            log.info(f"Nacht: {fixed} trips origin_id hersteld")
    except Exception as e:
        log.warning(f"repair_origin_ids fout: {e}")

    # ── Maandelijkse route stats ─────────────────────────────────
    if today.day == 1:
        prev_month = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        try:
            n = traindb.compute_route_stats(prev_month)
            log.info(f"Nacht: route_stats berekend voor {prev_month} ({n} ritten)")
        except Exception as e:
            log.error(f"route_stats fout: {e}")

    current_month = today.strftime("%Y-%m")
    try:
        traindb.compute_route_stats(current_month)
    except Exception as e:
        log.debug(f"route_stats current month: {e}")

    # ── DB integrity check ───────────────────────────────────────
    try:
        with traindb._conn() as conn:
            result = conn.execute("PRAGMA integrity_check").fetchone()
            if result and result[0] == "ok":
                log.info("Nacht: DB integrity check OK")
            else:
                log.error(f"Nacht: DB integrity check MISLUKT: {result}")
    except Exception as e:
        log.error(f"DB integrity check fout: {e}")

    # ── WAL checkpoint ───────────────────────────────────────────
    try:
        with traindb._conn() as conn:
            row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            # row = (busy, log, checkpointed)
            log.info(f"Nacht: WAL checkpoint — log={row[1] if row else '?'}, checkpointed={row[2] if row else '?'}")
    except Exception as e:
        log.warning(f"WAL checkpoint fout: {e}")

    # VACUUM/ANALYZE draait niet hier maar in jobs/db_maintenance.py
    # (traindb.maintenance(), wekelijks gethrottled via kv_store), zodat de
    # database niet twee keer per week volledig herschreven wordt.

    # ── poll_log cleanup ─────────────────────────────────────────
    try:
        cutoff_ts = int(_time.time()) - POLL_LOG_RETENTION_DAYS * 86400
        cutoff_ts_iso = datetime.fromtimestamp(cutoff_ts, tz=timezone.utc).isoformat()
        with traindb._conn() as conn:
            deleted = conn.execute(
                """DELETE FROM poll_log
                   WHERE (instr(CAST(polled_at AS TEXT), '-') = 0 AND CAST(polled_at AS REAL) < ?)
                      OR (instr(CAST(polled_at AS TEXT), '-') > 0 AND datetime(polled_at) < datetime(?))""",
                (cutoff_ts, cutoff_ts_iso),
            ).rowcount
            conn.commit()
        if deleted:
            log.info(f"Nacht: {deleted} oude poll_log entries verwijderd (>{POLL_LOG_RETENTION_DAYS}d)")
    except Exception as e:
        log.warning(f"poll_log cleanup fout: {e}")

    # daily_stats blijft staan: aggregaten vallen buiten de retentie (zie config.py).

    # ── DB-grootte loggen ────────────────────────────────────────
    try:
        import os
        db_path = traindb.db_path
        size_mb = os.path.getsize(db_path) / 1024 / 1024
        wal_path = db_path + "-wal"
        wal_mb = os.path.getsize(wal_path) / 1024 / 1024 if os.path.exists(wal_path) else 0
        log.info(f"Nacht: DB grootte — main={size_mb:.1f}MB, WAL={wal_mb:.1f}MB")
    except Exception as e:
        log.debug(f"DB grootte check fout: {e}")


async def run_nightly_stats(traindb):
    """Bereken statistieken zonder de API-eventloop te blokkeren.

    Op tragere NAS-opslag kan ``PRAGMA integrity_check`` minuten duren. Alle
    bewerkingen in deze onderhoudsrun zijn synchroon, dus voer het geheel in
    een worker-thread uit zodat healthchecks en de webinterface bereikbaar
    blijven.
    """
    await asyncio.to_thread(_run_nightly_stats_sync, traindb)


async def poll_compositions(fetch_composition_fn, traindb) -> int:
    """
    Poll wagonsamenstellingen voor actieve trips van vandaag die nog geen
    composition hebben. Beperkt tot 20 per cyclus om de iRail rate-limit
    te respecteren. Loopt elke ~30min (wordt getriggerd door de poller).
    """
    today     = now_bel().strftime("%Y-%m-%d")
    t0        = time.monotonic()
    polled_at = datetime.now(timezone.utc).isoformat()

    try:
        with traindb._conn() as conn:
            rows = conn.execute("""
                SELECT vehicle_id FROM trips
                WHERE trip_date = ?
                  AND COALESCE(has_composition, 0) = 0
                  AND vehicle_id IS NOT NULL
                ORDER BY last_seen DESC
                LIMIT 20
            """, (today,)).fetchall()
    except Exception as e:
        log.warning(f"composition poll query fout: {e}")
        ms = int((time.monotonic() - t0) * 1000)
        if traindb:
            traindb.log_poll(
                polled_at,
                "composition",
                trips_new=0,
                duration_ms=ms,
                error=str(e),
            )
        return 0

    if not rows:
        if traindb:
            ms = int((time.monotonic() - t0) * 1000)
            traindb.log_poll(
                polled_at,
                "composition",
                trips_new=0,
                duration_ms=ms,
            )
        return 0

    saved = errors = 0
    for row in rows:
        vid = row["vehicle_id"] if hasattr(row, "keys") else row[0]
        try:
            comp = await fetch_composition_fn(vid, today)
            if comp and comp.get("units"):
                traindb.ingest_composition(vid, today, comp, polled_at)
                saved += 1
            await asyncio.sleep(0.4)
        except Exception as e:
            errors += 1
            log.debug(f"composition poll {vid}: {e}")

    if saved:
        log.info(f"Composition poll: {saved}/{len(rows)} samenstellingen opgeslagen")
    ms = int((time.monotonic() - t0) * 1000)
    if traindb:
        traindb.log_poll(
            polled_at,
            "composition",
            trips_new=saved,
            duration_ms=ms,
            error=f"{errors} fouten" if errors else None,
        )
    return saved

_ENDPOINT_BACKFILL_BATCH = 2000
_ENDPOINT_BACKFILL_PAUSE_S = 0.05


async def _backfill_trip_endpoint_names(traindb, *, batch_size: int = _ENDPOINT_BACKFILL_BATCH,
                                        pause_s: float = _ENDPOINT_BACKFILL_PAUSE_S) -> int:
    """Vul trips.first_stop_name/last_stop_name voor bestaande ritten.

    Idempotent: ritten die al gevuld zijn worden overgeslagen, dus een herstart
    begint gewoon opnieuw vooraan zonder dubbel werk.
    """
    after = 0
    batches = 0
    started = time.monotonic()
    try:
        while True:
            upper = await asyncio.to_thread(traindb.backfill_trip_endpoint_names, after, batch_size)
            if upper is None:
                break
            after = upper
            batches += 1
            await asyncio.sleep(pause_s)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning("Backfill routefilter-namen gestopt na trip_id %s: %s", after, exc)
        return batches
    if batches:
        log.info("Backfill routefilter-namen klaar: %s batches in %.1f s", batches, time.monotonic() - started)
    return batches


async def run_poller(fetch_liveboard, fetch_vehicle, fetch_vehicle_raw, fetch_disturbances_fn,
                     fetch_stations_fn, fetch_composition_fn, traindb, interval: int = 60):
    # Geef de ASGI-lifespan eerst de kans om te yielden en Uvicorn/nginx hun
    # health-endpoints te openen voordat de eerste NAS-I/O start.
    await asyncio.sleep(0.25)
    log.info(f"Poller gestart — liveboard elke {interval}s, vehicle elke ~10min, storingen elke 5min")

    # Stations éénmalig bij startup
    await poll_stations(fetch_stations_fn, traindb)

    # Herstel bestaande trips met NULL origin_id (vertrekstation-bug)
    try:
        fixed = await asyncio.to_thread(traindb.repair_origin_ids)
        if fixed:
            log.info(f"Startup: {fixed} trips origin_id hersteld")
    except Exception as e:
        log.warning(f"Startup repair_origin_ids: {e}")

    # Routefilter-namen voor historische ritten: korte batches op de achtergrond,
    # zodat de poll-loop meteen start en schrijvers elkaar niet lang blokkeren.
    backfill_task = asyncio.create_task(_backfill_trip_endpoint_names(traindb))  # noqa: F841

    vehicle_counter     = 0
    disturbance_counter = 0
    composition_counter = 0
    nightly_done_date   = None   # track welke datum al nachteljiks berekend is


    while True:
        try:
            await poll_liveboard(fetch_liveboard, traindb)
            vehicle_counter     += 1
            disturbance_counter += 1
            composition_counter += 1

            if vehicle_counter >= 10:          # elke ~10 min
                await poll_vehicles(fetch_vehicle_raw, traindb)
                vehicle_counter = 0

            if disturbance_counter >= 5:       # elke ~5 min
                await poll_disturbances(fetch_disturbances_fn, traindb)
                disturbance_counter = 0

            if composition_counter >= 30:      # elke ~30 min
                try:
                    await poll_compositions(fetch_composition_fn, traindb)
                except Exception as _ce:
                    log.debug(f"composition poll fout: {_ce}")
                composition_counter = 0

            # Nachtelijke berekening rond 03:00
            now = now_bel()
            today_str = now.strftime("%Y-%m-%d")
            if now.hour == 3 and nightly_done_date != today_str:
                await run_nightly_stats(traindb)
                nightly_done_date = today_str
                # Aggregeer gisteren
                from datetime import timedelta
                yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
                try:
                    count = await asyncio.to_thread(traindb.aggregate_day, yesterday)
                    log.info(f"Nachtelijke aggregatie {yesterday}: {count} rijen")
                except Exception as _e:
                    log.warning(f"aggregate_day fout: {_e}")
                # Backfill ontbrekende vehicle data (afgelopen 3 dagen)
                try:
                    bf = await backfill_missing_vehicles(fetch_vehicle_raw, traindb, days_back=3)
                    if bf:
                        log.info(f"Nachtelijke backfill: {bf} trips bijgewerkt")
                except Exception as _e:
                    log.warning(f"backfill fout: {_e}")

            _record_poll_success()

        except asyncio.CancelledError:
            log.info("Poller gestopt")
            return
        except Exception as e:
            _record_poll_error(e)
            log.error(f"Poll onverwachte fout: {e}", exc_info=True)
        await asyncio.sleep(interval)



async def backfill_missing_vehicles(fetch_vehicle_raw, traindb, days_back: int = 3) -> int:
    """
    Zoek trips in de DB die vehicle-stops missen en herpolld ze.
    Runs maximaal 30 trips per aanroep om de API niet te overbelasten.
    Retourneert aantal bijgewerkte trips.
    """
    from datetime import timedelta
    today     = now_bel().strftime("%Y-%m-%d")
    since_dt  = now_bel() - timedelta(days=days_back)
    since     = since_dt.strftime("%Y-%m-%d")

    try:
        with traindb._conn() as conn:
            # Trips zonder stops of met minder dan 2 stops
            rows = conn.execute("""
                SELECT t.vehicle_id, t.trip_date
                FROM trips t
                LEFT JOIN trip_stops ts ON ts.trip_id = t.trip_id
                WHERE t.trip_date BETWEEN ? AND ?
                  AND t.vehicle_id IS NOT NULL
                GROUP BY t.trip_id
                HAVING COUNT(ts.stop_id) < 2
                ORDER BY t.trip_date DESC
                LIMIT 30
            """, (since, today)).fetchall()
    except Exception as e:
        log.warning(f"backfill query fout: {e}")
        return 0

    if not rows:
        return 0

    updated = 0
    for row in rows:
        vid   = row[0]
        tdate = row[1]
        try:
            raw = await fetch_vehicle_raw(vid)
            if raw and raw.get("stops"):
                polled_at = now_bel().isoformat()
                n, u = traindb.ingest_vehicle(
                    vehicle_id=vid,
                    trip_date=tdate,
                    stops=raw["stops"],
                    polled_at=polled_at,
                )
                if n + u > 0:
                    updated += 1
                    log.debug(f"Backfill {vid} ({tdate}): +{n} stops, {u} updates")
            await asyncio.sleep(0.5)  # respecteer rate limit
        except Exception as e:
            log.debug(f"backfill {vid} fout: {e}")

    if updated:
        log.info(f"Backfill: {updated}/{len(rows)} trips bijgewerkt")
    return updated


def create_poller_task(fetch_liveboard, fetch_vehicle, fetch_vehicle_raw, fetch_disturbances_fn,
                       fetch_stations_fn, fetch_composition_fn, traindb, interval: int = 60):
    global _task
    _task = asyncio.create_task(
        run_poller(fetch_liveboard, fetch_vehicle, fetch_vehicle_raw, fetch_disturbances_fn,
                   fetch_stations_fn, fetch_composition_fn, traindb, interval)
    )
    log.info("Poller-taak aangemaakt")
    return _task


async def stop_poller_task(task=None):
    global _task
    target = task or _task
    if target:
        target.cancel()
        try:
            await target
        except asyncio.CancelledError:
            pass
    if target is _task:
        _task = None
