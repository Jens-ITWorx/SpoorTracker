"""
Gedeelde FastAPI dependencies voor SpoorTrack routers.
Eén centrale plek voor db, store, auth en helpers.
"""
import hmac
import os, logging
from pathlib import Path
from typing import Optional

from fastapi import Depends, Header, HTTPException, Request

from .traindb import TrainDB
from .store import TripStore
from .profile_store import ProfileStore, sanitize_client_id
from .config import now_bel, ts_to_bel, ts_to_bel_hhmm, DATA_DIR, resolve_data_dir
from .db.startup_guard import assert_existing_sqlite_readable, verify_train_schema
from .auth import (
    get_optional_user, require_login, require_admin, require_auth,
    get_optional_user as optional_auth,
    SESSION_COOKIE, ROLE_ADMIN, ROLE_USER,
)

log = logging.getLogger("spoortrack")

# ── Gedeelde instanties (eenmalig bij startup) ────────────────
_DATA_DIR = str(resolve_data_dir())
# Refuse to let the legacy TrainDB corruption fallback silently replace a
# malformed persistent database with a fresh empty one.
assert_existing_sqlite_readable(Path(_DATA_DIR) / "trains.db")
traindb = TrainDB(data_dir=_DATA_DIR)
# Migration bookkeeping alone is insufficient because historical migrations
# tolerated duplicate-column errors broadly. Verify the actual runtime schema.
verify_train_schema(traindb)
store = TripStore(data_dir=_DATA_DIR)
profile_store = ProfileStore(data_dir=_DATA_DIR)

WEBHOOK_SECRET       = os.getenv("WEBHOOK_SECRET", "")
AI_ANALYSIS_SECRET   = os.getenv("AI_ANALYSIS_SECRET", WEBHOOK_SECRET)
ALLOW_INSECURE_NO_AUTH = os.getenv("ALLOW_INSECURE_NO_AUTH", "false").lower() == "true"
DEFAULT_CLIENT_ID    = os.getenv("DEFAULT_CLIENT_ID", "default")

ALLOWED_SENDERS = [
    "belgiantrain.be", "b-europe.com", "nmbs.be", "sncb.be",
    "thalys.com", "eurostar.com", "sales.belgiantrain.be",
]

# ── FastAPI dependency functies ────────────────────────────────
def get_client_id(request: Request, x_client_id: Optional[str] = Header(None)) -> str:
    """Return a server-controlled ownership key.

    Authenticated profiles always live below ``user:<id>``. Anonymous callers
    are forced into the separate ``guest:`` namespace, so a client-controlled
    X-Client-Id can never select an authenticated user's profile key.
    """
    user = get_optional_user(request)
    if user and user.get("id") is not None:
        return sanitize_client_id(f"user:{user['id']}")
    guest_hint = sanitize_client_id(x_client_id or DEFAULT_CLIENT_ID)
    if guest_hint.startswith("user:"):
        guest_hint = guest_hint.replace(":", "_", 1)
    return sanitize_client_id(f"guest:{guest_hint}")


def _secret_required(configured_secret: str, provided_secret: str) -> bool:
    if not configured_secret or not provided_secret:
        return False
    return hmac.compare_digest(configured_secret, provided_secret)


def verify_secret(x_webhook_secret: Optional[str] = Header(None)):
    if ALLOW_INSECURE_NO_AUTH:
        return
    if not _secret_required(WEBHOOK_SECRET, x_webhook_secret or ""):
        raise HTTPException(403, "Ongeldige webhook secret")


def verify_ai_secret(
    x_webhook_secret: Optional[str] = Header(None),
    x_ai_secret:      Optional[str] = Header(None),
):
    if ALLOW_INSECURE_NO_AUTH:
        return
    val = x_ai_secret or x_webhook_secret or ""
    if not _secret_required(AI_ANALYSIS_SECRET, val):
        raise HTTPException(403, "Ongeldige AI secret")


def sender_allowed(sender: str) -> bool:
    domain = sender.split("@")[-1].lower().strip()
    return any(domain == s or domain.endswith("." + s) for s in ALLOWED_SENDERS)


# Extra dependency helpers
def get_db():
    return traindb


def get_store():
    return store


def get_profile_store():
    return profile_store
