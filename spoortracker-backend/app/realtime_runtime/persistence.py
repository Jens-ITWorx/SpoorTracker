from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class RuntimeSnapshotRepository:
    """SQLite persistence for generated realtime snapshots."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def save(
        self,
        snapshot: dict[str, Any],
        *,
        source: str,
        recorded_at: str | None = None,
    ) -> dict[str, Any]:
        recorded = recorded_at or datetime.now(timezone.utc).isoformat()
        generated = snapshot.get("generated_at") if isinstance(snapshot, dict) else None
        count = _safe_count(snapshot.get("count") if isinstance(snapshot, dict) else 0)
        payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
        with closing(self._conn()) as conn:
            with conn:
                cursor = conn.execute(
                    """
                    INSERT INTO runtime_snapshots(recorded_at, generated_at, source, count, payload_json)
                    VALUES(?,?,?,?,?)
                    """,
                    (recorded, generated, source, count, payload),
                )
                row_id = int(cursor.lastrowid)
        return {
            "id": row_id,
            "recorded_at": recorded,
            "generated_at": generated,
            "source": source,
            "count": count,
            "snapshot": json.loads(payload),
        }

    def latest(self) -> dict[str, Any] | None:
        rows = self.list(limit=1)
        return rows[0] if rows else None

    def get(self, snapshot_id: int) -> dict[str, Any] | None:
        try:
            row_id = int(snapshot_id)
        except (TypeError, ValueError):
            return None
        with closing(self._conn()) as conn:
            row = conn.execute(
                """
                SELECT id, recorded_at, generated_at, source, count, payload_json
                FROM runtime_snapshots
                WHERE id = ?
                """,
                (row_id,),
            ).fetchone()
        return _row_to_record(row) if row else None

    def list(self, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded = _normalize_limit(limit)
        with closing(self._conn()) as conn:
            rows = conn.execute(
                    """
                    SELECT id, recorded_at, generated_at, source, count, payload_json
                    FROM runtime_snapshots
                    ORDER BY recorded_at DESC, id DESC
                    LIMIT ?
                    """,
                    (bounded,),
                ).fetchall()
        return [_row_to_record(row) for row in rows]

    def list_index(self, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded = _normalize_limit(limit)
        with closing(self._conn()) as conn:
            rows = conn.execute(
                """
                SELECT id, recorded_at, generated_at, source, count, payload_json
                FROM runtime_snapshots
                ORDER BY recorded_at DESC, id DESC
                LIMIT ?
                """,
                (bounded,),
            ).fetchall()
        return [_row_to_index_record(row) for row in rows]

    def cleanup_older_than(self, *, days: int = 7) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(0, int(days or 0)))).isoformat()
        with closing(self._conn()) as conn:
            with conn:
                cursor = conn.execute("DELETE FROM runtime_snapshots WHERE recorded_at < ?", (cutoff,))
                return int(cursor.rowcount or 0)

    def prune_to_limit(self, *, max_records: int = 5000) -> int:
        keep = max(1, int(max_records or 5000))
        with closing(self._conn()) as conn:
            with conn:
                cursor = conn.execute(
                    """
                    DELETE FROM runtime_snapshots
                    WHERE id NOT IN (
                        SELECT id
                        FROM runtime_snapshots
                        ORDER BY recorded_at DESC, id DESC
                        LIMIT ?
                    )
                    """,
                    (keep,),
                )
                return int(cursor.rowcount or 0)

    def vacuum(self) -> None:
        """Geef ruimte van verwijderde snapshots terug aan het bestandssysteem."""
        conn = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        try:
            conn.execute("VACUUM")
        finally:
            conn.close()

    def summary(self) -> dict[str, Any]:
        latest = self.latest()
        with closing(self._conn()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM runtime_snapshots").fetchone()[0]
        return {
            "count": int(total or 0),
            "latest_generated_at": latest.get("generated_at") if latest else None,
            "latest_recorded_at": latest.get("recorded_at") if latest else None,
            "latest_count": latest.get("count") if latest else 0,
            "db_path": str(self.db_path),
        }

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    def _init_db(self) -> None:
        with closing(self._conn()) as conn:
            with conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS runtime_snapshots (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        recorded_at TEXT NOT NULL,
                        generated_at TEXT,
                        source TEXT NOT NULL,
                        count INTEGER NOT NULL DEFAULT 0,
                        payload_json TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_runtime_snapshots_recorded_at
                    ON runtime_snapshots(recorded_at DESC);
                    """
                )


def _row_to_record(row: sqlite3.Row) -> dict[str, Any]:
    replayable = True
    payload_error = None
    try:
        snapshot = json.loads(row["payload_json"] or "{}")
    except Exception:
        snapshot = None
        replayable = False
        payload_error = "invalid_json"
    return {
        "id": int(row["id"]),
        "recorded_at": row["recorded_at"],
        "generated_at": row["generated_at"],
        "source": row["source"],
        "count": int(row["count"] or 0),
        "snapshot": snapshot,
        "replayable": replayable,
        "payload_error": payload_error,
    }


def _row_to_index_record(row: sqlite3.Row) -> dict[str, Any]:
    replayable = True
    payload_error = None
    try:
        json.loads(row["payload_json"] or "{}")
    except Exception:
        replayable = False
        payload_error = "invalid_json"
    return {
        "id": int(row["id"]),
        "recorded_at": row["recorded_at"],
        "generated_at": row["generated_at"],
        "source": row["source"],
        "count": int(row["count"] or 0),
        "replayable": replayable,
        "payload_error": payload_error,
    }


def _normalize_limit(limit: Any) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return 50
    if value <= 0:
        return 50
    return min(value, 500)


def _safe_count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0
