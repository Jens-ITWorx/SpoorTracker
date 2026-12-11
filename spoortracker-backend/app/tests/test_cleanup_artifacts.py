from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPOSITORY_ROOT / "scripts" / "cleanup_artifacts.py"
SPEC = importlib.util.spec_from_file_location("cleanup_artifacts", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def _git(repository: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", *arguments],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    )


def test_cleanup_only_accepts_ignored_paths_without_tracked_content(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("audit-*.jpeg\npytest_tmp*/\n", encoding="utf-8")
    ignored = tmp_path / "audit-generated.jpeg"
    ignored.write_text("generated", encoding="utf-8")
    tracked = tmp_path / "audit-tracked.jpeg"
    tracked.write_text("source", encoding="utf-8")
    unignored = tmp_path / "source.txt"
    unignored.write_text("source", encoding="utf-8")
    tracked_dir = tmp_path / "pytest_tmp_tracked"
    tracked_dir.mkdir()
    (tracked_dir / "fixture.txt").write_text("source", encoding="utf-8")
    _git(tmp_path, "add", ".gitignore")
    _git(tmp_path, "add", "-f", "audit-tracked.jpeg", "pytest_tmp_tracked/fixture.txt")

    monkeypatch.setattr(MODULE, "REPO_ROOT", tmp_path)

    assert MODULE._is_ignored_untracked(ignored) is True
    assert MODULE._is_ignored_untracked(tracked) is False
    assert MODULE._is_ignored_untracked(tracked_dir) is False
    assert MODULE._is_ignored_untracked(unignored) is False
