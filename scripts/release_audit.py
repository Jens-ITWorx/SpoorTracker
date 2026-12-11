#!/usr/bin/env python3
"""Release-readiness audit for SpoorTracker.

This script is intentionally dependency-light and safe to run before creating a
release zip. It checks for source-tree artifacts, stale hardcoded local targets,
legacy shadow modules, duplicate FastAPI method/path registrations, and critical
runtime endpoint sanity through FastAPI's TestClient.
"""
from __future__ import annotations

import atexit
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from cleanup_artifacts import remove_artifacts
except ImportError:  # pragma: no cover - direct module fallback
    remove_artifacts = None
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "spoortracker-backend"
FORBIDDEN_PATHS = [
    REPO_ROOT / ".env",
    REPO_ROOT / "package-lock.json",
    REPO_ROOT / "dist",
    REPO_ROOT / ".vite-build",
    REPO_ROOT / "app",
    REPO_ROOT / "dazzling-griffin-slide",
    REPO_ROOT / ".dyad",
    REPO_ROOT / ".vs",
    REPO_ROOT / ".claude",
    REPO_ROOT / "src" / "components" / "visual-polish.tsx",
    REPO_ROOT / "src" / "components" / "visual-polish.css",
    # Legacy one-page/Dyad shell artifacts from the pre-router frontend.
    REPO_ROOT / "src" / "components" / "layout" / "AppShell.tsx",
    REPO_ROOT / "src" / "components" / "layout" / "Header.tsx",
    REPO_ROOT / "src" / "components" / "layout" / "MobileNav.tsx",
    REPO_ROOT / "src" / "components" / "dashboard" / "NationalBoard.tsx",
    REPO_ROOT / "src" / "pages" / "Dashboard.tsx",
    REPO_ROOT / "src" / "pages" / "PlannerView.tsx",
    REPO_ROOT / "src" / "pages" / "KaartView.tsx",
    REPO_ROOT / "src" / "pages" / "RapportView.tsx",
    REPO_ROOT / "src" / "pages" / "PersonalView.tsx",
    REPO_ROOT / "src" / "pages" / "StoringenView.tsx",
    REPO_ROOT / "src" / "pages" / "HistoriekView.tsx",
    REPO_ROOT / "src" / "pages" / "MetricsView.tsx",
    REPO_ROOT / "src" / "hooks" / "useNationalBoard.ts",
    REPO_ROOT / "src" / "services" / "national.ts",
    REPO_ROOT / "src" / "services" / "personal.ts",
    # Legacy static/Dyad generated artifacts that are not used by the Vite app.
    REPO_ROOT / "nginx",
    REPO_ROOT / "static",
    REPO_ROOT / "mailpoller",
    REPO_ROOT / "scripts" / "cleanup-generator-artifacts.py",
    REPO_ROOT / "devserver.py",
    REPO_ROOT / "vercel.json",
    REPO_ROOT / "backfill.sh",
    REPO_ROOT / "src" / "components" / "made-with-dyad.tsx",
    REPO_ROOT / "src" / "components" / "station" / "StationDetailSheet.tsx",
    REPO_ROOT / "src" / "components" / "disruptions" / "DisruptionsList.tsx",
    REPO_ROOT / "src" / "services" / "api.ts",
    REPO_ROOT / "src" / "services" / "planner.ts",
    REPO_ROOT / "src" / "hooks" / "usePlanner.ts",
    REPO_ROOT / "src" / "hooks" / "usePersonal.ts",
    # Legacy backend static/mailpoller artifacts that are not part of the
    # active Docker/Vite deployment.
    BACKEND_ROOT / "static",
    BACKEND_ROOT / "app" / "static",
    BACKEND_ROOT / "mailpoller",
    BACKEND_ROOT / "backfill.sh",

]
FORBIDDEN_FILE_PATTERNS = [
    re.compile(r"__pycache__"),
    re.compile(r"\.pyc$"),
    re.compile(r"\.pytest_cache"),
    re.compile(r"\.db(?:$|[.-])"),
    re.compile(r"\.sqlite3?$"),
    re.compile(r"\.log$"),
    re.compile(r"^test-results/"),
    re.compile(r"^playwright-report/"),
]
PRIVATE_REFERENCE_PATTERNS = {
    "RFC1918 address": re.compile(
        r"(?<![0-9])(?:10\.(?:[0-9]{1,3}\.){2}[0-9]{1,3}|"
        r"192\.168\.(?:[0-9]{1,3}\.)[0-9]{1,3}|"
        r"172\.(?:1[6-9]|2[0-9]|3[01])\.(?:[0-9]{1,3}\.)[0-9]{1,3})(?![0-9])"
    ),
    "Windows user path": re.compile(r"[A-Za-z]:\\Users\\[^\\\s]+", re.IGNORECASE),
    "Unix user path": re.compile(r"/(?:home|Users)/[^/\s]+"),
    "private Gitea storage path": re.compile(r"/mnt/user/appdata/" + "gitea", re.IGNORECASE),
}
EXPECTED_SW_CACHE = "spoortracker-v86-stitch-transplant"
CRITICAL_ENDPOINTS = [
    "/health",
    "/api/auth/me",
    "/api/realtime/status",
    "/api/realtime/observability",
    "/api/map/live?limit=5",
    "/api/board/national?limit=5",
    "/api/stations-list",
    "/api/station-search?q=bru",
    "/api/belgium-border",
    "/api/rapport?days=30",
    "/api/reports/network?days=30",
    "/api/reports/delays?days=30",
    "/api/reports/train-types?days=30",
    "/api/user/trips",
    "/api/user/favorites",
    "/api/datahub/status",
]
USER_AUTH_ENDPOINTS = {
    "/api/reports/network?days=30",
    "/api/reports/delays?days=30",
    "/api/reports/train-types?days=30",
}
ADMIN_AUTH_ENDPOINTS = {"/api/datahub/status"}
OPTIONAL_AUTH_ENDPOINTS = (
    "/api/auth/me",
    "/api/user/trips",
    "/api/user/favorites",
)


