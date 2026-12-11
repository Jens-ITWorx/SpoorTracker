"""
SpoorTrack v4 — backend API
===========================
Main applicatie file. API routes zijn opgesplitst in routers/.
- FastAPI serveert de backend API; de Vite/nginx frontend is een aparte laag.
- Achtergrondpoller slaat Belgische treinen op in SQLite.
- Persoonlijke ritten via mail poller of handmatig.
"""
from collections import deque
import hashlib
import logging
import os
import time as _rl_time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from .build_info import VERSION
from .core.router_registry import INACTIVE_ROUTER_MODULES, include_active_routers
from .jobs import create_lifespan
from .logger import setup_logging
from .auth import get_session

setup_logging()
log = logging.getLogger("spoortrack")

BASE_DIR = Path(__file__).parent.parent
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "60"))
SECURE_COOKIES = os.getenv("SECURE_COOKIES", "false").lower() == "true"

# ── FastAPI app ────────────────────────────────────────────────
app = FastAPI(
    title="SpoorTrack",
    version=VERSION,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    description="Persoonlijk NMBS treinvolgsysteem",
    lifespan=create_lifespan(poll_interval=POLL_INTERVAL),
)

# ── CORS ───────────────────────────────────────────────────────
_cors_origins_raw = os.getenv("CORS_ORIGINS", "").strip()
if _cors_origins_raw:
    _cors_origins = [o.strip() for o in _cors_origins_raw.split(",") if o.strip()]
else:
    _cors_origins = [
        "http://localhost:32112",
        "http://127.0.0.1:32112",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

# Compress large JSON payloads (live map/board responses easily reach
# hundreds of KB). Small responses stay uncompressed to avoid overhead.
app.add_middleware(GZipMiddleware, minimum_size=1024)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS", "HEAD"],
    allow_headers=["Content-Type", "X-Client-Id", "X-Webhook-Secret", "Authorization"],
    expose_headers=[
        "X-SpoorTrack-Version",
        "X-Cache-Status",
        "X-Response-Time-ms",
        "Server-Timing",
        "Retry-After",
        "X-Rate-Limit-RPM",
        "X-Rate-Limit-Scope",
        "X-Rate-Limit-Remaining",
    ],
    max_age=600,
)


# ── Rate limiting middleware (Sprint 9.1) ─────────────────────
def _is_ai_endpoint(path: str) -> bool:
    """True voor AI-routes (/api/ai/..., /api/ai-analyse, /api/reports/ai-draft).

    Matcht op padsegmenten i.p.v. een substring, zodat /api/trains, /detail en
    /mail niet onder de strengere AI-limiet vallen.
    """
    return any(seg == "ai" or seg.startswith("ai-") for seg in path.lower().split("/"))


