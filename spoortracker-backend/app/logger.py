"""
SpoorTrack — gestructureerde logging
======================================
Roterende logbestanden + in-memory ring buffer voor live download via API.
"""
import logging
import logging.handlers
import json
import time
import threading
from collections import deque
from pathlib import Path
from typing import List, Dict, Any

from .config import DATA_DIR, LOG_DIR, LOG_LEVEL, LOG_MAX_BYTES, LOG_BACKUP_COUNT

# ── Ring buffer voor live UI-download ─────────────────────────────
_LOG_BUFFER: deque = deque(maxlen=2000)
_buffer_lock = threading.Lock()


class _BufferHandler(logging.Handler):
    """Slaat log-records op in een in-memory ring buffer."""
    def emit(self, record: logging.LogRecord) -> None:
        entry = {
            "ts":      round(record.created, 3),
            "time":    self.formatter.formatTime(record, "%Y-%m-%d %H:%M:%S") if self.formatter else "",
            "level":   record.levelname,
            "logger":  record.name,
            "msg":     record.getMessage(),
        }
        if record.exc_info:
            formatter = self.formatter or logging.Formatter()
            entry["exc"] = formatter.formatException(record.exc_info)
        with _buffer_lock:
            _LOG_BUFFER.append(entry)


def setup_logging() -> None:
    """Initialiseer alle handlers. Aanroepen bij app-startup."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, LOG_LEVEL.upper(), logging.INFO))

    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-8s %(name)-28s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # ── Console handler ──────────────────────────────────────────
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)

    # ── Roterende file handler ───────────────────────────────────
    # Een logbestand dat niet schrijfbaar is (bv. achtergelaten door een
    # container die als root draaide) mag de app niet laten crashen: dan
    # loggen we enkel naar console en de ring buffer.
    log_file = LOG_DIR / "spoortrack.log"
    file_error: OSError | None = None
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_h = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
    except OSError as exc:
        file_error = exc
    else:
        file_h.setFormatter(fmt)
        root.addHandler(file_h)

    # ── In-memory buffer handler ─────────────────────────────────
    buf_h = _BufferHandler()
    buf_h.setFormatter(fmt)
    root.addHandler(buf_h)

    # Zet httpx/uvicorn op WARNING om ruis te beperken
    for noisy in ("httpx", "httpcore", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    log = logging.getLogger("spoortrack")
    if file_error is None:
        log.info(f"Logging geïnitialiseerd — level={LOG_LEVEL}, file={log_file}")
    else:
        log.warning(
            f"Logbestand {log_file} niet schrijfbaar ({file_error.__class__.__name__}: "
            f"{file_error.strerror or file_error}); logging enkel naar console en buffer"
        )


def get_buffer(level: str = "DEBUG", limit: int = 500) -> List[Dict[str, Any]]:
    """Geef de laatste `limit` log-entries terug, gefilterd op niveau."""
    levels = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
    min_level = levels.get(level.upper(), 0)
    with _buffer_lock:
        entries = list(_LOG_BUFFER)
    filtered = [e for e in entries if levels.get(e["level"], 0) >= min_level]
    return filtered[-limit:]


def get_log_file_path() -> Path:
    return LOG_DIR / "spoortrack.log"


def get_all_log_files() -> List[Path]:
    """Geef alle aanwezige logbestanden terug (huidig + rotaties)."""
    base = LOG_DIR / "spoortrack.log"
    files = [base] if base.exists() else []
    for i in range(1, LOG_BACKUP_COUNT + 1):
        p = LOG_DIR / f"spoortrack.log.{i}"
        if p.exists():
            files.append(p)
    return files