def _relative(path: Path) -> str:
    try:
        return path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _temporary_data_dir(prefix: str) -> str:
    path = Path(tempfile.mkdtemp(prefix=prefix))
    atexit.register(shutil.rmtree, path, True)
    return str(path)


def _is_git_ignored(path: Path) -> bool:
    if not (REPO_ROOT / ".git").exists():
        return False
    result = subprocess.run(
        ["git", "check-ignore", "-q", _relative(path)],
        cwd=REPO_ROOT,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def _iter_repo_paths():
    """Yield source paths without descending into VCS or dependency trees."""
    for root, dir_names, file_names in os.walk(REPO_ROOT, topdown=True):
        dir_names[:] = [name for name in dir_names if name not in {".git", "node_modules"}]
        yield from (Path(root) / name for name in dir_names)
        yield from (Path(root) / name for name in file_names)


def _tracked_files() -> list[Path]:
    if not (REPO_ROOT / ".git").exists():
        manifest_path = REPO_ROOT / "MIRROR_EXPORT_MANIFEST.json"
        if not manifest_path.is_file():
            raise RuntimeError("release audit requires Git metadata or an export manifest")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        records = manifest.get("source_files", []) + manifest.get("generated_files", [])
        paths = [REPO_ROOT / record["path"] for record in records if isinstance(record, dict) and record.get("path")]
        paths.append(manifest_path)
        return paths
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=REPO_ROOT,
        check=True,
        stdout=subprocess.PIPE,
    )
    return [REPO_ROOT / item.decode("utf-8") for item in result.stdout.split(b"\0") if item]


def check_artifacts() -> list[str]:
    offenders: list[str] = []
    for path in FORBIDDEN_PATHS:
        if path.exists():
            if path == REPO_ROOT / ".env" and _is_git_ignored(path):
                continue
            offenders.append(_relative(path))

    for path in _tracked_files():
        rel = _relative(path)
        if any(pattern.search(rel) for pattern in FORBIDDEN_FILE_PATTERNS):
            offenders.append(rel)
    return sorted(set(offenders))


def check_hardcoded_lan() -> list[str]:
    offenders: list[str] = []
    for path in _tracked_files():
        try:
            if path.is_symlink() or not path.is_file():
                continue
            raw = path.read_bytes()
        except OSError:
            continue
        if b"\0" in raw:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        matched = [label for label, pattern in PRIVATE_REFERENCE_PATTERNS.items() if pattern.search(text)]
        if matched:
            offenders.append(f"{_relative(path)} ({', '.join(matched)})")
    return sorted(set(offenders))


def _find_route_duplicates(app: Any) -> list[str]:
    """Inspect direct and lazily included FastAPI routes for collisions."""
    seen: dict[tuple[str, str], str] = {}
    duplicates: list[str] = []
    for registered_route in app.routes:
        # FastAPI 0.134+ bewaart included APIRouters als lazy wrappers. Alleen
        # app.routes doorlopen controleert dan vooral frameworkroutes en mist
        # vrijwel alle API-registraties. De effectieve contexts bevatten de
        # volledig opgeloste paden en methodes die de runtime werkelijk inzet.
        effective_contexts = getattr(registered_route, "effective_route_contexts", None)
        routes = effective_contexts() if callable(effective_contexts) else (registered_route,)
        for route in routes:
            path = getattr(route, "path", None)
            methods = getattr(route, "methods", None) or []
            endpoint = getattr(route, "endpoint", None)
            module = getattr(endpoint, "__module__", "unknown") if endpoint else "unknown"
            qualname = getattr(endpoint, "__qualname__", "") if endpoint else ""
            owner = f"{module}.{qualname}" if qualname else module
            if not path:
                continue
            for method in sorted(methods):
                if method in {"HEAD", "OPTIONS"}:
                    continue
                key = (method, path)
                previous = seen.get(key)
                if previous is not None:
                    duplicates.append(f"{method} {path}: {previous} / {owner}")
                seen[key] = owner
    return duplicates


def check_route_duplicates() -> list[str]:
    sys.path.insert(0, str(BACKEND_ROOT))
    os.environ["SPOORTRACK_DATA_DIR"] = _temporary_data_dir("spoortracker-release-audit-")
    os.environ["SPOORTRACK_DISABLE_BACKGROUND_JOBS"] = "true"
    os.environ["LOG_LEVEL"] = "CRITICAL"
    from app.main import app  # noqa: WPS433

    return _find_route_duplicates(app)


