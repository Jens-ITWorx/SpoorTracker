"""Minimal liveness/readiness checks for deployment orchestration."""
from __future__ import annotations

import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from ..build_info import build_identity
from ..config import DATA_DIR
from ..deps import traindb


def liveness_payload() -> dict:
    return {
        "status": "ok",
        "probe": "liveness",
        **build_identity(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _check_data_dir() -> tuple[bool, str | None]:
    path = Path(DATA_DIR)
    try:
        path.mkdir(parents=True, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".spoortrack-ready-", dir=str(path))
        os.close(fd)
        os.unlink(probe)
        return True, None
    except Exception as exc:
        return False, f"data_dir: {type(exc).__name__}"


def _check_traindb() -> tuple[bool, str | None]:
    if not traindb:
        return False, "traindb: unavailable"
    try:
        with traindb._conn() as conn:
            conn.execute("SELECT 1").fetchone()
            conn.execute("PRAGMA schema_version").fetchone()
        return True, None
    except (sqlite3.Error, OSError) as exc:
        return False, f"traindb: {type(exc).__name__}"


def readiness_payload() -> tuple[dict, int]:
    checks: dict[str, dict] = {}
    failures: list[str] = []
    for name, checker in (("data_dir", _check_data_dir), ("traindb", _check_traindb)):
        ok, detail = checker()
        checks[name] = {"ok": ok}
        if detail:
            checks[name]["detail"] = detail
        if not ok:
            failures.append(name)
    ready = not failures
    payload = {
        "status": "ok" if ready else "not_ready",
        "probe": "readiness",
        "ready": ready,
        "checks": checks,
        **build_identity(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return payload, 200 if ready else 503
