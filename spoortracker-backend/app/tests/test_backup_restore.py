from __future__ import annotations

import os
import shlex
import sqlite3
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]


def _bash_path(path: Path) -> str:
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


def _make_source_data(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path / "trains.db")
    try:
        connection.execute(
            "CREATE TABLE proof (id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
        )
        connection.execute("INSERT INTO proof(value) VALUES ('round-trip-ok')")
        connection.commit()
    finally:
        connection.close()
    (path / "seen_mails.json").write_text('["message-1"]', encoding="utf-8")


def test_backup_and_restore_round_trip(tmp_path: Path) -> None:
    source = tmp_path / "source-data"
    backups = tmp_path / "backups"
    restored = tmp_path / "restored-data"
    _make_source_data(source)

    backup = _run_script(
        REPO_ROOT / "backup_data.sh",
        DATA_DIR=_bash_path(source),
        BACKUP_DIR=_bash_path(backups),
    )
    assert backup.returncode == 0, backup.stderr or backup.stdout
    archives = sorted(backups.glob("spoortracker_data_*.tar.gz"))
    assert len(archives) == 1

    restore = _run_script(
        REPO_ROOT / "restore_data.sh",
        BACKUP_FILE=_bash_path(archives[0]),
        DATA_DIR=_bash_path(restored),
    )
    assert restore.returncode == 0, restore.stderr or restore.stdout

    connection = sqlite3.connect(restored / "trains.db")
    try:
        value = connection.execute("SELECT value FROM proof").fetchone()[0]
    finally:
        connection.close()
    assert value == "round-trip-ok"
    assert (restored / "seen_mails.json").read_text(encoding="utf-8") == '["message-1"]'


def test_restore_refuses_nonempty_target_without_explicit_force(tmp_path: Path) -> None:
    source = tmp_path / "source-data"
    backups = tmp_path / "backups"
    target = tmp_path / "target-data"
    _make_source_data(source)
    target.mkdir()
    sentinel = target / "keep-me.txt"
    sentinel.write_text("do-not-overwrite", encoding="utf-8")

    backup = _run_script(
        REPO_ROOT / "backup_data.sh",
        DATA_DIR=_bash_path(source),
        BACKUP_DIR=_bash_path(backups),
    )
    assert backup.returncode == 0, backup.stderr or backup.stdout
    archive = next(backups.glob("spoortracker_data_*.tar.gz"))

    result = _run_script(
        REPO_ROOT / "restore_data.sh",
        BACKUP_FILE=_bash_path(archive),
        DATA_DIR=_bash_path(target),
    )
    assert result.returncode == 3
    assert sentinel.read_text(encoding="utf-8") == "do-not-overwrite"