def check_runtime_smoke() -> dict[str, Any]:
    sys.path.insert(0, str(BACKEND_ROOT))
    smoke_data_dir = Path(_temporary_data_dir("spoortracker-release-smoke-"))
    os.environ["SPOORTRACK_DATA_DIR"] = str(smoke_data_dir)
    os.environ["SPOORTRACK_DISABLE_BACKGROUND_JOBS"] = "true"
    os.environ["LOG_LEVEL"] = "CRITICAL"
    from fastapi.testclient import TestClient  # noqa: WPS433
    from app import auth as auth_mod  # noqa: WPS433
    from app.main import app  # noqa: WPS433

    results: dict[str, Any] = {}

    def valid_belgian_position(item: Any) -> bool:
        if not isinstance(item, dict):
            return False
        try:
            lat = float(item.get("lat"))
            lon = float(item.get("lon"))
        except Exception:
            return False
        if lat == 0 and lon == 0:
            return False
        return 49.0 <= lat <= 52.3 and 2.0 <= lon <= 6.8

    def optional_auth_contract_issues(endpoint: str, payload: Any, auth_role: str) -> list[str]:
        if endpoint not in OPTIONAL_AUTH_ENDPOINTS:
            return []
        if not isinstance(payload, dict):
            return ["optional-auth endpoint did not return a JSON object"]
        if endpoint == "/api/auth/me":
            expected_authenticated = auth_role == "user"
            issues = []
            if payload.get("authenticated") is not expected_authenticated:
                issues.append(f"authenticated must be {str(expected_authenticated).lower()}")
            expected_role = "user" if expected_authenticated else "guest"
            if payload.get("role") != expected_role:
                issues.append(f"role must be {expected_role}")
            return issues

        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        filters = meta.get("filters") if isinstance(meta.get("filters"), dict) else {}
        issues = []
        if payload.get("error") is not None:
            issues.append("optional-auth envelope contains an error")
        if auth_role == "public":
            if payload.get("data") != [] or meta.get("count") != 0:
                issues.append("guest envelope must contain an empty data list and zero count")
            if meta.get("source") != "guest" or filters.get("guest") is not True:
                issues.append("guest envelope must identify the guest source and filter")
        elif meta.get("source") != "db" or filters.get("guest") is True:
            issues.append("authenticated envelope must use the database-backed user path")
        return issues

    original_auth_db_path = auth_mod.AUTH_DB_PATH
    auth_mod.AUTH_DB_PATH = str(smoke_data_dir / "auth.db")
    try:
        auth_mod.init_auth_db()
        user = auth_mod.create_user(
            "release-audit-user",
            secrets.token_urlsafe(24),
            role=auth_mod.ROLE_USER,
        )
        admin = auth_mod.create_user(
            "release-audit-admin",
            secrets.token_urlsafe(24),
            role=auth_mod.ROLE_ADMIN,
        )
        sessions = {
            "user": auth_mod.create_session(user["id"]),
            "admin": auth_mod.create_session(admin["id"]),
        }

        with TestClient(app) as client:
            runtime_cases = [(endpoint, endpoint, None) for endpoint in CRITICAL_ENDPOINTS]
            runtime_cases.extend(
                (f"{endpoint} [authenticated]", endpoint, "user")
                for endpoint in OPTIONAL_AUTH_ENDPOINTS
            )
            for result_key, endpoint, forced_auth_role in runtime_cases:
                auth_role = (
                    forced_auth_role
                    or (
                        "admin"
                        if endpoint in ADMIN_AUTH_ENDPOINTS
                        else "user"
                        if endpoint in USER_AUTH_ENDPOINTS
                        else "public"
                    )
                )
                if auth_role == "public":
                    client.cookies.delete(auth_mod.SESSION_COOKIE)
                else:
                    client.cookies.set(auth_mod.SESSION_COOKIE, sessions[auth_role])

                response = client.get(endpoint)
                payload: Any
                try:
                    payload = response.json()
                except Exception:  # pragma: no cover - defensive audit output
                    payload = response.text[:200]
                ok = response.status_code == 200
                checks: list[str] = []
                if not ok:
                    checks.append(f"expected HTTP 200, got {response.status_code}")
                optional_auth_issues = optional_auth_contract_issues(endpoint, payload, auth_role)
                if optional_auth_issues:
                    ok = False
                    checks.extend(optional_auth_issues)
                if endpoint.startswith("/api/map/live") and isinstance(payload, dict):
                    stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
                    missing_stats = [
                        key
                        for key in ("visible_train_count", "active_train_count", "raw_source_count")
                        if key not in stats
                    ]
                    if missing_stats:
                        ok = False
                        checks.append("missing canonical live-map stats: " + ",".join(missing_stats))
                    trains = payload.get("trains") if isinstance(payload.get("trains"), list) else []
                    invalid_positions = [train.get("id") for train in trains if not valid_belgian_position(train)]
                    if invalid_positions:
                        ok = False
                        checks.append("invalid live-map coordinates: " + ",".join(map(str, invalid_positions[:5])))
                    visible_count = int(stats.get("visible_train_count") or 0)
                    payload_count = int(payload.get("count") or 0)
                    if payload_count != visible_count:
                        ok = False
                        checks.append(f"payload count {payload_count} != visible_train_count {visible_count}")
                if endpoint == "/api/belgium-border" and isinstance(payload, dict):
                    coords = payload.get("coords") if isinstance(payload.get("coords"), list) else []
                    if len(coords) < 4:
                        ok = False
                        checks.append("Belgium outline has fewer than four coordinate pairs")
                    elif any(
                        not isinstance(pair, list)
                        or len(pair) < 2
                        or not valid_belgian_position({"lat": pair[0], "lon": pair[1]})
                        for pair in coords
                    ):
                        ok = False
                        checks.append("Belgium outline contains invalid latitude/longitude pairs")

                results[result_key] = {
                    "status": response.status_code,
                    "ok": ok,
                    "auth": auth_role,
                    "keys": sorted(payload.keys())[:12] if isinstance(payload, dict) else [],
                }
                if checks:
                    results[result_key]["checks"] = checks
    finally:
        auth_mod.AUTH_DB_PATH = original_auth_db_path
    return results


