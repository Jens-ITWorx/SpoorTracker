from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
LAN_BACKEND_TARGET = ".".join(("192", "168", "10", "150"))
FASTAPI_ON_EVENT_DECORATOR = "@app." + "on_event"
ON_EVENT_CALL = "on_" + "event("


def test_repo_defaults_do_not_include_hardcoded_lan_backend_target():
    files = [
        REPO_ROOT / ".env.example",
        REPO_ROOT / "vite.config.ts",
        REPO_ROOT / "src" / "components" / "layout" / "BackendStatus.tsx",
        REPO_ROOT / "spoortracker-backend" / "docker-compose.yml",
    ]

    offenders = [
        str(path.relative_to(REPO_ROOT))
        for path in files
        if path.exists() and LAN_BACKEND_TARGET in path.read_text(encoding="utf-8")
    ]

    assert offenders == []


def test_active_runtime_modules_do_not_register_on_event_handlers():
    active_files = [
        REPO_ROOT / "spoortracker-backend" / "app" / "main.py",
        REPO_ROOT / "spoortracker-backend" / "app" / "poller.py",
        REPO_ROOT / "spoortracker-backend" / "app" / "mailpoller.py",
        REPO_ROOT / "spoortracker-backend" / "app" / "jobs" / "session_cleanup.py",
        REPO_ROOT / "spoortracker-backend" / "app" / "jobs" / "db_maintenance.py",
        REPO_ROOT / "spoortracker-backend" / "app" / "jobs" / "realtime_startup.py",
        REPO_ROOT / "spoortracker-backend" / "app" / "jobs" / "gtfs_refresh.py",
        REPO_ROOT / "spoortracker-backend" / "app" / "jobs" / "startup_tasks.py",
    ]

    offenders = []
    for path in active_files:
        text = path.read_text(encoding="utf-8")
        if FASTAPI_ON_EVENT_DECORATOR in text or ON_EVENT_CALL in text:
            offenders.append(str(path.relative_to(REPO_ROOT)))

    assert offenders == []


def test_data_dir_resolver_is_single_source_of_truth(monkeypatch, tmp_path):
    from app import config, deps

    assert Path(config.DATA_DIR) == Path(deps._DATA_DIR)

    primary = tmp_path / "primary"
    legacy = tmp_path / "legacy"
    monkeypatch.setenv("SPOORTRACK_DATA_DIR", str(primary))
    monkeypatch.setenv("DATA_DIR", str(legacy))

    assert config.resolve_data_dir() == primary

    monkeypatch.delenv("SPOORTRACK_DATA_DIR")
    assert config.resolve_data_dir() == legacy


def test_runtime_artifacts_are_not_present_in_source_tree():
    forbidden_paths = [
        REPO_ROOT / "package-lock.json",
        REPO_ROOT / "dist",
        REPO_ROOT / "app" / "realtime",
        REPO_ROOT / "dazzling-griffin-slide",
        REPO_ROOT / "src" / "components" / "visual-polish.tsx",
        REPO_ROOT / "src" / "components" / "visual-polish.css",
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
        REPO_ROOT / "nginx",
        REPO_ROOT / "static",
        REPO_ROOT / "mailpoller",
        REPO_ROOT / "spoortracker-backend" / "static",
        REPO_ROOT / "spoortracker-backend" / "app" / "static",
        REPO_ROOT / "spoortracker-backend" / "mailpoller",
        REPO_ROOT / "scripts" / "cleanup-generator-artifacts.py",
        REPO_ROOT / "src" / "components" / "made-with-dyad.tsx",
        REPO_ROOT / "src" / "components" / "station" / "StationDetailSheet.tsx",
        REPO_ROOT / "src" / "components" / "disruptions" / "DisruptionsList.tsx",
        REPO_ROOT / "src" / "services" / "api.ts",
        REPO_ROOT / "src" / "services" / "planner.ts",
        REPO_ROOT / "src" / "hooks" / "usePlanner.ts",
        REPO_ROOT / "src" / "hooks" / "usePersonal.ts",
    ]
    forbidden_db_files = [
        path
        for path in (REPO_ROOT / "spoortracker-backend" / "data").glob("*")
        if path.is_file() and (path.suffix == ".db" or ".db." in path.name or path.name.endswith((".db-wal", ".db-shm")))
    ]
    forbidden_logs = list((REPO_ROOT / "spoortracker-backend" / "data" / "logs").glob("*.log"))

    offenders = [str(path.relative_to(REPO_ROOT)) for path in forbidden_paths if path.exists()]
    offenders.extend(str(path.relative_to(REPO_ROOT)) for path in forbidden_db_files)
    offenders.extend(str(path.relative_to(REPO_ROOT)) for path in forbidden_logs)

    assert offenders == []


