"""SpoorTrack auth shim.

Houdt legacy imports via ``app.auth`` compatibel terwijl de echte logica
in ``app.services.auth.auth_core`` leeft.
"""

from .services.auth import auth_core as _auth_core

# publieke symbolen
init_auth_db = _auth_core.init_auth_db
create_user = _auth_core.create_user
get_user_by_id = _auth_core.get_user_by_id
get_user_by_username = _auth_core.get_user_by_username
list_users = _auth_core.list_users
update_user_role = _auth_core.update_user_role
_ensure_admin_exists = _auth_core._ensure_admin_exists
set_user_active = _auth_core.set_user_active
change_password = _auth_core.change_password
create_session = _auth_core.create_session
get_session_user = _auth_core.get_session_user
invalidate_session = _auth_core.invalidate_session
cleanup_expired_sessions = _auth_core.cleanup_expired_sessions
get_optional_user = _auth_core.get_optional_user
require_login = _auth_core.require_login
require_admin = _auth_core.require_admin
get_auth_setting = _auth_core.get_auth_setting
set_auth_setting = _auth_core.set_auth_setting
revoke_session = _auth_core.revoke_session
get_session = _auth_core.get_session
active_session_count = _auth_core.active_session_count
cleanup_sessions = _auth_core.cleanup_sessions
get_current_user_optional = _auth_core.get_current_user_optional
get_current_user = _auth_core.get_current_user
require_auth = _auth_core.require_auth
is_admin = _auth_core.is_admin
is_authenticated = _auth_core.is_authenticated
get_auth_client_id = _auth_core.get_auth_client_id
UserStore = _auth_core.UserStore

# compat constants
AUTH_DB_PATH = _auth_core.AUTH_DB_PATH
SESSION_TTL_DAYS = _auth_core.SESSION_TTL_DAYS
SESSION_COOKIE = _auth_core.SESSION_COOKIE
ROLE_ADMIN = _auth_core.ROLE_ADMIN
ROLE_USER = _auth_core.ROLE_USER
ROLE_GUEST = _auth_core.ROLE_GUEST

# compat internal helpers used in tests / monkeypatching
_auth_conn = _auth_core._auth_conn
_hash_password = _auth_core._hash_password
_verify_password = _auth_core._verify_password

__all__ = [
    "AUTH_DB_PATH", "SESSION_TTL_DAYS", "SESSION_COOKIE",
    "ROLE_ADMIN", "ROLE_USER", "ROLE_GUEST",
    "init_auth_db", "create_user", "get_user_by_id", "get_user_by_username",
    "list_users", "update_user_role", "set_user_active", "change_password",
    "create_session", "get_session_user", "invalidate_session", "cleanup_expired_sessions",
    "get_optional_user", "require_login", "require_admin",
    "get_auth_setting", "set_auth_setting", "revoke_session", "get_session",
    "active_session_count", "cleanup_sessions",
    "get_current_user_optional", "get_current_user", "require_auth",
    "is_admin", "is_authenticated", "get_auth_client_id", "UserStore",
    "_auth_conn", "_hash_password", "_verify_password",
]