def check_frontend_runtime_hygiene() -> list[str]:
    issues: list[str] = []
    index_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8", errors="ignore")
    sw_js = (REPO_ROOT / "public" / "sw.js").read_text(encoding="utf-8", errors="ignore")
    nginx_conf = (REPO_ROOT / "nginx.conf").read_text(encoding="utf-8", errors="ignore")

    if 'rel="manifest"' not in index_html:
        issues.append("index.html mist rel=manifest")
    if "navigator.serviceWorker.register('/sw.js')" not in (REPO_ROOT / "src" / "main.tsx").read_text(encoding="utf-8", errors="ignore"):
        issues.append("service worker wordt niet geregistreerd in productie")
    if EXPECTED_SW_CACHE not in sw_js:
        issues.append("service worker cacheversie is niet op releaseversie R85 gezet")
    for marker in ["/api/", "/ws/", "/health", "/webhook/"]:
        if marker not in sw_js:
            issues.append(f"service worker sluit runtimepad {marker} niet expliciet uit")
    for header in ["X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy"]:
        if header not in nginx_conf:
            issues.append(f"nginx mist security header {header}")
    if "location = /sw.js" not in nginx_conf or "no-cache" not in nginx_conf:
        issues.append("nginx zet geen expliciete no-cache voor sw.js")
    if "viewport-fit=cover" not in index_html or "apple-mobile-web-app-capable" not in index_html:
        issues.append("index.html mist mobiele PWA viewport/apple metadata")
    if "favicon.svg" not in sw_js:
        issues.append("service worker cachet favicon.svg niet mee")
    if "oldSpoorCaches.length > 0" not in sw_js or "previousCaches" not in sw_js:
        issues.append("service worker toont update-event mogelijk ook bij eerste installatie")
    return issues


def check_hidden_operational_hygiene() -> list[str]:
    issues: list[str] = []
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8", errors="ignore")
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8", errors="ignore")
    manifest = (REPO_ROOT / "public" / "manifest.json").read_text(encoding="utf-8", errors="ignore")
    sw_js = (REPO_ROOT / "public" / "sw.js").read_text(encoding="utf-8", errors="ignore")
    nginx_conf = (REPO_ROOT / "nginx.conf").read_text(encoding="utf-8", errors="ignore")
    nginx_example = (REPO_ROOT / "nginx.conf.example").read_text(encoding="utf-8", errors="ignore")

    if "PORT      ?= 1201" not in makefile or "BACKEND_URL ?= http://$(HOST):8501" not in makefile:
        issues.append("Makefile gebruikt niet de huidige frontend/backend poorten")
    if "$(BACKEND_URL)/openapi.json" not in makefile:
        issues.append("Makefile api-routes leest nog de HTML docs in plaats van openapi.json")
    if "release-audit" not in makefile or "smoke:" not in makefile:
        issues.append("Makefile mist release-audit/smoke doelen")
    if "condition: service_healthy" not in compose:
        issues.append("docker-compose start frontend zonder backend health dependency")
    if "SpoorTracker" not in manifest:
        issues.append("PWA manifest gebruikt niet de finale appnaam SpoorTracker")
    if "Promise.allSettled" not in sw_js or "status: 503" not in sw_js:
        issues.append("service worker heeft geen robuuste offline fallback/install tolerantie")
    if "location /assets/" not in nginx_conf or "max-age=31536000" not in nginx_conf:
        issues.append("nginx mist immutable caching voor Vite assets")
    for path, text in {"nginx.conf": nginx_conf, "nginx.conf.example": nginx_example}.items():
        if "http://127.0.0.1:8500" in text or "localhost:8500" in text:
            issues.append(f"{path} bevat nog stale poort 8500")
    has_frontend_healthcheck = (
        "spoortracker-frontend" in compose
        and "healthcheck" in compose
        and (
            "wget -qO- http://localhost:8080/health/ready" in compose
            or "wget -qO- http://127.0.0.1:8080/health/ready" in compose
        )
    )
    if not has_frontend_healthcheck:
        issues.append("docker-compose mist frontend healthcheck")
    if "gzip_vary on" not in nginx_conf or "gzip_proxied any" not in nginx_conf:
        issues.append("nginx gzip-instellingen missen proxy/cache-vriendelijke headers")
    return issues


def check_frontend_performance_hygiene() -> list[str]:
    issues: list[str] = []
    app_tsx = (REPO_ROOT / "src" / "App.tsx").read_text(encoding="utf-8", errors="ignore")
    vite_config = (REPO_ROOT / "vite.config.ts").read_text(encoding="utf-8", errors="ignore")
    realtime_hook = (REPO_ROOT / "src" / "hooks" / "useRealtime.ts").read_text(encoding="utf-8", errors="ignore")
    reports_page = (REPO_ROOT / "src" / "pages" / "Reports.tsx").read_text(encoding="utf-8", errors="ignore")

    route_loading_path = REPO_ROOT / "src" / "components" / "platform" / "RouteLoadingFallback.tsx"
    route_loading = route_loading_path.read_text(encoding="utf-8", errors="ignore") if route_loading_path.exists() else ""
    has_lazy_pages = 'lazy(() => import("./pages/' in app_tsx or 'lazyRoute(() => import("./pages/' in app_tsx
    has_central_fallback = (
        "<Suspense fallback={<PageFallback />}" in app_tsx
        or (
            "<Suspense fallback={<RouteLoadingFallback />}" in app_tsx
            and "LoadingState" in route_loading
            and 'role="status"' in route_loading
        )
    )
    if not has_lazy_pages or not has_central_fallback:
        issues.append("routes worden niet lazy-loaded met een centrale paginafallback")
    if "likelyRoutesPreloaded" not in app_tsx:
        issues.append("route preloading is niet beschermd tegen dubbele StrictMode-start")
    for chunk in ["charts", "map-vendor", "ui-vendor", "state-vendor", "icons", "date-utils"]:
        if f'return "{chunk}"' not in vite_config:
            issues.append(f"Vite mist performantiechunk {chunk}")
    main_text = (REPO_ROOT / "src" / "main.tsx").read_text(encoding="utf-8", errors="ignore")
    if "train-store" not in main_text or ("removeItem" not in main_text and "safeRemoveLocalStorage" not in main_text):
        issues.append("oude persistente live train snapshots worden niet opgeruimd")
    if "pollInFlight" not in realtime_hook or "AbortController" not in realtime_hook:
        issues.append("realtime polling mist overlapbescherming of abort cleanup")
    if "browserListenersAttached" not in realtime_hook or "attachBrowserListeners" not in realtime_hook:
        issues.append("realtime hook registreert browser listeners nog per subscriber")
    if "api.network.live(1000)" in reports_page or "refetchInterval: 30_000" in reports_page:
        issues.append("rapportpagina gebruikt nog zware 1000-record live-map polling")
    sw_text = (REPO_ROOT / "public" / "sw.js").read_text(encoding="utf-8", errors="ignore")
    if "cacheFirst" not in sw_text:
        issues.append("service worker gebruikt geen cache-first strategie voor immutable assets")
    if "navigationPreload.enable" not in sw_text or "request.headers.has('range')" not in sw_text:
        issues.append("service worker mist navigation preload of range-request guard")
    if "MAX_ASSET_ENTRIES" not in sw_text or "trimAssetCache" not in sw_text:
        issues.append("service worker mist dynamische cachelimiet/trim")
    return issues


