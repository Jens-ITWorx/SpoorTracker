import json, os, re, sqlite3, threading, tempfile
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Iterator

from .db.connection import open_sqlite

_SAFE_RE = re.compile(r'[^a-zA-Z0-9_.:-]+')


def sanitize_client_id(client_id: str | None) -> str:
    raw = (client_id or 'default').strip()[:120] or 'default'
    return _SAFE_RE.sub('_', raw)


def _atomic_write_path(path: Path, data: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, str(path))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class ProfileStore:
    """
    Fase 1 profile store.
    - Primaire opslag in SQLite (`profile.db`)
    - Backwards-compatible API voor bestaande routers
    - Lazy migratie van oude JSON-profielen uit /data/profiles/*.json
    """

    def __init__(self, data_dir: str = '/data'):
        self.data_dir = Path(data_dir)
        self.base = self.data_dir / 'profiles'
        self.base.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / 'profile.db'
        self._lock = threading.RLock()
        self._closed = False
        self._init_db()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = open_sqlite(str(self.db_path), timeout=10, foreign_keys=True)
        try:
            yield conn
        finally:
            conn.close()

    def close(self) -> None:
        self._closed = True

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS user_profiles (
                    owner_key   TEXT PRIMARY KEY,
                    user_id     INTEGER,
                    client_id   TEXT,
                    source      TEXT NOT NULL DEFAULT 'sqlite',
                    created_at  TEXT NOT NULL,
                    updated_at  TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS profile_sections (
                    owner_key   TEXT NOT NULL,
                    section_key TEXT NOT NULL,
                    payload     TEXT NOT NULL,
                    updated_at  TEXT NOT NULL,
                    PRIMARY KEY (owner_key, section_key),
                    FOREIGN KEY (owner_key) REFERENCES user_profiles(owner_key) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS user_favorites (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_key   TEXT NOT NULL,
                    kind        TEXT NOT NULL DEFAULT 'route',
                    value       TEXT NOT NULL,
                    label       TEXT,
                    payload     TEXT NOT NULL,
                    created_at  TEXT NOT NULL,
                    updated_at  TEXT NOT NULL,
                    UNIQUE(owner_key, kind, value),
                    FOREIGN KEY (owner_key) REFERENCES user_profiles(owner_key) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS user_routines (
                    id          TEXT PRIMARY KEY,
                    owner_key   TEXT NOT NULL,
                    name        TEXT,
                    from_station TEXT,
                    to_station  TEXT,
                    preferred_time TEXT,
                    enabled     INTEGER NOT NULL DEFAULT 1,
                    payload     TEXT NOT NULL,
                    created_at  TEXT NOT NULL,
                    updated_at  TEXT NOT NULL,
                    FOREIGN KEY (owner_key) REFERENCES user_profiles(owner_key) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS user_recent_searches (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_key   TEXT NOT NULL,
                    query       TEXT NOT NULL,
                    payload     TEXT NOT NULL,
                    created_at  TEXT NOT NULL,
                    FOREIGN KEY (owner_key) REFERENCES user_profiles(owner_key) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_profile_sections_owner ON profile_sections(owner_key);
                CREATE INDEX IF NOT EXISTS idx_favorites_owner ON user_favorites(owner_key);
                CREATE INDEX IF NOT EXISTS idx_routines_owner ON user_routines(owner_key);
                CREATE INDEX IF NOT EXISTS idx_recent_owner ON user_recent_searches(owner_key);
                CREATE INDEX IF NOT EXISTS idx_favorites_owner_kind ON user_favorites(owner_key, kind);
                CREATE INDEX IF NOT EXISTS idx_recent_owner_created ON user_recent_searches(owner_key, created_at DESC);
                """
            )
            conn.commit()

    def _path(self, client_id: str) -> Path:
        return self.base / f"{sanitize_client_id(client_id)}.json"

    def _default_profile(self) -> dict:
        return {
            'my_line': {},
            'favorites': [],
            'routines': [],
            'planner_recent': [],
            'meta': {},
        }

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _parse_owner(self, owner_key: str) -> tuple[int | None, str | None]:
        owner_key = sanitize_client_id(owner_key)
        if owner_key.startswith('user:'):
            try:
                return int(owner_key.split(':', 1)[1]), None
            except Exception:
                return None, owner_key
        return None, owner_key

    def _ensure_profile(self, conn: sqlite3.Connection, owner_key: str) -> None:
        owner_key = sanitize_client_id(owner_key)
        row = conn.execute('SELECT owner_key FROM user_profiles WHERE owner_key=?', (owner_key,)).fetchone()
        if row:
            return
        user_id, client_id = self._parse_owner(owner_key)
        now = self._now()
        conn.execute(
            'INSERT INTO user_profiles(owner_key, user_id, client_id, source, created_at, updated_at) VALUES (?,?,?,?,?,?)',
            (owner_key, user_id, client_id, 'sqlite', now, now)
        )

    def _touch_profile(self, conn: sqlite3.Connection, owner_key: str) -> None:
        self._ensure_profile(conn, owner_key)
        conn.execute('UPDATE user_profiles SET updated_at=? WHERE owner_key=?', (self._now(), sanitize_client_id(owner_key)))

    def _write_section_sql(self, conn: sqlite3.Connection, owner_key: str, key: str, value: Any) -> None:
        owner_key = sanitize_client_id(owner_key)
        self._ensure_profile(conn, owner_key)
        now = self._now()
        payload = json.dumps(value, ensure_ascii=False)
        conn.execute(
            """
            INSERT INTO profile_sections(owner_key, section_key, payload, updated_at)
            VALUES (?,?,?,?)
            ON CONFLICT(owner_key, section_key)
            DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at
            """,
            (owner_key, key, payload, now)
        )
        self._touch_profile(conn, owner_key)

    def _sync_specialized_tables(self, conn: sqlite3.Connection, owner_key: str, key: str, value: Any) -> None:
        owner_key = sanitize_client_id(owner_key)
        now = self._now()
        if key == 'favorites':
            conn.execute('DELETE FROM user_favorites WHERE owner_key=?', (owner_key,))
            for item in (value or []):
                if not isinstance(item, dict):
                    continue
                kind = str(item.get('type') or 'route')[:40]
                route = str(item.get('route') or item.get('value') or '')[:240]
                label = str(item.get('label') or route)[:240] or None
                created_at = str(item.get('addedAt') or item.get('created_at') or now)
                conn.execute(
                    'INSERT OR REPLACE INTO user_favorites(owner_key, kind, value, label, payload, created_at, updated_at) VALUES (?,?,?,?,?,?,?)',
                    (owner_key, kind, route, label, json.dumps(item, ensure_ascii=False), created_at, now)
                )
        elif key == 'routines':
            conn.execute('DELETE FROM user_routines WHERE owner_key=?', (owner_key,))
            for item in (value or []):
                if not isinstance(item, dict):
                    continue
                rid = str(item.get('id') or '')[:120]
                if not rid:
                    continue
                conn.execute(
                    'INSERT OR REPLACE INTO user_routines(id, owner_key, name, from_station, to_station, preferred_time, enabled, payload, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                    (
                        rid,
                        owner_key,
                        item.get('name'),
                        item.get('from_station'),
                        item.get('to_station'),
                        item.get('departure_time') or item.get('preferred_time'),
                        1 if item.get('enabled', True) else 0,
                        json.dumps(item, ensure_ascii=False),
                        str(item.get('created_at') or now),
                        now,
                    )
                )
        elif key == 'planner_recent':
            conn.execute('DELETE FROM user_recent_searches WHERE owner_key=?', (owner_key,))
            for item in (value or [])[:20]:
                if not isinstance(item, dict):
                    continue
                q = f"{str(item.get('from') or '').strip()} → {str(item.get('to') or '').strip()}".strip()
                if not q or q == '→':
                    continue
                created_at = item.get('created_at') or item.get('ts') or now
                conn.execute(
                    'INSERT INTO user_recent_searches(owner_key, query, payload, created_at) VALUES (?,?,?,?)',
                    (owner_key, q[:240], json.dumps(item, ensure_ascii=False), str(created_at))
                )

    def _read_section_sql(self, conn: sqlite3.Connection, owner_key: str, key: str) -> Any | None:
        owner_key = sanitize_client_id(owner_key)
        row = conn.execute('SELECT payload FROM profile_sections WHERE owner_key=? AND section_key=?', (owner_key, key)).fetchone()
        if not row:
            return None
        try:
            return json.loads(row['payload'])
        except Exception:
            return None

    def _legacy_json_load(self, owner_key: str) -> dict[str, Any] | None:
        path = self._path(owner_key)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            for key, default in self._default_profile().items():
                data.setdefault(key, default)
            return data
        except Exception:
            return None

    def _import_legacy_json_if_needed(self, owner_key: str) -> None:
        owner_key = sanitize_client_id(owner_key)
        with self._conn() as conn:
            exists = conn.execute('SELECT 1 FROM user_profiles WHERE owner_key=?', (owner_key,)).fetchone()
            has_sections = conn.execute('SELECT 1 FROM profile_sections WHERE owner_key=? LIMIT 1', (owner_key,)).fetchone()
            if exists and has_sections:
                return
            legacy = self._legacy_json_load(owner_key)
            if not legacy:
                return
            self._ensure_profile(conn, owner_key)
            for key, default in self._default_profile().items():
                val = legacy.get(key, default)
                self._write_section_sql(conn, owner_key, key, val)
                self._sync_specialized_tables(conn, owner_key, key, val)
            conn.execute('UPDATE user_profiles SET source=? WHERE owner_key=?', ('json-import', owner_key))
            conn.commit()

    def load(self, client_id: str) -> dict[str, Any]:
        owner_key = sanitize_client_id(client_id)
        self._import_legacy_json_if_needed(owner_key)
        out = self._default_profile()
        with self._conn() as conn:
            self._ensure_profile(conn, owner_key)
            rows = conn.execute('SELECT section_key, payload FROM profile_sections WHERE owner_key=?', (owner_key,)).fetchall()
            for row in rows:
                try:
                    out[row['section_key']] = json.loads(row['payload'])
                except Exception:
                    pass
            prof = conn.execute('SELECT created_at, updated_at, source, user_id, client_id FROM user_profiles WHERE owner_key=?', (owner_key,)).fetchone()
            meta = dict(out.get('meta') or {})
            if prof:
                meta.setdefault('created_at', prof['created_at'])
                meta['updated_at'] = prof['updated_at']
                meta['storage'] = prof['source']
                if prof['user_id'] is not None:
                    meta['user_id'] = prof['user_id']
                if prof['client_id']:
                    meta['client_id'] = prof['client_id']
            out['meta'] = meta
        return out

    def save(self, client_id: str, data: dict[str, Any]) -> dict[str, Any]:
        owner_key = sanitize_client_id(client_id)
        with self._lock:
            with self._conn() as conn:
                self._ensure_profile(conn, owner_key)
                merged = self._default_profile()
                merged.update(data or {})
                for key, default in self._default_profile().items():
                    val = merged.get(key, default)
                    self._write_section_sql(conn, owner_key, key, val)
                    self._sync_specialized_tables(conn, owner_key, key, val)
                conn.commit()
        return self.load(owner_key)

    def get_section(self, client_id: str, key: str, default: Any = None):
        if default is None:
            default = self._default_profile().get(key)
        owner_key = sanitize_client_id(client_id)
        self._import_legacy_json_if_needed(owner_key)
        with self._conn() as conn:
            self._ensure_profile(conn, owner_key)
            value = self._read_section_sql(conn, owner_key, key)
            return default if value is None else value

    def set_section(self, client_id: str, key: str, value: Any) -> Any:
        owner_key = sanitize_client_id(client_id)
        with self._lock:
            with self._conn() as conn:
                self._write_section_sql(conn, owner_key, key, value)
                self._sync_specialized_tables(conn, owner_key, key, value)
                conn.commit()
        return value

    def update_section(self, client_id: str, key: str, updater) -> Any:
        owner_key = sanitize_client_id(client_id)
        with self._lock:
            current = self.get_section(owner_key, key, self._default_profile().get(key))
            new_value = updater(current)
            self.set_section(owner_key, key, new_value)
        return new_value

    def get_sqlite_summary(self, client_id: str) -> dict[str, Any]:
        owner_key = sanitize_client_id(client_id)
        self._import_legacy_json_if_needed(owner_key)
        with self._conn() as conn:
            self._ensure_profile(conn, owner_key)
            profile = conn.execute('SELECT owner_key, user_id, client_id, source, created_at, updated_at FROM user_profiles WHERE owner_key=?', (owner_key,)).fetchone()
            fav_count = conn.execute('SELECT COUNT(*) AS n FROM user_favorites WHERE owner_key=?', (owner_key,)).fetchone()['n']
            routine_count = conn.execute('SELECT COUNT(*) AS n FROM user_routines WHERE owner_key=?', (owner_key,)).fetchone()['n']
            recent_count = conn.execute('SELECT COUNT(*) AS n FROM user_recent_searches WHERE owner_key=?', (owner_key,)).fetchone()['n']
        return {
            'profile': dict(profile) if profile else None,
            'counts': {
                'favorites': fav_count,
                'routines': routine_count,
                'recent_searches': recent_count,
            }
        }
