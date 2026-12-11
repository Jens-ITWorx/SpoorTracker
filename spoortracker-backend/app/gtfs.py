"""SpoorTrack GTFS ingest, diagnostics and lookup layer.

The module is still safe-by-default: if no GTFS source is configured, refresh
reports an explicit ``skipped`` result. When a local GTFS zip/directory or URL is
configured, the feed is imported into ``gtfs.db`` with a compact subset of the
standard GTFS tables and useful quality/status metadata.
"""
from __future__ import annotations

import csv
import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
import urllib.request
import zipfile
from contextlib import closing
from pathlib import Path
from typing import Iterable, Optional

from .config import DATA_DIR

GTFS_REQUIRED_TABLES = ("stops", "trips", "stop_times")
GTFS_OPTIONAL_TABLES = ("routes", "calendar", "calendar_dates", "feed_info")
GTFS_IMPORT_TABLES = (*GTFS_REQUIRED_TABLES, *GTFS_OPTIONAL_TABLES)
GTFS_MAX_DOWNLOAD_BYTES = int(os.getenv("GTFS_MAX_DOWNLOAD_BYTES", str(100 * 1024 * 1024)))
GTFS_MAX_EXPANDED_BYTES = int(os.getenv("GTFS_MAX_EXPANDED_BYTES", str(250 * 1024 * 1024)))
GTFS_MAX_MEMBER_BYTES = int(os.getenv("GTFS_MAX_MEMBER_BYTES", str(100 * 1024 * 1024)))
GTFS_MAX_COMPRESSION_RATIO = int(os.getenv("GTFS_MAX_COMPRESSION_RATIO", "200"))
GTFS_MAX_ROWS_PER_TABLE = int(os.getenv("GTFS_MAX_ROWS_PER_TABLE", "5000000"))
GTFS_MAX_FIELD_CHARS = int(os.getenv("GTFS_MAX_FIELD_CHARS", "65536"))

_GTFS_TABLE_COLUMNS: dict[str, list[str]] = {
    "stops": ["stop_id", "stop_code", "stop_name", "stop_desc", "stop_lat", "stop_lon", "zone_id", "parent_station", "location_type"],
    "routes": ["route_id", "agency_id", "route_short_name", "route_long_name", "route_desc", "route_type", "route_color", "route_text_color"],
    "trips": ["route_id", "service_id", "trip_id", "trip_headsign", "trip_short_name", "direction_id", "block_id", "shape_id"],
    "stop_times": ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "stop_headsign", "pickup_type", "drop_off_type", "shape_dist_traveled", "timepoint"],
    "calendar": ["service_id", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "start_date", "end_date"],
    "calendar_dates": ["service_id", "date", "exception_type"],
    "feed_info": ["feed_publisher_name", "feed_publisher_url", "feed_lang", "feed_start_date", "feed_end_date", "feed_version"],
}


def _utc_iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts or time.time()))


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except Exception:
        return default


