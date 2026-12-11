from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

import pytest


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPOSITORY_ROOT / "scripts" / "unraid_redeploy.sh"
MARKERS = (
    "Dockerfile.unraid",
    "package.json",
    "scripts/unraid_redeploy.sh",
    "spoortracker-backend/app/main.py",
    "unraid/spoortracker-template.xml",
)


def _bash_path(path: Path) -> str:
    if os.name != "nt":
        return str(path)
    resolved = path.resolve()
    drive = resolved.drive.removesuffix(":").lower()
    relative = resolved.as_posix().split(":", maxsplit=1)[1].lstrip("/")
    return f"/mnt/{drive}/{relative}"


def _make_checkout(path: Path) -> None:
    for marker in MARKERS:
        marker_path = path / marker
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        marker_path.touch()


def _clean_environment() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("SPOORTRACK_")
        and key not in {"ADMIN_USERNAME", "ADMIN_PASSWORD", "WEBHOOK_SECRET", "AI_ANALYSIS_SECRET"}
    }


def test_redeploy_loads_runtime_configuration_after_local_env(tmp_path):
    checkout = tmp_path / "checkout"
    _make_checkout(checkout)

    (checkout / ".env").write_text(
        "\n".join(
            (
                "ADMIN_USERNAME=test-admin",
                "ADMIN_PASSWORD=test-password",
                "WEBHOOK_SECRET=test-webhook-secret",
                "AI_ANALYSIS_SECRET=test-analysis-secret",
                "SPOORTRACK_WEB_PORT=41201",
                "SPOORTRACK_DATA_DIR_HOST=data",
                "SPOORTRACK_IMAGE=spoortracker:test-config",
                "SPOORTRACK_CONTAINER_NAME=spoortracker-test-config",
                "SPOORTRACK_BRANCH=reviewed-release",
            )
        ),
        encoding="utf-8",
    )

    environment = _clean_environment()
    command = (
        f"SPOORTRACK_DIR={shlex.quote(_bash_path(checkout))} "
        "SPOORTRACK_VALIDATE_CONFIG_ONLY=true "
        f"bash {shlex.quote(_bash_path(SCRIPT))}"
    )
    result = subprocess.run(
        ["bash", "-lc", command],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert result.returncode == 0, result.stderr

    configuration = dict(line.split("=", 1) for line in result.stdout.splitlines())
    assert configuration == {
        "APP_DIR": _bash_path(checkout.resolve()),
        "WEB_PORT": "41201",
        "DATA_DIR": _bash_path((checkout / "data").resolve()),
        "IMAGE": "spoortracker:test-config",
        "CONTAINER_NAME": "spoortracker-test-config",
        "BRANCH": "reviewed-release",
    }


def test_redeploy_rejects_broad_data_directories_before_any_side_effect(tmp_path):
    checkout = tmp_path / "checkout"
    _make_checkout(checkout)
    invalid_paths = (
        "/boot/config",
        "/mnt/user",
        "/etc/spoortracker",
        _bash_path(Path.home()),
        _bash_path(checkout.parent),
    )

    for invalid_path in invalid_paths:
        (checkout / ".env").write_text(
            "\n".join(
                (
                    "ADMIN_USERNAME=test-admin",
                    "ADMIN_PASSWORD=test-password",
                    "WEBHOOK_SECRET=test-webhook-secret",
                    "AI_ANALYSIS_SECRET=test-analysis-secret",
                    f"SPOORTRACK_DATA_DIR_HOST={invalid_path}",
                    "SPOORTRACK_IMAGE=spoortracker:test-config",
                )
            ),
            encoding="utf-8",
        )
        command = (
            f"SPOORTRACK_DIR={shlex.quote(_bash_path(checkout))} "
            "SPOORTRACK_VALIDATE_CONFIG_ONLY=true "
            f"bash {shlex.quote(_bash_path(SCRIPT))}"
        )
        result = subprocess.run(
            ["bash", "-lc", command],
            check=False,
            capture_output=True,
            text=True,
            env=_clean_environment(),
        )

        assert result.returncode == 2, (invalid_path, result.stderr)
        assert "Refusing broad SPOORTRACK_DATA_DIR_HOST" in result.stderr


def test_redeploy_accepts_spoortracker_specific_unraid_appdata_path(tmp_path):
    checkout = tmp_path / "checkout"
    _make_checkout(checkout)
    (checkout / ".env").write_text(
        "\n".join(
            (
                "ADMIN_USERNAME=test-admin",
                "ADMIN_PASSWORD=test-password",
                "WEBHOOK_SECRET=test-webhook-secret",
                "AI_ANALYSIS_SECRET=test-analysis-secret",
                "SPOORTRACK_DATA_DIR_HOST=/mnt/user/appdata/spoortracker/data",
                "SPOORTRACK_IMAGE=spoortracker:test-config",
            )
        ),
        encoding="utf-8",
    )
    command = (
        f"SPOORTRACK_DIR={shlex.quote(_bash_path(checkout))} "
        "SPOORTRACK_VALIDATE_CONFIG_ONLY=true "
        f"bash {shlex.quote(_bash_path(SCRIPT))}"
    )
    result = subprocess.run(
        ["bash", "-lc", command],
        check=False,
        capture_output=True,
        text=True,
        env=_clean_environment(),
    )

    assert result.returncode == 0, result.stderr
    assert "DATA_DIR=/mnt/user/appdata/spoortracker/data" in result.stdout


def test_redeploy_rejects_symlinked_data_directory(tmp_path):
    checkout = tmp_path / "checkout"
    _make_checkout(checkout)
    target = tmp_path / "target"
    target.mkdir()
    link_result = subprocess.run(
        [
            "bash",
            "-lc",
            f"ln -s {shlex.quote(_bash_path(target))} {shlex.quote(_bash_path(checkout / 'data'))}",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if link_result.returncode != 0:
        pytest.skip(f"symlink setup unavailable: {link_result.stderr}")

    (checkout / ".env").write_text(
        "\n".join(
            (
                "ADMIN_USERNAME=test-admin",
                "ADMIN_PASSWORD=test-password",
                "WEBHOOK_SECRET=test-webhook-secret",
                "AI_ANALYSIS_SECRET=test-analysis-secret",
                "SPOORTRACK_DATA_DIR_HOST=data",
                "SPOORTRACK_IMAGE=spoortracker:test-config",
            )
        ),
        encoding="utf-8",
    )
    command = (
        f"SPOORTRACK_DIR={shlex.quote(_bash_path(checkout))} "
        "SPOORTRACK_VALIDATE_CONFIG_ONLY=true "
        f"bash {shlex.quote(_bash_path(SCRIPT))}"
    )
    result = subprocess.run(
        ["bash", "-lc", command],
        check=False,
        capture_output=True,
        text=True,
        env=_clean_environment(),
    )

    assert result.returncode == 2
    assert "Refusing symlinked SPOORTRACK_DATA_DIR_HOST" in result.stderr


def test_redeploy_rejects_internal_data_symlink_before_docker_actions(tmp_path):
    checkout = tmp_path / "checkout"
    _make_checkout(checkout)
    data_dir = checkout / "data"
    data_dir.mkdir()
    target = tmp_path / "outside"
    target.mkdir()
    link_result = subprocess.run(
        [
            "bash",
            "-lc",
            f"ln -s {shlex.quote(_bash_path(target))} {shlex.quote(_bash_path(data_dir / 'escape'))}",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if link_result.returncode != 0:
        pytest.skip(f"symlink setup unavailable: {link_result.stderr}")

    (checkout / ".env").write_text(
        "\n".join(
            (
                "ADMIN_USERNAME=test-admin",
                "ADMIN_PASSWORD=test-password",
                "WEBHOOK_SECRET=test-webhook-secret",
                "AI_ANALYSIS_SECRET=test-analysis-secret",
                "SPOORTRACK_INSTALL_UNRAID_TEMPLATE=false",
                "SPOORTRACK_DATA_DIR_HOST=data",
                "SPOORTRACK_IMAGE=spoortracker:test-config",
            )
        ),
        encoding="utf-8",
    )
    command = (
        f"SPOORTRACK_DIR={shlex.quote(_bash_path(checkout))} "
        "GITEA_COMMIT_SHA=reviewed-sha "
        f"bash {shlex.quote(_bash_path(SCRIPT))}"
    )
    result = subprocess.run(
        ["bash", "-lc", command],
        check=False,
        capture_output=True,
        text=True,
        env=_clean_environment(),
    )

    assert result.returncode != 0
    assert "Refusing symlink inside SpoorTracker data directory" in result.stderr
    assert "Cannot connect to the Docker daemon" not in result.stderr


@pytest.mark.parametrize("scenario", ("foreign", "owned-unhealthy"))
def test_redeploy_refuses_foreign_container_and_rolls_back_unhealthy_start(tmp_path, scenario):
    checkout = tmp_path / "checkout"
    _make_checkout(checkout)
    (checkout / ".env").write_bytes(
        b"\n".join(
            (
                b"ADMIN_USERNAME=test-admin",
                b"ADMIN_PASSWORD=test-password",
                b"WEBHOOK_SECRET=test-webhook-secret",
                b"AI_ANALYSIS_SECRET=test-analysis-secret",
                b"SPOORTRACK_INSTALL_UNRAID_TEMPLATE=false",
                b"SPOORTRACK_DATA_DIR_HOST=data",
                b"SPOORTRACK_IMAGE=spoortracker:test-runtime",
                b"SPOORTRACK_CONTAINER_NAME=spoortracker",
                b"SPOORTRACK_HEALTH_TIMEOUT_SECONDS=30",
            )
        )
        + b"\n"
    )

    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    log = tmp_path / "docker.log"
    state = tmp_path / "docker.state"
    docker = fake_bin / "docker"
    docker.write_bytes(
        b"""#!/usr/bin/env bash
set -u
printf '%s\\n' "$*" >> "$FAKE_DOCKER_LOG"
command_name="${1:-}"
subcommand="${2:-}"
target="${@: -1}"
case "$command_name" in
  compose|build) exit 0 ;;
  volume) exit 1 ;;
esac
if [ "$command_name" = container ] && [ "$subcommand" = inspect ]; then
  if [ "$target" = spoortracker ]; then exit 0; fi
  if [ -f "$FAKE_DOCKER_STATE" ] && grep -Fxq "rollback=$target" "$FAKE_DOCKER_STATE"; then exit 0; fi
  exit 1
fi
if [ "$command_name" = inspect ]; then
  format="${3:-}"
  case "$format" in
    *'.Id'*) [ "$FAKE_DOCKER_SCENARIO" = foreign ] && printf '%s\\n' foreign-id || printf '%s\\n' old-id ;;
    *'org.spoortracker.application'*) [ "$FAKE_DOCKER_SCENARIO" = foreign ] && printf '%s\\n' '<no value>' || printf '%s\\n' spoortracker ;;
    *'org.spoortracker.commit'*) [ "$FAKE_DOCKER_SCENARIO" = foreign ] && printf '%s\\n' '<no value>' || printf '%s\\n' reviewed-old ;;
    *'.State.Running'*) printf '%s\\n' true ;;
    *'.State.Status'*) printf '%s\\n' 'exited unhealthy' ;;
  esac
  exit 0
fi
if [ "$command_name" = rename ]; then
  if [ "${2:-}" = old-id ]; then printf 'rollback=%s\\n' "${3:-}" > "$FAKE_DOCKER_STATE"; fi
  exit 0
fi
if [ "$command_name" = run ]; then printf '%s\\n' new-id; exit 0; fi
if [ "$command_name" = logs ]; then printf '%s\\n' 'synthetic unhealthy container' >&2; exit 0; fi
exit 0
"""
    )
    docker.chmod(0o755)

    shell_path = f"{_bash_path(fake_bin)}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    assignments = {
        "SPOORTRACK_DIR": _bash_path(checkout),
        "GITEA_COMMIT_SHA": "reviewed-sha",
        "FAKE_DOCKER_SCENARIO": scenario,
        "FAKE_DOCKER_LOG": _bash_path(log),
        "FAKE_DOCKER_STATE": _bash_path(state),
        "PATH": shell_path,
    }
    command = " ".join(f"{key}={shlex.quote(value)}" for key, value in assignments.items())
    command = f"{command} bash {shlex.quote(_bash_path(SCRIPT))}"
    result = subprocess.run(
        ["bash", "-lc", command],
        check=False,
        capture_output=True,
        text=True,
        env=_clean_environment(),
    )
    commands = log.read_text(encoding="utf-8").splitlines()

    assert result.returncode != 0
    if scenario == "foreign":
        assert "no SpoorTracker ownership label" in result.stderr
        assert not any(line.startswith(("stop ", "rename ", "rm ", "run ")) for line in commands)
    else:
        assert any(line == "stop --time 30 old-id" for line in commands)
        assert any(line.startswith("rename old-id spoortracker-predeploy-") for line in commands)
        assert "rm -f new-id" in commands
        assert any(line.startswith("rename spoortracker-predeploy-") and line.endswith(" spoortracker") for line in commands)
        assert "start spoortracker" in commands