def check_backend_performance_hygiene() -> list[str]:
    issues: list[str] = []
    main_py = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8", errors="ignore")
    if "deque[float]" not in main_py or "popleft()" not in main_py:
        issues.append("rate limiter gebruikt geen deque/sliding-window cleanup")
    if "requests_tracked" not in main_py:
        issues.append("rate limiter stats tonen geen request footprint")
    if "Server-Timing" not in main_py or "X-Response-Time-ms" not in main_py:
        issues.append("backend mist request duration observability headers")
    return issues


def check_ux_hardening_hygiene() -> list[str]:
    issues: list[str] = []
    storage = (REPO_ROOT / "src" / "lib" / "storage.ts").read_text(encoding="utf-8", errors="ignore")
    header = (REPO_ROOT / "src" / "components" / "layout" / "GlobalHeader.tsx").read_text(encoding="utf-8", errors="ignore")
    sidebar = (REPO_ROOT / "src" / "components" / "layout" / "Sidebar.tsx").read_text(encoding="utf-8", errors="ignore")
    globals_css = (REPO_ROOT / "src" / "globals.css").read_text(encoding="utf-8", errors="ignore")
    app = (REPO_ROOT / "src" / "App.tsx").read_text(encoding="utf-8", errors="ignore")
    api_client = (REPO_ROOT / "src" / "api" / "client.ts").read_text(encoding="utf-8", errors="ignore")
    api_fetch = (REPO_ROOT / "src" / "api" / "fetch.ts").read_text(encoding="utf-8", errors="ignore")
    planner_api = (REPO_ROOT / "src" / "api" / "planner.ts").read_text(encoding="utf-8", errors="ignore")
    error_boundary = (REPO_ROOT / "src" / "components" / "ErrorBoundary.tsx").read_text(encoding="utf-8")

    if "memoryFallback" not in storage or "safeRemoveLocalStorage" not in storage:
        issues.append("storage helpers hebben geen private-browsing fallback/remove")
    if "useDebouncedValue" not in header or "header-station-suggestions" not in header:
        issues.append("globale zoekbalk mist gedebouncede suggestions of combobox semantics")
    if "rememberSearch(name)" not in header:
        issues.append("globale zoekbalk bewaart gekozen stationsuggesties niet in recente zoekopdrachten")
    if "closeButtonRef" not in sidebar or "lastFocusedElement" not in sidebar:
        issues.append("mobiele drawer mist focusherstel")
    if "data-mobile-sidebar-drawer" not in sidebar or "event.key !== 'Tab'" not in sidebar:
        issues.append("mobiele drawer mist focus-trap")
    if "prefers-reduced-motion" not in globals_css:
        issues.append("CSS respecteert reduced-motion niet")
    if "PreloadLikelyRoutes" not in app or "preloadRoutes" not in app:
        issues.append("belangrijke lazy routes worden niet idle/gecontroleerd gepreload")
    if "RouteMetadata" not in app or "document.title" not in app:
        issues.append("routes zetten geen expliciete titel/metadata")
    if "RouteLiveAnnouncer" not in app:
        issues.append("routes kondigen paginawissels niet aan voor screenreaders")
    route_not_found_path = REPO_ROOT / "src" / "components" / "platform" / "RouteNotFound.tsx"
    route_not_found = route_not_found_path.read_text(encoding="utf-8", errors="ignore") if route_not_found_path.exists() else ""
    has_not_found_route = (
        ("NotFound" in app and "Deze pagina bestaat niet" in app)
        or (
            "<RouteNotFound />" in app
            and "Deze pagina bestaat niet" in route_not_found
            and "Route 404" in route_not_found
        )
    )
    if not has_not_found_route:
        issues.append("fallback route toont geen duidelijke 404-pagina")
    if "RouteErrorBoundary" not in app or "<ErrorBoundary key={location.pathname}" not in app:
        issues.append("error boundary reset niet per route")
    if (
        "resetKey={location.search}" not in app
        or "previousState.hasError && previousProps.resetKey !== this.props.resetKey" not in error_boundary
        or "this.handleRetry();" not in error_boundary
    ):
        issues.append("error boundary reset niet bij querygedreven detailflows")
    if "clampDays" not in api_client or "cleanTextParam" not in api_client:
        issues.append("API client mist centrale dagen/text normalisatie")
    if "Accept" not in api_fetch or "response.status === 204" not in api_fetch:
        issues.append("API fetch mist Accept header of lege response handling")
    if "normalizeTextParam" not in api_client or "clampNumberParam" not in api_client:
        issues.append("API client normaliseert tekst/numeric querywaarden niet defensief genoeg")
    if "Retry-After" not in api_fetch or "429" not in api_fetch:
        issues.append("API fetch respecteert geen retry-after/429 transient gedrag")
    if "from_:" in planner_api or "to:" not in planner_api:
        issues.append("planner advanced helper gebruikt niet de backend-verwachte from_station/to_station parameters")
    planner_page = (REPO_ROOT / "src" / "pages" / "Planner.tsx").read_text(encoding="utf-8", errors="ignore")
    if "searchAbortRef" not in planner_page or "signal: searchController.signal" not in planner_page:
        issues.append("planner handmatige zoekflow annuleert oude requests niet bij snelle nieuwe zoekopdrachten")
    if "wait(retryDelayMs" not in api_fetch or "options.signal" not in api_fetch:
        issues.append("API retry-wacht respecteert geen caller abort signal")
    if "Math.max(0, retryAfter * 1000)" not in api_fetch:
        issues.append("API retry-after 0 wordt niet als onmiddellijke retry toegestaan")
    if "error.isCancelled" not in app or "retryAfterSeconds !== undefined" not in app:
        issues.append("QueryClient retryt cancelled requests of behandelt Retry-After: 0 niet correct")
    search_page = (REPO_ROOT / "src" / "pages" / "Search.tsx").read_text(encoding="utf-8", errors="ignore")
    trips_page = (REPO_ROOT / "src" / "pages" / "Trips.tsx").read_text(encoding="utf-8", errors="ignore")
    mobile_nav = (REPO_ROOT / "src" / "components" / "layout" / "MobileBottomNav.tsx").read_text(encoding="utf-8", errors="ignore")
    reports_page = (REPO_ROOT / "src" / "pages" / "Reports.tsx").read_text(encoding="utf-8", errors="ignore")
    bounded_train_query = re.search(
        r"useNetworkMap\(\s*(?:250|1000),\s*\{\s*enabled:\s*searchTrains\b",
        search_page,
    )
    if not bounded_train_query or "const searchTrains =" not in search_page:
        issues.append("zoekpagina beperkt zware trein/map zoekopdrachten niet")
    if "trainResultId" not in search_page or "setSelectedTrain(null)" not in search_page:
        issues.append("zoekpagina sluit oude detailpanelen niet bij nieuwe query en mist robuuste trein-id normalisatie")
    if not all(marker in search_page for marker in ("key={name}", "key={id}", "const id = trainResultId(train)")):
        issues.append("zoekpagina gebruikt geen stabiele keys voor station/treinresultaten")
    reset_markers = ("const clearSearch", "setSearchInput('')", "navigate('/search')", "inputRef.current?.focus()")
    if not all(marker in search_page for marker in reset_markers):
        issues.append("zoekpagina heeft geen echte resetflow voor querygedreven zoekresultaten")
    progressive_markers = (
        "stations.slice(0, 12)", "filteredTrains.slice(0, 12)",
        "setShowAllStations(true)", "setShowAllTrains(true)",
    )
    if not all(marker in search_page for marker in progressive_markers):
        issues.append("zoekpagina mist progressieve resultaatweergave")
    if "Typ minstens 2 tekens" not in search_page:
        issues.append("zoekpagina mist korte-query feedback")
    if "AlertDialog" not in trips_page or "window.confirm" in trips_page:
        issues.append("ritten verwijderen gebruikt geen toegankelijke bevestigingsdialoog")
    if "selectedTrainId &&" not in trips_page:
        issues.append("ritten detail sheet wordt niet conditioneel gerenderd")
    if "secondaryLabel" not in mobile_nav:
        issues.append("mobiele bottomnav toont geen contextlabel voor secundaire routes")
    if "useDisturbances({ enabled: isMobile" not in mobile_nav:
        issues.append("mobiele bottomnav blijft storingspolling doen buiten mobiele context")
    if "countActiveDisturbances" not in mobile_nav or "isPrimaryRoute" not in mobile_nav:
        issues.append("mobiele bottomnav normaliseert storingspayloads of primaire route-active state niet robuust")
    if reports_page.count("const internationalLive") != 1:
        issues.append("rapportpagina bevat een dubbele internationalLive declaratie")
    if "escapeHtml" not in reports_page or ".replace(/[<>&]/g" in reports_page:
        issues.append("rapport print/export HTML wordt niet centraal geescaped")
    if "preloadRoute" not in mobile_nav or "preloadRoute" not in sidebar:
        issues.append("navigatie prefetcht lazy routes niet bij intentie")
    if "recentSearches" not in search_page or "rememberSearch" not in search_page:
        issues.append("zoekpagina mist recente zoekopdrachten")
    if "unwrapLiveTrainPayload(boardData)" not in search_page:
        issues.append("zoekpagina ondersteunt FeatureCollection/live-map payloads niet in treinresultaten")
    if "{searchTrains && <section" not in search_page:
        issues.append("zoekpagina toont treinpaneel niet contextueel")
    hooks = (REPO_ROOT / "src" / "api" / "hooks.ts").read_text(encoding="utf-8", errors="ignore")
    if "api.vehicle.detail(normalizedServiceId" not in hooks or "api.trips.list(safeParams, { signal })" not in hooks:
        issues.append("belangrijke React Query calls geven abort-signals niet door")
    if "clampQueryNumber" not in hooks:
        issues.append("React Query hooks laten NaN/ongeldige numeric inputs richting API door")
    if "normalizedStation.length > 0" not in hooks or "safeDays" not in hooks:
        issues.append("hooks gebruiken nog ongeclampte querykeys of whitespace stationinputs")
    admin_page = (REPO_ROOT / "src" / "pages" / "Admin.tsx").read_text(encoding="utf-8", errors="ignore")
    gtfs_page = (REPO_ROOT / "src" / "pages" / "GTFS.tsx").read_text(encoding="utf-8", errors="ignore")
    api_client = (REPO_ROOT / "src" / "api" / "client.ts").read_text(encoding="utf-8", errors="ignore")
    if "useRealtimeHealth({ enabled: adminQueriesEnabled })" not in admin_page or "api.admin.systemStatus({ signal })" not in admin_page:
        issues.append("adminpagina laat admin-only realtime/adminqueries niet netjes afhangen van rechten en abort-signals")
    if "api.gtfs.schedule(" not in gtfs_page or "api.gtfs.datahub({ signal" not in gtfs_page:
        issues.append("GTFS-pagina gebruikt geen gecentraliseerde API-wrapper met abort-signals")
    for marker in ["vehicleAlerts: (params?: Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions)", "capabilities: (options?: ApiFetchOptions)", "schedule: (num: string, options?: ApiFetchOptions)", "history: (params?: string | Record<string, UnsafeBackendPayload>, options?: ApiFetchOptions)"]:
        if marker not in api_client:
            issues.append(f"API client mist R49 cancellable wrapper: {marker}")

    # R52 regression checks: final query hygiene and mobile/navigation polish.
    if "normalizeTextParam" not in api_client or "clampNumberParam" not in api_client:
        issues.append("R52 API client mist geëxporteerde centrale normalizers")
    if "cleanTextParam(serviceId)" not in api_client or "cleanTextParam(snapshotId)" not in api_client:
        issues.append("R52 API route-id wrappers trimmen/normaliseren padparameters niet centraal")
    if "normalizeQueryText" not in hooks or "normalizedServiceId" not in hooks:
        issues.append("R52 hooks normaliseren service/train/station ids niet vóór querykeys")
    if not all(marker in search_page for marker in ("trainResultId(t).toLowerCase()", "seen.has(key)", "replace(/\\s+/g, ' ')")):
        issues.append("R52 zoekpagina normaliseert resultaatkeys/whitespace niet robuust")
    if "badgeCount: activeAlerts" not in mobile_nav or "compactBadge" not in mobile_nav:
        issues.append("R52 mobiele bottomnav toont storingen niet contextueel op Meer met compacte badge")
    if 'id="mobile-sidebar-drawer"' not in sidebar or 'focusTimer' not in sidebar:
        issues.append("R52 mobiele drawer mist aria-controls doel of ruimt focus-timer niet op")
    route_preload = (REPO_ROOT / "src" / "lib" / "route-preload.ts").read_text(encoding="utf-8", errors="ignore")
    if "shouldAvoidSpeculativePreload" not in route_preload or "saveData" not in route_preload:
        issues.append("R52 route-preload respecteert databesparing/trage verbindingen niet")
    if "normalizeQueryParams" not in api_client or "const normalizedParams = normalizeQueryParams(params)" not in api_client:
        issues.append("R53 API-client mist centrale queryparam-normalisatie vóór querystringbouw")
    if "queryKey: ['rapport', safeParams]" not in hooks or "normalizeQueryParams(params)" not in hooks:
        issues.append("R53 hooks gebruiken nog rauwe param-objecten in querykeys")
    if "routeLabel(pathname, search)" not in app or "[pathname, search]" not in app:
        issues.append("R53 route metadata/live announcer reageert niet op querystring-context")
    if "navigator.serviceWorker.controller) registration.waiting.postMessage" not in (REPO_ROOT / "src" / "main.tsx").read_text(encoding="utf-8", errors="ignore"):
        issues.append("R53 service-worker waiting flow kan nog valse eerste-installatie updates triggeren")
    sw_js = (REPO_ROOT / "public" / "sw.js").read_text(encoding="utf-8", errors="ignore")
    rail_types = (REPO_ROOT / "src" / "types" / "rail.ts").read_text(encoding="utf-8", errors="ignore")
    if "key.startsWith('spoortracker-') && !OWN_CACHES.has(key)" not in sw_js:
        issues.append("R54 service worker kan nog niet-SpoorTracker caches op dezelfde origin verwijderen")
    if "normalizeQueryValue" not in api_client or "Number.isFinite(value) ? value : undefined" not in api_client:
        issues.append("R54 API-querynormalisatie filtert NaN/Infinity of ongeldige Date-waarden niet centraal")
    if "createAbortError" not in api_fetch or "safeTimeoutMs = Number.isFinite(timeoutNumber)" not in api_fetch:
        issues.append("R54 API fetch heeft geen DOMException-fallback of expliciete timeout-disable guard")
    if "serviceId?: string" not in rail_types or "train_id?: string" not in rail_types or "name?: string" not in rail_types:
        issues.append("R54 LiveTrain type mist backendcompatibele optionele id-velden")
    if "return safeValue > 99 ? \"99+\" : String(safeValue)" not in mobile_nav and "value > 99 ? \"99+\" : String(value)" not in mobile_nav:
        issues.append("R54 mobiele storingsbadge toont 10-99 niet exact")
    if EXPECTED_SW_CACHE not in sw_js or "shouldStoreResponse" not in sw_js or "favicon.ico" not in sw_js:
        issues.append("R85 service worker mist cacheversie, no-store guard of favicon.ico cache")
    if "isPlainQueryObject" not in api_client or "Object.fromEntries(Object.entries(normalized).sort" not in api_client:
        issues.append("R56 API-querynormalisatie filtert objectwaarden of sorteert string-query's niet defensief")
    if "typeof DOMException !== 'undefined'" not in api_fetch or "firstObject?.msg" not in api_fetch:
        issues.append("R56 API fetch mist DOMException-safe abortdetectie of array-object error parsing")
    if "cachedStorage" not in storage or "normalizeStorageKey" not in storage:
        issues.append("R56 storage helper blijft storage-probe herhalen of accepteert lege keys")
    if "normalizeRecentSearch" not in (REPO_ROOT / "src" / "lib" / "recent-searches.ts").read_text(encoding="utf-8", errors="ignore"):
        issues.append("R56 recente zoekopdrachten missen gedeelde normalizer")
    if "safeDelay" not in (REPO_ROOT / "src" / "hooks" / "useDebouncedValue.ts").read_text(encoding="utf-8", errors="ignore"):
        issues.append("R56 debounce hook begrenst ongeldige delaywaarden niet")
    if "stableRowKey" not in reports_page:
        issues.append("R56 rapportpagina gebruikt nog instabiele indexkeys voor dynamische data")
    if "stableTrainRowKey" not in (REPO_ROOT / "src" / "components" / "dashboard" / "TrainDetailSheet.tsx").read_text(encoding="utf-8", errors="ignore"):
        issues.append("R56 treindetail gebruikt nog instabiele indexkeys voor dynamische rijen")
    if "typeof FormData !== 'undefined'" not in api_fetch or "+json" not in api_fetch:
        issues.append("R56 API fetch mist runtime-safe BodyInit guards of +json content-type detectie")
    if "MAX_MEMORY_FALLBACK_ITEMS" not in storage or "rememberInMemory" not in storage:
        issues.append("R56 storage fallback heeft geen limiet/LRU-achtig gedrag")
    if "document.visibilityState === 'hidden'" not in route_preload or "mailto:" not in route_preload:
        issues.append("R56 route-preload negeert verborgen tabs of niet-route links niet")
    if "protocol !== self.location.protocol" not in sw_js or "response.status === 206" not in sw_js:
        issues.append("R56 service worker filtert cross-protocol requests of partial responses niet defensief")
    # R57 regression checks: extra deep safety/UX/accessibility hardening.
    if EXPECTED_SW_CACHE not in sw_js or "safeRequestUrl" not in sw_js or "client.postMessage(message)" not in sw_js:
        issues.append("R85 service worker mist veilige URL parsing, cacheversie of client-notify guard")
    if "await Promise.all(oldSpoorCaches.map" not in sw_js or "response.status === 304" not in sw_js:
        issues.append("R57 service worker verwijdert caches of bewaart 304 responses niet defensief genoeg")
    if "maxLength = 512" not in api_client or "slice(0, 80)" not in api_client or "normalizeTextParam(key, 96)" not in api_client:
        issues.append("R57 querynormalisatie begrenst tekst, arrays of querykeys niet defensief genoeg")
    reports_page = (REPO_ROOT / "src" / "pages" / "Reports.tsx").read_text(encoding="utf-8", errors="ignore")
    if "win.opener = null" not in reports_page or "URL.revokeObjectURL(url), 1000" not in reports_page:
        issues.append("R57 rapportdownloads/printvenster hebben geen robuuste object-url cleanup of opener-guard")
    button_without_type = []
    for tsx in (REPO_ROOT / "src").rglob("*.tsx"):
        if re.search(r"<button(?![^>]*\btype=)", tsx.read_text(encoding="utf-8", errors="ignore")):
            button_without_type.append(_relative(tsx))
    if button_without_type:
        issues.append("R57 niet alle native buttons hebben type=button: " + ", ".join(sorted(button_without_type)[:8]))
    return issues

