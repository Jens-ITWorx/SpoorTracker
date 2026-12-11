"""SpoorTrack — Auth router."""
import logging
import os
import collections as _rl_col
import threading
import time as _time_module
from datetime import datetime, timezone, date
from typing import Optional

from fastapi import APIRouter, Request, Response, HTTPException, Depends, Cookie

from ..auth import (
    SESSION_COOKIE,
    UserStore,
    create_session,
    get_current_user, get_current_user_optional,
    revoke_session,
)
from ..deps import verify_secret, sender_allowed
from ..parser import parse_nmbs_mail
from ..services.external_service import enrich_mail_trip_delay
from ..services.mail_import_service import import_mail_trip, resolve_mail_import_user
from ..presenters import auth_presenter

log = logging.getLogger("spoortrack")
router = APIRouter()
SECURE_COOKIES = os.getenv("SECURE_COOKIES", "false").lower() == "true"
_LOGIN_WINDOW_S = 60 * 5
_LOGIN_MAX_ATTEMPTS = 10
_login_attempts: dict[str, list[tuple[float, str]]] = {}
_login_lock = threading.Lock()
user_store = UserStore()

# ── Rate limiting ─────────────────────────────────────────────
class _RateLimiter:
    """Token bucket per client-id voor API-endpoints."""
    def __init__(self, rpm: int = 120):
        self._rpm   = rpm
        self._store: dict[str, list] = _rl_col.defaultdict(list)
        self._lock  = threading.Lock()

    def is_allowed(self, client_id: str, endpoint: str = "") -> bool:
        limit = max(10, self._rpm // 4) if "ai" in endpoint or "admin" in endpoint else self._rpm
        now = _time_module.time()
        window_start = now - 60
        with self._lock:
            timestamps = self._store[client_id]
            while timestamps and timestamps[0] < window_start:
                timestamps.pop(0)
            if len(timestamps) >= limit:
                return False
            timestamps.append(now)
            return True

    def stats(self) -> dict:
        with self._lock:
            return {"clients_tracked": len(self._store)}



def _consume_login_attempt(ip: str, username: str) -> bool:
    """Atomically check and record one login attempt for an IP."""
    now = _time_module.time()
    cutoff = now - _LOGIN_WINDOW_S
    with _login_lock:
        attempts = [t for t in _login_attempts.get(ip, []) if t[0] > cutoff]
        if len(attempts) >= _LOGIN_MAX_ATTEMPTS:
            _login_attempts[ip] = attempts
            return False
        attempts.append((now, username))
        _login_attempts[ip] = attempts
        if len(_login_attempts) > 500:
            stale_ips = [
                key for key, values in _login_attempts.items()
                if not values or values[-1][0] <= cutoff
            ]
            for key in stale_ips:
                _login_attempts.pop(key, None)
        return True


def _extract_user_id(user: dict) -> int:
    uid = user.get("user_id", user.get("id"))
    if uid is None:
        raise HTTPException(401, "Sessie ongeldig")
    try:
        return int(uid)
    except (TypeError, ValueError) as exc:
        raise HTTPException(401, "Sessie ongeldig") from exc


@router.post("/api/auth/login")
async def login(request: Request, response: Response):
    """Login met username/password en zet een HttpOnly server-side sessiecookie."""
    if not user_store:
        raise HTTPException(503, "Gebruikersbeheer niet beschikbaar")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Ongeldige JSON body")

    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    if not username or not password:
        raise HTTPException(422, "username en password zijn verplicht")

    ip = (request.client.host if request.client else "unknown")
    if not _consume_login_attempt(ip, username):
        raise HTTPException(429, "Te veel inlogpogingen. Wacht 5 minuten.")

    user = user_store.authenticate(username, password, ip=ip)
    if not user:
        raise HTTPException(401, "Ongeldige gebruikersnaam of wachtwoord")

    token = create_session(
        user["user_id"],
        ip=ip,
        ua=(request.headers.get("user-agent") or "")[:500] or None,
    )
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        path="/",
        max_age=30 * 24 * 3600,
        secure=SECURE_COOKIES,
    )
    return auth_presenter.format_login_response({
        "ok": True,
        "user": {
            "id": user["user_id"],
            "username": user["username"],
            "role": user["role"],
            "display_name": user.get("display_name") or user["username"],
        }
    })


@router.post("/api/auth/logout")
async def logout(response: Response,
                 st_session: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE)):
    if st_session:
        revoke_session(st_session)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return auth_presenter.format_password_change_response({"ok": True})


@router.get("/api/auth/me")
async def get_me(user: dict | None = Depends(get_current_user_optional)):
    if not user:
        return auth_presenter.format_auth_me({"authenticated": False, "role": "guest"})
    user_id = _extract_user_id(user)
    return auth_presenter.format_auth_me({
        "authenticated": True,
        "user_id": user_id,
        "username": user["username"],
        "role": user["role"],
        "display_name": user.get("display_name") or user["username"],
    })


@router.post("/api/auth/change-password")
async def change_password(request: Request,
                          response: Response,
                          user: dict = Depends(get_current_user)):
    """Wijzig eigen wachtwoord en trek alle bestaande sessies in."""
    if not user_store:
        raise HTTPException(503, "Gebruikersbeheer niet beschikbaar")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Ongeldige JSON body")

    current_pw = body.get("current_password") or ""
    new_pw = body.get("new_password") or ""
    uid = _extract_user_id(user)
    ok = user_store.authenticate(user["username"], current_pw)
    if not ok:
        raise HTTPException(401, "Huidig wachtwoord incorrect")
    try:
        user_store.change_password(uid, new_pw)
    except ValueError as e:
        raise HTTPException(422, str(e))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return auth_presenter.format_logout_response({"ok": True, "reauth_required": True})


@router.post("/webhook/mail", dependencies=[Depends(verify_secret)])
async def receive_mail(request: Request):
    """Import an NMBS mail into exactly one canonical user's personal trips."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "Ongeldige JSON")

    sender = (payload.get("from") or "").lower()
    subject = payload.get("subject") or ""
    body = payload.get("body") or payload.get("bodyHtml") or payload.get("bodyText") or ""
    received = payload.get("receivedAt") or datetime.now(timezone.utc).isoformat()
    mailbox = payload.get("mailbox") or os.getenv("USER_EMAIL", "")

    if not sender_allowed(sender):
        return auth_presenter.format_mail_hook_response({"status": "ignored", "reason": "sender_not_whitelisted"})

    owner = resolve_mail_import_user(mailbox)
    if not owner:
        raise HTTPException(
            409,
            "Mailimport-owner is ambigu of ontbreekt. Configureer MAIL_IMPORT_USER_ID of koppel USER_EMAIL aan exact één actief account.",
        )

    trips = parse_nmbs_mail(body=body, subject=subject, received_at=received)
    if not trips:
        return auth_presenter.format_mail_hook_response({"status": "no_trips_found", "parsed": 0})

    today, saved = date.today().isoformat(), []
    for trip in trips:
        trip.setdefault("source", "email")
        trip = await enrich_mail_trip_delay(trip, today_iso=today)
        saved.append(import_mail_trip(owner["id"], trip))

    return auth_presenter.format_mail_hook_response({
        "status": "ok",
        "parsed": len(saved),
        "owner_user_id": int(owner["id"]),
        "trips": saved,
    })
