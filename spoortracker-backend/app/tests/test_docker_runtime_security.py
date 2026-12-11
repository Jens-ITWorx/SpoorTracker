from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]


def _text(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


def test_production_dockerfiles_run_as_explicit_non_root_users():
    frontend = _text("Dockerfile")
    single = _text("Dockerfile.unraid")
    backend = _text("spoortracker-backend/Dockerfile")

    assert "USER nginx" in frontend
    assert "USER spoortracker" in single
    assert "USER spoortracker" in backend
    assert "USER root" not in frontend + single + backend

    assert "EXPOSE 8080" in frontend
    assert "EXPOSE 8080" in single
    assert "EXPOSE 8501" in backend
    assert "listen 8080;" in _text("nginx.conf")
    assert "listen 8080;" in _text("nginx.single.conf")


def test_external_web_port_contract_maps_to_unprivileged_nginx_port():
    compose = _text("docker-compose.yml")
    redeploy = _text("scripts/unraid_redeploy.sh")
    template = _text("unraid/spoortracker-template.xml")

    assert '${SPOORTRACK_WEB_PORT:-1201}:8080' in compose
    assert '"1201:8080"' in compose
    assert 'http://127.0.0.1:8080/health/ready' in compose
    assert '-p "$HOST_WEB_PORT:8080"' in redeploy
    assert 'set_template_config_default_value "8080" "$HOST_WEB_PORT"' in redeploy
    assert 'Target="8080" Default="1201"' in template
    assert "http://[IP]:[PORT:1201]/" in template


def test_unraid_redeploy_prepares_only_validated_data_tree_for_runtime_user():
    redeploy = _text("scripts/unraid_redeploy.sh")

    assert 'RUNTIME_UID="${SPOORTRACK_RUNTIME_UID:-10001}"' in redeploy
    assert 'RUNTIME_GID="${SPOORTRACK_RUNTIME_GID:-10001}"' in redeploy
    assert 'if [ "$(id -u)" -ne 0 ]; then' in redeploy
    assert 'find "$DATA_DIR" -xdev -exec chown -h "$RUNTIME_UID:$RUNTIME_GID" {} +' in redeploy
    assert '--build-arg "SPOORTRACK_RUNTIME_UID=$RUNTIME_UID"' in redeploy
    assert '--build-arg "SPOORTRACK_RUNTIME_GID=$RUNTIME_GID"' in redeploy
    assert "--untracked-files=all" in redeploy
    assert "Refusing broad SPOORTRACK_DATA_DIR_HOST" in redeploy
    assert "Refusing symlink inside SpoorTracker data directory" in redeploy


def test_single_image_context_excludes_local_test_and_runtime_artifacts():
    dockerignore = _text(".dockerignore")
    backend_dockerignore = _text("spoortracker-backend/.dockerignore")
    broad_include = dockerignore.index("!spoortracker-backend/app/**")

    required_late_excludes = (
        "spoortracker-backend/app/tests/**",
        "**/__pycache__/**",
        "**/*.py[cod]",
        "**/.env",
        "**/*.db",
        "**/*.log",
    )
    for pattern in required_late_excludes:
        assert dockerignore.index(pattern) > broad_include

    assert "app/tests/**" in backend_dockerignore
    assert "**/__pycache__/**" in backend_dockerignore
    assert "**/*.py[cod]" in backend_dockerignore


def test_single_image_refreshes_os_packages_before_copying_frontend():
    single = _text("Dockerfile.unraid")
    install = single.index("apk add")
    refresh = single.index("apk upgrade", install)
    revision = single.index("ARG SOURCE_REVISION")
    assets = single.index("COPY --from=frontend /app/.vite-build /usr/share/nginx/html")

    assert revision < refresh < assets
    assert refresh < single.index("COPY nginx.runtime.conf")
    assert refresh < single.index("COPY nginx.single.conf")
    assert "apk " not in single[assets:]


def test_single_image_runs_in_brussels_timezone():
    """Uurgroeperingen via SQLite 'localtime' moeten Belgische uren geven."""
    dockerfile = _text("Dockerfile.unraid")
    assert "ENV TZ=Europe/Brussels" in dockerfile
