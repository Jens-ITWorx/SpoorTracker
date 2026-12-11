"""
SpoorTrack — centrale configuratie
===================================
Alle hardcoded waarden op één plek. Overschrijf via omgevingsvariabelen.
"""
import os
import logging
from pathlib import Path

from .build_info import IRAIL_USER_AGENT

# ── Paden ──────────────────────────────────────────────────────────
BASE_DIR  = Path(__file__).resolve().parent


def resolve_data_dir() -> Path:
    log = logging.getLogger("spoortrack.config")

    env = os.environ.get("SPOORTRACK_DATA_DIR") or os.environ.get("DATA_DIR")
    if env:
        candidate = Path(env)
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".spoortrack_write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except Exception as exc:
            # An explicitly configured persistent directory is a production
            # contract. Falling back into the application/container filesystem
            # can make the service look healthy while writes become ephemeral.
            log.critical(
                "Geconfigureerde SPOORTRACK_DATA_DIR is onbruikbaar (%s): %s",
                candidate,
                exc,
            )
            raise RuntimeError(
                f"Geconfigureerde SpoorTracker data-directory is niet schrijfbaar: {candidate}"
            ) from exc

    # No persistent location was explicitly configured: keep the convenient
    # repository-local fallback for development and isolated test runs only.
    fallback = BASE_DIR.parent / "data"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


DATA_DIR  = resolve_data_dir()
LOG_DIR   = DATA_DIR / "logs"

# ── iRail API ──────────────────────────────────────────────────────
IRAIL_BASE    = "https://api.irail.be/v1"
IRAIL_TIMEOUT = float(os.environ.get("IRAIL_TIMEOUT", "10.0"))
IRAIL_UA      = IRAIL_USER_AGENT
IRAIL_MAX_RETRIES = 3

# ── Poller intervallen (seconden) ──────────────────────────────────
POLL_LIVEBOARD_INTERVAL = int(os.environ.get("POLL_INTERVAL", "60"))
POLL_VEHICLE_EVERY      = 10   # iteraties × POLL_LIVEBOARD_INTERVAL = ~10 min
POLL_DISTURBANCES_EVERY = 5    # iteraties × POLL_LIVEBOARD_INTERVAL = ~5 min
NIGHTLY_HOUR            = int(os.environ.get("NIGHTLY_HOUR", "3"))

# ── Database ───────────────────────────────────────────────────────
DB_CONNECT_TIMEOUT   = 15       # seconden
DB_WAL_AUTOCHECKPOINT = 1000    # pagina's
DB_VACUUM_INTERVAL_DAYS = 7     # wekelijkse VACUUM
POLL_LOG_RETENTION_DAYS = 14    # poll_log cleanup
# Retentie (afgesproken 2026-11-20): ritten 24 mnd, detail-logs 12 mnd,
# runtime-snapshots 30 dagen. Aggregaten (daily_stats, daily_aggregates,
# route_stats) blijven altijd staan.
TRIP_RETENTION_DAYS     = int(os.environ.get("TRIP_RETENTION_DAYS", "730"))
LOG_RETENTION_DAYS      = int(os.environ.get("LOG_RETENTION_DAYS", "365"))
SNAPSHOT_RETENTION_DAYS = int(os.environ.get("SNAPSHOT_RETENTION_DAYS", "30"))

# ── Stationsboard filters ──────────────────────────────────────────
STATION_BOARD_MAX_PAST_SEC  = 10 * 60   # max 10 min in verleden
STATION_BOARD_LEFT_GRACE_SEC = 2 * 60   # 2 min genade voor left=True treinen

# ── Historiek / export ─────────────────────────────────────────────
HIST_DEFAULT_LIMIT  = 50
HIST_MAX_LIMIT      = 500
EXPORT_MAX_ROWS     = 50_000

# ── Scoring ────────────────────────────────────────────────────────
DELAY_LIGHT_MIN  = 3    # < 3 min = op tijd
DELAY_HEAVY_MIN  = 15   # >= 15 min = ernstige vertraging
RELIABILITY_MIN_SAMPLES = 10

# ── Rapport / vergelijking ─────────────────────────────────────────
RAPPORT_COMPARISON_MAX_AGE_S = 300  # 5 min cache

# ── Logging ────────────────────────────────────────────────────────
LOG_LEVEL      = os.environ.get("LOG_LEVEL", "INFO")
LOG_MAX_BYTES  = 5 * 1024 * 1024   # 5 MB per logbestand
LOG_BACKUP_COUNT = 3                # 3 roterende backups

# ── Reisbegeleider ─────────────────────────────────────────────────
GUIDE_UPDATE_INTERVAL_S  = int(os.environ.get("GUIDE_UPDATE_INTERVAL", "30"))
GUIDE_UPDATE_MIN_S       = 10
GUIDE_UPDATE_MAX_S       = 300

# ── INT treinen fallback ───────────────────────────────────────────
INT_TRAIN_OPERATORS = ["Eurostar", "Thalys", "ICE", "TGV", "EC"]
INT_TRAIN_PREFIXES  = ["EST", "THA", "ICE", "TGV", "EC", "INT"]

# ── Timezone helpers ───────────────────────────────────────────────
from zoneinfo import ZoneInfo as _ZoneInfo
from datetime import datetime as _dt

BEL_TZ = _ZoneInfo("Europe/Brussels")


def now_bel() -> _dt:
    """Huidige tijd in Europe/Brussels."""
    return _dt.now(BEL_TZ)


def ts_to_bel(ts: int | float) -> _dt:
    """Unix timestamp naar Brussels datetime."""
    return _dt.fromtimestamp(ts, tz=BEL_TZ)


def ts_to_bel_hhmm(ts: int | float) -> str | None:
    """Unix timestamp naar 'HH:MM' in Brussels time. None bij ongeldige input."""
    if not ts or str(ts) == "0":
        return None
    try:
        return ts_to_bel(int(ts)).strftime("%H:%M")
    except Exception:
        return None


def operational_day(dt: _dt | None = None) -> str:
    """
    Operationele dag als YYYY-MM-DD.
    Nachttreinen vóór 04:00 horen bij de vorige dag.
    """
    d = dt or now_bel()
    if d.tzinfo is None:
        d = d.replace(tzinfo=BEL_TZ)
    if d.hour < 4:
        from datetime import timedelta as _td
        d = d - _td(days=1)
    return d.strftime("%Y-%m-%d")


def board_day(dt: _dt | None = None) -> str:
    """Kalenderdag als YYYY-MM-DD in Brussels time (voor stationsbord)."""
    d = dt or now_bel()
    if d.tzinfo is None:
        d = d.replace(tzinfo=BEL_TZ)
    return d.strftime("%Y-%m-%d")