def main() -> int:
    cleaned_before = remove_artifacts() if remove_artifacts else []
    hardcoded_lan = check_hardcoded_lan()
    route_duplicates = check_route_duplicates()
    runtime_smoke = check_runtime_smoke()
    frontend_hygiene = check_frontend_runtime_hygiene()
    hidden_operational_hygiene = check_hidden_operational_hygiene()
    frontend_performance_hygiene = check_frontend_performance_hygiene()
    backend_performance_hygiene = check_backend_performance_hygiene()
    ux_hardening_hygiene = check_ux_hardening_hygiene()
    # Imports/TestClient can create pycache files; release audit should leave the
    # working tree zip-ready even when it is executed after compileall/pytest.
    cleaned_after = remove_artifacts() if remove_artifacts else []
    artifacts = check_artifacts()

    report = {
        "cleaned_before": cleaned_before,
        "cleaned_after": cleaned_after,
        "artifacts": artifacts,
        "hardcoded_lan": hardcoded_lan,
        "route_duplicates": route_duplicates,
        "runtime_smoke": runtime_smoke,
        "frontend_hygiene": frontend_hygiene,
        "hidden_operational_hygiene": hidden_operational_hygiene,
        "frontend_performance_hygiene": frontend_performance_hygiene,
        "backend_performance_hygiene": backend_performance_hygiene,
        "ux_hardening_hygiene": ux_hardening_hygiene,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))

    has_runtime_fail = any(not item.get("ok") for item in runtime_smoke.values())
    failed = any([artifacts, hardcoded_lan, route_duplicates, has_runtime_fail, frontend_hygiene, hidden_operational_hygiene, frontend_performance_hygiene, backend_performance_hygiene, ux_hardening_hygiene])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