class GTFSFeed:
    def __init__(self, data_dir: str | os.PathLike | None = None):
        self.data_dir = Path(data_dir) if data_dir is not None else DATA_DIR
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = str(self.data_dir / "gtfs.db")

    def _conn(self, path: str | os.PathLike | None = None) -> sqlite3.Connection:
        conn = sqlite3.connect(str(path or self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _table_names(self) -> list[str]:
        path = Path(self.db_path)
        if not path.exists() or path.stat().st_size == 0:
            return []
        with self._conn() as conn:
            return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]

    def _counts_for(self, tables: list[str]) -> dict[str, int]:
        counts: dict[str, int] = {}
        if not tables:
            return counts
        with self._conn() as conn:
            for table in (*GTFS_REQUIRED_TABLES, *GTFS_OPTIONAL_TABLES):
                if table in tables:
                    counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        return counts

    def _metadata(self) -> dict:
        if not Path(self.db_path).exists():
            return {}
        try:
            with self._conn() as conn:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
                if "gtfs_import_metadata" not in tables:
                    return {}
                rows = conn.execute("SELECT key, value FROM gtfs_import_metadata").fetchall()
            out: dict = {}
            for row in rows:
                value = row["value"]
                try:
                    out[row["key"]] = json.loads(value)
                except Exception:
                    out[row["key"]] = value
            return out
        except Exception:
            return {}

    def _calendar_summary(self, tables: list[str]) -> dict:
        summary = {"start_date": None, "end_date": None, "service_count": 0, "exception_dates": 0, "feed_start_date": None, "feed_end_date": None}
        if not tables:
            return summary
        try:
            with self._conn() as conn:
                if "calendar" in tables:
                    row = conn.execute("SELECT MIN(start_date), MAX(end_date), COUNT(DISTINCT service_id) FROM calendar").fetchone()
                    if row:
                        summary.update({"start_date": row[0], "end_date": row[1], "service_count": row[2] or 0})
                if "calendar_dates" in tables:
                    row = conn.execute("SELECT COUNT(*), MIN(date), MAX(date) FROM calendar_dates").fetchone()
                    if row:
                        summary["exception_dates"] = row[0] or 0
                        summary["start_date"] = summary["start_date"] or row[1]
                        summary["end_date"] = summary["end_date"] or row[2]
                if "feed_info" in tables:
                    row = conn.execute("SELECT feed_start_date, feed_end_date FROM feed_info LIMIT 1").fetchone()
                    if row:
                        summary["feed_start_date"] = row[0]
                        summary["feed_end_date"] = row[1]
        except Exception:
            pass
        return summary

    def status(self) -> dict:
        path = Path(self.db_path)
        try:
            tables = self._table_names()
            counts = self._counts_for(tables)
        except Exception as exc:
            return {
                "available": False,
                "mode": "error",
                "source": "gtfs_db",
                "db_path": self.db_path,
                "error": str(exc),
                "capabilities": self.capabilities(),
            }

        missing_required = [table for table in GTFS_REQUIRED_TABLES if table not in tables]
        has_required = not missing_required and all(counts.get(table, 0) > 0 for table in GTFS_REQUIRED_TABLES)
        exists = path.exists() and path.stat().st_size > 0
        metadata = self._metadata()
        mode = "active" if has_required else "placeholder"
        quality_checks = self.quality_checks(tables=tables, counts=counts)
        return {
            "available": has_required,
            "mode": mode,
            "source": "gtfs_db" if exists else "placeholder_safe",
            "db_path": self.db_path,
            "db_size_mb": round(path.stat().st_size / 1024 / 1024, 2) if path.exists() else 0,
            "tables": tables,
            "counts": counts,
            "required_tables": list(GTFS_REQUIRED_TABLES),
            "missing_required_tables": missing_required,
            "last_modified": path.stat().st_mtime if path.exists() else None,
            "last_modified_iso": _utc_iso(path.stat().st_mtime) if path.exists() else None,
            "imported_at": metadata.get("imported_at"),
            "feed_source": metadata.get("source"),
            "feed_fingerprint": metadata.get("fingerprint"),
            "service_calendar": self._calendar_summary(tables),
            "skipped": not has_required,
            "reason": None if has_required else "Geen complete GTFS-database aanwezig. Configureer GTFS_FEED_PATH of GTFS_FEED_URL en start een refresh.",
            "capabilities": self.capabilities(),
            "quality": quality_checks,
        }

    def capabilities(self) -> dict:
        source_configured = bool(os.getenv("GTFS_FEED_PATH") or os.getenv("GTFS_FEED_URL"))
        return {
            "download": bool(os.getenv("GTFS_FEED_URL")),
            "import": True,
            "source_configured": source_configured,
            "schedule_lookup": True,
            "station_coordinates": True,
            "quality_checks": True,
            "manual_refresh": True,
            "route_calculation": False,
        }

    def quality_checks(self, *, tables: list[str] | None = None, counts: dict[str, int] | None = None) -> list[dict]:
        tables = tables if tables is not None else self._table_names()
        counts = counts if counts is not None else self._counts_for(tables)
        checks: list[dict] = []

        for table in GTFS_REQUIRED_TABLES:
            present = table in tables
            count = counts.get(table, 0)
            checks.append({
                "id": f"gtfs_{table}",
                "label": f"GTFS-tabel {table}",
                "status": "ok" if present and count > 0 else "missing",
                "count": count,
                "message": f"{count:,} records" if present and count > 0 else f"Tabel {table} ontbreekt of is leeg.",
            })

        if "stops" in tables:
            missing_coords = 0
            try:
                with self._conn() as conn:
                    missing_coords = conn.execute(
                        "SELECT COUNT(*) FROM stops WHERE stop_lat IS NULL OR stop_lon IS NULL OR TRIM(COALESCE(stop_lat, '')) = '' OR TRIM(COALESCE(stop_lon, '')) = ''"
                    ).fetchone()[0]
            except Exception:
                missing_coords = 0
            checks.append({
                "id": "gtfs_stop_coordinates",
                "label": "Haltecoördinaten",
                "status": "ok" if missing_coords == 0 else "warning",
                "count": missing_coords,
                "message": "Alle GTFS-haltes hebben coördinaten." if missing_coords == 0 else f"{missing_coords:,} haltes missen coördinaten.",
            })

        if {"trips", "stop_times"}.issubset(set(tables)):
            try:
                with self._conn() as conn:
                    without_times = conn.execute(
                        "SELECT COUNT(*) FROM trips t WHERE NOT EXISTS (SELECT 1 FROM stop_times st WHERE st.trip_id = t.trip_id)"
                    ).fetchone()[0]
                checks.append({
                    "id": "gtfs_trips_without_stop_times",
                    "label": "Ritten zonder stopmomenten",
                    "status": "ok" if without_times == 0 else "warning",
                    "count": without_times,
                    "message": "Alle GTFS-ritten hebben stopmomenten." if without_times == 0 else f"{without_times:,} ritten hebben geen stopmomenten.",
                })
            except Exception:
                pass

        if {"stops", "stop_times"}.issubset(set(tables)):
            try:
                with self._conn() as conn:
                    orphan_stop_times = conn.execute(
                        "SELECT COUNT(*) FROM stop_times st LEFT JOIN stops s ON s.stop_id = st.stop_id WHERE s.stop_id IS NULL"
                    ).fetchone()[0]
                checks.append({
                    "id": "gtfs_orphan_stop_times",
                    "label": "Stopmomenten zonder halte",
                    "status": "ok" if orphan_stop_times == 0 else "warning",
                    "count": orphan_stop_times,
                    "message": "Alle stopmomenten verwijzen naar een bekende halte." if orphan_stop_times == 0 else f"{orphan_stop_times:,} stopmomenten verwijzen naar ontbrekende haltes.",
                })
            except Exception:
                pass

        return checks

    def diagnostics(self) -> dict:
        status = self.status()
        return {
            "status": "ok" if status.get("available") else "placeholder",
            "gtfs": status,
            "actions": [
                {
                    "id": "refresh_gtfs",
                    "label": "GTFS-refresh aanvragen",
                    "enabled": True,
                    "admin_required": True,
                    "description": "Importeert een lokale GTFS zip/map of downloadt GTFS_FEED_URL indien geconfigureerd.",
                },
                {
                    "id": "schedule_lookup",
                    "label": "Dienstregeling opzoeken",
                    "enabled": True,
                    "admin_required": False,
                    "description": "Zoekt in de lokale GTFS-database indien die aanwezig is.",
                },
                {
                    "id": "route_calculation",
                    "label": "Eigen GTFS-routeberekening",
                    "enabled": False,
                    "admin_required": True,
                    "description": "Nog niet actief. De routeplanner gebruikt momenteel iRail/live data.",
                },
            ],
        }

    def needs_refresh(self, max_age_seconds: int = 7 * 24 * 3600) -> bool:
        path = Path(self.db_path)
        if not path.exists() or path.stat().st_size == 0:
            return True
        return (time.time() - path.stat().st_mtime) > max_age_seconds

    def _resolve_source(self, *, feed_url: str | None = None, source_path: str | os.PathLike | None = None) -> tuple[str | None, str | None]:
        path_value = str(source_path or os.getenv("GTFS_FEED_PATH") or "").strip()
        url_value = str(feed_url or os.getenv("GTFS_FEED_URL") or "").strip()
        if path_value:
            return "path", path_value
        if url_value:
            return "url", url_value
        return None, None

    def _download_to_temp(self, url: str) -> Path:
        target = self.data_dir / "gtfs_download.zip"
        req = urllib.request.Request(url, headers={"User-Agent": "SpoorTracker/gtfs-import"})
        with urllib.request.urlopen(req, timeout=60) as response:  # nosec - configured admin URL
            declared = response.headers.get("Content-Length")
            if declared and int(declared) > GTFS_MAX_DOWNLOAD_BYTES:
                raise ValueError("GTFS download exceeds configured byte limit")
            total = 0
            with target.open("wb") as handle:
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > GTFS_MAX_DOWNLOAD_BYTES:
                        raise ValueError("GTFS download exceeds configured byte limit")
                    handle.write(chunk)
        return target

    def _feed_files(self, source: Path) -> dict[str, bytes]:
        files: dict[str, bytes] = {}
        if source.is_dir():
            for table in GTFS_IMPORT_TABLES:
                path = source / f"{table}.txt"
                if path.exists():
                    if path.stat().st_size > GTFS_MAX_MEMBER_BYTES:
                        raise ValueError(f"GTFS table exceeds configured byte limit: {table}")
                    files[table] = path.read_bytes()
            return files
        if source.is_file() and zipfile.is_zipfile(source):
            with zipfile.ZipFile(source) as zf:
                if len(zf.infolist()) > 100:
                    raise ValueError("GTFS archive contains too many entries")
                names = {Path(name).name: name for name in zf.namelist() if name.endswith(".txt")}
                expanded_total = 0
                for table in GTFS_IMPORT_TABLES:
                    member = names.get(f"{table}.txt")
                    if member:
                        info = zf.getinfo(member)
                        if info.file_size > GTFS_MAX_MEMBER_BYTES:
                            raise ValueError(f"GTFS table exceeds configured byte limit: {table}")
                        ratio = info.file_size / max(1, info.compress_size)
                        if ratio > GTFS_MAX_COMPRESSION_RATIO:
                            raise ValueError(f"GTFS archive has an unsafe compression ratio: {table}")
                        expanded_total += info.file_size
                        if expanded_total > GTFS_MAX_EXPANDED_BYTES:
                            raise ValueError("GTFS archive exceeds configured expanded-byte limit")
                        files[table] = zf.read(member)
            return files
        raise ValueError(f"GTFS source is not a directory or zip file: {source}")

    def _create_schema(self, conn: sqlite3.Connection) -> None:
        for table, cols in _GTFS_TABLE_COLUMNS.items():
            col_sql = ", ".join(f"{col} TEXT" for col in cols)
            conn.execute(f"CREATE TABLE IF NOT EXISTS {table} ({col_sql}, raw_json TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS gtfs_import_metadata (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gtfs_trips_short_name ON trips(trip_short_name)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gtfs_trips_trip_id ON trips(trip_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gtfs_stop_times_trip ON stop_times(trip_id, CAST(stop_sequence AS INTEGER))")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gtfs_stop_times_stop ON stop_times(stop_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gtfs_stops_name ON stops(stop_name)")

    def _insert_rows(self, conn: sqlite3.Connection, table: str, content: bytes) -> int:
        text = content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        cols = _GTFS_TABLE_COLUMNS[table]
        placeholders = ", ".join("?" for _ in (*cols, "raw_json"))
        col_sql = ", ".join((*cols, "raw_json"))
        sql = f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})"
        batch: list[tuple] = []
        count = 0
        for row in reader:
            if count + len(batch) >= GTFS_MAX_ROWS_PER_TABLE:
                raise ValueError(f"GTFS table exceeds configured row limit: {table}")
            values = tuple((row.get(col) or "").strip() for col in cols)
            if any(len(value) > GTFS_MAX_FIELD_CHARS for value in values):
                raise ValueError(f"GTFS table contains an oversized field: {table}")
            payload = values + (json.dumps(row, ensure_ascii=False),)
            batch.append(payload)
            if len(batch) >= 5000:
                conn.executemany(sql, batch)
                count += len(batch)
                batch.clear()
        if batch:
            conn.executemany(sql, batch)
            count += len(batch)
        return count

    def _import_files(self, files: dict[str, bytes], *, source_label: str, fingerprint: str | None = None) -> dict:
        missing = [table for table in GTFS_REQUIRED_TABLES if table not in files]
        if missing:
            raise ValueError(f"GTFS feed mist vereiste bestanden: {', '.join(missing)}")
        with tempfile.NamedTemporaryFile(prefix="gtfs_import_", suffix=".db", dir=self.data_dir, delete=False) as tmp:
            tmp_path = Path(tmp.name)
        counts: dict[str, int] = {}
        try:
            with closing(self._conn(tmp_path)) as conn:
                with conn:
                    self._create_schema(conn)
                    for table in GTFS_IMPORT_TABLES:
                        if table in files:
                            counts[table] = self._insert_rows(conn, table, files[table])
                    metadata = {
                        "source": source_label,
                        "fingerprint": fingerprint,
                        "imported_at": _utc_iso(),
                        "counts": counts,
                    }
                    for key, value in metadata.items():
                        conn.execute(
                            "INSERT OR REPLACE INTO gtfs_import_metadata(key, value) VALUES (?, ?)",
                            (key, json.dumps(value, ensure_ascii=False)),
                        )
            shutil.move(str(tmp_path), self.db_path)
            return {"ok": True, "status": "imported", "counts": counts, "source": source_label, "imported_at": _utc_iso(), "db_path": self.db_path}
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass

    def download_and_import(self, force: bool = False, *, feed_url: str | None = None, source_path: str | os.PathLike | None = None) -> dict:
        source_kind, source_value = self._resolve_source(feed_url=feed_url, source_path=source_path)
        if not source_value:
            return {
                "ok": True,
                "status": "skipped",
                "skipped": True,
                "reason": "Geen GTFS_FEED_PATH of GTFS_FEED_URL geconfigureerd.",
                "force": force,
                "capabilities": self.capabilities(),
            }
        if not force and not self.needs_refresh():
            status = self.status()
            return {"ok": True, "status": "fresh", "skipped": True, "reason": "Bestaande GTFS-database is nog vers.", "gtfs": status}
        try:
            if source_kind == "url":
                source = self._download_to_temp(source_value)
                source_label = source_value
            else:
                source = Path(source_value)
                source_label = str(source)
            files = self._feed_files(source)
            fingerprint = f"{len(files)}:{sum(len(v) for v in files.values())}"
            result = self._import_files(files, source_label=source_label, fingerprint=fingerprint)
            result["capabilities"] = self.capabilities()
            return result
        except Exception as exc:
            return {"ok": False, "status": "error", "error": str(exc), "force": force, "capabilities": self.capabilities()}

    def get_trip_schedule(self, train_number: str, trip_date: Optional[str] = None) -> list[dict]:
        if not Path(self.db_path).exists():
            return []
        try:
            with self._conn() as conn:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
                if not {"trips", "stop_times", "stops"}.issubset(set(tables)):
                    return []
                rows = conn.execute(
                    """
                    SELECT
                      t.trip_id,
                      t.trip_short_name,
                      t.trip_headsign,
                      t.route_id,
                      r.route_short_name,
                      r.route_long_name,
                      s.stop_id,
                      s.stop_name,
                      s.stop_lat,
                      s.stop_lon,
                      st.arrival_time,
                      st.departure_time,
                      st.stop_sequence
                    FROM trips t
                    JOIN stop_times st ON st.trip_id = t.trip_id
                    JOIN stops s ON s.stop_id = st.stop_id
                    LEFT JOIN routes r ON r.route_id = t.route_id
                    WHERE t.trip_short_name = ? OR t.route_id = ? OR t.trip_id LIKE ?
                    ORDER BY t.trip_id, CAST(st.stop_sequence AS INTEGER)
                    LIMIT 300
                    """,
                    (train_number, train_number, f"%{train_number}%"),
                ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_all_station_coords(self) -> list[dict]:
        if not Path(self.db_path).exists():
            return []
        try:
            with self._conn() as conn:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
                if "stops" not in tables:
                    return []
                rows = conn.execute(
                    "SELECT stop_id, stop_name, stop_lat AS lat, stop_lon AS lon FROM stops WHERE stop_lat IS NOT NULL AND stop_lon IS NOT NULL LIMIT 10000"
                ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []


def parse_gtfs(source_path: str | os.PathLike, data_dir: str | os.PathLike | None = None):
    return GTFSFeed(data_dir=data_dir).download_and_import(force=True, source_path=source_path)


def build_indexes(*args, **kwargs):
    return {"ok": True, "status": "ready", "message": "GTFS indexes are created during import."}


def ensure_gtfs_loaded(*args, **kwargs):
    return GTFSFeed(*args, **kwargs)


def refresh_gtfs(*args, **kwargs):
    return GTFSFeed(kwargs.get("data_dir")).download_and_import(force=kwargs.get("force", False), feed_url=kwargs.get("feed_url"), source_path=kwargs.get("source_path"))
