from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, suppress
import logging
from pathlib import Path
from datetime import datetime, timezone

from ..auth import _ensure_admin_exists, init_auth_db
from ..deps import traindb, store, profile_store
from ..personal_db import init_personal_db
from ..auth import AUTH_DB_PATH
from ..irail import (
    fetch_composition,
    fetch_disturbances,
    fetch_liveboard_raw,
    fetch_stations_list,
    fetch_vehicle,
    fetch_vehicle_raw,
)
from .db_maintenance import start_db_maintenance
from .gtfs_refresh import start_gtfs_refresh
from .live_poller import start_live_poller, stop_live_poller
from .mail_poller import start_mail_poller, stop_mail_poller
from .realtime_startup import start_realtime_manager
from .session_cleanup import start_session_cleanup
from ..realtime_runtime.snapshots import default_snapshot_repository
from ..config import DATA_DIR
from ..poller import poll_stations, poll_liveboard, poll_disturbances, poll_vehicles, poll_compositions


log = logging.getLogger("spoortrack.startup")


async def _cancel_task(task: asyncio.Task | None) -> None:
    if not task:
        return
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


def create_lifespan(*, poll_interval: int):
    """Maak de FastAPI lifespan-context voor auth-init en background jobs."""

    @asynccontextmanager
    async def lifespan(_app):
        init_auth_db()
        init_personal_db()
        _ensure_storage_ready()
        _ensure_admin_exists()

        disable_background = os.getenv("SPOORTRACK_DISABLE_BACKGROUND_JOBS", "false").lower() in {"1", "true", "yes"}
        if disable_background:
            # Release audits and deterministic smoke tests should validate routes
            # without starting network pollers or scheduled maintenance jobs.
            try:
                yield
            finally:
                await _close_irail_client()
            return

        # Start de realtime manager eerst. Die initialisatie yieldt kort naar
        # de eventloop; als de live-poller dan al bestaat kan zijn eerste,
        # synchroon opgeslagen stationsbatch op trage NAS-opslag de volledige
        # FastAPI-startup blokkeren voordat de lifespan kan yielden.
        await start_realtime_manager()

        live_task = start_live_poller(
            fetch_liveboard=fetch_liveboard_raw,
            fetch_vehicle=fetch_vehicle,
            fetch_vehicle_raw=fetch_vehicle_raw,
            fetch_disturbances=fetch_disturbances,
            fetch_stations_list=fetch_stations_list,
            fetch_composition=fetch_composition,
            traindb=traindb,
            interval=poll_interval,
        )
        mail_task = start_mail_poller(interval=poll_interval)
        session_task = start_session_cleanup()
        gtfs_task = start_gtfs_refresh()
        db_maintenance_task = start_db_maintenance(traindb)
        bootstrap_task = asyncio.create_task(_prime_live_data_if_stale(poll_interval=poll_interval))

        try:
            yield
        finally:
            await stop_live_poller(live_task)
            await stop_mail_poller(mail_task)
            await _cancel_task(bootstrap_task)
            await _cancel_task(session_task)
            await _cancel_task(gtfs_task)
            await _cancel_task(db_maintenance_task)
            await _close_irail_client()

    return lifespan


async def _close_irail_client() -> None:
    from ..integrations.http_clients import aclose_all
    from ..integrations.irail_client import aclose_shared_client

    await aclose_shared_client()
    await aclose_all()


def _ensure_storage_ready() -> dict[str, object]:
    details: dict[str, object] = {
        "data_dir": str(DATA_DIR),
        "files": [],
        "warnings": [],
    }
    db_files = [
        str(traindb.db_path),
        str(store.db_path),
        str(profile_store.db_path),
        str(AUTH_DB_PATH),
        str(default_snapshot_repository().db_path),
    ]

    # Zorg dat de belangrijkste kern-DBs bestaan. Als een DB corrupt is, zorgt
    # de eigen init-routine al voor herstel/aanmaak; hier zorgen we alleen
    # voor fysieke aanwezigheid op het juiste pad.
    # ProfileStore en TripStore zijn al geïnitialiseerd bij module-import.
    # default_snapshot_repository() initieerd het schema op eerste call.
    try:
        from .. import personal_db
        personal_db.get_conn().close()
    except Exception as exc:
        details["warnings"].append(f"Personal DB kon niet gegarandeerd worden: {exc}")

    for path in db_files:
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).touch(exist_ok=True)
            details["files"].append(path)
        except Exception as exc:
            details["warnings"].append(f"{path}: {exc}")
    return details


def _parse_iso_timestamp(value: str | None):
    if not value:
        return None
    try:
        value = str(value)
        value = value.rstrip("Z")
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _needs_bootstrap_poll(poll_interval: int) -> bool:
    try:
        stats = traindb.stats()
        last_poll = _parse_iso_timestamp(stats.get("last_poll"))
        if not last_poll:
            return True
        age_seconds = (datetime.now(timezone.utc) - last_poll).total_seconds()
        stale_after_seconds = max(300, poll_interval * 6)
        return age_seconds > stale_after_seconds
    except Exception as exc:
        log.warning("Kon recentheid van trainpoll niet bepalen: %s", exc)
        return True


async def _prime_live_data_if_stale(poll_interval: int) -> dict[str, object]:
    needs_bootstrap = await asyncio.to_thread(_needs_bootstrap_poll, poll_interval)
    if not needs_bootstrap:
        result = {"status": "fresh", "reason": "recent-live-data", "steps": []}
        try:
            await poll_compositions(fetch_composition, traindb)
            result["steps"].append("compositions")
        except Exception as exc:
            result["steps"].append(f"compositions_error:{exc}")
        return result

    result = {"status": "started", "steps": []}
    log.warning("Geen recente live-polls gevonden; voer snelle bootstrap uit om historie te verversen.")
    try:
        await poll_stations(fetch_stations_list, traindb)
        result["steps"].append("stations")
    except Exception as exc:
        result["steps"].append(f"stations_error:{exc}")

    try:
        await poll_liveboard(fetch_liveboard_raw, traindb)
        result["steps"].append("liveboard")
    except Exception as exc:
        result["steps"].append(f"liveboard_error:{exc}")

    try:
        await poll_disturbances(fetch_disturbances, traindb)
        result["steps"].append("disturbances")
    except Exception as exc:
        result["steps"].append(f"disturbances_error:{exc}")

    # Laat voertuigdetail alleen eenmalig draaien; als er nog geen trips zijn
    # is er niets extra's in te laden, maar foutmeldingen registreren we wel.
    try:
        await poll_vehicles(fetch_vehicle_raw, traindb)
        result["steps"].append("vehicles")
    except Exception as exc:
        result["steps"].append(f"vehicles_error:{exc}")

    try:
        await poll_compositions(fetch_composition, traindb)
        result["steps"].append("compositions")
    except Exception as exc:
        result["steps"].append(f"compositions_error:{exc}")

    log.info("Bootstrap-live-data voltooid: %s", result["steps"])
    return result
