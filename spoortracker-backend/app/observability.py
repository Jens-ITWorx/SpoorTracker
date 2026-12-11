"""Observability helpers for admin endpoints and tests."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path


def read_poll_observability(last_poll_ts: float | None, last_poll_errors: int) -> dict:
    now_ts = datetime.now(timezone.utc).timestamp()
    lag = round(now_ts - last_poll_ts, 0) if last_poll_ts else None
    return {
        "last_poll_ts": last_poll_ts,
        "last_poll_errors": last_poll_errors,
        "poll_lag_s": lag,
        "poll_health": "stale" if lag and lag > 900 else "warning" if lag and lag > 300 else "ok",
    }


def db_file_metrics(paths: list[tuple[str, str | None]]) -> dict:
    files = []
    for label, path in paths:
        if not path:
            continue
        p = Path(path)
        wal = Path(str(path) + '-wal')
        shm = Path(str(path) + '-shm')
        files.append({
            "label": label,
            "path": str(p),
            "exists": p.exists(),
            "size_mb": round(p.stat().st_size / 1024 / 1024, 3) if p.exists() else 0,
            "wal_size_mb": round(wal.stat().st_size / 1024 / 1024, 3) if wal.exists() else 0,
            "shm_size_mb": round(shm.stat().st_size / 1024 / 1024, 3) if shm.exists() else 0,
        })
    return {"files": files}


def summarize_poll_rows(rows: list[dict]) -> dict:
    durations = [int(r.get('duration_ms') or 0) for r in rows if r.get('duration_ms') is not None]
    errors = [r for r in rows if (r.get('error') or '').strip()]
    latest = rows[0] if rows else None
    by_source = {}
    for row in rows:
        src = row.get('source') or 'unknown'
        item = by_source.setdefault(src, {"runs": 0, "errors": 0, "avg_duration_ms": 0})
        item['runs'] += 1
        if (row.get('error') or '').strip():
            item['errors'] += 1
    for src, item in by_source.items():
        src_durations = [int(r.get('duration_ms') or 0) for r in rows if (r.get('source') or 'unknown') == src and r.get('duration_ms') is not None]
        item['avg_duration_ms'] = round(sum(src_durations) / len(src_durations), 1) if src_durations else 0
    return {
        "latest": latest,
        "recent_runs": len(rows),
        "recent_errors": len(errors),
        "avg_duration_ms": round(sum(durations) / len(durations), 1) if durations else 0,
        "sources": by_source,
        "rows": rows,
    }
