"""
SpoorTrack — Auth module (Auth Fase 1)
======================================
Gebruikersbeheer, sessies, rollen en permissions.

Rollen:
  guest  — niet ingelogd, alleen publieke endpoints
  user   — ingelogd, eigen persoonlijke data
  admin  — volledige beheerrechten

Sessies: server-side met httpOnly cookie (SESSION_ID → user_id in DB).
"""
import hashlib
import hmac
import os
import secrets
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import Cookie, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from ...config import now_bel, DATA_DIR

AUTH_DB_PATH = str(Path(DATA_DIR) / "auth.db")
SESSION_TTL_DAYS = 30
SESSION_COOKIE = "spoortrack_session"
ROLE_ADMIN = "admin"
ROLE_USER = "user"
ROLE_GUEST = "guest"


def _session_token_key(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def _auth_conn() -> sqlite3.Connection:
    auth_db_path = AUTH_DB_PATH
    shim = sys.modules.get("app.auth")
    if shim is not None and getattr(shim, "AUTH_DB_PATH", None):
        auth_db_path = shim.AUTH_DB_PATH
    conn = sqlite3.connect(auth_db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_auth_db():
    with _auth_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                email TEXT UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                last_login TEXT
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                ip_address TEXT,
                user_agent TEXT
            );
            CREATE TABLE IF NOT EXISTS auth_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
            CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
        """)
        conn.execute("INSERT OR IGNORE INTO auth_settings (key, value) VALUES ('open_registration', 'false')")
        storage_version = conn.execute("SELECT value FROM auth_settings WHERE key='session_storage_version'").fetchone()
        if not storage_version or storage_version[0] != "2":
            conn.execute("DELETE FROM sessions")
            conn.execute("INSERT OR REPLACE INTO auth_settings (key, value) VALUES ('session_storage_version', '2')")
        conn.commit()


def _ensure_admin_exists():
    import logging
    _log = logging.getLogger("spoortrack.auth")
    admin_pw = os.getenv("ADMIN_PASSWORD", "").strip()
    admin_username = os.getenv("ADMIN_USERNAME", "").strip()
    if not admin_username or not admin_pw:
        _log.warning("ADMIN_USERNAME/ADMIN_PASSWORD niet ingesteld; automatisch admin-account wordt niet aangemaakt. Stel beide expliciet in voor productie of test.")
        return
    if len(admin_pw) < 8:
        _log.error("ADMIN_PASSWORD te kort; minimaal 8 tekens vereist.")
        return
    with _auth_conn() as conn:
        existing = conn.execute("SELECT id, password_hash FROM users WHERE username = ? COLLATE NOCASE", (admin_username,)).fetchone()
        if not existing:
            try:
                create_user(admin_username, admin_pw, role=ROLE_ADMIN, email="admin@spoortrack.local")
                _log.info("Admin account '%s' aangemaakt. Wachtwoord is gehashed opgeslagen. Wijzig het via /api/auth/change-password.", admin_username)
            except ValueError as exc:
                _log.warning("Admin aanmaken mislukt: %s", exc)
    with _auth_conn() as conn:
        admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role = ?", (ROLE_ADMIN,)).fetchone()[0]
        if admin_count == 0:
            _log.error("Geen admin accounts gevonden! Herstart met ADMIN_PASSWORD env var.")


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000)
    return f"{salt}${h.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt, h = stored.split("$", 1)
        expected = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000)
        return hmac.compare_digest(expected.hex(), h)
    except Exception:
        return False


def create_user(username: str, password: str, role: str = ROLE_USER, email: Optional[str] = None) -> dict:
    username_clean = (username or "").strip()
    email_clean = (email or "").strip() or None
    role_clean = (role or ROLE_USER).strip().lower()
    if role_clean not in (ROLE_USER, ROLE_ADMIN):
        raise ValueError("Rol moet 'user' of 'admin' zijn")
    if len(password or "") < 8:
        raise ValueError("Wachtwoord moet minstens 8 tekens zijn")
    if len(username_clean) < 2:
        raise ValueError("Gebruikersnaam moet minstens 2 tekens zijn")
    pw_hash = _hash_password(password)
    now = now_bel().isoformat()
    with _auth_conn() as conn:
        try:
            cursor = conn.execute("INSERT INTO users (username, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)", (username_clean, email_clean, pw_hash, role_clean, now))
            conn.commit()
            return get_user_by_id(cursor.lastrowid)
        except sqlite3.IntegrityError as exc:
            if "username" in str(exc).lower():
                raise ValueError(f"Gebruikersnaam '{username_clean}' is al in gebruik")
            if "email" in str(exc).lower():
                raise ValueError("E-mailadres is al in gebruik")
            raise


def get_user_by_id(user_id: int) -> Optional[dict]:
    with _auth_conn() as conn:
        row = conn.execute("SELECT id,username,email,role,is_active,created_at,last_login FROM users WHERE id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def get_user_by_username(username: str) -> Optional[dict]:
    with _auth_conn() as conn:
        row = conn.execute("SELECT id,username,email,role,is_active,created_at,last_login,password_hash FROM users WHERE username=? COLLATE NOCASE", (username.strip(),)).fetchone()
    return dict(row) if row else None


def list_users() -> list[dict]:
    with _auth_conn() as conn:
        rows = conn.execute("SELECT id,username,email,role,is_active,created_at,last_login FROM users ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def update_user_role(user_id: int, role: str) -> bool:
    if role not in (ROLE_USER, ROLE_ADMIN):
        raise ValueError(f"Ongeldige rol: {role}")
    with _auth_conn() as conn:
        n = conn.execute("UPDATE users SET role=? WHERE id=?", (role, user_id)).rowcount
        conn.commit()
    return n > 0


def set_user_active(user_id: int, active: bool) -> bool:
    with _auth_conn() as conn:
        n = conn.execute("UPDATE users SET is_active=? WHERE id=?", (int(active), user_id)).rowcount
        conn.commit()
    return n > 0


def change_password(user_id: int, new_password: str) -> bool:
    if len(new_password) < 8:
        raise ValueError("Wachtwoord moet minstens 8 tekens zijn")
    pw_hash = _hash_password(new_password)
    with _auth_conn() as conn:
        n = conn.execute("UPDATE users SET password_hash=? WHERE id=?", (pw_hash, user_id)).rowcount
        if n > 0:
            conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        conn.commit()
    return n > 0


def create_session(user_id: int, ip: Optional[str] = None, ua: Optional[str] = None) -> str:
    token = secrets.token_urlsafe(32)
    token_key = _session_token_key(token)
    now = now_bel()
    expires = now + timedelta(days=SESSION_TTL_DAYS)
    with _auth_conn() as conn:
        conn.execute("INSERT INTO sessions (token, user_id, created_at, expires_at, ip_address, user_agent) VALUES (?, ?, ?, ?, ?, ?)", (token_key, user_id, now.isoformat(), expires.isoformat(), ip, ua))
        conn.execute("UPDATE users SET last_login=? WHERE id=?", (now.isoformat(), user_id))
        conn.commit()
    return token


def get_session_user(token: str) -> Optional[dict]:
    if not token:
        return None
    now = now_bel().isoformat()
    token_key = _session_token_key(token)
    with _auth_conn() as conn:
        row = conn.execute("SELECT u.id, u.username, u.email, u.role, u.is_active FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ? AND s.expires_at > ? AND u.is_active = 1", (token_key, now)).fetchone()
    return dict(row) if row else None


def invalidate_session(token: str) -> bool:
    if not token:
        return False
    with _auth_conn() as conn:
        n = conn.execute("DELETE FROM sessions WHERE token=?", (_session_token_key(token),)).rowcount
        conn.commit()
    return n > 0


def cleanup_expired_sessions():
    now = now_bel().isoformat()
    with _auth_conn() as conn:
        n = conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,)).rowcount
        conn.commit()
    return n


def _get_token(request: Request) -> Optional[str]:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        return token
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:]
    return None


def get_optional_user(request: Request) -> Optional[dict]:
    token = _get_token(request)
    return get_session_user(token) if token else None


def require_login(request: Request) -> dict:
    user = get_optional_user(request)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inloggen vereist voor deze actie", headers={"WWW-Authenticate": "Bearer"})
    return user


def require_admin(request: Request) -> dict:
    user = require_login(request)
    if user.get("role") != ROLE_ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin-rechten vereist")
    return user


def get_auth_setting(key: str, default: str = "") -> str:
    with _auth_conn() as conn:
        row = conn.execute("SELECT value FROM auth_settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_auth_setting(key: str, value: str):
    with _auth_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO auth_settings (key,value) VALUES (?,?)", (key, value))
        conn.commit()


def revoke_session(token: str) -> bool:
    return invalidate_session(token)


def _create_session_compat(user_or_id, ip=None, ua=None) -> str:
    if isinstance(user_or_id, dict):
        uid = user_or_id.get("user_id") or user_or_id.get("id")
    else:
        uid = int(user_or_id)
    return create_session(uid, ip=ip, ua=ua)


def get_session(token: str) -> Optional[dict]:
    return get_session_user(token)


def active_session_count() -> int:
    now = now_bel().isoformat()
    with _auth_conn() as conn:
        return conn.execute("SELECT COUNT(*) FROM sessions WHERE expires_at > ?", (now,)).fetchone()[0]


def cleanup_sessions() -> int:
    return cleanup_expired_sessions()


def get_current_user_optional(request: Request) -> Optional[dict]:
    return get_optional_user(request)


def get_current_user(request: Request) -> dict:
    return require_login(request)


def require_auth(request: Request) -> dict:
    return require_login(request)


def is_admin(user: Optional[dict]) -> bool:
    return bool(user and user.get("role") == ROLE_ADMIN)


def is_authenticated(user: Optional[dict]) -> bool:
    return bool(user)


def get_auth_client_id(request: Request) -> str:
    user = get_optional_user(request)
    if user:
        return f"user:{user['id']}"
    return "guest"


class UserStore:
    def authenticate(self, username: str, password: str, ip: Optional[str] = None) -> Optional[dict]:
        user = get_user_by_username(username)
        if not user or not user.get("is_active"):
            return None
        if not _verify_password(password, user.get("password_hash", "")):
            return None
        try:
            with _auth_conn() as conn:
                conn.execute("UPDATE users SET last_login=? WHERE id=?", (now_bel().isoformat(), user["id"]))
                conn.commit()
        except Exception:
            pass
        return {"user_id": user["id"], "username": user["username"], "role": user["role"], "display_name": user.get("email") or user["username"]}

    def create_user(self, username: str, password: str, role: str = ROLE_USER, display_name: Optional[str] = None) -> dict:
        user = create_user(username, password, role=role, email=display_name)
        return {"user_id": user["id"], "username": user["username"], "role": user["role"], "display_name": user.get("email") or user["username"], "is_active": user["is_active"]}

    def list_users(self) -> list[dict]:
        return [{"user_id": u["id"], "username": u["username"], "role": u["role"], "display_name": u.get("email") or u["username"], "is_active": u["is_active"], "created_at": u.get("created_at"), "last_login": u.get("last_login")} for u in list_users()]

    def update_user(self, user_id: int, **kwargs) -> None:
        if "role" in kwargs:
            update_user_role(user_id, kwargs["role"])
        if "is_active" in kwargs:
            set_user_active(user_id, bool(kwargs["is_active"]))

    def delete_user(self, user_id: int) -> None:
        with _auth_conn() as conn:
            conn.execute("DELETE FROM users WHERE id=?", (user_id,))
            conn.commit()

    def change_password(self, user_id: int, new_password: str) -> None:
        change_password(user_id, new_password)

    def recent_logins(self, limit: int = 50) -> list[dict]:
        with _auth_conn() as conn:
            rows = conn.execute("SELECT u.username, s.created_at, s.ip_address FROM sessions s JOIN users u ON u.id = s.user_id ORDER BY s.created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