def test_only_root_docker_compose_is_supported():
    legacy_backend_compose = REPO_ROOT / "spoortracker-backend" / "docker-compose.yml"
    assert not legacy_backend_compose.exists()

    root_compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${ADMIN_USERNAME:?" in root_compose
    assert "${ADMIN_PASSWORD:?" in root_compose
    assert "${WEBHOOK_SECRET:?" in root_compose
    assert "${AI_ANALYSIS_SECRET:?" in root_compose
    assert "WEBHOOK_URL:" in root_compose
    assert "GTFS_FEED_PATH:" in root_compose
    assert "GTFS_FEED_URL:" in root_compose


def test_pnpm_is_the_only_javascript_lockfile():
    assert (REPO_ROOT / "pnpm-lock.yaml").exists()
    assert not (REPO_ROOT / "package-lock.json").exists()


def test_pnpm_workspace_is_project_specific():
    workspace = (REPO_ROOT / "pnpm-workspace.yaml").read_text(encoding="utf-8")
    assert "dyad-default-allow-builds" not in workspace
    assert "@anthropic-ai/claude-code" not in workspace
    assert "packages:" in workspace


def test_frontend_source_imports_resolve_to_existing_files():
    """Catch stale imports after removing legacy frontend layers.

    This is intentionally a lightweight resolver for source-local imports. It
    does not try to resolve npm packages; it only guards relative and @/ alias
    imports that should always exist inside the source tree on case-sensitive
    filesystems.
    """
    import re

    src_root = REPO_ROOT / "src"
    import_re = re.compile(r"(?:import|export)\s+(?:[^'\"]*?from\s+)?['\"]([^'\"]+)['\"]")
    offenders: list[str] = []

    def candidates_for(base: Path, *, has_explicit_suffix: bool) -> list[Path]:
        if has_explicit_suffix:
            return [base]
        return [
            Path(f"{base}.ts"),
            Path(f"{base}.tsx"),
            Path(f"{base}.js"),
            Path(f"{base}.jsx"),
            base / "index.ts",
            base / "index.tsx",
        ]

    for path in sorted(src_root.rglob("*")):
        if path.suffix not in {".ts", ".tsx"}:
            continue
        text = path.read_text(encoding="utf-8")
        for match in import_re.finditer(text):
            specifier = match.group(1)
            if specifier.startswith("."):
                base = path.parent / specifier
            elif specifier.startswith("@/"):
                base = src_root / specifier[2:]
            else:
                continue

            has_explicit_suffix = base.suffix in {".ts", ".tsx", ".js", ".jsx", ".css"}
            if not any(candidate.exists() for candidate in candidates_for(base, has_explicit_suffix=has_explicit_suffix)):
                offenders.append(f"{path.relative_to(REPO_ROOT)} -> {specifier}")

    assert offenders == []


def test_legacy_static_and_generated_branding_are_absent():
    forbidden = [
        REPO_ROOT / "nginx",
        REPO_ROOT / "static",
        REPO_ROOT / "mailpoller",
        REPO_ROOT / "spoortracker-backend" / "static",
        REPO_ROOT / "spoortracker-backend" / "app" / "static",
        REPO_ROOT / "spoortracker-backend" / "mailpoller",
        REPO_ROOT / "src" / "components" / "made-with-dyad.tsx",
    ]
    offenders = [str(path.relative_to(REPO_ROOT)) for path in forbidden if path.exists()]
    assert offenders == []

