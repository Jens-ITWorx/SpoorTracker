"""
SpoorTrack Mail Poller — ingebouwd in de hoofdapp
==================================================
Pollt Microsoft 365 mailbox via Graph API en stuurt NMBS-mails
door naar de eigen webhook. Draait als asyncio-taak naast de FastAPI server.

Wordt enkel gestart als TENANT_ID, CLIENT_ID, CLIENT_SECRET en USER_EMAIL aanwezig zijn
en de mailbox fail-closed aan exact één actieve SpoorTracker-gebruiker kan worden gekoppeld.
"""
import os, json, logging, asyncio
from email.utils import parseaddr
from datetime import datetime, timezone, timedelta
from pathlib import Path

import httpx

from .config import DATA_DIR
from .integrations.http_clients import shared_client
from .services.mail_import_service import resolve_mail_import_user

log = logging.getLogger("spoortrack.mailpoller")

ALLOWED_SENDERS = [
    "belgiantrain.be", "b-europe.com", "nmbs.be", "sncb.be",
    "thalys.com", "eurostar.com", "sales.belgiantrain.be",
]

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
_token_cache: dict = {}
_MAX_SEEN_MAILS = 10_000


def _client() -> httpx.AsyncClient:
    return shared_client("mailpoller", timeout=15)


async def _get_token(tenant_id: str, client_id: str, client_secret: str) -> str:
    now = __import__('time').time()
    if _token_cache.get("expires_at", 0) > now + 60:
        return _token_cache["token"]
    r = await _client().post(
        f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token",
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": "https://graph.microsoft.com/.default",
        },
    )
    r.raise_for_status()
    data = r.json()
    _token_cache["token"] = data["access_token"]
    _token_cache["expires_at"] = now + data["expires_in"]
    return _token_cache["token"]


async def _graph_get(path: str, params: dict, token: str) -> dict:
    r = await _client().get(
        f"{GRAPH_BASE}{path}",
        headers={"Authorization": f"Bearer {token}"},
        params=params,
    )
    r.raise_for_status()
    return r.json()


async def _fetch_recent_mails(user_email: str, token: str, since_minutes: int) -> list:
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=since_minutes)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    data = await _graph_get(
        f"/users/{user_email}/mailFolders/inbox/messages",
        params={
            "$select": "id,subject,from,receivedDateTime,body",
            "$top": "25",
            "$orderby": "receivedDateTime desc",
            "$filter": f"receivedDateTime ge {cutoff}",
        },
        token=token,
    )
    return data.get("value", [])


def _sender_allowed(sender: str) -> bool:
    addr = parseaddr(sender)[1].lower().strip()
    if '@' not in addr:
        return False
    domain = addr.split('@', 1)[1]
    return any(domain == allowed or domain.endswith('.' + allowed) for allowed in ALLOWED_SENDERS)


def _mail_sender(mail: dict) -> str:
    return (mail.get('from', {}).get('emailAddress', {}).get('address') or '').lower()


async def _forward(mail: dict, webhook_url: str, webhook_secret: str, mailbox_email: str) -> bool:
    sender = _mail_sender(mail)
    if not _sender_allowed(sender):
        return False
    headers = {"Content-Type": "application/json"}
    if webhook_secret:
        headers["X-Webhook-Secret"] = webhook_secret
    r = await _client().post(
        webhook_url,
        json={
            "from": sender,
            "mailbox": mailbox_email,
            "subject": mail.get("subject", ""),
            "body": mail.get("body", {}).get("content", ""),
            "receivedAt": mail.get("receivedDateTime", ""),
        },
        headers=headers,
    )
    if r.status_code == 200:
        parsed = r.json().get("parsed", 0)
        log.info("✓ '%s' → %s rit(ten)", mail.get('subject', ''), parsed)
        return True
    log.warning("Webhook %s: %s", r.status_code, r.text[:200])
    return False


