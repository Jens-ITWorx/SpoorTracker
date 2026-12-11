from __future__ import annotations

import os
import shlex
import shutil
import sqlite3
import stat
import subprocess
import tarfile
import uuid
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
BACKUP_SCRIPT = REPO_ROOT / "backup_data.sh"
RESTORE_SCRIPT = REPO_ROOT / "restore_data.sh"


pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash is required")


def _bash_path(path: Path) -> str:
    """Return a path usable by Bash, including when pytest runs on Windows/WSL."""

    if os.name != "nt":
        return str(path)
    resolved = path.resolve()
    drive = resolved.drive.removesuffix(":").lower()
    relative = resolved.as_posix().split(":", maxsplit=1)[1].lstrip("/")
    return f"/mnt/{drive}/{relative}"


def _run_script(script: Path, **environment: str) -> subprocess.CompletedProcess[str]:
    assignments = " ".join(
        f"{key}={shlex.quote(value)}" for key, value in environment.items()
    )
    command = f"{assignments} bash {shlex.quote(_bash_path(script))}"
    return subprocess.run(
        ["bash", "-lc", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _create_sqlite_database(path: Path, value: str) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample (value) VALUES (?)", (value,))
        connection.commit()
    finally:
        connection.close()


def test_backup_restore_round_trip_preserves_data_and_avoids_rollback_collision(
    tmp_path: Path,
) -> None:
    source = tmp_path / "data"
    backup_dir = tmp_path / "backups"
    restore_target = tmp_path / "restored"
    source.mkdir()
    backup_dir.mkdir()
    restore_target.mkdir()
    (source / "nested").mkdir()
    (source / "nested" / "payload.txt").write_text("persisted\n", encoding="utf-8")
    _create_sqlite_database(source / "app.db", "round-trip")
    (restore_target / "previous.txt").write_text("previous\n", encoding="utf-8")

    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    fake_date = fake_bin / "date"
    fake_date.write_bytes(b"#!/bin/sh\nprintf '%s\\n' '20300102_030405'\n")
    fake_date.chmod(0o755)
    shell_path = (
        f"{_bash_path(fake_bin)}:"
        "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    )
    occupied_archive = backup_dir / "spoortracker_data_20300102_030405.tar.gz"
    occupied_archive.write_bytes(b"existing-archive-do-not-overwrite")

    backup = _run_script(
        BACKUP_SCRIPT,
        DATA_DIR=_bash_path(source),
        BACKUP_DIR=_bash_path(backup_dir),
        PATH=shell_path,
    )
    assert backup.returncode == 0, backup.stderr
    assert occupied_archive.read_bytes() == b"existing-archive-do-not-overwrite"
    archive = backup_dir / "spoortracker_data_20300102_030405_1.tar.gz"
    assert archive.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(archive.stat().st_mode) == 0o600
    assert sorted(backup_dir.glob("spoortracker_data_*.tar.gz")) == [
        occupied_archive,
        archive,
    ]

    occupied_rollback = tmp_path / "restored.pre_restore_20300102_030405"
    occupied_rollback.mkdir()
    (occupied_rollback / "collision-marker.txt").write_text(
        "do-not-overwrite\n", encoding="utf-8"
    )

    restore = _run_script(
        RESTORE_SCRIPT,
        BACKUP_FILE=_bash_path(archive),
        DATA_DIR=_bash_path(restore_target),
        FORCE_RESTORE="true",
        PATH=shell_path,
    )
    assert restore.returncode == 0, restore.stderr
    assert (occupied_rollback / "collision-marker.txt").read_text(encoding="utf-8") == (
        "do-not-overwrite\n"
    )
    rollback = tmp_path / "restored.pre_restore_20300102_030405_1"
    assert (rollback / "previous.txt").read_text(encoding="utf-8") == "previous\n"
    assert (restore_target / "nested" / "payload.txt").read_text(encoding="utf-8") == (
        "persisted\n"
    )
    connection = sqlite3.connect(restore_target / "app.db")
    try:
        assert connection.execute("SELECT value FROM sample").fetchone() == ("round-trip",)
    finally:
        connection.close()
    assert not list(tmp_path.glob(".restored.restore.*"))


@pytest.mark.parametrize(
    ("source_relative", "backup_relative"),
    (
        ("data", "data/backups"),
        ("storage/data", "storage"),
    ),
)
def test_backup_rejects_source_and_destination_overlap_in_both_directions(
    tmp_path: Path,
    source_relative: str,
    backup_relative: str,
) -> None:
    source = tmp_path / source_relative
    backup_dir = tmp_path / backup_relative
    source.mkdir(parents=True, exist_ok=True)
    backup_dir.mkdir(parents=True, exist_ok=True)
    (source / "payload.txt").write_text("payload\n", encoding="utf-8")

    backup = _run_script(
        BACKUP_SCRIPT,
        DATA_DIR=_bash_path(source),
        BACKUP_DIR=_bash_path(backup_dir),
    )

    assert backup.returncode != 0
    assert "DATA_DIR en BACKUP_DIR mogen niet overlappen" in backup.stderr
    assert not list(tmp_path.rglob("spoortracker_data_*.tar.gz"))


@pytest.mark.parametrize("dangerous_source", ("/", _bash_path(REPO_ROOT)))
def test_backup_rejects_dangerously_broad_source_paths(
    tmp_path: Path,
    dangerous_source: str,
) -> None:
    backup = _run_script(
        BACKUP_SCRIPT,
        DATA_DIR=dangerous_source,
        BACKUP_DIR=_bash_path(tmp_path / "backups"),
    )

    assert backup.returncode != 0
    assert "Te breed bronpad voor backup geweigerd" in backup.stderr
    assert not (tmp_path / "backups").exists()


@pytest.mark.parametrize("dangerous_target", ("/", _bash_path(REPO_ROOT)))
def test_restore_rejects_dangerously_broad_targets(
    tmp_path: Path,
    dangerous_target: str,
) -> None:
    archive = tmp_path / "valid.tar.gz"
    payload = tmp_path / "payload.txt"
    payload.write_text("payload\n", encoding="utf-8")
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(payload, arcname="payload.txt")

    restore = _run_script(
        RESTORE_SCRIPT,
        BACKUP_FILE=_bash_path(archive),
        DATA_DIR=dangerous_target,
    )

    assert restore.returncode != 0
    assert "Te breed hersteldoel geweigerd" in restore.stderr


def test_backup_and_restore_reject_the_home_directory(tmp_path: Path) -> None:
    home = subprocess.run(
        ["bash", "-lc", 'printf "%s" "$HOME"'],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout
    archive = tmp_path / "valid.tar.gz"
    payload = tmp_path / "payload.txt"
    payload.write_text("payload\n", encoding="utf-8")
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(payload, arcname="payload.txt")

    backup = _run_script(
        BACKUP_SCRIPT,
        DATA_DIR=home,
        BACKUP_DIR=_bash_path(tmp_path / "backups"),
    )
    restore = _run_script(
        RESTORE_SCRIPT,
        BACKUP_FILE=_bash_path(archive),
        DATA_DIR=home,
    )

    assert backup.returncode != 0
    assert "Te breed bronpad voor backup geweigerd" in backup.stderr
    assert restore.returncode != 0
    assert "Te breed hersteldoel geweigerd" in restore.stderr


def test_backup_rejects_symlinks_inside_the_source_directory(tmp_path: Path) -> None:
    source = tmp_path / "data"
    external_file = tmp_path / "external.txt"
    source_link = source / "linked-external.txt"
    source.mkdir()
    (source / "payload.txt").write_text("payload\n", encoding="utf-8")
    external_file.write_text("must-not-enter-backup\n", encoding="utf-8")
    link_result = subprocess.run(
        [
            "bash",
            "-lc",
            f"ln -s -- {shlex.quote(_bash_path(external_file))} "
            f"{shlex.quote(_bash_path(source_link))}",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if link_result.returncode != 0 and os.name == "nt":
        pytest.skip(f"WSL symlink creation unavailable: {link_result.stderr}")
    assert link_result.returncode == 0, link_result.stderr

    backup = _run_script(
        BACKUP_SCRIPT,
        DATA_DIR=_bash_path(source),
        BACKUP_DIR=_bash_path(tmp_path / "backups"),
    )
    assert backup.returncode != 0
    assert "Symlink in DATA_DIR geweigerd: linked-external.txt" in backup.stderr
    assert not list((tmp_path / "backups").glob("*.tar.gz"))


def test_backup_rejects_a_fifo_inside_the_source_directory(tmp_path: Path) -> None:
    if os.name == "nt":
        # NTFS cannot host a POSIX FIFO, so exercise the same Bash script in WSL's
        # native /tmp filesystem while keeping the test runner on Windows.
        test_root = f"/tmp/spoortrack-backup-fifo-{uuid.uuid4().hex}"
        quoted_root = shlex.quote(test_root)
        command = "\n".join(
            (
                "set -u",
                f"test_root={quoted_root}",
                'trap \'rm -rf -- "$test_root"\' EXIT',
                'mkdir -p "$test_root/data" "$test_root/backups"',
                'mkfifo "$test_root/data/import.pipe"',
                (
                    'DATA_DIR="$test_root/data" BACKUP_DIR="$test_root/backups" '
                    f"bash {shlex.quote(_bash_path(BACKUP_SCRIPT))}"
                ),
            )
        )
        backup = subprocess.run(
            ["bash", "-lc", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    else:
        source = tmp_path / "data"
        source.mkdir()
        os.mkfifo(source / "import.pipe")
        backup = _run_script(
            BACKUP_SCRIPT,
            DATA_DIR=_bash_path(source),
            BACKUP_DIR=_bash_path(tmp_path / "backups"),
        )

    assert backup.returncode != 0
    assert "Niet-regulier item in DATA_DIR geweigerd: import.pipe" in backup.stderr


def test_restore_rejects_a_special_archive_member(tmp_path: Path) -> None:
    archive = tmp_path / "special-member.tar.gz"
    special = tarfile.TarInfo("named-pipe")
    special.type = tarfile.FIFOTYPE
    with tarfile.open(archive, "w:gz") as tar:
        tar.addfile(special)

    target = tmp_path / "restored"
    restore = _run_script(
        RESTORE_SCRIPT,
        BACKUP_FILE=_bash_path(archive),
        DATA_DIR=_bash_path(target),
    )
    assert restore.returncode != 0
    assert "Niet-regulier archive-item geweigerd: named-pipe" in restore.stderr
    assert not target.exists()
    assert not list(tmp_path.glob(".restored.restore.*"))