class _RateLimiter:
    """Sliding-window limiter per server-derived client identity."""

    def __init__(self, rpm: int = 120):
        self._rpm = rpm
        self._store: dict[tuple[str, str], deque[float]] = {}
        self._lock = __import__("threading").Lock()
        self._last_prune = 0.0

    def _prune_old(self, timestamps: deque[float], window_start: float) -> None:
        while timestamps and timestamps[0] < window_start:
            timestamps.popleft()

    def _prune_empty_clients(self, now: float, window_start: float) -> None:
        if now - self._last_prune < 60:
            return
        self._last_prune = now
        for client_scope, timestamps in list(self._store.items()):
            self._prune_old(timestamps, window_start)
            if not timestamps:
                self._store.pop(client_scope, None)

    def _scope_for_endpoint(self, endpoint: str) -> str:
        endpoint_lower = endpoint.lower()
        if _is_ai_endpoint(endpoint_lower):
            return "ai"
        if endpoint_lower.startswith("/api/admin") or endpoint_lower.startswith("/api/logs"):
            return "admin"
        return "api"

    def _limit_for_endpoint(self, endpoint: str) -> int:
        scope = self._scope_for_endpoint(endpoint)
        if scope == "ai":
            return max(10, self._rpm // 4)
        if scope == "admin":
            return max(60, self._rpm // 2)
        return self._rpm

    def consume_request(self, client_id: str, endpoint: str = "") -> tuple[bool, int, int]:
        now = _rl_time.time()
        window_start = now - 60
        with self._lock:
            self._prune_empty_clients(now, window_start)
            scope = self._scope_for_endpoint(endpoint)
            timestamps = self._store.setdefault((client_id, scope), deque())
            self._prune_old(timestamps, window_start)
            limit = self._limit_for_endpoint(endpoint)
            if len(timestamps) >= limit:
                return False, limit, 0
            timestamps.append(now)
            remaining = max(0, limit - len(timestamps))
            return True, limit, remaining

    def is_allowed(self, client_id: str, endpoint: str = "") -> bool:
        allowed, _, _ = self.consume_request(client_id, endpoint)
        return allowed

    def stats(self) -> dict:
        with self._lock:
            return {"clients_tracked": len(self._store), "requests_tracked": sum(len(v) for v in self._store.values())}


_rate_limiter = _RateLimiter(rpm=int(os.getenv("RATE_LIMIT_RPM", "120")))
_rate_limit_enabled = os.getenv("ENABLE_RATE_LIMIT", "false").lower() == "true"

if _rate_limit_enabled:
    log.info("Rate limiting enabled: %s requests/minute", _rate_limiter._rpm)
else:
    log.info("Rate limiting is disabled via ENABLE_RATE_LIMIT")


def _rate_limit_client_key(request: Request) -> str:
    """Build a limiter key from server-issued credentials or trusted client IP.

    ``X-Client-Id`` remains a non-security profile hint for legacy guest UX, but
    is intentionally ignored here because callers can rotate it freely.
    """
    token = request.cookies.get("spoortrack_session") or ""
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
    if token:
        try:
            if get_session(token):
                digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
                return f"session:{digest}"
        except Exception:
            log.warning("Session lookup failed while deriving rate-limit identity", exc_info=True)
    ip = request.client.host if request.client else "unknown"
    return f"ip:{ip}"


def _apply_backend_headers(request: Request, response) -> None:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("X-SpoorTrack-Version", VERSION)
    if request.url.path.startswith(("/api/", "/webhook/")) or request.url.path == "/health":
        response.headers.setdefault("Cache-Control", "no-store")


@app.middleware("http")
async def _request_observability_middleware(request: Request, call_next):
    start = _rl_time.perf_counter()
    response = await call_next(request)
    duration_ms = max(0.0, (_rl_time.perf_counter() - start) * 1000)
    response.headers.setdefault("X-Response-Time-ms", f"{duration_ms:.1f}")
    response.headers.setdefault("Server-Timing", f"app;dur={duration_ms:.1f}")
    return response


@app.middleware("http")
async def _security_headers_middleware(request: Request, call_next):
    """Add defensive headers also when the backend is exposed directly.

    Nginx sets the same headers for the packaged frontend container, but local
    dev, API-only deployments and reverse proxies can hit FastAPI directly.
    Keep this conservative: no strict CSP here because API docs and embedded
    Swagger assets need their own rules.
    """
    response = await call_next(request)
    _apply_backend_headers(request, response)
    return response


@app.middleware("http")
async def _rate_limit_middleware(request: Request, call_next):
    endpoint = request.url.path
    rate_limit_skip = (
        request.method == "OPTIONS"
        or endpoint in {"/", "/health", "/openapi.json"}
        or endpoint.startswith(("/api/docs", "/api/redoc", "/docs/"))
    )
    request_rate_limit = None
    request_rate_limit_remaining = None
    request_scope = _rate_limiter._scope_for_endpoint(endpoint)
    if _rate_limit_enabled and not rate_limit_skip:
        client_id = _rate_limit_client_key(request)
        allowed, request_limit, remaining = _rate_limiter.consume_request(client_id, endpoint)
        request_rate_limit = request_limit
        request_rate_limit_remaining = remaining
        if not allowed:
            from fastapi.responses import JSONResponse

            response = JSONResponse(
                {"detail": "Rate limit bereikt. Wacht 60 seconden.", "retry_after": 60},
                status_code=429,
                headers={
                    "Retry-After": "60",
                    "X-Rate-Limit-RPM": str(request_limit),
                    "X-Rate-Limit-Scope": request_scope,
                    "X-Rate-Limit-Remaining": str(remaining),
                },
            )
            _apply_backend_headers(request, response)
            return response
        response = await call_next(request)
    else:
        response = await call_next(request)
    _apply_backend_headers(request, response)
    if _rate_limit_enabled and not rate_limit_skip and "X-Rate-Limit-RPM" not in response.headers:
        response.headers["X-Rate-Limit-RPM"] = str(request_rate_limit or _rate_limiter._limit_for_endpoint(endpoint))
        response.headers["X-Rate-Limit-Scope"] = request_scope
        response.headers["X-Rate-Limit-Remaining"] = str(request_rate_limit_remaining if request_rate_limit_remaining is not None else 0)
    return response


# ── Startup / background jobs ──────────────────────────────────
# ── Routers registreren ────────────────────────────────────────
include_active_routers(app)
# Inactive router modules are intentionally kept out of the runtime registry.
# Keep the inventory explicit in app.core.router_registry so the active API set
# remains predictable and duplicate/legacy entrypoints are not accidentally
# reintroduced.
_ = INACTIVE_ROUTER_MODULES


# ── Backend-only root ──────────────────────────────────────────
@app.get("/", include_in_schema=False)
def root():
    return {
        "service": "spoortracker-backend",
        "status": "ok",
        "docs": "/api/docs",
        "health": "/health",
    }