def _load_seen(path: Path) -> set[str]:
    if not path.exists():
        return set()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {str(item) for item in raw if item}
    except Exception as exc:
        log.warning("seen_mails.json niet leesbaar; start met lege dedupe-set: %s", exc)
        return set()


def _persist_seen(path: Path, seen: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Graph only fetches a bounded recent window; retaining a bounded set keeps
    # the file from growing indefinitely without affecting practical dedupe.
    values = list(seen)
    if len(values) > _MAX_SEEN_MAILS:
        values = values[-_MAX_SEEN_MAILS:]
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(values), encoding="utf-8")
    os.replace(tmp, path)


async def run_mailpoller(interval: int = 60):
    tenant_id = os.getenv("TENANT_ID", "")
    client_id = os.getenv("CLIENT_ID", "")
    client_secret = os.getenv("CLIENT_SECRET", "")
    user_email = os.getenv("USER_EMAIL", "")
    webhook_secret = os.getenv("WEBHOOK_SECRET", "")
    data_dir = DATA_DIR

    webhook_url = os.getenv("WEBHOOK_URL", "http://127.0.0.1:8501/webhook/mail")

    if not all([tenant_id, client_id, client_secret, user_email]):
        log.info("Mail poller uitgeschakeld (TENANT_ID/CLIENT_ID/CLIENT_SECRET/USER_EMAIL niet ingesteld)")
        return

    owner = resolve_mail_import_user(user_email)
    if not owner:
        log.error(
            "Mail poller uitgeschakeld: mailbox %s kan niet eenduidig aan een actieve gebruiker worden gekoppeld. "
            "Configureer MAIL_IMPORT_USER_ID of zet USER_EMAIL op het e-mailadres van exact één account.",
            user_email,
        )
        return

    seen_file = Path(data_dir) / "seen_mails.json"
    seen = _load_seen(seen_file)

    log.info("Mail poller gestart — %s → user:%s, interval %ss", user_email, owner.get("id"), interval)
    first_run = True
    auth_backoff = 60

    while True:
        try:
            token = await _get_token(tenant_id, client_id, client_secret)
            since = 1440 if first_run else max(5, (interval * 2) // 60 + 5)
            mails = await _fetch_recent_mails(user_email, token, since)

            new_count = 0
            changed_seen = False
            for mail in mails:
                mid = str(mail.get("id") or "")
                if not mid or mid in seen:
                    continue

                # Non-rail mail is intentionally ignored permanently. A valid
                # rail mail is marked seen only after the webhook succeeds, so
                # transient backend/config errors are retried instead of lost.
                if not _sender_allowed(_mail_sender(mail)):
                    seen.add(mid)
                    changed_seen = True
                    continue

                if await _forward(mail, webhook_url, webhook_secret, user_email):
                    seen.add(mid)
                    changed_seen = True
                    new_count += 1

            if changed_seen or not seen_file.exists():
                _persist_seen(seen_file, seen)

            if first_run:
                log.info("Eerste run: %s mails bekeken, %s doorgestuurd", len(mails), new_count)
                first_run = False
            elif new_count:
                log.info("%s nieuwe mail(s) verwerkt", new_count)

            auth_backoff = 60

        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            body = e.response.text[:200]
            if status in (400, 401):
                auth_backoff = min(auth_backoff * 2, 3600)
                log.error("Graph API %s: %s — volgende poging over %ss", status, body, auth_backoff)
                await asyncio.sleep(auth_backoff)
                continue
            log.error("Graph API %s: %s", status, body)
        except asyncio.CancelledError:
            log.info("Mail poller gestopt")
            return
        except Exception as e:
            log.error("Mail poller fout: %s", e)

        await asyncio.sleep(interval)


def create_mailpoller_task(interval: int = 60):
    """Start de mail poller als lifespan-managed asyncio-taak."""
    return asyncio.create_task(run_mailpoller(interval))


async def stop_mailpoller_task(task):
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
